"""Один расчёт МКЭ по заявке — запуск ccx по образцу fea/*/run_ccx.sh (CP-139, Д-184).

    python tools/fea_run_one.py --request fea/<ID>/M_ov-1/request.yaml
    python tools/fea_run_one.py --request ... --dry-run
    CCX=/opt/ccx_2.22/ccx python tools/fea_run_one.py --request ...

Дека `job.inp` лежит рядом с заявкой; прогон идёт там же (ccx -i job → job.dat/frd/out).
Проверки как в run_ccx.sh: rc, *ERROR в job.out, «Job finished», непустой job.dat;
разбор → check.yaml: K-mono (монолит, объёмная дека C3D20R) — НОВЫЙ модуль tools/fea_rows.py,
остальные (K-free / K-pack — сборный венец на болтах, кольцо B32) — старый tools/fea_parse.py (Д-255);
затем tools/fea_result.py → result.yaml (C = МКЭ/формула, Д-185) и пересборка fea/registry.yaml. Итог пишется в заявку
(status/rc/check) и в журнал fea/RUNS-QUEUE.md.
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
JOURNAL = ROOT / "fea/RUNS-QUEUE.md"
ART = ("job.dat", "job.frd", "job.sta", "job.cvg", "job.12d", "job.inp.dat")


def sha(p):
    h = hashlib.sha256()
    h.update(Path(p).read_bytes())
    return h.hexdigest()


def find_ccx(explicit=""):
    for c in (explicit, os.environ.get("CCX", "")):
        if c:
            return c if Path(c).exists() or shutil.which(c) else ""
    for b in ("ccx", "ccx_2.22", "ccx_2.21", "ccx_2.20", "ccx.exe"):
        if shutil.which(b):
            return shutil.which(b)
    return ""


def parse(dirp, deck):
    frd = dirp / "job.frd"
    # Д-255: K-mono (монолит) разбирает НОВЫЙ tools/fea_rows.py; сборный венец на болтах
    # (K-free / K-pack, кольцо B32) — старый tools/fea_parse.py
    mono = '"case": "K-mono"' in deck.read_text(encoding="utf-8", errors="replace")[:20000]
    tool = "tools/fea_rows.py" if mono else "tools/fea_parse.py"
    cmd = [sys.executable, str(ROOT / tool), "--inp", str(deck),
           "--dat", str(dirp / "job.dat")]
    if frd.exists() and frd.stat().st_size:
        cmd += ["--frd", str(frd)]
    cmd += ["-o", str(dirp / "check.yaml")]
    with open(dirp / "parse.log", "w", encoding="utf-8") as f:
        rc = subprocess.call(cmd, stdout=f, stderr=subprocess.STDOUT)
    return rc


def main(argv):
    ap = argparse.ArgumentParser(description="один прогон ccx по заявке (Д-184)")
    ap.add_argument("--request", required=True)
    ap.add_argument("--ccx", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-parse", action="store_true")
    a = ap.parse_args(argv)

    req_p = Path(a.request).resolve()
    dirp = req_p.parent
    req = yaml.safe_load(req_p.read_text(encoding="utf-8")) or {}
    deck = dirp / "job.inp"
    case = dirp.parent.name
    print(f"заявка {req.get('config')} · {req.get('form')} · hash {req.get('key', {}).get('hash')}")
    if not deck.exists():
        print(" деки нет — собираю tools/fea_decks.py --id", case)
        subprocess.call([sys.executable, str(ROOT / "tools/fea_decks.py"), "--id", case])
    if not deck.exists():
        print(f" ! нет деки {deck.relative_to(ROOT)}: генератор её не собрал")
        return 2
    txt = deck.read_text(encoding="utf-8", errors="replace")
    if "** fea_inp " not in txt:
        print(" ! в деке нет шапки tools/fea_inp.py")
        return 2
    steps = txt.count("*STEP")
    run = ""
    for line in txt.splitlines():
        if line.startswith("** run:"):
            run = line.split(":", 1)[1].strip()
            break
    dsha = sha(deck)
    print(f" дека: {steps} шагов, прогон {run or '—'}, sha256 {dsha[:16]}…")
    if a.dry_run:
        print(f" [dry] cd {dirp.relative_to(ROOT)} && <ccx> -i job")
        return 0
    ccx = find_ccx(a.ccx)
    if not ccx:
        print(" ! ccx не найден: задайте --ccx / CCX= или PATH (ccx, ccx_2.22…)")
        return 3
    for name in ART:
        (dirp / name).unlink(missing_ok=True)
    with open(dirp / "job.out", "w", encoding="utf-8") as f:
        rc = subprocess.call([ccx, "-i", "job"], cwd=dirp, stdout=f, stderr=subprocess.STDOUT)
    out = (dirp / "job.out").read_text(encoding="utf-8", errors="replace")
    why = ""
    if rc != 0:
        why = f"ccx rc={rc}"
    elif any(l.startswith("*ERROR") for l in out.splitlines()):
        why = next(l for l in out.splitlines() if l.startswith("*ERROR"))
    elif "Job finished" not in out:
        why = "в job.out нет «Job finished»"
    elif not (dirp / "job.dat").exists() or (dirp / "job.dat").stat().st_size == 0:
        why = "job.dat пуст или отсутствует"
    ok = not why
    parsed = None
    res_rc = None
    if ok and not a.no_parse:
        parsed = parse(dirp, deck)
        if parsed != 0:
            why, ok = f"{tool.split('/')[-1]} упал (см. parse.log)", False
        else:
            res_rc = subprocess.call([sys.executable, str(ROOT / "tools/fea_result.py"),
                                      "--request", str(req_p)])
            if res_rc != 0:
                why, ok = "fea_result не собрал result.yaml (см. вывод выше)", False
    ddat = sha(dirp / "job.dat") if (dirp / "job.dat").exists() else "—"
    req["status"] = "done" if ok else "failed"
    req["run"] = {"date": datetime.now().strftime("%Y-%m-%d %H:%M"), "case": case,
                  "steps": steps, "deck_sha": dsha, "dat_sha": ddat, "ccx_rc": rc,
                  "parse_rc": parsed, "result_rc": res_rc, "why": why}
    req_p.write_text(yaml.safe_dump(req, allow_unicode=True, sort_keys=False), encoding="utf-8")
    if not JOURNAL.exists():
        JOURNAL.write_text("# Журнал очереди МКЭ (tools/fea_run_one.py, Д-184)\n\n"
                           "| дата | исполнение | форма | шагов | sha256 деки | sha256 .dat | итог |\n"
                           "|---|---|---|---|---|---|---|\n", encoding="utf-8")
    with open(JOURNAL, "a", encoding="utf-8") as f:
        f.write(f"| {req['run']['date']} | {case} | {req.get('form')} | {steps} | "
                f"{dsha[:16]} | {ddat[:16]} | {'ok' if ok else why} |\n")
    print(f" {'OK' if ok else 'ОШИБКА: ' + why}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
