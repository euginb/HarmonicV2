"""Очередь МКЭ: реестр → заявки под текущие исполнения → один скрипт запуска (CP-139, Д-184).

Одна команда:
    python tools/fea_queue.py            # реестр (если нет) + заявки + fea/run_queue.py
    python tools/fea_queue.py --dry-run  # только показать, что будет создано
    python tools/fea_queue.py --self-test

Заявка — fea/<ID>/_<форма>/request.yaml: ключ (params/coords/cat/hash) из egm.fea.ring_key,
поэтому заявка и будущий result.yaml считаются по одному ключу. Уже посчитанное (есть прогон
C с тем же hash) и уже поставленное в очередь не дублируется: повторный запуск идемпотентен.
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from egm import config, fea, ptk               # noqa: E402

FORM = "M_ov/1"
QUEUE = ROOT / "fea"
REQ = "request.yaml"


def _rows(cfg_path):
    d = yaml.safe_load(Path(cfg_path).read_text(encoding="utf-8")) or []
    rows = d if isinstance(d, list) else (d.get("configs") or d.get("rows") or [])
    return [r for r in rows if isinstance(r, dict)]


def _lim(cfg_path):
    d = config.load(Path(cfg_path))
    return ptk.load_config(d)[0]


def ensure_registry(dry=False):
    """Реестр МКЭ: fea/registry.yaml нет — собрать; есть — только проверить сборку."""
    reg = QUEUE / "registry.yaml"
    if not QUEUE.exists():
        if dry:
            return "реестр: каталога fea/ нет — будет создан"
        QUEUE.mkdir(parents=True, exist_ok=True)
    if not reg.exists():
        if dry:
            return "реестр: нет — будет собран"
        fea.write_registry(QUEUE)
        return f"реестр: собран, прогонов {len(fea.build_registry(QUEUE)['runs'])}"
    n = len(fea.build_registry(QUEUE)["runs"])
    return f"реестр: есть, прогонов {n}"


def planned(rows, lim, reg, dry=False):
    """Заявки под строки ptk_configs, которых нет ни в прогонах C, ни в очереди."""
    done = {r["hash"] for r in reg["runs"] if r["form"] == FORM and r["status"] == "accepted"}
    out, skip_done, skip_queue, errs, seen = [], 0, 0, [], set()
    for r in rows:
        if r.get("excluded"):
            continue
        rid = str(r.get("id") or "")
        if not rid:
            continue
        try:
            key = fea.ring_key(r, lim)
        except (KeyError, TypeError, ValueError) as e:
            errs.append(f"{rid}: ключ не собран — {e!r}")
            continue
        if key["hash"] in done:
            skip_done += 1
            continue
        p = QUEUE / rid / FORM.replace("/", "-") / REQ   # как у run_ccx.sh: M_ov-1
        if p.exists() or p in seen:
            skip_queue += 1
            continue
        seen.add(p)
        out.append({"run": f"{rid}__{FORM.replace('/', '_')}", "kind": "C", "form": FORM,
                    "config": rid, "geom_sha": str(r.get("geom_sha") or r.get("hash") or ""),
                    "key": {k: key[k] for k in ("limiter", "form", "params", "coords", "cat", "hash")},
                    "status": "pending", "created": date.today().isoformat(),
                    "exec": {k: r.get(k) for k in ("id", "u", "roller", "D", "B", "M", "M_by")},
                    "path": p})
    return out, skip_done, skip_queue, errs


RUNNER = '''"""Запуск очереди МКЭ (сгенерировано tools/fea_queue.py, Д-184).

    python fea/run_queue.py --list          # что в очереди (ничего не запускает)
    python fea/run_queue.py                 # запустить ccx по всем pending
    python fea/run_queue.py --limit 2       # только первые N
    python fea/run_queue.py --dry-run       # план без ccx

Перед прогоном проверяется наличие ccx (--ccx / CCX= / PATH): без него очередь не
трогается и заявки остаются pending. Каждый расчёт — отдельный вызов
tools/fea_run_one.py; упавший не останавливает очередь.
"""
import argparse
import shutil
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
QUEUE = Path(__file__).resolve().parent


def find_ccx(explicit=""):
    for c in (explicit, os.environ.get("CCX", "")):
        if c:
            return c if Path(c).exists() or shutil.which(c) else ""
    for b in ("ccx", "ccx_2.22", "ccx_2.21", "ccx_2.20", "ccx.exe"):
        if shutil.which(b):
            return shutil.which(b)
    return ""


def main(argv):
    ap = argparse.ArgumentParser(description="очередь МКЭ: запуск ccx по заявкам (Д-184)")
    ap.add_argument("--list", action="store_true", help="только показать очередь")
    ap.add_argument("--limit", type=int, default=0, help="не больше N расчётов")
    ap.add_argument("--dry-run", action="store_true", help="план без запуска ccx")
    ap.add_argument("--ccx", default="", help="путь к ccx (иначе CCX= или PATH)")
    a = ap.parse_args(argv)
    items = sorted(QUEUE.glob("*/*/request.yaml"))
    todo = [p for p in items if (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("status") == "pending"]
    if a.limit:
        todo = todo[:a.limit]
    if a.list:
        for p in todo:
            print(p.relative_to(ROOT).as_posix())
        print(f"в очереди: {len(todo)}")
        print("запуск: python fea/run_queue.py   (--dry-run — план, --limit N — первые N)")
        return 0
    if not todo:
        print("очередь пуста: все заявки не pending (см. fea/RUNS-QUEUE.md)")
        return 0
    ccx = find_ccx(a.ccx)
    if not ccx and not a.dry_run:
        print(f"ccx не найден: {len(todo)} заявок остаются pending. "
              "Задайте --ccx / CCX=/путь/к/ccx или добавьте ccx в PATH")
        return 2
    print(f"ccx: {ccx or '<dry-run>'}; заявок: {len(todo)}")
    bad = 0
    for i, p in enumerate(todo, 1):
        print(f"[{i}/{len(todo)}] {p.parent.parent.name}")
        cmd = [sys.executable, str(ROOT / "tools/fea_run_one.py"), "--request", str(p)]
        if a.ccx:
            cmd += ["--ccx", a.ccx]
        if a.dry_run:
            cmd += ["--dry-run"]
        rc = subprocess.call(cmd)
        bad += rc != 0
    print(f"готово: {len(todo) - bad}, с ошибкой: {bad}")
    print("дальше: check.yaml и result.yaml рядом с заявкой, fea/registry.yaml пересобран (Д-185)")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
'''

ONE = '''"""Один расчёт МКЭ по заявке (точка расширения, Д-184).

Заявка уже содержит ключ и параметры постановки. Сюда подключается решатель конкретного
исполнения (скрипт препроцессора/решателя/постпроцессора); на выходе — result.yaml по
схеме egm/fea.py (REQ) со status accepted и C = МКЭ/формула, затем registry пересобирается.
"""
import argparse
import sys
from pathlib import Path

import yaml


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--request", required=True)
    a = ap.parse_args(argv)
    req = yaml.safe_load(Path(a.request).read_text(encoding="utf-8")) or {}
    print(f"заявка {req.get('config')} · {req.get('form')} · hash {req['key']['hash']}")
    print("решатель не подключён: заполните tools/fea_run_one.py (Д-184),")
    print("результат — fea/<ID>/<форма>/result.yaml по схеме egm/fea.py")
    return 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
'''


def write_all(items, dry=False):
    made = 0
    for it in items:
        p = it["path"]
        if dry:
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(yaml.safe_dump({k: v for k, v in it.items() if k != "path"},
                                    allow_unicode=True, sort_keys=False), encoding="utf-8")
        made += 1
    if not dry:
        (QUEUE / "run_queue.py").write_text(RUNNER, encoding="utf-8")
        w = ROOT / "tools/fea_run_one.py"
        if not w.exists():
            w.write_text(ONE, encoding="utf-8")
    return made


def self_test():
    lim = _lim(ROOT / "specs/ptk_input.yaml")
    rows = _rows(ROOT / "specs/ptk_configs.yaml")
    reg = fea.build_registry(QUEUE)
    items, sd, sq, errs = planned(rows, lim, reg, dry=True)
    assert not errs, errs[:3]
    assert len({i["path"] for i in items}) == len(items), "дубли путей"
    for i in items[:3]:
        assert i["key"]["hash"] == fea._hash(i["form"], i["key"]["params"])
    print(f"self-test OK: строк {len(rows)}, в очередь {len(items)}, уже посчитано {sd}, уже в очереди {sq}")
    return 0


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", default="specs/ptk_configs.yaml")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    msg = ensure_registry(a.dry_run)
    lim = _lim(ROOT / "specs/ptk_input.yaml")
    rows = _rows(ROOT / a.configs)
    reg = fea.build_registry(QUEUE)
    items, sd, sq, errs = planned(rows, lim, reg, a.dry_run)
    made = write_all(items, a.dry_run)
    if not a.dry_run:
        import subprocess
        subprocess.call([sys.executable, str(ROOT / "tools/fea_decks.py"), "--all"])
    print(msg)
    print(f"строк {len(rows)}: в очередь {made}, уже посчитано {sd}, уже в очереди {sq}, ошибок {len(errs)}")
    for e in errs[:5]:
        print(" !", e)
    if not a.dry_run:
        print("дальше: python fea/run_queue.py --list   # очередь")
        print("        python fea/run_queue.py          # запуск ccx по всей очереди")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
