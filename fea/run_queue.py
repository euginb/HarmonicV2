"""Запуск очереди МКЭ (сгенерировано tools/fea_queue.py, Д-184).

    python fea/run_queue.py --list     # что в очереди
    python fea/run_queue.py            # прогнать все pending
Каждый расчёт — отдельный вызов tools/fea_run_one.py; упавший не останавливает очередь.
"""
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
QUEUE = Path(__file__).resolve().parent


def main(argv):
    items = sorted(QUEUE.glob("*/*/request.yaml"))
    todo = [p for p in items if (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("status") == "pending"]
    if "--list" in argv:
        for p in todo:
            print(p.relative_to(ROOT).as_posix())
        print(f"в очереди: {len(todo)}")
        return 0
    bad = 0
    for i, p in enumerate(todo, 1):
        print(f"[{i}/{len(todo)}] {p.parent.parent.name}")
        rc = subprocess.call([sys.executable, str(ROOT / "tools/fea_run_one.py"), "--request", str(p)])
        bad += rc != 0
    print(f"готово: {len(todo) - bad}, с ошибкой: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
