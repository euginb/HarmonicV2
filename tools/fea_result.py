"""Сборка result.yaml из check.yaml — шаг цепочки МКЭ (Д-184/Д-185).

    python tools/fea_result.py --request fea/<ID>/M_ov-1/request.yaml
    python tools/fea_result.py --all [--dry-run]

C = МКЭ/формула по величинам постановки. w1 — амплитуда m = 2 радиального прогиба шага
«load» (нагрузка 1 Н·м) к formula.w1 из load.yaml. s1 в эту постановку не входит: дека
пишет только *NODE FILE U (напряжений в job.dat нет), поэтому C по s1 не выдумывается —
поле остаётся пустым, apply_ring берёт 1.0. Появится *EL FILE S — добавится и s1.
Статус: accepted, если все C в [C_MIN, C_MAX]; иначе returned (модель/дека под вопросом).
Реестр fea/registry.yaml пересобирается сразу (--no-registry — не пересобирать).
"""
import argparse
import math
import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from egm import fea  # noqa: E402


def amp2(step):
    """Амплитуда гармоники m = 2 шага check.yaml (ключи 2 / "2" после YAML)."""
    h = (step or {}).get("harm") or {}
    q = h.get(2) if h.get(2) is not None else h.get("2")
    if isinstance(q, dict) and q.get("amp") is not None:
        return float(q["amp"])
    w = (step or {}).get("w_rad") or {}
    if w.get("dD") is not None:                      # запасной путь: размах/2
        return float(w["dD"]) / 2.0
    return None


def c_mono(chk):
    """Монолит (mode mono, Д-249): в шаге load гармоника m = 2 гаснет фазами рядов
    0/90/180/270 — сверка идёт по гармоникам m = 2…6 (compare, basis section). C — отношение
    МКЭ/формула (поле ratio) по наибольшей по |ref| гармонике шага load.
    -> (C, m, compare ok) или (None, None, False)."""
    cmp_ = (chk.get("compare") or {}).get("load") or {}
    hh = cmp_.get("harm") or {}
    best = None
    for m, r in hh.items():
        if not isinstance(r, dict) or r.get("ratio") is None:
            continue
        A = math.hypot(float(r.get("ref_a") or 0.0), float(r.get("ref_b") or 0.0))
        if best is None or A > best[0]:
            best = (A, str(m), float(r["ratio"]))
    if best is None:
        return None, None, False
    return best[2], best[1], bool(cmp_.get("ok"))


def build(req_p, dry=False, st_force="", quiet=False):
    d = req_p.parent
    req = yaml.safe_load(req_p.read_text(encoding="utf-8")) or {}
    lp, cp = d / "load.yaml", d / "check.yaml"
    if not lp.exists():
        return None, "нет load.yaml (дека не через fea_decks.py)"
    if not cp.exists():
        return None, "нет check.yaml (ccx/fea_parse не отработали)"
    load = yaml.safe_load(lp.read_text(encoding="utf-8")) or {}
    chk = yaml.safe_load(cp.read_text(encoding="utf-8")) or {}
    kind = str(req.get("kind") or "C")
    if kind != "C":
        return None, f"kind {kind}: собирается только C (K — паритет кода, другая пара величин)"
    formula = load.get("formula") or {}
    wf = formula.get("w1")
    if not wf:
        return None, "в load.yaml нет formula.w1"
    steps = chk.get("steps") or []
    if not steps:
        return None, "в check.yaml нет steps"
    step = next((s for s in steps if s.get("name") == "load"), steps[0])
    mode = str(load.get("mode") or "").lower()
    note = "C по w1; s1 не входит в постановку (нет *EL FILE S)"
    if mode == "mono":                               # Д-252: m = 2 гаснет фазами рядов
        cw, hm, cmp_ok = c_mono(chk)
        if cw is None:
            return None, "mono: в compare шага load нет ratio (сверка section не прошла)"
        w1 = cw * float(wf)
        C = {"w1": cw}
        st_force = st_force or ("" if cmp_ok else "returned")
        note = (f"C по w1; mono: гармоника m = {hm} шага load (m = 2 гаснет фазами рядов "
                f"0/90/180/270), сверка section {'ok' if cmp_ok else 'НЕ ok'}; "
                f"s1 не входит в постановку (нет *EL FILE S)")
    else:
        w1 = amp2(step)
        if w1 is None:
            return None, "в check.yaml нет амплитуды m = 2 у шага load"
        C = {"w1": w1 / float(wf)}
    st = st_force or ("accepted" if all(fea.C_MIN <= v <= fea.C_MAX for v in C.values())
                      else "returned")
    doc = {"run": f"{req.get('config')}/{d.name}", "kind": kind, "form": "M_ov/1",
           "config": req.get("config"), "geom_sha": req.get("geom_sha") or req["key"]["hash"],
           "key": load.get("key") or req.get("key"), "results": {"w1": round(w1, 9)},
           "formula": {"w1": round(float(wf), 12)},
           "C": {q: round(v, 6) for q, v in C.items()}, "status": st,
           "note": note, "date": str(date.today())}
    if not quiet:
        print(f" {req.get('config')}/{d.name}: w1 МКЭ {w1:.6g} / формула {float(wf):.6g} "
              f"= C {C['w1']:.4f} → {st}")
    if not dry:
        (d / "result.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False),
                                       encoding="utf-8")
    return doc, ""


def main(argv):
    ap = argparse.ArgumentParser(description="result.yaml из check.yaml (Д-185)")
    ap.add_argument("--request", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--status", default="", choices=("", "accepted", "returned", "rejected"))
    ap.add_argument("--no-registry", action="store_true")
    a = ap.parse_args(argv)
    if a.request:
        items = [Path(a.request).resolve()]
    elif a.all:
        items = [p for p in sorted((ROOT / "fea").glob("*/*/request.yaml"))]
    else:
        ap.error("нужен --request <путь> или --all")
    made, skip = 0, []
    for p in items:
        doc, why = build(p, dry=a.dry_run, st_force=a.status)
        if doc is None:
            skip.append((p, why))
            continue
        made += 1
    print(f"result.yaml: собрано {made}, пропущено {len(skip)}")
    for p, why in skip[:12]:
        print(f" - {p.parent.parent.name}/{p.parent.name}: {why}")
    if len(skip) > 12:
        print(f" … ещё {len(skip) - 12}")
    if made and not a.dry_run and not a.no_registry:
        fea.write_registry()
        print("реестр: fea/registry.yaml пересобран")
    return 0 if made or not skip else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
