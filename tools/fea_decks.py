"""Деки C-постановки M_ov/1 под заявки очереди (CP-139, Д-184).

    python tools/fea_decks.py --all          # все fea/<ID>/M_ov-1 без job.inp
    python tools/fea_decks.py --id <ID>      # одна заявка
    python tools/fea_decks.py --all --force  # пересобрать существующие

load.yaml берётся из fea/<ID>/M_ov-1/load.yaml (нет — экспорт egm.fea.export), дека —
build_k(load, "free") из tools/fea_inp.py, запись — job.inp + RUN.md рядом с заявкой.
"""
import argparse
import importlib.util
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from egm import fea as feam                       # noqa: E402


def _inp():
    sp = importlib.util.spec_from_file_location("fea_inp", ROOT / "tools/fea_inp.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def build(cid, force=False):
    fi = _inp()
    sub = ROOT / "fea" / cid / "M_ov-1"
    deck_p = sub / "job.inp"
    if deck_p.exists() and not force:
        return None
    lp = sub / "load.yaml"
    if not lp.exists():
        feam.export(cid)
    if not lp.exists():
        raise SystemExit(f"нет {lp.relative_to(ROOT)}")
    deck = fi.build_k(yaml.safe_load(lp.read_text(encoding="utf-8")), "free")
    sub.mkdir(parents=True, exist_ok=True)
    deck.meta["run"] = fi.RUN_NO or (fi._prev_run(deck_p) + 1)
    deck_p.write_text(deck.text(), encoding="utf-8")
    (sub / "RUN.md").write_text(fi.report(deck, deck_p), encoding="utf-8")
    return deck_p


def main(argv):
    ap = argparse.ArgumentParser(description="деки M_ov/1 по заявкам (Д-184)")
    ap.add_argument("--id")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    ids = [a.id] if a.id else sorted(p.parent.parent.name
                                     for p in (ROOT / "fea").glob("*/M_ov-1/request.yaml"))
    made, skip, bad, mono = 0, 0, 0, 0
    for cid in ids:
        try:
            p = build(cid, a.force)
        except (SystemExit, ValueError) as e:
            if "mode = mono" in str(e):
                mono += 1; continue
            print(f" ! {cid}: {e}"); bad += 1; continue
        if p:
            n = p.read_text(encoding="utf-8").count("*STEP")
            print(f" {cid}: {p.relative_to(ROOT)} ({n} шагов)"); made += 1
        else:
            skip += 1
    if mono:
        print(f" mono: {mono} заявок — экспорт нагрузки mono не готов (CP-136c)")
    print(f"дек собрано {made}, уже были {skip}, ошибок {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
