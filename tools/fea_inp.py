#!/usr/bin/env python3
"""fea_inp.py — генератор `job.inp` для постановок V и K (CP-139 шаг 1c, Д-160).

Четыре постановки, все — текст `.inp`, без FreeCAD и gmsh:

  V-cube    куб 20³ мм, C3D20, структурная сетка 4×4×4; на x = 0 только `ux` и три связи,
            на x = 20 давление 2.5 МПа. Ожидание δ = 2.381e-4 мм, ε_y = −7.143e-5 мм.
  V-ring    кольцо R 100, 144 элемента B32, сечение 10 (ось z) × 2 (радиус) → I = 6.667 мм⁴,
            ν = 0, две силы по 1 Н. Ожидание ΔD 0.10627 мм вдоль сил, −0.09759 мм поперёк.
  K-free    кольцо Rc из `ring_ov`, N_el = n·K_PHASE/2 элементов B32 (для n = 32 — 128),
            сечение t/5 × b·125 (I = `ring.I`), ν = 0; силы тел из `load.yaml` и распределённая
            реакция гармоники m = 1. Шаг 2 — две силы по 1 Н: 0.148778·Rc³/(E·I).
  K-pack    то же, ширина b·125·rows, силы всех рядов, свой ключ (`--mode pack`).

Вход K — `fea/<ID>/M_ov-1/load.yaml` (free) или `fea/<ID>/M_ov-1-K-pack/load.yaml` (pack).
Выход — `job.inp` и `RUN.md` в папке постановки.

Решателя в песочнице нет, поэтому артефакт проверяется двумя способами:
  `--check`    разбор записанного `.inp`: составы, углы тел, равновесие, DFT нагрузки против
               `formula.w1` (тот же расчёт, что `ring_unit`, — паритет постановки);
  `predict()`   балочная МКЭ по узлам и силам `.inp` — черновик-ориентир: на двух силах
               сходится с аналитикой 0.1488·PR³/EI, на телах K расходится с формулой в 1.9 раза
               (Q13 в запросе rev16.5). В проверки и в RUN.md не входит.

Числа, порядок узлов C3D20, знаки и связи — Д-160 (ответ модели rev16.5).
"""
import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from egm.ptk_force import K_PHASE                      # noqa: E402  (8 положений генератора)

E_STEEL = 210000.0      # МПа, как limits.E_mod
FEA = ROOT / "fea"
CASES = ("V-cube", "V-ring", "K-free", "K-pack")


# ---------------------------------------------------------------- построение .inp
class Deck:
    """Сборка `.inp`: узлы, элементы, наборы, материал, сечение, шаги."""

    def __init__(self, case, meta, notes=()):
        self.case, self.meta, self.notes = case, dict(meta), list(notes)
        self.nodes, self.elems, self.nsets, self.mats, self.sects = [], [], {}, [], []
        self.steps, self.beams = [], []                # beams — угловые узлы для `--predict`
        self.elsets = {}                               # ELSET по номерам элементов
        self.beam = {}                                 # E, A, I — для `--predict`

    def node(self, x, y, z):
        self.nodes.append((x, y, z))
        return len(self.nodes)

    def elem(self, kind, ids, elset):
        self.elems.append((kind, tuple(ids), elset))
        return len(self.elems)

    def nset(self, name, ids):
        self.nsets[name] = list(ids)

    def eset(self, name, ids):
        self.elsets[name] = list(ids)

    def material(self, name, E, nu):
        self.mats.append((name, E, nu))

    def solid(self, elset, mat):
        self.sects.append(("solid", elset, mat))

    def bsec(self, elset, mat, dims, direction=(0.0, 0.0, 1.0)):
        self.sects.append(("beam", elset, mat, tuple(dims), tuple(direction)))

    def step(self, name, bounds=(), cload=(), dload=(), prints=(), op_new=False):
        self.steps.append({"name": name, "bounds": list(bounds), "cload": list(cload),
                           "dload": list(dload), "prints": list(prints), "op_new": op_new})

    def text(self):
        L = [f"** {self.case} — tools/fea_inp.py (CP-139 1c, Д-160)",
             "** fea_inp " + json.dumps(self.meta, ensure_ascii=True, sort_keys=True),
             "** единицы: мм, Н, МПа"]
        L += [f"** {n}" for n in self.notes]
        L.append("*NODE, NSET=NALL")
        L += [f"{i}, {x:.6g}, {y:.6g}, {z:.6g}" for i, (x, y, z) in enumerate(self.nodes, 1)]
        for name, ids in self.nsets.items():
            L.append(f"*NSET, NSET={name}")
            L += _wrap(ids, 16)
        groups = defaultdict(list)
        for n, (kind, ids, elset) in enumerate(self.elems, 1):
            groups[(kind, elset)].append((n, ids))
        for (kind, elset), rows in groups.items():
            L.append(f"*ELEMENT, TYPE={kind}, ELSET={elset}")
            for n, ids in rows:
                rec = [n] + list(ids)                 # номер элемента первым, как в Abaqus
                cut = 3 if kind.startswith("B") and len(ids) == 3 else 16
                L.append(_line(rec[:cut]))            # C3D20: 16 (номер + 15 узлов), затем 5
                if len(rec) > cut:
                    L.append(_line(rec[cut:]))
        for name, ids in self.elsets.items():         # ELSET по номерам — без второго *ELEMENT
            L.append(f"*ELSET, ELSET={name}")
            L += _wrap(ids, 16)
        for name, E, nu in self.mats:
            L += [f"*MATERIAL, NAME={name}", "*ELASTIC", f"{E:.6g}, {nu:.6g}"]
        for s in self.sects:
            if s[0] == "solid":
                L.append(f"*SOLID SECTION, ELSET={s[1]}, MATERIAL={s[2]}")
            else:
                _, elset, mat, (a, b), d = s
                L += [f"*BEAM SECTION, ELSET={elset}, MATERIAL={mat}, SECTION=RECT",
                      f"{a:.6g}, {b:.6g}", _line(d, fmt=".6g")]
        for st in self.steps:
            L += ["*STEP", f"** step: {st['name']}", "*STATIC"]
            if st["bounds"]:
                L.append("*BOUNDARY")
                L += [_bound(b) for b in st["bounds"]]
            if st["cload"]:
                L.append("*CLOAD, OP=NEW" if st["op_new"] else "*CLOAD")
                L += [_line(c, fmt=".6g") for c in st["cload"]]
            if st["dload"]:
                L.append("*DLOAD")
                L += [f"{int(c[0])}, {c[1]}, {float(c[2]):.6g}" for c in st["dload"]]
            for nset, qty, totals in st["prints"]:
                kw = f"*NODE PRINT, NSET={nset}"
                L.append(kw + (", TOTALS=YES" if totals else ""))
                L.append(qty)
            L.append("*END STEP")
        return "\n".join(L) + "\n"


def _bound(b):
    """Строка *BOUNDARY: (набор|узел, dof1, dof2, значение)."""
    return f"{b[0]}, {int(b[1])}, {int(b[2])}, {float(b[3]):.6g}"


def _line(vals, fmt="d"):
    if fmt == "d":
        return ", ".join(str(int(v)) for v in vals)
    return ", ".join(f"{float(v):{fmt}}" for v in vals)


def _wrap(ids, per=16):
    return [", ".join(str(int(v)) for v in ids[i:i + per]) for i in range(0, len(ids), per)]


# ---------------------------------------------------------------- V-cube
def build_v_cube(L=20.0, n=4, E=E_STEEL, nu=0.3, p=2.5):
    """V-cube: 20³, C3D20, сетка n×n×n, давление p МПа на грань x = L (растяжение)."""
    g = 2 * n + 1
    d = Deck("V-cube", {"case": "V-cube", "L": L, "n": n, "E": E, "nu": nu, "p": p,
                        "nodes": g ** 3, "elements": n ** 3,
                        "delta_expect": p * L / E, "eps_y_expect": -nu * p * L / E},
             notes=[f"ожидание: ux(x={L:g}) = {p * L / E:.4e} мм у всех узлов грани x = {L:g}",
                    f"          uy(y={L:g}) = {-nu * p * L / E:.4e} мм",
                    "сетка структурная, C3D20 — patch test: линейное поле воспроизводится точно"])

    def nid(i, j, k):
        return i + 1 + g * j + g * g * k

    for k in range(g):
        for j in range(g):
            for i in range(g):
                d.node(i * L / (2 * n), j * L / (2 * n), k * L / (2 * n))
    xe = []
    for k in range(n):
        for j in range(n):
            for i in range(n):
                c = lambda a, b, cc: nid(2 * a, 2 * b, 2 * cc)
                ids = [c(i, j, k), c(i + 1, j, k), c(i + 1, j + 1, k), c(i, j + 1, k),
                       c(i, j, k + 1), c(i + 1, j, k + 1), c(i + 1, j + 1, k + 1), c(i, j + 1, k + 1),
                       nid(2 * i + 1, 2 * j, 2 * k), nid(2 * i + 2, 2 * j + 1, 2 * k),
                       nid(2 * i + 1, 2 * j + 2, 2 * k), nid(2 * i, 2 * j + 1, 2 * k),
                       nid(2 * i + 1, 2 * j, 2 * k + 2), nid(2 * i + 2, 2 * j + 1, 2 * k + 2),
                       nid(2 * i + 1, 2 * j + 2, 2 * k + 2), nid(2 * i, 2 * j + 1, 2 * k + 2),
                       nid(2 * i, 2 * j, 2 * k + 1), nid(2 * i + 2, 2 * j, 2 * k + 1),
                       nid(2 * i + 2, 2 * j + 2, 2 * k + 1), nid(2 * i, 2 * j + 2, 2 * k + 1)]
                en = d.elem("C3D20", ids, "EALL")
                if i == n - 1:
                    xe.append(en)                     # грань x = L — для давления
    d.eset("XE", xe)
    d.nset("NX0", [nid(0, j, k) for k in range(g) for j in range(g)])
    d.nset("NXEND", [nid(2 * n, j, k) for k in range(g) for j in range(g)])
    d.nset("NYEND", [nid(i, 2 * n, k) for k in range(g) for i in range(g)])
    d.nset("NFIX", d.nsets["NX0"])
    d.material("STEEL", E, nu)
    d.solid("EALL", "STEEL")
    d.step("load",
           bounds=[("NX0", 1, 1, 0.0), (nid(0, 0, 0), 2, 3, 0.0), (nid(0, 0, 2 * n), 2, 2, 0.0)],
           dload=[(e, "P4", -p) for e in xe],
           prints=[("NXEND", "U", False), ("NYEND", "U", False), ("NFIX", "RF", True)])
    return d


# ---------------------------------------------------------------- V-ring
def build_v_ring(R=100.0, nel=144, dims=(10.0, 2.0), E=E_STEEL, nu=0.0, P=1.0):
    """V-ring: кольцо R, nel B32, сечение dims (1-я ось ≈ z), две силы P наружу."""
    I = dims[0] * dims[1] ** 3 / 12
    d = Deck("V-ring", {"case": "V-ring", "R": R, "nel": nel, "dims": list(dims), "I": I,
                        "E": E, "nu": nu, "P": P,
                        "dD_expect": 0.148778 * P * R ** 3 / (E * I),
                        "dD_perp_expect": -0.136620 * P * R ** 3 / (E * I)},
             notes=[f"сечение {dims[0]:g} (ось z) × {dims[1]:g} (радиус), I = {I:.4f} мм⁴, ν = 0",
                    f"ожидание: ΔD вдоль сил = {0.148778 * P * R ** 3 / (E * I):.5f} мм, "
                    f"поперёк = {-0.136620 * P * R ** 3 / (E * I):.5f} мм"])
    for k in range(nel):
        a, am = 2 * math.pi * k / nel, 2 * math.pi * (k + 0.5) / nel
        d.node(R * math.cos(a), R * math.sin(a), 0.0)                  # 2k+1 — угол
        d.node(R * math.cos(am), R * math.sin(am), 0.0)                # 2k+2 — середина ребра
    for k in range(nel):
        a, b = 2 * k + 1, 2 * ((k + 1) % nel) + 1
        d.elem("B32", (a, a + 1, b), "EALL")
        d.beams.append((a - 1, b - 1))
    d.nset("NRING", list(range(1, 2 * nel + 1)))
    n90, n270 = 2 * (nel // 4) + 1, 2 * (3 * nel // 4) + 1
    d.nset("NFIX", [n90, n270])
    d.material("STEEL", E, nu)
    d.bsec("EALL", "STEEL", dims)
    d.beam = {"E": E, "A": dims[0] * dims[1], "I": I}
    d.step("two-point",
           bounds=[("NRING", 3, 3, 0.0), (n90, 1, 2, 0.0), (n270, 1, 1, 0.0)],
           cload=[(1, 1, P), (2 * (nel // 2) + 1, 1, -P)],
           prints=[("NRING", "U", False), ("NFIX", "RF", True)])
    return d


# ---------------------------------------------------------------- K
def pick_case(load):
    """Случай нагрузки для K: положение генератора j_W (худший прогиб), иначе первый."""
    cs = load.get("cases") or []
    if not cs:
        raise SystemExit("в load.yaml нет cases")
    for c in cs:
        if "j_W" in (c.get("tags") or []):
            return c
    return cs[0]


def harm_from_bodies(bodies):
    """Коэффициенты Фурье распределённой реакции по силам тел (формулы `ring_load`)."""
    h = dict.fromkeys(("A_r0", "A_r1", "B_r1", "A_t0", "A_t1", "B_t1"), 0.0)
    for b in bodies:
        p, fr, ft = math.radians(b["phi"]), float(b["F_r"]), float(b["F_t"])
        c, s = math.cos(p), math.sin(p)
        h["A_r0"] += fr / (2 * math.pi)
        h["A_r1"] += fr * c / math.pi
        h["B_r1"] += fr * s / math.pi
        h["A_t0"] += ft / (2 * math.pi)
        h["A_t1"] += ft * c / math.pi
        h["B_t1"] += ft * s / math.pi
    return h


def build_k(load, variant="free"):
    """K: кольцо Rc, N_el = n·K_PHASE/2 элементов B32, силы тел + реакция m = 1, два шага."""
    ring, key = load["ring"], load["key"]
    Rc, E = float(ring["Rc"]), float(load["E"])
    t, b = float(ring["t"]), float(ring["b"])
    rows = int(key["params"].get("rows") or 1)
    n = int(key["params"].get("n") or 32)
    n_el = n * K_PHASE // 2
    N = 2 * n_el
    h = t / 5                                     # высота сечения: убирает растяжение и сдвиг
    w = b * 125 * (rows if variant == "pack" else 1)
    I = w * h ** 3 / 12
    if abs(I / (float(ring["I"]) * (rows if variant == "pack" else 1)) - 1) > 5e-3:
        raise SystemExit(f"K: I сечения {I:.1f} не равно ring.I {ring['I']:.1f}"
                         + (f"·rows {rows}" if variant == "pack" else ""))
    case = pick_case(load)
    bodies = case["bodies"]
    A = harm_from_bodies(bodies)
    for k, v in (case.get("harm") or {}).items():      # сверка: в файле — те же коэффициенты
        if k in A and abs(A[k] - v) > 1e-5 * max(1.0, abs(v)):
            raise SystemExit(f"K: harm.{k} в load.yaml {v:.6g} против пересчёта {A[k]:.6g}")

    d = Deck(f"K-{variant}", {"case": f"K-{variant}", "config": load["config"], "Rc": Rc,
                              "n_el": n_el, "N": N, "h": h, "width": w, "I": I, "E": E,
                              "rows": rows, "j": case["j"], "tags": case.get("tags") or [],
                              "w1": load["formula"]["w1"], "M1": load["formula"].get("M1"),
                              "w_ring": load["formula"]["W"],
                              "two_point_expect": 0.148778 * Rc ** 3 / (E * I)},
                 notes=[f"кольцо Rc = {Rc:g}, {n_el} элементов B32 (шаг {360 / n_el:g}°), "
                        f"сечение {w:g} × {h:g}, I = {I:.1f} мм⁴, ν = 0",
                        f"случай j = {case['j']}, тел: {len(bodies)}; шаг 2 — две силы 1 Н: "
                        f"ожидание {0.148778 * Rc ** 3 / (E * I):.5f} мм"])
    for i in range(N):
        a = 2 * math.pi * i / N
        d.node(Rc * math.cos(a), Rc * math.sin(a), 0.0)
    for k in range(n_el):
        a, b2 = 2 * k + 1, 2 * ((k + 1) % n_el) + 1
        d.elem("B32", (a, a + 1, b2), "EALL")
        d.beams.append((a - 1, b2 - 1))
    d.nset("NRING", list(range(1, N + 1)))
    n90 = N // 4 + 1
    d.nset("NFIX", [1, n90])

    # силы: тела (в узлы тел) + распределённая реакция m = 1 (во все узлы)
    def node_of(a):
        k = int(round(a / (2 * math.pi / N))) % N
        res = (a - 2 * math.pi * k / N + math.pi) % (2 * math.pi) - math.pi
        if abs(res) > 1e-8:
            raise SystemExit(f"K: угол тела {math.degrees(a):.6f}° мимо узла ({math.degrees(res):.2e}°)")
        return k + 1

    F = defaultdict(float)
    for bd in bodies:
        p = math.radians(float(bd["phi"]))
        fr, ft = float(bd["F_r"]), float(bd["F_t"])
        nd = node_of(p)
        F[nd, 0] += fr * math.cos(p) - ft * math.sin(p)
        F[nd, 1] += fr * math.sin(p) + ft * math.cos(p)
    dth = 2 * math.pi / N
    for i in range(N):
        th = 2 * math.pi * i / N
        qr = -(A["A_r1"] * math.cos(th) + A["B_r1"] * math.sin(th))
        qt = -(A["A_t0"] + A["A_t1"] * math.cos(th) + A["B_t1"] * math.sin(th))
        F[i + 1, 0] += (qr * math.cos(th) - qt * math.sin(th)) * dth
        F[i + 1, 1] += (qr * math.sin(th) + qt * math.cos(th)) * dth
    g = lambda i, j: F.get((i, j), 0.0)
    summ = sum(math.hypot(g(i, 0), g(i, 1)) for i in range(1, N + 1))
    fx = sum(g(i, 0) for i in range(1, N + 1))
    fy = sum(g(i, 1) for i in range(1, N + 1))
    mom = sum(Rc * math.cos(2 * math.pi * (i - 1) / N) * g(i, 1)
              - Rc * math.sin(2 * math.pi * (i - 1) / N) * g(i, 0) for i in range(1, N + 1))
    for name, v in (("ΣFx", fx), ("ΣFy", fy), ("M", mom)):
        if abs(v) > 1e-9 * max(1.0, summ):
            raise SystemExit(f"K: {name} = {v:.3e} не уравновешен (Σ|F| = {summ:.3e})")
    cload = [(nid, dof + 1, v) for (nid, dof), v in sorted(F.items()) if abs(v) > 1e-15]
    d.material("STEEL", E, 0.0)
    d.bsec("EALL", "STEEL", (w, h))
    d.beam = {"E": E, "A": w * h, "I": I}
    d.step("load",
           bounds=[("NRING", 3, 3, 0.0), (1, 1, 2, 0.0), (n90, 1, 1, 0.0)],
           cload=cload, prints=[("NRING", "U", False), ("NFIX", "RF", True)])
    s = 0.7071067811865476                        # 45°: силы вдоль диагонали, иначе пара сил — момент 1.414·R
    d.step("two-point", cload=[(N // 8 + 1, 1, s), (N // 8 + 1, 2, s),
                                      (5 * N // 8 + 1, 1, -s), (5 * N // 8 + 1, 2, -s)], op_new=True,
           prints=[("NRING", "U", False), ("NFIX", "RF", True)])
    return d


# ---------------------------------------------------------------- разбор и проверки
def parse_inp(text):
    """Минимальный разбор `.inp`: узлы, элементы, наборы, шаги с *CLOAD, метаданные."""
    out = {"nodes": {}, "elems": [], "nsets": {}, "steps": [], "meta": {}}
    kw, cur, step, buf, need = "", None, None, [], 0
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("**"):
            if s.startswith("** fea_inp "):
                out["meta"] = json.loads(s[len("** fea_inp "):])
            elif s.startswith("** step: ") and out["steps"] and not out["steps"][-1]["name"]:
                out["steps"][-1]["name"] = s[len("** step: "):].strip()
            continue
        if s.startswith("*"):
            if cur == "elem" and buf:
                out["elems"].append(buf)
            buf = []
            kw = s.upper().split(",")[0].strip()
            if kw == "*NODE":
                cur = "node"
                for tok in s.split(",")[1:]:
                    if "NSET" in tok.upper():
                        out["nsets"][tok.split("=")[1].strip()] = None
            elif kw == "*ELEMENT":
                cur, need = "elem", (21 if "C3D20" in s.upper() else 4)
            elif kw == "*NSET":
                cur = ("nset", s.split("NSET=")[1].split(",")[0].strip())
                out["nsets"].setdefault(cur[1], [])
            elif kw == "*STEP":
                up = s.upper()
                nm = s[up.index("NAME=") + 5:].split(",")[0].strip() if "NAME=" in up else ""
                step = {"name": nm, "cload": [], "bounds": []}
                out["steps"].append(step)
                cur = "step"
            elif kw in ("*CLOAD", "*BOUNDARY"):
                cur = "cload" if kw == "*CLOAD" else "bounds"
            else:
                cur = None
            continue
        if cur == "node":
            p = [x.strip() for x in s.split(",")]
            out["nodes"][int(p[0])] = tuple(float(x) for x in p[1:4])
        elif cur == "elem":
            buf += [int(x) for x in s.split(",")]
            if len(buf) >= need:
                out["elems"].append(buf)
                buf = []
        elif isinstance(cur, tuple) and cur[0] == "nset":
            out["nsets"][cur[1]] += [int(x) for x in s.split(",")]
        elif cur == "cload":
            p = [x.strip() for x in s.split(",")]
            step["cload"].append((int(p[0]), int(p[1]), float(p[2])))
        elif cur == "bounds":
            p = [x.strip() for x in s.split(",")]
            step["bounds"].append(tuple(p))
    if cur == "elem" and buf:
        out["elems"].append(buf)
    return out


def check(deck):
    """Проверки `.inp`: составы, углы, равновесие, DFT нагрузки против `formula.w1`."""
    err = []
    p = parse_inp(deck.text())
    m = p["meta"]
    if len(p["nodes"]) != len(deck.nodes):
        err.append(f"узлов {len(p['nodes'])} вместо {len(deck.nodes)}")
    if len(p["elems"]) != len(deck.elems):
        err.append(f"элементов {len(p['elems'])} вместо {len(deck.elems)}")
    if any(len(e) != (21 if deck.elems[0][0] == "C3D20" else 4) for e in p["elems"]):
        err.append("в элементах не то число узлов")
    if m.get("case", "").startswith("K"):
        if len(p["elems"]) != m["n_el"]:
            err.append(f"K: элементов {len(p['elems'])} вместо n_el = {m['n_el']}")
        st = p["steps"][0]["cload"]
        if not st:
            err.append("K: в первом шаге нет *CLOAD")
        for nid, _, _ in st:
            if nid not in p["nodes"]:
                err.append(f"K: *CLOAD в узел {nid}, которого нет")
        w1 = dft_w1(p, m)
        if w1 is None:
            err.append("K: DFT не сошёлся")
        elif m.get("case") == "K-pack":
            pass          # formula.w1 в пакетном load.yaml — от free-записи (Q11): не эталон
        elif abs(w1 / m["w1"] - 1) > 0.03:
            err.append(f"K: DFT прогиба {w1:.4e} против formula.w1 {m['w1']:.4e} "
                       f"({100 * (w1 / m['w1'] - 1):+.1f} %) — нагрузка .inp не та")
    if m.get("case") == "V-cube" and (len(p["nodes"]) != m["nodes"]
                                      or len(p["elems"]) != m["elements"]):
        err.append("V-cube: составы сетки не 9³ / 4³")
    if m.get("case") == "V-ring":
        if len(p["elems"]) != m["nel"]:
            err.append(f"V-ring: элементов {len(p['elems'])} вместо {m['nel']}")
        if abs(m["I"] - 10.0 * 2 ** 3 / 12) > 1e-3:
            err.append(f"V-ring: I = {m['I']:.4f} вместо 6.6667")
    return err


def dft_w1(p, m):
    """Прогиб кольца от узловой нагрузки `.inp` по формулам `ring_unit` (m = 2…12)."""
    Rc, E, I = m["Rc"], m["E"], m["I"]
    N = len(p["nodes"])
    fr, ft = [0.0] * N, [0.0] * N
    th = [2 * math.pi * i / N for i in range(N)]
    for nid, dof, v in p["steps"][0]["cload"]:
        i = nid - 1
        if dof == 1:
            fr[i] += v * math.cos(th[i])
            ft[i] += -v * math.sin(th[i])
        else:
            fr[i] += v * math.sin(th[i])
            ft[i] += v * math.cos(th[i])
    best = 0.0
    for g in range(72):
        t = 2 * math.pi * g / 72
        w = 0.0
        for mm in range(2, 13):
            a = 2 / N * sum(fr[i] * math.cos(mm * th[i]) for i in range(N))
            b = 2 / N * sum(fr[i] * math.sin(mm * th[i]) for i in range(N))
            c = 2 / N * sum(ft[i] * math.cos(mm * th[i]) for i in range(N))
            d = 2 / N * sum(ft[i] * math.sin(mm * th[i]) for i in range(N))
            C = (a - d / mm) * N / 2
            S = (b + c / mm) * N / 2
            w += (C * math.cos(mm * t) + S * math.sin(mm * t)) / (mm * mm - 1) ** 2
        best = max(best, abs(w))
    return Rc ** 3 / (E * I) * best / math.pi


def predict(deck):
    """Балочная МКЭ по узлам и силам `.inp` (прямые элементы вместо дуги) — предсказание ccx."""
    import numpy as np
    nel = len(deck.beams)
    E, A, I = deck.beam["E"], deck.beam["A"], deck.beam["I"]
    xy = [(x, y) for x, y, _ in deck.nodes]
    corner = [b[0] for b in deck.beams]
    idx = {n: i for i, n in enumerate(corner)}
    ang = {n: math.atan2(xy[n][1], xy[n][0]) % (2 * math.pi) for n in corner}
    out = []
    for st in deck.steps:
        ndof = 3 * nel
        K = np.zeros((ndof, ndof))
        geo = []
        for e, (a, b) in enumerate(deck.beams):
            x0, y0, x1, y1 = xy[a][0], xy[a][1], xy[b][0], xy[b][1]
            L = math.hypot(x1 - x0, y1 - y0)
            c, s = (x1 - x0) / L, (y1 - y0) / L
            ea, ei = E * A / L, E * I
            kl = np.array([
                [ea, 0, 0, -ea, 0, 0],
                [0, 12 * ei / L ** 3, 6 * ei / L ** 2, 0, -12 * ei / L ** 3, 6 * ei / L ** 2],
                [0, 6 * ei / L ** 2, 4 * ei / L, 0, -6 * ei / L ** 2, 2 * ei / L],
                [-ea, 0, 0, ea, 0, 0],
                [0, -12 * ei / L ** 3, -6 * ei / L ** 2, 0, 12 * ei / L ** 3, -6 * ei / L ** 2],
                [0, 6 * ei / L ** 2, 2 * ei / L, 0, -6 * ei / L ** 2, 4 * ei / L]])
            T = np.array([[c, s, 0, 0, 0, 0], [-s, c, 0, 0, 0, 0], [0, 0, 1, 0, 0, 0],
                          [0, 0, 0, c, s, 0], [0, 0, 0, -s, c, 0], [0, 0, 0, 0, 0, 1]])
            kg = T.T @ kl @ T
            dof = [3 * idx[a], 3 * idx[a] + 1, 3 * idx[a] + 2,
                   3 * idx[b], 3 * idx[b] + 1, 3 * idx[b] + 2]
            for r in range(6):
                for cc in range(6):
                    K[dof[r], dof[cc]] += kg[r, cc]
            geo.append((kl, T, dof))
        F = np.zeros(ndof)
        tot = 0.0
        for nid, dof_, v in st["cload"]:
            i = nid - 1
            a = math.atan2(xy[i][1], xy[i][0]) % (2 * math.pi)
            s_ = a / (2 * math.pi / nel)
            k0, f_ = int(math.floor(s_)) % nel, s_ - math.floor(s_)
            for kk, wgt in ((k0, 1 - f_), ((k0 + 1) % nel, f_)):
                if wgt:
                    F[3 * kk + dof_ - 1] += v * wgt
            tot += abs(v)
        fixed = set()
        for row in st["bounds"]:
            ids = deck.nsets.get(row[0], []) if isinstance(row[0], str) else [row[0]]
            for nid in ids:
                nid = int(nid)
                if nid - 1 not in idx:
                    continue
                for dd in range(int(row[1]), int(row[2]) + 1):
                    if dd <= 2:                       # dof 3 = uz: вне плоскости, 2D-модель его не знает
                        fixed.add(3 * idx[nid - 1] + dd - 1)
        free = [i for i in range(ndof) if i not in fixed]
        u = np.zeros(ndof)
        if free:
            u[free] = np.linalg.solve(K[np.ix_(free, free)], F[free])
        R = K @ u - F
        mmax = 0.0
        for kl, T, dof in geo:
            ue = np.array([u[d] for d in dof])
            f = kl @ (T @ ue)
            mmax = max(mmax, abs(f[2]), abs(f[5]))
        wn = {}
        for n in corner:
            a = ang[n]
            wn[a] = u[3 * idx[n]] * math.cos(a) + u[3 * idx[n] + 1] * math.sin(a)
        dD = dDp = None
        if 0.0 in wn and math.pi in [k for k in wn]:
            dD = wn[0.0] + wn[_near(wn, math.pi)]
        if _near(wn, math.pi / 2) is not None:
            dDp = wn[_near(wn, math.pi / 2)] + wn[_near(wn, 3 * math.pi / 2)]
        out.append({"step": st["name"], "w_max": max(abs(v) for v in wn.values()),
                    "M_max": mmax, "dD": dD, "dD_perp": dDp,
                    "rf": max((abs(x) for i, x in enumerate(R) if i in fixed), default=0.0),
                    "load": tot})
    return out


def _near(wn, a, tol=1e-6):
    for k in wn:
        if abs((k - a + math.pi) % (2 * math.pi) - math.pi) < tol:
            return k
    return None


def report(deck, path):
    """Отчёт `.inp` для RUN.md."""
    m = deck.meta
    L = [f"# {deck.case} — прогон CalculiX", "",
         f"Файл: `{path.name}` ({len(deck.nodes)} узлов, {len(deck.elems)} элементов).",
         "", "## Что должно получиться", "", "| величина | ожидание | допуск |", "|---|---|---|"]
    if deck.case == "V-cube":
        L += [f"| ux на x = {m['L']:g} | {m['delta_expect']:.4e} мм | 1 % |",
              f"| uy на y = {m['L']:g} | {m['eps_y_expect']:.4e} мм | 1 % |"]
    elif deck.case == "V-ring":
        L += [f"| ΔD вдоль сил | {m['dD_expect']:.5f} мм | 2 % |",
              f"| ΔD поперёк | {m['dD_perp_expect']:.5f} мм | 2 % |"]
    else:
        L += [f"| max\\|w\\| (шаг 1) | {m['w1']:.4e} мм | 5 % (гармоники m 2…6 — 2 %) |",
              f"| max\\|M\\| (шаг 1) | {m['M1']:.4f} Н·мм | 5 % |",
              f"| ΔD (шаг 2, две силы 1 Н) | {m['two_point_expect']:.5f} мм | 1 % |"]
    L += ["", "## Как запустить", "", "```", "cd <папка с job.inp>", "<путь к ccx> -i job", "```",
          "", "Прислать: `job.dat` целиком, `job.inp` (как есть), снимок деформированного вида,",
          "`run.yaml` (версия ccx, число элементов).", ""]
    return "\n".join(L)


def write(deck, base=None):
    """Записать `job.inp` и `RUN.md` в папку постановки."""
    m = deck.meta
    if deck.case == "V-cube":
        p = Path(base or FEA) / "_V" / "V-cube"
    elif deck.case == "V-ring":
        p = Path(base or FEA) / "_V" / "V-ring"
    else:
        p = Path(base or FEA) / m["config"] / f"M_ov-1-K-{deck.case.split('-')[1]}"
    p.mkdir(parents=True, exist_ok=True)
    (p / "job.inp").write_text(deck.text(), encoding="utf-8")
    (p / "RUN.md").write_text(report(deck, p / "job.inp"), encoding="utf-8")
    return p


def build(case, cid=None, base=None, variant=None):
    if case == "V-cube":
        return build_v_cube()
    if case == "V-ring":
        return build_v_ring()
    var = variant or ("pack" if case == "K-pack" else "free")
    sub = f"M_ov-1-K-{var}" if var == "pack" else "M_ov-1"
    lp = Path(base or FEA) / cid / sub / "load.yaml"
    if not lp.exists():
        raise SystemExit(f"нет {lp.relative_to(ROOT)} — сначала python -m egm.fea --export {cid}"
                         + (" --mode pack" if var == "pack" else ""))
    return build_k(yaml.safe_load(lp.read_text(encoding="utf-8")), var)


# ---------------------------------------------------------------- CLI
def self_test():
    d = build_v_cube()
    assert not check(d), check(d)
    r = build_v_ring()
    assert not check(r), check(r)
    cids = sorted(p.parent.parent.name for p in FEA.glob("*/M_ov-1/load.yaml"))
    if cids:
        k = build("K-free", cids[0])
        assert not check(k), check(k)
        if (FEA / cids[0] / "M_ov-1-K-pack" / "load.yaml").exists():
            kp = build("K-pack", cids[0])
            assert not check(kp), check(kp)
            assert abs(kp.meta["I"] / k.meta["I"] - kp.meta["rows"]) < 1e-6
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="генератор .inp для V и K (CP-139 1c, Д-160)")
    ap.add_argument("--V-cube", action="store_true")
    ap.add_argument("--V-ring", action="store_true")
    ap.add_argument("--K-free", metavar="ID")
    ap.add_argument("--K-pack", metavar="ID")
    ap.add_argument("--all", action="store_true", help="V-cube, V-ring и K по всем load.yaml")
    ap.add_argument("--check", action="store_true", help="проверить записанные .inp")

    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        print(self_test())
        return 0
    if a.check:
        bad = 0
        for p in sorted(FEA.rglob("job.inp")):
            deck = _deck_of(p.read_text(encoding="utf-8"), p)
            if deck is None:
                print(f"{p.relative_to(ROOT)}: не разобран")
                bad += 1
                continue
            e = check(deck)
            print(f"{p.relative_to(ROOT)}: " + ("OK" if not e else "; ".join(e)))
            bad += bool(e)
        return 1 if bad else 0
    todo = []
    if a.all:
        todo += [("V-cube", None), ("V-ring", None)]
        todo += [("K-free", p.parent.parent.name) for p in sorted(FEA.glob("*/M_ov-1/load.yaml"))]
        todo += [("K-pack", p.parent.parent.name)
                 for p in sorted(FEA.glob("*/M_ov-1-K-pack/load.yaml"))]
    if a.V_cube:
        todo.append(("V-cube", None))
    if a.V_ring:
        todo.append(("V-ring", None))
    if a.K_free:
        todo.append(("K-free", a.K_free))
    if a.K_pack:
        todo.append(("K-pack", a.K_pack))
    if not todo:
        ap.print_help()
        return 2
    bad = 0
    for case, cid in todo:
        deck = build(case, cid)
        e = check(deck)
        p = write(deck)
        print(f"{case}{' ' + cid if cid else ''} → {p.relative_to(ROOT)}/job.inp: "
              + ("OK" if not e else "; ".join(e)))
        bad += bool(e)
    return 1 if bad else 0


def _deck_of(text, path):
    """Восстановить Deck из текста файла (для `--check`/`--predict`)."""
    p = parse_inp(text)
    m = p["meta"]
    if not m:
        return None
    deck = Deck(m.get("case", path.parent.name), m)
    deck.nodes = [p["nodes"][i] for i in sorted(p["nodes"])]
    for rec in p["elems"]:
        # запись = номер элемента + узлы: 21 для C3D20, 4 для B32
        deck.elems.append(("C3D20" if len(rec) == 21 else "B32", tuple(rec[1:]), "EALL"))
    if "n_el" in m:
        deck.beam = {"E": m["E"], "A": m["width"] * m["h"], "I": m["I"]}
        nel = m["n_el"]
        deck.beams = [(2 * k, 2 * ((k + 1) % nel)) for k in range(nel)]
    elif m.get("case") == "V-ring":
        deck.beam = {"E": m["E"], "A": m["dims"][0] * m["dims"][1], "I": m["I"]}
        deck.beams = [(2 * k, 2 * ((k + 1) % m["nel"])) for k in range(m["nel"])]
    deck.nsets = {k: v for k, v in p["nsets"].items() if v}
    for s in p["steps"]:
        deck.step(s["name"], cload=s["cload"], bounds=[
            (r[0] if not str(r[0]).isdigit() else int(r[0]), int(r[1]), int(r[2]),
             float(r[3]) if len(r) > 3 else 0.0) for r in s["bounds"]])
    return deck


if __name__ == "__main__":
    sys.exit(main())
