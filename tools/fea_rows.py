"""fea_rows — разбор K-mono (Д-255): job.frd → check.yaml, сверка прогиба по рядам с rows_w (Д-249).

НОВЫЙ модуль для МОНОЛИТА (K-mono, объёмная оболочка C3D20R, tools/fea_inp.build_mono).
СБОРНЫЙ ВЕНЕЦ НА БОЛТАХ (K-free / K-pack, балочное кольцо B32) разбирает СТАРЫЙ модуль
tools/fea_parse.py — он этим файлом не заменяется (выбор модуля — tools/fea_run_one.py).

    python tools/fea_rows.py --inp fea/<ID>/M_ov-1/job.inp --frd .../job.frd -o .../check.yaml
    python tools/fea_rows.py --self-test

w_ряд(θ) — u_r, усреднённый по сечению: Симпсон по толщине (r: 1/6, 4/6, 1/6), трапеция по z
в [z0, z1]. DFT m = 2…6 против rows_w; C(ряд, m) = проекция got на ref, если |ref| ≥ 5 % max
по гармонике и сама гармоника ≥ 1 % общего max (Д-257; раньше — 5 % общего max).
C.w1 = max|w| МКЭ / max|w| эталона (m = 2…6, по рядам и окружности). s1 — справочно (s1_info;
σ_θ, гармоники m = 2…12; против s1_h из load.yaml, если есть, иначе s1; в C не входит).
bc в check.yaml — ГУ зубьев деки (Д-257): pin — эталон (шарнир), clamp — справочно (нет поля — clamp).
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from egm import fea                                   # noqa: E402

AMP_MAJOR = 0.05     # Д-263: главная пара — |ref| ≥ 5 % общего max → окно C (Д-185)
RES_MINOR = 0.02     # Д-263: малая пара — |got − ref| ≤ 2 % общего max (векторно)

FL = re.compile(r"[-+]?\d\.\d+E[-+]\d+", re.I)


def read_frd(p):
    """Узлы (xyz) и блоки результатов (.frd) → (xyz, [(имя блока, {узел: значения})])."""
    xyz, blocks, cur = {}, [], None
    for ln in open(p, encoding="latin-1"):
        if ln.startswith("    2C"):
            cur = "xyz"
        elif ln.startswith(" -4"):
            blocks.append((ln.split()[1], {}))
            cur = "res"
        elif ln.startswith(" -3"):
            cur = None
        elif ln.startswith(" -1") and cur:
            v = [float(x) for x in FL.findall(ln[13:])]
            (xyz if cur == "xyz" else blocks[-1][1])[int(ln[3:13])] = v
    return xyz, blocks


def last(blocks, name):
    """Последний блок с именем name (DISP, STRESS, …)."""
    b = [d for n, d in blocks if n.upper().startswith(name)]
    return b[-1] if b else {}


def meta_of(inp):
    """Шапка `** fea_inp {…}` из job.inp."""
    for ln in Path(inp).read_text(encoding="utf-8").splitlines():
        if ln.startswith("** fea_inp "):
            return json.loads(ln[len("** fea_inp "):])
    raise SystemExit("нет шапки fea_inp")


def dft(w, N, ms):
    """Гармоники m из ms: {m: (a, b)} для w = Σ a cos mθ + b sin mθ на N узлах."""
    th = [2 * math.pi * i / N for i in range(N)]
    return {m: (2 / N * sum(w[i] * math.cos(m * th[i]) for i in range(N)),
                2 / N * sum(w[i] * math.sin(m * th[i]) for i in range(N))) for m in ms}


def wmax(h, n=720):
    """max|w(θ)| по гармоникам h = {m: (a, b)} на сетке n точек."""
    return max(abs(sum(a * math.cos(m * 2 * math.pi * g / n) + b * math.sin(m * 2 * math.pi * g / n)
                       for m, (a, b) in h.items())) for g in range(n))


def main(argv):
    ap = argparse.ArgumentParser(description="разбор K-mono (.frd) → check.yaml (Д-255)")
    ap.add_argument("--inp", required=False)
    ap.add_argument("--dat", default="")
    ap.add_argument("--frd", required=False)
    ap.add_argument("-o", required=False)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        print(self_test())
        return 0
    if not (a.inp and a.frd and a.o):
        ap.error("нужен --inp, --frd и -o (или --self-test)")
    m = meta_of(a.inp)
    N, Rc, t, ze = m["N"], m["Rc"], m["t"], m["ze"]
    load = yaml.safe_load((Path(a.inp).parent / "load.yaml").read_text(encoding="utf-8"))
    case = next(c for c in load["cases"] if c["j"] == m["j"])
    xyz, blocks = read_frd(a.frd)
    U, S = last(blocks, "DISP"), last(blocks, "STRESS")
    if not U:
        raise SystemExit("в .frd нет DISP")
    g = {}
    for n_, (x, y, z) in xyz.items():
        th = math.atan2(y, x) % (2 * math.pi)
        i = round(th / (2 * math.pi / N)) % N
        j = round((math.hypot(x, y) - (Rc - t / 2)) / (t / 4))
        k = next((q for q, v in enumerate(ze) if abs(v - z) < 1e-6), None)
        if k is not None and j in (0, 2, 4):
            g[j, i, k] = n_

    def ur(n_, i):
        th = 2 * math.pi * i / N
        u = U[n_]
        return u[0] * math.cos(th) + u[1] * math.sin(th)

    rows, ref_all, got_all, s_fe, ms = [], {}, {}, 0.0, [2, 3, 4, 5, 6]
    for q in case["rows_w"]:
        z0, z1 = m["bands"][str(q["row"])]
        wz = {}
        for e in range(len(ze) - 1):
            if ze[e] >= z0 - 1e-9 and ze[e + 1] <= z1 + 1e-9:
                h = ze[e + 1] - ze[e]
                wz[e] = wz.get(e, 0) + h / 2 / (z1 - z0)
                wz[e + 1] = wz.get(e + 1, 0) + h / 2 / (z1 - z0)
        w = [sum(wk * (ur(g[0, i, k], i) + 4 * ur(g[2, i, k], i) + ur(g[4, i, k], i)) / 6
                 for k, wk in wz.items()) for i in range(N)]
        got = dft(w, N, ms)
        ref = {mm: (aa, bb) for mm, aa, bb in zip(q["m"], q["a"], q["b"])}
        ref_all[q["row"]], got_all[q["row"]] = ref, got
        if S:                                          # s1 справочно: σ_θ, m = 2…12
            kc = min(wz, key=lambda k: abs(ze[k] - (z0 + z1) / 2))
            for j in (0, 4):
                st = []
                for i in range(N):
                    th = 2 * math.pi * i / N
                    sx, sy, _, sxy = S[g[j, i, kc]][:4]
                    st.append(sx * math.sin(th) ** 2 + sy * math.cos(th) ** 2
                              - 2 * sxy * math.sin(th) * math.cos(th))
                s_fe = max(s_fe, wmax(dft(st, N, range(2, 13))))
    amax = max(math.hypot(*v) for r in ref_all.values() for v in r.values())
    mmax = {mm: max(math.hypot(*r.get(mm, (0.0, 0.0))) for r in ref_all.values()) for mm in ms}   # Д-257
    res_max = 0.0
    ok = True
    for row, ref in ref_all.items():
        hh = {}
        for mm, (ra, rb) in ref.items():
            ga, gb = got_all[row][mm]
            e = {"ref_a": ra, "ref_b": rb, "got_a": ga, "got_b": gb}
            ar = math.hypot(ra, rb)
            if mmax[mm] >= 0.01 * amax and ar >= 0.05 * mmax[mm]:   # Д-257: отбор пары
                c = (ga * ra + gb * rb) / (ra * ra + rb * rb)
                e["ratio"] = round(c, 6)
                if ar >= AMP_MAJOR * amax:                          # Д-263: главная — окно C
                    e.update(cls="major", ok=fea.C_MIN <= c <= fea.C_MAX)
                else:                                               # Д-263: малая — невязка
                    res = math.hypot(ga - ra, gb - rb) / amax
                    e.update(cls="minor", res=round(res, 6), ok=res <= RES_MINOR)
                    res_max = max(res_max, res)
                ok &= e["ok"]
            hh[mm] = e
        rows.append({"row": row, "harm": hh})
    wfe = max(wmax(h) for h in got_all.values())
    wref = max(wmax(h) for h in ref_all.values())
    out = {"basis": "rows", "bc": m.get("bc", "clamp"), "steps": [{"name": "load"}], "rows": rows,
           "amp_min": 0.05 * amax,
           "amp_rule": ("отбор: |ref| ≥ 5 % max гармоники, гармоника ≥ 1 % общего max (Д-257); "
                        "главная |ref| ≥ 5 % общего max — C ∈ [0.7; 1.4]; малая — "
                        "|got − ref| ≤ 2 % общего max (Д-263)"),
           "res_max_minor": res_max,
           "w_max_fe": wfe, "w_max_ref": wref, "C_w1": wfe / wref, "ok": bool(ok)}
    if S and (m.get("s1_h") or m.get("s1")):
        sf = m.get("s1_h") or m["s1"]
        out["s1_info"] = {"fe": s_fe, "formula": sf, "ratio": s_fe / sf,
                          "basis": "s1_h" if m.get("s1_h") else "s1 (с местным членом)",
                          "note": "σ_θ гармоники 2…12, справочно — в C не входит (Д-255)"}
        s1tw = (load.get("formula") or {}).get("s1_h_tw")       # Д-261: тот же знаменатель с кручением
        if s1tw:
            out["s1_info"]["formula_tw"] = s1tw
            out["s1_info"]["ratio_tw"] = s_fe / s1tw
    Path(a.o).write_text(yaml.safe_dump(out, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"K-mono: C_w1 {wfe / wref:.4f}, ok {ok}")
    return 0


def self_test():
    """Синтетический .frd: u_r = amp·cos 4θ на всех узлах → C_w1 = 1, ratio(4) = 1."""
    import tempfile
    N, Rc, t, nr = 32, 100.0, 10.0, 2
    ze = [0.0, 4.0, 8.0]
    amp, m0 = 1e-3, 4
    xyz, disp, nd = {}, {}, 0
    for j in (0, 2, 4):
        r = Rc - t / 2 + t * j / (2 * nr)
        for i in range(N):
            th = 2 * math.pi * i / N
            for z in ze:
                nd += 1
                xyz[nd] = (r * math.cos(th), r * math.sin(th), z)
                u = amp * math.cos(m0 * th)
                disp[nd] = (u * math.cos(th), u * math.sin(th), 0.0)
    lines = ["    2C"]
    lines += [f" -1{n:10d}" + "".join(f"{v:12.5E}" for v in xyz[n]) for n in xyz]
    lines += [" -3", " -4  DISP        4    1"]
    lines += [f" -1{n:10d}" + "".join(f"{v:12.5E}" for v in disp[n]) for n in disp]
    lines += [" -3"]
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.frd").write_text("\n".join(lines) + "\n", encoding="latin-1")
        meta = {"case": "K-mono", "N": N, "Rc": Rc, "t": t, "ze": ze, "j": 0,
                "bands": {"1": [0.0, 8.0]}}
        (d / "job.inp").write_text("** fea_inp " + json.dumps(meta) + "\n", encoding="utf-8")
        (d / "load.yaml").write_text(yaml.safe_dump(
            {"mode": "mono", "cases": [{"j": 0, "bodies": [], "rows_w": [
                {"row": 1, "z0": 0.0, "z1": 8.0, "m": [2, 4, 6],
                 "a": [0.0, amp, 0.0], "b": [0.0, 0.0, 0.0]}]}]},
            allow_unicode=True), encoding="utf-8")
        rc = main(["--inp", str(d / "job.inp"), "--frd", str(d / "job.frd"),
                   "-o", str(d / "check.yaml")])
        out = yaml.safe_load((d / "check.yaml").read_text(encoding="utf-8"))
    assert rc == 0
    assert abs(out["C_w1"] - 1.0) < 1e-4, out["C_w1"]
    assert out["ok"] is True
    r4 = out["rows"][0]["harm"][4]
    assert abs(r4["ratio"] - 1.0) < 1e-4 and r4["ok"] is True, r4
    assert "s1_info" not in out                        # STRESS нет — s1 не считается
    assert out["bc"] == "clamp" and "amp_rule" in out  # Д-257: нет bc в шапке — старая дека (clamp)
    assert "ratio" not in out["rows"][0]["harm"][2]    # Д-257: m = 2 нулевой — вне приёмки
    # Д-263: малая пара (|ref| < 5 % общего max) — по невязке: got повёрнут на 90° → ratio ≈ 0, ok по res
    A2, a4 = 1e-3, 1.2e-5
    xyz2, disp2, nd2 = {}, {}, 0
    for j in (0, 2, 4):
        r = Rc - t / 2 + t * j / (2 * nr)
        for i in range(N):
            th = 2 * math.pi * i / N
            for z in ze:
                nd2 += 1
                xyz2[nd2] = (r * math.cos(th), r * math.sin(th), z)
                u = A2 * math.cos(2 * th) + a4 * math.sin(4 * th)
                disp2[nd2] = (u * math.cos(th), u * math.sin(th), 0.0)
    l2 = ["    2C"] + [" -1%10d" % n + "".join("%12.5E" % v for v in xyz2[n]) for n in xyz2]
    l2 += [" -3", " -4  DISP        4    1"] + [" -1%10d" % n + "".join("%12.5E" % v for v in disp2[n]) for n in disp2] + [" -3"]
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.frd").write_text("\n".join(l2) + "\n", encoding="latin-1")
        (d / "job.inp").write_text("** fea_inp " + json.dumps(
            {"case": "K-mono", "N": N, "Rc": Rc, "t": t, "ze": ze, "j": 0, "bands": {"1": [0.0, 8.0]}}), encoding="utf-8")
        (d / "load.yaml").write_text(yaml.safe_dump(
            {"mode": "mono", "cases": [{"j": 0, "bodies": [], "rows_w": [
                {"row": 1, "z0": 0.0, "z1": 8.0, "m": [2, 4], "a": [A2, a4], "b": [0.0, 0.0]}]}]}), encoding="utf-8")
        main(["--inp", str(d / "job.inp"), "--frd", str(d / "job.frd"), "-o", str(d / "check.yaml")])
        o2 = yaml.safe_load((d / "check.yaml").read_text(encoding="utf-8"))
    h2, h4 = o2["rows"][0]["harm"][2], o2["rows"][0]["harm"][4]
    assert h2.get("cls") == "major" and h2["ok"] is True and abs(h2["ratio"] - 1.0) < 1e-4, h2
    assert h4.get("cls") == "minor" and abs(h4["ratio"]) < 1e-3 and h4["ok"] is True, h4
    assert abs(o2["res_max_minor"] - math.hypot(a4, a4) / A2) < 1e-5 and o2["ok"] is True, o2["res_max_minor"]
    return True


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
