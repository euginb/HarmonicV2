#!/usr/bin/env python3
"""Разложения по узлам: баланс *CLOAD (шаги 1 и 3) и профиль u_r(z) из .frd."""
import argparse, math, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fea_parse as fp


def balance(inp, topn=8):
    nodes = inp.get("nodes") or {}
    out = []
    for i, st in enumerate(inp.get("steps") or [], 1):
        cl = st.get("cloads") or []
        if not cl:
            out.append({"index": i, "note": "нет *CLOAD"})
            continue
        per = {}
        for nid, d, f in cl:
            per.setdefault(nid, [0.0, 0.0, 0.0])[d - 1] += f
        sx = sum(v[0] for v in per.values())
        sy = sum(v[1] for v in per.values())
        sz = sum(v[2] for v in per.values())
        tot = math.sqrt(sx * sx + sy * sy + sz * sz)
        sa = sum(abs(f) for _, _, f in cl)
        c1 = s1 = c2 = s2 = 0.0
        rows = []
        for nid, (fx, fy, fz) in per.items():
            xyz = nodes.get(nid)
            if not xyz:
                continue
            th = math.atan2(xyz[1], xyz[0])
            fr = fx * math.cos(th) + fy * math.sin(th)
            c1 += fr * math.cos(th); s1 += fr * math.sin(th)
            c2 += fr * math.cos(2 * th); s2 += fr * math.sin(2 * th)
            rows.append((abs(fr), nid, fr, th))
        rows.sort(reverse=True)
        x, y, z = (sx, sy, sz)
        proj = []
        if tot > 0:
            ux, uy, uz = sx / tot, sy / tot, sz / tot
            for nid, (fx, fy, fz) in per.items():
                proj.append((abs(fx * ux + fy * uy + fz * uz), nid, fx, fy, fz))
            proj.sort(reverse=True)
        out.append({"index": i, "n_loads": len(cl), "n_nodes": len(per),
                    "sum_abs": sa, "sum": (sx, sy, sz), "res_abs": tot,
                    "leak": tot / sa if sa else None,
                    "m1": (c1, s1), "m2": (c2, s2),
                    "dup": sum(1 for nid in per if sum(1 for n, _, _ in cl if n == nid) > 1),
                    "top_res": proj[:topn], "top_m1": rows[:topn]})
    return out


def _f12(s, i):
    try:
        return float(s[i:i + 12])
    except ValueError:
        return None


def parse_frd(path):
    L = Path(path).read_text(encoding="latin-1", errors="replace").splitlines()
    coords, blocks = {}, []
    mode, cur = None, None
    for s in L:
        t = s.strip()
        if t.startswith("2C") and "DISP" not in t:
            mode = "nodes"; continue
        if "DISP" in t and "100CL" not in t and "1P" not in t:
            blocks.append({"hdr": t, "vals": {}})
            mode, cur = "disp", blocks[-1]; continue
        if not s.startswith(" -1"):
            continue
        nid = None
        try:
            nid = int(s[3:13])
        except ValueError:
            continue
        v = (_f12(s, 13), _f12(s, 25), _f12(s, 37))
        if mode == "nodes" and all(x is not None for x in v):
            coords[nid] = v
        elif mode == "disp" and cur is not None and all(x is not None for x in v):
            cur["vals"][nid] = v
    return coords, blocks


def profile(coords, block, angle_deg, tol_deg=2.5):
    th0 = math.radians(angle_deg)
    rows = []
    for nid, u in block["vals"].items():
        c = coords.get(nid)
        if not c:
            continue
        th = math.atan2(c[1], c[0])
        d = abs((th - th0 + math.pi) % (2 * math.pi) - math.pi)
        if d > math.radians(tol_deg):
            continue
        ur = u[0] * math.cos(th) + u[1] * math.sin(th)
        rows.append((c[2], ur, math.hypot(c[0], c[1]), math.degrees(th), nid))
    rows.sort()
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inp", required=True)
    ap.add_argument("--frd")
    ap.add_argument("--step", type=int, default=2)
    ap.add_argument("--angle", type=float, default=45.0)
    ap.add_argument("--top", type=int, default=8)
    a = ap.parse_args()

    inp = fp.parse_inp(a.inp)
    print("# баланс *CLOAD:", Path(a.inp).parent.name)
    for b in balance(inp, a.top):
        if "note" in b:
            print(f" шаг {b['index']}: {b['note']}"); continue
        sx, sy, sz = b["sum"]
        print(f" шаг {b['index']}: {b['n_loads']} сил / {b['n_nodes']} узлов, "
              f"Σ|F|={b['sum_abs']:.6g}, Σ=({sx:+.4e}, {sy:+.4e}, {sz:+.1e}), "
              f"leak={b['leak']:.3e}, m1=({b['m1'][0]:+.4e}, {b['m1'][1]:+.4e}), "
              f"m2=({b['m2'][0]:+.4e}, {b['m2'][1]:+.4e}), дубли={b['dup']}")
        for p, nid, fx, fy, fz in b["top_res"][:5]:
            print(f"    вклад в остаток: узел {nid:4d}  F=({fx:+.3e}, {fy:+.3e}, {fz:+.1e})  proj={p:.3e}")

    if a.frd:
        coords, blocks = parse_frd(a.frd)
        print(f"\n# .frd: узлов {len(coords)}, блоков DISP {len(blocks)}")
        for i, b in enumerate(blocks, 1):
            print(f"  блок {i}: {b['hdr']}  точек {len(b['vals'])}")
        if blocks:
            idx = min(a.step, len(blocks)) - 1
            rows = profile(coords, blocks[idx], a.angle)
            print(f"# профиль u_r при θ={a.angle:.0f}° (блок {idx+1}), точек {len(rows)}")
            byz = {}
            for z, ur, r, th, nid in rows:
                byz.setdefault(round(z, 4), []).append(ur)
            for z in sorted(byz):
                v = byz[z]
                print(f"  z={z:+8.3f}  n={len(v):3d}  u_r ср={sum(v)/len(v):+.6e}  min={min(v):+.3e}  max={max(v):+.3e}")


if __name__ == "__main__":
    main()
