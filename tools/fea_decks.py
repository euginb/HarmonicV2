"""Деки C-постановки M_ov/1 под заявки очереди (CP-139, Д-184).

    python tools/fea_decks.py --all          # все fea/<ID>/M_ov-1 без job.inp
    python tools/fea_decks.py --id <ID>      # одна заявка
    python tools/fea_decks.py --all --force  # пересобрать существующие
    python tools/fea_decks.py --id <ID> --force --bc clamp   # ГУ зубьев заделка — справочно (Д-257)
    python tools/fea_decks.py --id <ID> --force --bc pin     # точечный шарнир — справочно (Д-259)

load.yaml берётся из fea/<ID>/M_ov-1/load.yaml (нет — экспорт egm.fea.export), дека из
tools/fea_inp.py: mode = mono → build_mono (K-mono, объёмная оболочка C3D20R, Д-255; разбор — новый
tools/fea_rows.py), иначе build_k(load, "free") (K-кольцо B32, сборный венец на болтах; разбор —
старый tools/fea_parse.py). Запись — job.inp + RUN.md рядом с заявкой.
"""
import argparse
import importlib.util
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from egm import fea as feam                       # noqa: E402

BC = "harm"                    # Д-259: паритет с mono_infl — гармонический шарнир; pin/clamp — справочно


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
    ld = yaml.safe_load(lp.read_text(encoding="utf-8"))
    deck = (fi.build_mono(ld, bc=BC) if str(ld.get("mode")) == "mono"
            else fi.build_k(ld, "free"))                                   # Д-255/257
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
    ap.add_argument("--bc", default="harm", choices=("harm", "pin", "clamp"))   # Д-259: K-mono ГУ зубьев
    a = ap.parse_args(argv)
    global BC
    BC = a.bc
    ids = [a.id] if a.id else sorted(p.parent.parent.name
                                     for p in (ROOT / "fea").glob("*/M_ov-1/request.yaml"))
    made, skip, bad = 0, 0, 0
    rows = yaml.safe_load((ROOT / "specs/ptk_configs.yaml").read_text(encoding="utf-8")) or []
    by = {str(r.get("id")): r for r in rows if isinstance(r, dict)}
    for cid in ids:
        if feam._mono_block(by.get(cid) or {}):            # Д-250: нереализуемые — деку не собрать
            print(f" {cid}: skip — нереализуемые ошибки (Д-250)")
            skip += 1
            continue
        try:
            p = build(cid, a.force)
        except (SystemExit, ValueError) as e:
            print(f" ! {cid}: {e}"); bad += 1; continue
        if p:
            n = p.read_text(encoding="utf-8").count("*STEP")
            print(f" {cid}: {p.relative_to(ROOT)} ({n} шагов)"); made += 1
        else:
            skip += 1
    print(f"дек собрано {made}, уже были {skip}, ошибок {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
