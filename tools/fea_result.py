"""Сборка result.yaml из check.yaml — шаг цепочки МКЭ (Д-184/Д-185, Д-252, Д-254).

    python tools/fea_result.py --request fea/<ID>/M_ov-1/request.yaml
    python tools/fea_result.py --all [--dry-run]

C = МКЭ/формула по величинам постановки. free/pack: w1 — амплитуда m = 2 радиального
прогиба шага «load» (нагрузка 1 Н·м) к formula.w1 из load.yaml.
mono — два вида check.yaml:
  * basis = rows (Д-255, НОВЫЙ модуль tools/fea_rows.py, объёмная дека C3D20R K-mono):
    сверка u_r по рядам с rows_w (m = 2…6); results.w1 = max|w| МКЭ, formula.w1 = max|w|
    эталон, C = got/ref; s1 — справочно (s1_info), в C не входит; partial не ставится —
    прогон полный (usable, калибровка по Д-249/Д-185);
  * basis = section (старые mono-деки B32, Д-252/Д-254, разбор старым tools/fea_parse.py):
    m = 2 гаснет фазами рядов 0/90/180/270 — сверка по compare (гармоники m = 2…6);
    определяющая — наибольшая по |ref| гармоника шага load: results.w1 = |got| (МКЭ),
    formula.w1 = |ref| (эталон), C = |got|/|ref|; partial: true — частичная проверка
    (m = 4), в калибровку не входит (usable: false; статус «проверено частично», [✓m4]).
s1 в C не входит: у K-mono дека пишет *EL FILE S, но σ_θ идёт только в s1_info (справочно,
Д-255); apply_ring берёт C_s = 1 до первого прогона и решения по s1.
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
    """Старая mono-дека B32 (Д-249/Д-254, basis section): определяющая гармоника шага load —
    наибольшая по |ref| в compare. -> (C, m, compare ok, |ref|, |got|) или (None,)*5.
    Д-255: для монолита используется НОВЫЙ модуль tools/fea_rows.py (basis rows) и c_mono не нужен."""
    cmp_ = (chk.get("compare") or {}).get("load") or {}
    hh = cmp_.get("harm") or {}
    best = None
    for m, r in hh.items():
        if not isinstance(r, dict):
            continue
        ref = math.hypot(float(r.get("ref_a") or 0.0), float(r.get("ref_b") or 0.0))
        got = math.hypot(float(r.get("got_a") or 0.0), float(r.get("got_b") or 0.0))
        if ref <= 0:
            continue
        if best is None or ref > best[0]:
            best = (ref, str(m), got / ref, got)
    if best is None:
        return None, None, False, None, None
    return best[2], best[1], bool(cmp_.get("ok")), best[0], best[3]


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
    partial = False
    s1i = None
    bc_m = "clamp"
    if mode == "mono" and chk.get("basis") == "rows":     # Д-255: объёмная дека, сверка по рядам
        bc_m = chk.get("bc", "clamp")                      # Д-257: pin — эталон, clamp — справочно
        w1, wfu = float(chk["w_max_fe"]), float(chk["w_max_ref"])
        if wfu <= 0:
            return None, "mono (rows): w_max_ref = 0 в check.yaml"
        C = {"w1": round(w1 / wfu, 6)}
        st_force = st_force or ("returned" if bc_m != "harm" or not chk.get("ok") else "")  # Д-259
        s1i = chk.get("s1_info")
        if s1i and (load.get("formula") or {}).get("s1_h_tw"):              # Д-261
            s1h = float(load["formula"]["s1_h_tw"])
            s1i = {**s1i, "formula_tw": s1h, "ratio_tw": round(float(s1i["fe"]) / s1h, 6)}
        note = (f"mono (Д-255/257/259): объёмная дека C3D20R (tools/fea_rows.py), bc {bc_m}"
                + ("" if bc_m == "harm" else " ≠ эталон harm — справочно (Д-259)")
                + "; сверка rows_w по рядам m = 2…6; results.w1 = max|w| МКЭ по рядам и окружности, "
                  "formula.w1 = max|w| эталон, C = got/ref; s1 — справочно (s1_info), в C не входит")
    elif mode == "mono":                             # Д-252/Д-254: старая дека B32 — паритет кольца
        cw, hm, cmp_ok, ref, got = c_mono(chk)
        if cw is None:
            return None, "mono: в compare шага load нет гармоник (сверка section не прошла)"
        w1, wfu, partial = got, ref, True
        C = {"w1": round(cw, 6)}
        st_force = st_force or ("" if cmp_ok else "returned")
        note = (f"mono: гармоника m = {hm} шага load (m = 2 гаснет фазами рядов 0/90/180/270), "
                f"сверка section {'ok' if cmp_ok else 'НЕ ok'}; results.w1 = |got| МКЭ, "
                f"formula.w1 = |ref| эталон, C = |got|/|ref| — частичная проверка (Д-254), "
                f"в калибровку не входит; s1 не входит в постановку (нет *EL FILE S)")
    else:
        w1 = amp2(step)
        if w1 is None:
            return None, "в check.yaml нет амплитуды m = 2 у шага load"
        wfu = float(wf)
        C = {"w1": w1 / float(wf)}
        note = "C по w1; s1 не входит в постановку (нет *EL FILE S)"
    st = st_force or ("accepted" if all(fea.C_MIN <= v <= fea.C_MAX for v in C.values())
                      else "returned")
    doc = {"run": f"{req.get('config')}/{d.name}", "kind": kind, "form": "M_ov/1",
           "config": req.get("config"), "geom_sha": req.get("geom_sha") or req["key"]["hash"],
           "key": load.get("key") or req.get("key"), "results": {"w1": round(w1, 9)},
           "formula": {"w1": round(float(wfu), 12)},
           "C": {q: round(v, 6) for q, v in C.items()}, "status": st}
    if partial:
        doc["partial"] = True
    if s1i:
        doc["s1_info"] = s1i
    if mode == "mono" and chk.get("basis") == "rows":
        doc["bc"] = bc_m                                    # Д-257: ГУ зубьев деки
        twv = next((c.get("rows_w_twist") for c in (load.get("cases") or [])
                    if c.get("rows_w_twist") is not None), 1.0)
        doc["tw"] = float(twv)                              # Д-261: кручение эталона rows_w
        tev = next((c.get("rows_w_edge") for c in (load.get("cases") or [])
                    if c.get("rows_w_edge") is not None), 0.0)
        doc["te"] = float(tev)                              # Д-263: Сен-Венан эталона rows_w
    doc["note"], doc["date"] = note, str(date.today())
    if not quiet:
        print(f" {req.get('config')}/{d.name}: w1 МКЭ {w1:.6g} / эталон {wfu:.6g} "
              f"= C {C['w1']:.4f} → {st}{' (частично)' if partial else ''}")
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
