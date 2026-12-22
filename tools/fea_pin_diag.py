"""fea_pin_diag — диагностика поля m = 2 прогона K-mono (Д-258): профиль a2(z), ноль, w(0), u_z(0).

    python tools/fea_pin_diag.py --inp fea/<ID>/M_ov-1/job.inp --frd .../job.frd [-o out.yaml]
    python tools/fea_pin_diag.py --self-test

Читает job.frd (DISP) и шапку `** fea_inp` из job.inp. По срединной поверхности r = Rc
(полные кольца из N узлов окружности): a2(z), b2(z) — гармоника m = 2 прогиба w = u_r
(w = a2·cos 2θ + b2·sin 2θ), МНК-прямая a2(z) = c + k·z → k, c, z0 = −c/k; на z = 0:
w m = 2, u_z m = 0, 1, 2 и u_θ на зубьях. Справочно, в C не входит: паритет m = 2 —
вопрос Д-257/Д-258 (шарнир pin в эталоне vs 3D-ГУ зубьев).
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

import yaml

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


def meta_of(inp):
    for ln in Path(inp).read_text(encoding="utf-8").splitlines():
        if ln.startswith("** fea_inp "):
            return json.loads(ln[len("** fea_inp "):])
    raise SystemExit("нет шапки fea_inp")


def dft(v, N, ms):
    return {m: (2 / N * sum(v[i] * math.cos(m * 2 * math.pi * i / N) for i in range(N)),
                2 / N * sum(v[i] * math.sin(m * 2 * math.pi * i / N) for i in range(N))) for m in ms}


def analyze(meta, xyz, U):
    """Поле m = 2 по кольцам r = Rc → dict (см. модульный docstring)."""
    N, Rc = int(meta["N"]), float(meta["Rc"])
    lvl = {}
    for n_, (x, y, z) in xyz.items():
        if abs(math.hypot(x, y) - Rc) < 1e-3:
            i = int(round((math.atan2(y, x) % (2 * math.pi)) / (2 * math.pi / N))) % N
            lvl.setdefault(round(z, 6), {})[i] = n_
    full = sorted(z for z, d in lvl.items() if len(d) == N)

    def comp(n_, th):
        u = U[n_]
        return (u[0] * math.cos(th) + u[1] * math.sin(th), u[2])

    a2, b2 = [], []
    for z in full:
        w = [comp(lvl[z][i], 2 * math.pi * i / N)[0] for i in range(N)]
        h = dft(w, N, [2])
        a2.append(h[2][0])
        b2.append(h[2][1])
    n = len(full)
    sx, sy = sum(full), sum(a2)
    sxx = sum(z * z for z in full)
    sxy = sum(z * v for z, v in zip(full, a2))
    k = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    c = (sy - k * sx) / n
    res = max(abs(v - (k * z + c)) for z, v in zip(full, a2))
    w0 = [comp(lvl[full[0]][i], 2 * math.pi * i / N)[0] for i in range(N)]
    uz0 = [comp(lvl[full[0]][i], 2 * math.pi * i / N)[1] for i in range(N)]
    nt = int(meta.get("teeth") or 0)
    teeth = [int(round(q * N / nt)) % N for q in range(nt)] if nt else []
    out = {"z_levels": n, "a2_z0": a2[0], "b2_z0": b2[0], "slope": k, "intercept": c,
           "zero_z": -c / k if k else None, "max_res": res,
           "max_res_z25": max((abs(v - (k * z + c)) for z, v in zip(full, a2) if z < 25.0),
                              default=None),          # Д-261: остаток линейного фита в краевом слое
           "uz_z0": {str(m): list(v) for m, v in dft(uz0, N, [0, 1, 2]).items()}}
    if teeth:
        out["w_z0_teeth"] = [w0[i] for i in teeth]
    return out


def main(argv):
    ap = argparse.ArgumentParser(description="диагностика поля m = 2 K-mono (.frd, Д-258)")
    ap.add_argument("--inp")
    ap.add_argument("--frd")
    ap.add_argument("-o", default="")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        print(self_test())
        return 0
    if not (a.inp and a.frd):
        ap.error("нужен --inp и --frd (или --self-test)")
    meta = meta_of(a.inp)
    xyz, blocks = read_frd(a.frd)
    U = [d for nm, d in blocks if nm.upper().startswith("DISP")]
    if not U:
        raise SystemExit("в .frd нет DISP")
    out = {"run": meta.get("config"), "bc": meta.get("bc"), **analyze(meta, xyz, U[-1])}
    txt = yaml.safe_dump(out, allow_unicode=True, sort_keys=False)
    if a.o:
        Path(a.o).write_text(txt, encoding="utf-8")
    print(txt)
    return 0


def self_test():
    """Синтетика: w = (c0 + k0·z)·cos 2θ на кольцах r = Rc → k, c, z0 восстанавливаются."""
    N, Rc, t, ze, k0, c0 = 16, 100.0, 10.0, [0.0, 4.0, 10.0], 2e-7, -1e-6
    xyz, disp, nd = {}, {}, 0
    for z in ze:
        for i in range(N):
            th = 2 * math.pi * i / N
            nd += 1
            xyz[nd] = (Rc * math.cos(th), Rc * math.sin(th), z)
            w = (c0 + k0 * z) * math.cos(2 * th)
            uz = -0.25 * k0 * Rc * math.cos(2 * th)
            disp[nd] = (w * math.cos(th), w * math.sin(th), uz)
    lines = ["    2C"]
    lines += [f" -1{n_:10d}" + "".join(f"{v:12.5E}" for v in xyz[n_]) for n_ in xyz]
    lines += [" -3", " -4  DISP        4    1"]
    lines += [f" -1{n_:10d}" + "".join(f"{v:12.5E}" for v in disp[n_]) for n_ in disp]
    lines += [" -3"]
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "job.frd").write_text("\n".join(lines) + "\n", encoding="latin-1")
        (d / "job.inp").write_text("** fea_inp " + json.dumps(
            {"N": N, "Rc": Rc, "t": t, "ze": ze, "teeth": 0, "config": "T", "bc": "pin"}) + "\n",
            encoding="utf-8")
        meta = meta_of(d / "job.inp")
        xyz2, bl = read_frd(d / "job.frd")
        o = analyze(meta, xyz2, [dd for nm, dd in bl if nm.upper().startswith("DISP")][-1])
    assert abs(o["slope"] - k0) < 1e-12, o["slope"]
    assert abs(o["intercept"] - c0) < 1e-10, o["intercept"]
    assert abs(o["zero_z"] + c0 / k0) < 1e-3, o["zero_z"]
    assert abs(o["a2_z0"] - c0) < 1e-10
    assert o["max_res_z25"] is not None and o["max_res_z25"] < 1e-12   # Д-261: синтетика линейна
    assert abs(o["uz_z0"]["2"][0] + 0.25 * k0 * Rc) < 1e-10 and abs(o["uz_z0"]["0"][0]) < 1e-12
    return True


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
