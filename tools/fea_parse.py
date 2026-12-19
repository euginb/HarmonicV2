"""fea_parse — разбор результатов CalculiX (.dat) для СБОРНОГО ВЕНЦА НА БОЛТАХ (CP-139, 1d-1/1d-2).

МОДУЛЬ ДЛЯ СБОРНОГО ВЕНЦА НА БОЛТАХ: K-free / K-pack — балочное кольцо B32 (силы тел +
распределённая реакция m = 1, 4–6 шагов). ДЛЯ МОНОЛИТА (K-mono, объёмная оболочка C3D20R)
используется НОВЫЙ модуль tools/fea_rows.py (Д-255) — этот файл его не обслуживает
(вызывается из tools/fea_run_one.py только для free/pack).

1d-1: .dat -> result.yaml: перемещения по узлам, реакции, равновесие, вердикт.
1d-2: сверка с ожиданиями деки (шапка `** fea_inp {...}`, `harm_expect`) по гармоникам;
      база — среднее u_r по сечению из `.frd` (Д-169), без `.frd` — узлы NRING (край).

Единицы: мм, Н, МПа. Реакции — узлы NFIX, перемещения — NRING.

Правила (Д-168):
  * реакция опоры = RF − F_прил (ccx печатает RF = K·u); max|реакции| / sum|F| <= 1e-3,
    иначе шаг помечается `returned` (разбор без сверки) — Д-169;
  * суммарный момент реакций sum Mz сравнивается с приложенным (допуск 1e-8*sum|F|*rmax);
  * гармоники m >= 2 на закреплённых узлах — ошибка постановки (жёсткое смещение m <= 1
    деформаций не даёт).

Запуск:
  python tools/fea_parse.py --inp <job.inp> --dat <job.dat> [--frd <job.frd>] [-o result.yaml] [--json]
  python tools/fea_parse.py --self-test
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

ORDERS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)
LEAK_TOL = 1e-3


# ---------------------------------------------------------------- inp

def parse_inp(path):
    """Узлы, наборы, нагрузки по шагам и шапка fea_inp (JSON)."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    header = {}
    for ln in lines[:12]:
        if ln.startswith("** fea_inp"):
            try:
                header = json.loads(ln[len("** fea_inp"):].strip())
            except json.JSONDecodeError:
                header = {}
            break

    nodes, sets, cloads, steps = {}, {}, [], []
    cur_set = None
    mode = None
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        if s.startswith("**"):
            if s.startswith("** step:") and steps:
                steps[-1]["name"] = s[len("** step:"):].strip()
            continue
        if s.startswith("*"):
            up = s.upper()
            mode = None
            cur_set = None
            if re.match(r"\*NODE(\s*,|$)", up) or re.match(r"\*NSET(\s*,|$)", up):
                m = re.search(r"NSET\s*=\s*([^,\s]+)", s, re.I)
                if m:
                    cur_set = m.group(1)
                    sets.setdefault(cur_set, [])
                mode = "node" if re.match(r"\*NODE", up) else "nsets"
            elif re.match(r"\*ELEMENT(\s*,|$)", up):
                mode = "elem"
            elif up.startswith("*STEP"):
                steps.append({"cloads": [], "name": ""})
            elif up.startswith("*CLOAD"):
                mode = "cload"
            elif up.startswith("*BOUNDARY"):
                mode = "boundary"
            continue
        if mode == "node":
            if not re.match(r"^\d+\s*,", s):
                continue
            p = [x.strip() for x in s.split(",")]
            nid = int(p[0])
            nodes[nid] = (float(p[1]), float(p[2]), float(p[3]) if len(p) > 3 and p[3] else 0.0)
            if cur_set:
                sets[cur_set].append(nid)
        elif mode == "nsets":
            for tok in re.split(r"[,\s]+", s):
                if tok.isdigit():
                    sets[cur_set].append(int(tok))
        elif mode == "cload" and steps:
            p = [x.strip() for x in s.split(",")]
            if len(p) >= 3:
                try:
                    steps[-1]["cloads"].append((int(p[0]), int(p[1]), float(p[2])))
                except ValueError:
                    pass

    return {"header": header, "nodes": nodes, "sets": sets, "steps": steps}


# ---------------------------------------------------------------- dat

_NUM = r"[-+]?\d*\.?\d+(?:[EeDd][-+]?\d+)?"
_RE_ROW = re.compile(rf"^\s*(\d+)\s+({_NUM})\s+({_NUM})\s+({_NUM})\s*$")
_RE_DISP = re.compile(r"displacements \(vx,vy,vz\) for set (\S+) and time\s+(\S+)")
_RE_FORCE = re.compile(r"^\s*forces \(fx,fy,fz\) for set (\S+) and time\s+(\S+)")
_RE_TOTAL = re.compile(r"total force \(fx,fy,fz\) for set (\S+) and time\s+(\S+)")


def _f(tok):
    return float(tok.replace("D", "E").replace("d", "e"))


def parse_dat(path):
    """Блоки шагов: перемещения и реакции по узлам, суммарные силы."""
    steps, cur, mode = [], None, None

    def new_step(t):
        for st in steps:
            if abs(st["t"] - t) < 1e-9:
                return st
        st = {"t": t, "disp": {}, "forces": {}, "total": None, "disp_set": None, "force_set": None}
        steps.append(st)
        return st

    for ln in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        m = _RE_DISP.search(ln)
        if m:
            cur = new_step(_f(m.group(2)))
            cur["disp_set"] = m.group(1)
            mode = "disp"
            continue
        m = _RE_FORCE.search(ln)
        if m:
            cur = new_step(_f(m.group(2)))
            cur["force_set"] = m.group(1)
            mode = "forces"
            continue
        m = _RE_TOTAL.search(ln)
        if m:
            cur = new_step(_f(m.group(2)))
            mode = "total"
            continue
        if not ln.strip():
            continue
        if cur is None:
            continue
        if mode == "total":
            toks = re.findall(_NUM, ln)
            if len(toks) >= 3:
                cur["total"] = (_f(toks[0]), _f(toks[1]), _f(toks[2]))
                mode = None
            continue
        m = _RE_ROW.match(ln)
        if m and mode in ("disp", "forces"):
            nid = int(m.group(1))
            val = (_f(m.group(2)), _f(m.group(3)), _f(m.group(4)))
            cur["disp" if mode == "disp" else "forces"][nid] = val

    return steps


# ---------------------------------------------------------------- frd (Д-169)

def _f12(s, i):
    try:
        return float(s[i:i + 12])
    except ValueError:
        return None


def parse_frd(path):
    """Координаты узлов и блоки DISP по шагам (как tools/s7_extra.py)."""
    coords, blocks, mode, cur = {}, [], None, None
    for s in Path(path).read_text(encoding="latin-1", errors="replace").splitlines():
        t = s.strip()
        if t.startswith("2C") and "DISP" not in t:
            mode = "nodes"
            continue
        if "DISP" in t and "100CL" not in t and "1P" not in t:
            blocks.append({"hdr": t, "vals": {}})
            mode, cur = "disp", blocks[-1]
            continue
        if not s.startswith(" -1"):
            continue
        try:
            nid = int(s[3:13])
        except ValueError:
            continue
        v = (_f12(s, 13), _f12(s, 25), _f12(s, 37))
        if any(x is None for x in v):
            continue
        if mode == "nodes":
            coords[nid] = v
        elif mode == "disp" and cur is not None:
            cur["vals"][nid] = v
    return coords, blocks


def section_harm(coords, vals, Rc, t, b, N):
    """Среднее u_r по сечению развёрнутого B32 (8-узловая грань C3D20: углы −1/12, середины
    сторон +1/3 — точный интеграл серендипова поля) и гармоники; край (|z| = b/2) — диагностика."""
    tol, dth = 0.02 * min(t, b), 2 * math.pi / N
    grp = {}
    for nid, (x, y, z) in coords.items():
        u = vals.get(nid)
        if u is None:
            continue
        th = math.atan2(y, x)
        k = int(round(th / dth)) % N
        r = math.hypot(x, y)
        ur = u[0] * math.cos(th) + u[1] * math.sin(th)
        edge, rim = abs(abs(z) - b / 2) < tol, abs(abs(r - Rc) - t / 2) < tol
        if edge and rim:
            w = -1.0 / 12
        elif (edge and abs(r - Rc) < tol) or (rim and abs(z) < tol):
            w = 1.0 / 3
        else:
            continue
        g = grp.setdefault(k, {"n": 0, "s": 0.0, "e": []})
        g["n"] += 1
        g["s"] += w * ur
        if edge:
            g["e"].append(ur)
    ts, us, te, ue = [], [], [], []
    for k in sorted(grp):
        g = grp[k]
        if g["n"] == 8:                     # узлы-концы элемента: полная грань
            ts.append(k * dth)
            us.append(g["s"])
        if g["e"]:
            te.append(k * dth)
            ue.append(sum(g["e"]) / len(g["e"]))
    if len(ts) < 2 * max(ORDERS) + 2:
        return None
    hs = harmonics(ts, us, ORDERS)
    out = {"n_sec": len(ts), "a0": hs["a0"], "harm": {str(m): hs[m] for m in ORDERS}}
    if len(te) >= 2 * max(ORDERS) + 2:
        he = harmonics(te, ue, ORDERS)
        out["edge_harm2"] = he[2]
        out["edge_ratio"] = he[2]["amp"] / hs[2]["amp"] if hs[2]["amp"] > 0 else None
    return out


def section_steps(frd, header):
    """Среднее по сечению для каждого блока DISP (по одному на шаг)."""
    coords, blocks = parse_frd(frd)
    Rc, t, b, N = (float(header["Rc"]), float(header["h"]), float(header["b_sect"]),
                   int(header["N"]))
    return [section_harm(coords, blk["vals"], Rc, t, b, N) for blk in blocks]


# ---------------------------------------------------------------- метрики

def _theta(nodes, nid):
    x, y, _ = nodes[nid]
    return math.atan2(y, x)


def harmonics(thetas, values, orders=ORDERS):
    """МНК-разложение w(theta) = a0 + sum(a_m cos m theta + b_m sin m theta)."""
    n = len(values)
    cols = [math.cos(m * t) for m in ()]
    a = [[1.0] * n]
    for m in orders:
        a.append([math.cos(m * t) for t in thetas])
    for m in orders:
        a.append([math.sin(m * t) for t in thetas])
    # нормальные уравнения (малые системы, без numpy)
    k = len(a)
    ata = [[sum(a[i][p] * a[j][p] for p in range(n)) for j in range(k)] for i in range(k)]
    atb = [sum(a[i][p] * values[p] for p in range(n)) for i in range(k)]
    x = _solve(ata, atb)
    out = {"a0": x[0]}
    for idx, m in enumerate(orders):
        ca, sb = x[1 + idx], x[1 + len(orders) + idx]
        out[m] = {"a": ca, "b": sb, "amp": math.hypot(ca, sb),
                  "phase_deg": math.degrees(math.atan2(sb, ca))}
    return out


def _solve(a, b):
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        if abs(m[p][i]) < 1e-30:
            raise ValueError("вырожденная система гармоник")
        m[i], m[p] = m[p], m[i]
        piv = m[i][i]
        for j in range(i, n + 1):
            m[i][j] /= piv
        for r in range(n):
            if r != i and m[r][i]:
                f = m[r][i]
                for j in range(i, n + 1):
                    m[r][j] -= f * m[i][j]
    return [m[i][n] for i in range(n)]


def analyze(inp, dat_path, name=None, frd=None):
    steps_dat = parse_dat(dat_path)
    nodes = inp["nodes"]
    ring = inp["sets"].get("NRING") or sorted(nodes)
    fix = inp["sets"].get("NFIX") or []
    inp_steps = inp["steps"] or [{} for _ in steps_dat]
    names = ["load", "two-point", "m2-radial", "m2-tangent"]
    secs = section_steps(frd, inp["header"]) if frd else []

    out = {"case": name or inp["header"].get("case") or Path(dat_path).stem,
           "steps": [], "header": inp["header"]}

    for i, st in enumerate(steps_dat):
        nm = inp_steps[i].get("name") if i < len(inp_steps) else ""
        rec = {"index": i + 1, "t": st["t"],
               "name": nm or (names[i] if i < len(names) else f"step{i + 1}"),
               "u": st["disp"]}

        th = [_theta(nodes, n) for n in ring if n in nodes]
        ids = [n for n in ring if n in nodes]
        wr = []
        for n in ids:
            ux, uy, _ = st["disp"].get(n, (0.0, 0.0, 0.0))
            t = _theta(nodes, n)
            wr.append(ux * math.cos(t) + uy * math.sin(t))

        if wr:
            imax = max(range(len(wr)), key=lambda k: abs(wr[k]))
            rec["w_abs_max"] = max(math.hypot(*st["disp"].get(n, (0.0, 0.0))[:2]) for n in ids)
            rec["w_rad"] = {"min": min(wr), "max": max(wr), "dD": max(wr) - min(wr),
                            "at_max": ids[imax], "theta_max_deg": round(math.degrees(th[imax]), 3)}
            orders = tuple(m for m in ORDERS if 2 * m + 1 <= len(ids) - 1)
            if len(ids) >= 8 and orders:
                hh = harmonics(th, wr, orders)
                rec["harm"] = {str(m): v for m, v in hh.items()}
        if i < len(secs) and secs[i]:
            rec["sec"] = secs[i]

        cl = inp_steps[i]["cloads"] if i < len(inp_steps) else []
        ssum, smz = 0.0, 0.0
        for nid, comp, val in cl:
            x, y, _ = nodes.get(nid, (0.0, 0.0, 0.0))
            if comp == 1:
                ssum += abs(val)
                smz -= y * val
            elif comp == 2:
                ssum += abs(val)
                smz += x * val
            else:
                ssum += abs(val)
        rec["applied"] = {"sum_abs_F": ssum, "sum_Mz": smz, "n_loads": len(cl)}

        rf = st["forces"]
        if fix:
            rf = {n: v for n, v in rf.items() if n in fix}       # RF по NRING у B32 — не реакции
        if rf:
            # ccx печатает RF = K·u: в узле опоры это нагрузка узла + реакция опоры. Реакция опоры —
            # RF − F_прил; нагрузка, попавшая в узел опоры, деформацию не меняет (Д-169)
            fap = defaultdict(lambda: [0.0, 0.0])
            for nid, comp, val in cl:
                if nid in rf and comp in (1, 2):
                    fap[nid][comp - 1] += val
            sup = {n: (fx - fap[n][0], fy - fap[n][1]) for n, (fx, fy, _) in rf.items()}
            raw = max(math.hypot(fx, fy) for fx, fy, _ in rf.values())
            rmax = max(math.hypot(*v) for v in sup.values())
            alt = max(math.hypot(fx + fap[n][0], fy + fap[n][1]) for n, (fx, fy, _) in rf.items())
            rmz = sum(nodes[n][0] * v[1] - nodes[n][1] * v[0] for n, v in sup.items() if n in nodes)
            leak = rmax / ssum if ssum else float("inf")
            rec["reaction"] = {"max_abs_RF": raw, "max_support": rmax, "sum_Mz": rmz, "leak": leak,
                              "alt_leak": alt / ssum if ssum else float("inf"),
                              "verdict": "ok" if leak <= LEAK_TOL else "returned",
                              "n_nodes": len(rf)}
            rec["reaction"]["mom_balance"] = rmz              # момент опор при самоуравн. нагрузке ≈ 0
            rmax_geo = max(math.hypot(*nodes[n][:2]) for n in nodes) if nodes else 1.0
            rec["reaction"]["mom_tol"] = LEAK_TOL * ssum * rmax_geo   # .dat — 7 знаков
            rec["reaction"]["mom_ok"] = abs(rmz) <= rec["reaction"]["mom_tol"]
        if st["total"]:
            rec["total_force"] = list(st["total"])
        out["steps"].append(rec)

    return out


def _u_rad(st, nodes, nid):
    ux, uy, _ = st.get("u", {}).get(nid, (0.0, 0.0, 0.0))
    t = _theta(nodes, nid)
    return ux * math.cos(t) + uy * math.sin(t)


def compare(rec, header, inp=None):
    """Сверка v4 (Д-169): гармоники каждого шага против `harm_expect` деки (из узловых сил того же
    шага, с поправкой толстого кольца k_m). База — среднее по сечению из `.frd` (`sec`); без `.frd`
    — узлы NRING (край сечения, на m = 2 ≈ +2.6 % к среднему), basis: edge — вердикт не засчитывать.
    Основные гармоники (≥ 5 % от наибольшей) — относительная ошибка вектора (a, b); малые —
    абсолютная, в долях наибольшей. Допуск: шаг load 2 %, остальные 1 %."""
    he = header.get("harm_expect")
    if not he:
        return {"note": "в шапке нет harm_expect — дека до rev17.0, пересобрать tools/fea_inp.py"}
    out = {}
    for st in rec["steps"]:
        name = st["name"]
        ref = he.get(name)
        if not ref:
            continue
        verdict = (st.get("reaction") or {}).get("verdict")
        if verdict and verdict != "ok":
            out[name] = {"skipped": verdict, "leak": st["reaction"]["leak"],
                         "alt_leak": st["reaction"].get("alt_leak")}
            continue
        if st.get("sec"):
            hh, basis = st["sec"]["harm"], "section"
        else:
            hh, basis = st.get("harm") or {}, "edge"
        amax = max(math.hypot(v["a"], v["b"]) for v in ref.values()) or 1e-30
        tol = 0.02 if name == "load" else 0.01
        rows, ok = {}, True
        for m, r in ref.items():
            g = hh.get(m) or hh.get(int(m))
            if g is None:
                rows[m], ok = {"skipped": "нет гармоники"}, False
                continue
            A = math.hypot(r["a"], r["b"])
            da = math.hypot(g["a"] - r["a"], g["b"] - r["b"])
            row = {"ref_a": r["a"], "ref_b": r["b"], "got_a": g["a"], "got_b": g["b"]}
            if A >= 0.05 * amax:
                row["ratio"] = (g["a"] * r["a"] + g["b"] * r["b"]) / (A * A)
                row["err"] = da / A
                row["ok"] = row["err"] <= tol
            else:
                row["err_abs"] = da / amax
                row["ok"] = da <= tol * amax
            ok = ok and row["ok"]
            rows[m] = row
        res = {"basis": basis, "tol": tol, "ok": ok and basis == "section", "harm": rows}
        if st.get("sec") and st["sec"].get("edge_ratio") is not None:
            res["edge_ratio"] = st["sec"]["edge_ratio"]
        out[name] = res
    return out


# ---------------------------------------------------------------- вывод

def to_yaml(d):
    def fmt(v, ind=0):
        pad = "  " * ind
        if isinstance(v, dict):
            out = []
            for k, x in v.items():
                if isinstance(x, (dict, list)):
                    out.append(f"{pad}{k}:")
                    out.append(fmt(x, ind + 1))
                else:
                    out.append(f"{pad}{k}: {js(x)}")
            return "\n".join(out)
        if isinstance(v, list):
            out = []
            for x in v:
                if isinstance(x, dict):
                    body = fmt(x, ind + 1).splitlines()
                    out.append(f"{pad}- " + body[0].lstrip())
                    out.extend(body[1:])
                else:
                    out.append(f"{pad}- {js(x)}")
            return "\n".join(out)
        return f"{pad}{js(v)}"

    def js(x):
        if isinstance(x, bool):
            return "true" if x else "false"
        if isinstance(x, float):
            return f"{x:.6g}"
        if x is None:
            return "null"
        return json.dumps(x, ensure_ascii=False) if isinstance(x, str) else str(x)

    return fmt(d)


def report(res):
    h = res["header"]
    print(f"# {res['case']}  Rc={h.get('Rc')}  E={h.get('E')}  I={h.get('I')}  rows={h.get('rows')}")
    for st in res["steps"]:
        print(f"\n## шаг {st['index']} [{st['name']}] t={st['t']:g}")
        if "w_rad" in st:
            w = st["w_rad"]
            print(f"   w_rad: min={w['min']:.6e} max={w['max']:.6e} dD={w['dD']:.6e} "
                  f"(макс. на узле {w['at_max']}, {w['theta_max_deg']}°)")
            print(f"   |w|max по узлам = {st['w_abs_max']:.6e}")
        if "harm" in st:
            hh = st["harm"]
            ms = [m for m in hh if m != "a0"]
            line = "  ".join(f"m{m}:{hh[m]['amp']:.3e}" for m in ms[:5])
            print(f"   гармоники: a0={hh['a0']:.3e}  {line}")
        ap = st.get("applied", {})
        print(f"   приложено: sum|F|={ap.get('sum_abs_F'):.6e}  sum Mz={ap.get('sum_Mz'):.6e}  "
              f"точек {ap.get('n_loads')}")
        ar = st.get("reaction")
        if ar:
            print(f"   реакции: max|RF|={ar['max_abs_RF']:.6e}  leak={ar['leak']:.3e} -> {ar['verdict'].upper()}"
                  f"  Mz={ar['sum_Mz']:.6e}  баланс={ar['mom_balance']:.3e} (доп {ar['mom_tol']:.2e})"
                  f" {'ok' if ar['mom_ok'] else 'НЕ СХОДИТСЯ'}")


def self_test():
    """Синтетические inp/dat: разбор, гармоники, равновесие."""
    import tempfile

    n = 8
    nodes = "\n".join(f"{i + 1}, {100 * math.cos(2 * math.pi * i / n):.6f}, "
                      f"{100 * math.sin(2 * math.pi * i / n):.6f}, 0" for i in range(n))
    inp = ("** fea_inp {\"case\": \"T\", \"w1\": 2e-5, \"two_point_expect\": 4e-5}\n"
           f"*NODE, NSET=NALL\n{nodes}\n"
           f"*NSET, NSET=NRING\n" + ", ".join(str(i + 1) for i in range(n)) + "\n"
           "*NSET, NSET=NFIX\n1, 2\n"
           "*STEP\n*STATIC\n*BOUNDARY\n1,1,2\n2,2,2\n*CLOAD\n1, 1, 1.0\n2, 2, 1.0\n*END STEP\n"
           "*STEP\n*STATIC\n*CLOAD, OP=NEW\n3, 1, 0.5\n7, 1, -0.5\n*END STEP\n")
    # w_r = A cos 2theta, A = 1e-4; узлы 1,2 закреплены -> нули
    amp = 1e-4
    rows1 = []
    for i in range(n):
        t = 2 * math.pi * i / n
        wr = amp * math.cos(2 * t)
        rows1.append(f"{i + 1}  {wr * math.cos(t):.6e}  {wr * math.sin(t):.6e}  0")
    dat = ("\n                        S T E P       1\n\n"
           " displacements (vx,vy,vz) for set NRING and time  0.1000000E+01\n\n"
           + "\n".join(rows1) + "\n\n"
           " forces (fx,fy,fz) for set NFIX and time  0.1000000E+01\n\n"
           "         1 -5.000000E-01  1.000000E-01  0.0\n"
           "         2  4.900000E-01 -1.000000E-01  0.0\n\n"
           " total force (fx,fy,fz) for set NFIX and time  0.1000000E+01\n\n"
           "       -1.000000E-02  0.000000E+00  0.000000E+00\n")

    with tempfile.TemporaryDirectory() as d:
        pi, pd = Path(d, "t.inp"), Path(d, "t.dat")
        pi.write_text(inp, encoding="utf-8")
        pd.write_text(dat, encoding="utf-8")
        I, D = parse_inp(pi), parse_dat(pd)
        assert len(I["nodes"]) == 8, I["nodes"]
        assert I["sets"]["NRING"] == list(range(1, 9))
        assert len(I["steps"]) == 2 and len(I["steps"][0]["cloads"]) == 2
        assert len(D) == 1 and len(D[0]["forces"]) == 2, D
        assert abs(D[0]["total"][0] + 1e-2) < 1e-12
        res = analyze(I, pd, name="synthetic")
        st = res["steps"][0]
        assert abs(st["w_rad"]["max"] - amp) < 1e-9, st["w_rad"]
        assert abs(st["harm"]["2"]["a"] - amp) < 1e-9, st["harm"]
        for m in ("1", "3"):
            assert st["harm"][m]["amp"] < 1e-9, (m, st["harm"][m])
        assert st["reaction"]["leak"] > LEAK_TOL
        assert st["reaction"]["verdict"] == "returned"
        y = to_yaml(res)
        assert "case:" in y and "w_rad:" in y
        # сверка: w1 = 2e-5, max = 1e-4 -> ratio 5
        cmp_ = compare(res, I["header"], I)
        assert isinstance(cmp_, dict), cmp_

    # среднее по сечению (Д-169): u_r = A·cos 2θ·(1 + c·(2z/b)²) → среднее A·(1 + c/3), край A·(1 + c)
    Rc, t, b, N, A, c = 100.0, 10.0, 50.0, 64, 1e-4, 0.06
    coords, vals, nid = {}, {}, 0
    for k in range(0, N, 2):
        th = 2 * math.pi * k / N
        for r, z in ((Rc - t / 2, -b / 2), (Rc + t / 2, -b / 2), (Rc + t / 2, b / 2),
                     (Rc - t / 2, b / 2), (Rc, -b / 2), (Rc, b / 2),
                     (Rc - t / 2, 0.0), (Rc + t / 2, 0.0)):
            nid += 1
            ur = A * math.cos(2 * th) * (1 + c * (2 * z / b) ** 2)
            coords[nid] = (r * math.cos(th), r * math.sin(th), z)
            vals[nid] = (ur * math.cos(th), ur * math.sin(th), 0.0)
    sec = section_harm(coords, vals, Rc, t, b, N)
    assert abs(sec["harm"]["2"]["a"] / (A * (1 + c / 3)) - 1) < 1e-9, sec["harm"]["2"]
    assert abs(sec["edge_ratio"] - (1 + c) / (1 + c / 3)) < 1e-9, sec["edge_ratio"]
    print("fea_parse.self_test: OK")
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="Разбор .dat CalculiX (CP-139 1d)")
    ap.add_argument("--inp")
    ap.add_argument("--dat")
    ap.add_argument("--frd", help="job.frd — среднее по сечению (Д-169)")
    ap.add_argument("-o", "--out")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return 0 if self_test() else 1
    if not (a.inp and a.dat):
        ap.error("нужны --inp и --dat (или --self-test)")
    inp = parse_inp(a.inp)
    res = analyze(inp, a.dat, frd=a.frd)
    res["compare"] = compare(res, res["header"], inp)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1, default=float))
    else:
        report(res)
        for nm, cc in (res["compare"] or {}).items():
            if isinstance(cc, dict) and "harm" in cc:
                main_m = {m: r.get("ratio") for m, r in cc["harm"].items() if "ratio" in r}
                print(f"   сверка [{nm}] basis={cc['basis']} ok={cc['ok']} ratio={main_m}"
                      + (f" edge/sec={cc['edge_ratio']:.4f}" if cc.get("edge_ratio") else ""))
    if a.out:
        clean = dict(res)
        clean["steps"] = [{k: v for k, v in st.items() if k != "u"} for st in res["steps"]]
        Path(a.out).write_text(to_yaml(clean) + "\n", encoding="utf-8")
        print(f"\n-> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
