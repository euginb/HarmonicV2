"""Запуск очереди МКЭ (сгенерировано tools/fea_queue.py, Д-184; Д-254).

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
    cnt = {"pending": 0, "stale": 0, "skip": 0, "done": 0, "failed": 0}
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
              f"done: {cnt['done']}, failed: {cnt['failed']}")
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
