"""Очередь МКЭ: реестр → заявки под текущие исполнения → один скрипт запуска (CP-139, Д-184).

Одна команда:
    python tools/fea_queue.py              # реестр (если нет) + статусы + заявки + fea/run_queue.py
    python tools/fea_queue.py --dry-run    # только показать, что будет создано
    python tools/fea_queue.py --purge-stale  # перенести stale-заявки в fea/_stale/ (Д-254)
    python tools/fea_queue.py --self-test

Заявка — fea/<ID>/M_ov-1/request.yaml: ключ (params/coords/cat/hash) из egm.fea.ring_key,
поэтому заявка и будущий result.yaml считаются по одному ключу. Уже посчитанное (есть прогон
C с тем же hash) и уже поставленное в очередь не дублируется: повторный запуск идемпотентен.

Д-254 (по ревью М rev21.6): sweep() сверяет существующие заявки с текущим ptk_configs —
  stale  — ID нет в ptk_configs / строка excluded / ключ устарел (hash ≠ ring_key);
  skip   — строка с нереализуемыми ошибками (Д-250): деку не собрать;
  pending — было stale, ключ снова совпал.
Заявки не удаляются: stale переносятся в fea/_stale/<ID>/<форма>/ (--purge-stale).
"""
import argparse
import json
import shutil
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
STALE_DIR = "_stale"


def _rows(cfg_path):
    d = yaml.safe_load(Path(cfg_path).read_text(encoding="utf-8")) or []
    rows = d if isinstance(d, list) else (d.get("configs") or d.get("rows") or [])
    return [r for r in rows if isinstance(r, dict)]


def _lim(cfg_path):
    d = config.load(Path(cfg_path))
    return ptk.load_config(d)[0]


def _req(p):
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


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


def sweep(rows, lim, dry=False, reg=None):
    """Д-254: статусы существующих заявок по текущим ptk_configs (stale / skip / pending).
    Д-266: дубль геометрии — hash уже у принятого прогона (другой ID) или у другой
    pending-заявки: status same_as, поле same_as: <run> (деку не собирать и не запускать)."""
    reg = fea.build_registry(QUEUE) if reg is None else reg
    acc = {}
    for x in sorted(reg["runs"], key=lambda z: z["run"]):
        if x["kind"] == "C" and x["status"] == "accepted" and x["form"] == FORM:
            acc.setdefault(x["hash"], []).append((x["run"], str(x.get("config") or "")))
    by_id = {str(r.get("id")): r for r in rows if r.get("id")}
    res = {"stale": [], "skip": [], "revived": [], "same_as": [], "ok": 0}
    pend = {}
    for p in sorted(QUEUE.glob("*/*/request.yaml")):
        req = _req(p)
        st = req.get("status")
        if st in ("done", "failed"):
            continue
        cid = str(req.get("config") or p.parent.parent.name)
        name = f"{p.parent.parent.name}/{p.parent.name}"
        r = by_id.get(cid)
        old = (req.get("key") or {}).get("hash")
        new, why, kh, same = st, "", None, req.get("same_as")
        if r is None:
            new, why = "stale", "ID нет в specs/ptk_configs.yaml"
        elif r.get("excluded"):
            new, why = "stale", "строка excluded"
        else:
            try:
                kh = fea.ring_key(r, lim)["hash"]
            except (KeyError, TypeError, ValueError) as e:
                new, why = "stale", f"ключ не собран — {e!r}"
            if kh and kh != old:
                new, why = "stale", f"ключ устарел: hash {old} → {kh}"
            elif kh and fea._mono_block(r):
                new, why = "skip", f"нереализуемые ошибки (Д-250): {fea._mono_block(r)[0]}"
            elif kh and kh in pend:
                same = pend[kh]
                new, why = "same_as", f"дубль геометрии: same_as {same} (Д-266)"
            elif kh and any(c != cid for _, c in acc.get(kh, [])):
                same = [rn for rn, c in acc[kh] if c != cid][0]
                new, why = "same_as", f"дубль геометрии: same_as {same} (Д-266)"
            elif kh and st == "stale":
                new, why = "pending", ""
            if kh and new in ("pending", "same_as"):
                pend.setdefault(kh, name)
        if new == st and (req.get("reason") or "") == why and same == req.get("same_as"):
            res["ok"] += 1
            continue
        if new == "pending":
            res["revived"].append((cid, ""))
        elif new in res:
            res[new].append((cid, why))
        if not dry:
            req["status"], req["reason"] = new, why
            if same:
                req["same_as"] = same
            else:
                req.pop("same_as", None)
            p.write_text(yaml.safe_dump(req, allow_unicode=True, sort_keys=False),
                         encoding="utf-8")
    return res


def purge_stale(dry=False):
    """Д-254: stale-заявки → fea/_stale/<ID>/<форма>/ (данные не удаляются)."""
    moved = []
    for p in sorted(QUEUE.glob("*/*/request.yaml")):
        if _req(p).get("status") != "stale":
            continue
        dst = QUEUE / STALE_DIR / p.parent.parent.name / p.parent.name
        k = 1
        while dst.exists():
            k += 1
            dst = dst.with_name(f"{p.parent.name}_dup{k}")
        moved.append(f"{p.parent.parent.name}/{p.parent.name}")
        if not dry:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p.parent), str(dst))
    return moved


def planned(rows, lim, reg, dry=False):
    """Заявки под строки ptk_configs, которых нет ни в прогонах C, ни в очереди.
    Д-266: дубль геометрии — одна заявка на hash (вторая строка не планируется)."""
    done = {r["hash"] for r in reg["runs"] if r["form"] == FORM and r["status"] == "accepted"}
    qhash = set()
    for p in sorted(QUEUE.glob("*/*/request.yaml")):
        q = _req(p)
        h = (q.get("key") or {}).get("hash")
        if h and q.get("status") not in ("done", "failed"):
            qhash.add(h)
    out, skip_done, skip_queue, skip_same, errs, seen = [], 0, 0, 0, [], set()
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
        if key["hash"] in qhash:          # Д-266: дубль геометрии — одна заявка на hash
            skip_same += 1
            continue
        seen.add(p)
        qhash.add(key["hash"])
        out.append({"run": f"{rid}__{FORM.replace('/', '_')}", "kind": "C", "form": FORM,
                    "config": rid, "geom_sha": str(r.get("geom_sha") or r.get("hash") or ""),
                    "key": {k: key[k] for k in ("limiter", "form", "params", "coords", "cat", "hash")},
                    "status": "pending", "created": date.today().isoformat(),
                    "exec": {k: r.get(k) for k in ("id", "u", "roller", "D", "B", "M", "M_by")},
                    "path": p})
    return out, skip_done, skip_queue, skip_same, errs


RUNNER = '''"""Запуск очереди МКЭ (сгенерировано tools/fea_queue.py, Д-184; Д-254).

    python fea/run_queue.py --list           # что в очереди: pending (stale/skip — счётчиком)
    python fea/run_queue.py                  # запустить ccx по всем pending
    python fea/run_queue.py --limit 2        # только первые N
    python fea/run_queue.py --dry-run        # план без ccx
    python fea/run_queue.py --purge-stale    # перенести stale-заявки в fea/_stale/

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


def status_of(p):
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("status") or ""


def purge(dry=False):
    """Д-254: stale-заявки → fea/_stale/<ID>/<форма>/ (не удаляются)."""
    moved = []
    for p in sorted(QUEUE.glob("*/*/request.yaml")):
        if status_of(p) != "stale":
            continue
        dst = QUEUE / "_stale" / p.parent.parent.name / p.parent.name
        k = 1
        while dst.exists():
            k += 1
            dst = dst.with_name(f"{p.parent.name}_dup{k}")
        moved.append(f"{p.parent.parent.name}/{p.parent.name}")
        if not dry:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p.parent), str(dst))
    return moved


def main(argv):
    ap = argparse.ArgumentParser(description="очередь МКЭ: запуск ccx по заявкам (Д-184, Д-254)")
    ap.add_argument("--list", action="store_true", help="только показать очередь")
    ap.add_argument("--limit", type=int, default=0, help="не больше N расчётов")
    ap.add_argument("--dry-run", action="store_true", help="план без запуска ccx")
    ap.add_argument("--ccx", default="", help="путь к ccx (иначе CCX= или PATH)")
    ap.add_argument("--purge-stale", action="store_true",
                    help="перенести stale-заявки в fea/_stale/")
    a = ap.parse_args(argv)
    if a.purge_stale:
        mv = purge(a.dry_run)
        print(f"в fea/_stale/: {len(mv)}" + (" (dry-run)" if a.dry_run else " заявок перенесено"))
    items = sorted(QUEUE.glob("*/*/request.yaml"))
    cnt = {"pending": 0, "stale": 0, "skip": 0, "same_as": 0, "done": 0, "failed": 0}
    todo = []
    for p in items:
        st = status_of(p)
        cnt[st] = cnt.get(st, 0) + 1
        if st == "pending":
            todo.append(p)
    if a.limit:
        todo = todo[:a.limit]
    if a.list:
        for p in todo:
            print(p.relative_to(ROOT).as_posix())
        print(f"в очереди pending: {len(todo)}; stale: {cnt['stale']}, skip: {cnt['skip']}, "
              f"same_as: {cnt['same_as']}, done: {cnt['done']}, failed: {cnt['failed']}")
        print("запуск: python fea/run_queue.py   (--dry-run — план, --limit N — первые N, "
              "--purge-stale — stale в fea/_stale/)")
        return 0
    if not todo:
        print("очередь пуста: pending-заявок нет (см. fea/RUNS-QUEUE.md)")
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
    print("        тот же .frd, но новый эталон/критерий (без ccx) — python tools/fea_recheck.py (Д-263)")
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
    items, sd, sq, sm, errs = planned(rows, lim, reg, dry=True)
    assert not errs, errs[:3]
    assert len({i["path"] for i in items}) == len(items), "дубли путей"
    for i in items[:3]:
        assert i["key"]["hash"] == fea._hash(i["form"], i["key"]["params"])
    sw = sweep(rows, lim, dry=True, reg=reg)
    print(f"self-test OK: строк {len(rows)}, в очередь {len(items)}, уже посчитано {sd}, уже в очереди {sq}, "
          f"дублей {sm}; stale {len(sw['stale'])}, skip {len(sw['skip'])}, same_as {len(sw['same_as'])}")
    return 0


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", default="specs/ptk_configs.yaml")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--purge-stale", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    msg = ensure_registry(a.dry_run)
    lim = _lim(ROOT / "specs/ptk_input.yaml")
    rows = _rows(ROOT / a.configs)
    reg = fea.build_registry(QUEUE)
    sw = sweep(rows, lim, a.dry_run, reg)
    if a.purge_stale:
        mv = purge_stale(a.dry_run)
        print(f"в fea/_stale/: {len(mv)} заявок")
    items, sd, sq, sm, errs = planned(rows, lim, reg, a.dry_run)
    made = write_all(items, a.dry_run)
    if not a.dry_run:
        import subprocess
        subprocess.call([sys.executable, str(ROOT / "tools/fea_decks.py"), "--all"])
    print(msg)
    print(f"заявки: stale {len(sw['stale'])}, skip {len(sw['skip'])}, same_as {len(sw['same_as'])}, "
          f"снова pending {len(sw['revived'])}, без изменений {sw['ok']}")
    print(f"строк {len(rows)}: в очередь {made}, уже посчитано {sd}, уже в очереди {sq}, "
          f"дублей геометрии {sm}, ошибок {len(errs)}")
    for e in errs[:5]:
        print(" !", e)
    if not a.dry_run:
        print("дальше: python fea/run_queue.py --list   # очередь")
        print("        python fea/run_queue.py          # запуск ccx по всей очереди")
        print("        python fea/run_queue.py --purge-stale  # stale → fea/_stale/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
