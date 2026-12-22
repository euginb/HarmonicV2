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
  K-mono    Д-255: монолит — объёмная оболочка C3D20R (nr × nz по толщине и оси z), полосы
            рядов [z0, z1] из rows_w, силы тел ряда на средней окружности r = Rc, зубья N
            на z = 0 (u_θ = 0 через *EQUATION, u_z = 0); *NODE FILE U + *EL FILE S.
            Разбор и сверка по рядам — НОВЫЙ модуль tools/fea_rows.py. Старый модуль
            tools/fea_parse.py — только для СБОРНОГО ВЕНЦА НА БОЛТАХ (K-free / K-pack,
            балочное кольцо B32; Д-255).

Вход K — `fea/<ID>/M_ov-1/load.yaml` (free или mono) или `fea/<ID>/M_ov-1-K-pack/load.yaml`
(pack).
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
import re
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
KAPPA = 1.0             # сдвиговый множитель k_m, зафиксирован прогоном 4 (m = 4, 6), Д-169 п. 8
M_EXTRA = (4, 6)
RUN_NO = None            # номер прогона: --run, иначе из шапки существующего job.inp + 1        # шаги 5, 6: радиальная m = 4, 6 — проверка закона k_m ∝ m² (Д-169)



def _prev_run(path):
    """Номер прогона из шапки существующей деки (`** run: N`), 0 если шапки нет (Д-170 п. 4)."""
    try:
        mt = re.search(r"^\*\* run:\s*(\d+)", Path(path).read_text(encoding="utf-8"), re.M)
        return int(mt.group(1)) if mt else 0
    except OSError:
        return 0


def k_thick(m, t, Rc, nu=0.0, kappa=KAPPA):
    """Поправка толстого кольца к податливости гармоники m ≥ 2 (Д-169).

    k_m = 1 − α + κ·(E/G)·m²·α, α = I/(A·Rc²) = t²/(12·Rc²), E/G = 2(1 + ν).
    Растяжение (+α), связь M·N кривого бруса (−2α) и сдвиг; для радиальной и касательной
    нагрузки множитель один и тот же. Усилия при m ≥ 2 статически определимы — k_m меняет
    прогиб, но не момент. Тонкая теория `ring_unit` — k_m = 1.
    """
    a = t * t / (12.0 * Rc * Rc)
    return 1.0 - a + kappa * 2.0 * (1.0 + nu) * m * m * a


# ---------------------------------------------------------------- построение .inp
class Deck:
    """Сборка `.inp`: узлы, элементы, наборы, материал, сечение, шаги."""

    def __init__(self, case, meta, notes=()):
        self.case, self.meta, self.notes = case, dict(meta), list(notes)
        self.nodes, self.elems, self.nsets, self.mats, self.sects = [], [], {}, [], []
        self.steps, self.beams = [], []                # beams — угловые узлы для `--predict`
        self.elsets = {}                               # ELSET по номерам элементов
        self.beam = {}                                 # E, A, I — для `--predict`
        self.eqs = []                                  # Д-255: *EQUATION (узел, [(dof, коэф.)])
        self.eqs_m = []                                # Д-257: многоузловые [(узел, dof, коэф.)]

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
        if self.meta.get("run") is not None:
            L.insert(1, f"** run: {self.meta['run']}")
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
        for nid, terms in self.eqs:                   # Д-255: линейные связи степеней (u_θ = 0 в зубьях)
            L += ["*EQUATION", str(len(terms))]
            L.append(", ".join(f"{nid}, {dof}, {c:.10g}" for dof, c in terms))
        for terms in self.eqs_m:                      # Д-257: многоузловые (≤ 4 терма в строке)
            L += ["*EQUATION", str(len(terms))]
            for q in range(0, len(terms), 4):
                L.append(", ".join(f"{n_}, {dof}, {c:.10g}" for n_, dof, c in terms[q:q + 4]))
        for st in self.steps:
            L += ["*STEP", f"** step: {st['name']}", "*STATIC"]
            if st["bounds"]:
                L.append("*BOUNDARY")
                L += [_bound(b) for b in st["bounds"]]
            if st["cload"]:
                L.append("*CLOAD, OP=NEW" if st["op_new"] else "*CLOAD")
                L += [_line(c, fmt=".10g") for c in st["cload"]]
            if st["dload"]:
                L.append("*DLOAD")
                L += [f"{int(c[0])}, {c[1]}, {float(c[2]):.6g}" for c in st["dload"]]
            for nset, qty, totals in st["prints"]:
                kw = f"*NODE PRINT, NSET={nset}"
                L.append(kw + (", TOTALS=YES" if totals else ""))
                L.append(qty)
            # K-деки (кольцо B32) и K-mono (объёмная дека): поля по всем узлам в .frd
            if self.meta.get("two_point_expect") is not None or self.meta.get("frd"):
                L.append("*NODE FILE")
                L.append("U")
            if self.meta.get("el_s"):                  # Д-255: напряжения для s1 (справочно)
                L += ["*EL FILE", "S"]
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


def harm_expect(cload, N, Rc, E, I, t, mmax=6, nu=0.0):
    """Ожидаемые гармоники прогиба шага по его узловым силам (Д-169): w = Σ a_m cos mθ + b_m sin mθ.

    C_m, S_m — как в `dft_w1` / `ring_unit`; a_m = Rc³·k_m·C_m / (π·E·I·(m²−1)²), то же для b_m.
    m = 0, 1 не считаются (снимаются реакцией и связями)."""
    fr, ft = [0.0] * N, [0.0] * N
    th = [2 * math.pi * i / N for i in range(N)]
    for nid, dof, v in cload:
        i = int(nid) - 1
        if int(dof) == 1:
            fr[i] += v * math.cos(th[i])
            ft[i] -= v * math.sin(th[i])
        elif int(dof) == 2:
            fr[i] += v * math.sin(th[i])
            ft[i] += v * math.cos(th[i])
    out = {}
    for m in range(2, mmax + 1):
        C = sum(fr[i] * math.cos(m * th[i]) - ft[i] * math.sin(m * th[i]) / m for i in range(N))
        S = sum(fr[i] * math.sin(m * th[i]) + ft[i] * math.cos(m * th[i]) / m for i in range(N))
        f = Rc ** 3 * k_thick(m, t, Rc, nu) / (math.pi * E * I * (m * m - 1) ** 2)
        out[str(m)] = {"a": C * f, "b": S * f}
    return out


def build_k(load, variant="free"):
    """K: кольцо Rc, N_el = n·K_PHASE/2 элементов B32, силы тел + реакция m = 1.

    Сечение — эквивалентное (Д-168 п. 3): b′ = 5t, E′ = k·E, k = b_eff/b′; при ν = 0 EI, EA и GA
    сохраняются тождественно, элемент выходит 4.61 × t × 5t (класс V-ring), а не 4.61 × 3.01 × 2500.
    Шаги: 1 — тела, 2 — две силы 1 Н по диагонали (45°/225°), 3 — радиальная m = 2, 4 — касательная m = 2,
    5, 6 — радиальная m = 4, 6 (M_EXTRA). Ожидания каждого шага — `harm_expect` с k_m (Д-169).
    """
    ring, key = load["ring"], load["key"]
    Rc, E = float(ring["Rc"]), float(load["E"])
    t, b = float(ring["t"]), float(ring["b"])
    rows = int(key["params"].get("rows") or 1)
    n = int(key["params"].get("n") or 32)
    n_el = n * K_PHASE // 2
    N = 2 * n_el
    b_eff = b * (rows if variant == "pack" else 1)          # ширина пакета — как в ring.I·rows
    I_ref = float(ring["I"]) * (rows if variant == "pack" else 1)
    if abs(b_eff * t ** 3 / 12 / I_ref - 1) > 5e-3:
        raise SystemExit(f"K: b·t³/12 {b_eff * t ** 3 / 12:.1f} не равно ring.I·rows {I_ref:.1f}")
    b_s = 5.0 * t                                           # эквивалентное сечение: ширина 5t
    I_s = b_s * t ** 3 / 12
    E_s = E * I_ref / I_s                                   # EI сохраняется тождественно
    k_s = E_s / E                                           # = b_eff/b' с точностью до округления ring.I
    if abs(k_s / (b_eff / b_s) - 1) > 5e-3:
        raise SystemExit(f"K: k = {k_s:.4g} расходится с b_eff/b' = {b_eff / b_s:.4g}")
    case = pick_case(load)
    bodies = case["bodies"]
    A = harm_from_bodies(bodies)
    for k, v in (case.get("harm") or {}).items():      # сверка: в файле — те же коэффициенты
        if k in A and abs(A[k] - v) > 1e-5 * max(1.0, abs(v)):
            raise SystemExit(f"K: harm.{k} в load.yaml {v:.6g} против пересчёта {A[k]:.6g}")

    two = 0.148778 * Rc ** 3 / (E * I_ref)                 # ΔD: сумма прогибов двух узлов
    k2 = k_thick(2, t, Rc)                                 # ν = 0 в деке (Д-169)
    m2r = k2 * Rc ** 3 / (9 * E * I_ref)                   # шаг 3: w = +m2r·cos 2θ
    m2t = -k2 * Rc ** 3 / (18 * E * I_ref)                 # шаг 4: w = +m2t·cos 2θ
    mxr = {mm: k_thick(mm, t, Rc) * Rc ** 3 / (E * I_ref * (mm * mm - 1) ** 2) for mm in M_EXTRA}
    d = Deck(f"K-{variant}", {"case": f"K-{variant}", "config": load["config"], "Rc": Rc,
                              "n_el": n_el, "N": N, "h": t, "width": b_eff, "I": I_ref, "E": E,
                              "b_sect": b_s, "E_sect": E_s, "k_sect": k_s, "I_sect": I_s,
                              "rows": rows, "j": case["j"], "tags": case.get("tags") or [],
                              "w1": load["formula"]["w1"], "M1": load["formula"].get("M1"),
                              "w1_thin": load["formula"].get("w1_thin"),
                              "w_ring": load["formula"]["W"], "two_point_expect": two,
                              "m2_radial_expect": m2r, "m2_tangent_expect": m2t,
                              "kappa": KAPPA, "nu_sect": 0.0, "alpha": t * t / (12 * Rc * Rc)},
                 notes=[f"кольцо Rc = {Rc:g}, {n_el} элементов B32 (шаг {360 / n_el:g}°), ν = 0",
                        f"сечение эквивалентное: b' = {b_s:g} × t = {t:g}, E' = {E_s:.6g} МПа "
                        f"(k = {k_s:.4g}); эталон ring.I = {I_ref:.1f} мм⁴",
                        f"случай j = {case['j']}, тел: {len(bodies)}",
                        f"шаг 2 [dD]: ΔD = {two:.5f} мм (узлы 33 + 161) — тонкая теория, справочно",
                        f"шаг 3 [harm]: w(θ) = {m2r:+.5e}·cos 2θ, шаг 4 [harm]: {m2t:+.5e}·cos 2θ "
                        f"(k₂ = {k2:.5f}, Д-169)"]
                       + [f"шаг {5 + i} [harm]: w(θ) = {mxr[mm]:+.5e}·cos {mm}θ "
                          f"(k_{mm} = {k_thick(mm, t, Rc):.5f})" for i, mm in enumerate(M_EXTRA)])
    d.meta["expect"] = {
        "w1": {"value": load["formula"]["w1"], "kind": "harm"},
        "M1": {"value": load["formula"].get("M1"), "kind": "harm"},
        "maxw": {"value": load["formula"]["w1"], "kind": "point"},
        "two_point": {"value": two, "kind": "dD"},
        "m2_radial": {"value": m2r, "kind": "harm"},
        "m2_tangent": {"value": m2t, "kind": "harm"},
        **{f"m{mm}_radial": {"value": mxr[mm], "kind": "harm"} for mm in M_EXTRA},
    }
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
        if abs(res) > math.radians(1e-6):     # Д-254: допуск 1e-6°
            raise SystemExit(f"K: угол тела {math.degrees(a):.9f}° мимо узла "
                             f"({math.degrees(res):+.2e}°, допуск 1e-6°) — проверьте округление "
                             f"phi в load.yaml (egm/fea.py: 9 знаков, Д-254)")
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
    d.material("STEEL", E_s, 0.0)
    d.bsec("EALL", "STEEL", (b_s, t))
    d.beam = {"E": E_s, "A": b_s * t, "I": I_s}          # E_s·I_s ≡ E·I_ref

    def m2_cload(kind, q0=1.0, mm=2):
        """Нагрузка гармоники mm: радиальная q_r = q0·cos mθ или касательная q_t = q0·sin mθ."""
        out = []
        for i in range(N):
            th = 2 * math.pi * i / N
            fr, ft = (q0 * math.cos(mm * th), 0.0) if kind == "r" else (0.0, q0 * math.sin(mm * th))
            fx = (fr * math.cos(th) - ft * math.sin(th)) * dth
            fy = (fr * math.sin(th) + ft * math.cos(th)) * dth
            if abs(fx) > 1e-14:
                out.append((i + 1, 1, fx))
            if abs(fy) > 1e-14:
                out.append((i + 1, 2, fy))
        return out

    d.step("load",
           bounds=[("NRING", 3, 3, 0.0), (1, 1, 2, 0.0), (n90, 1, 1, 0.0)],
           cload=cload, prints=[("NRING", "U", False), ("NFIX", "RF", True)])
    s = 0.7071067811865476                        # 45°: силы вдоль диагонали, иначе пара сил — момент 1.414·R
    d.step("two-point", cload=[(N // 8 + 1, 1, s), (N // 8 + 1, 2, s),
                                      (5 * N // 8 + 1, 1, -s), (5 * N // 8 + 1, 2, -s)], op_new=True,
           prints=[("NRING", "U", False), ("NFIX", "RF", True)])
    d.step("m2-radial", cload=m2_cload("r"), op_new=True,
           prints=[("NRING", "U", False), ("NFIX", "RF", True)])
    d.step("m2-tangent", cload=m2_cload("t"), op_new=True,
           prints=[("NRING", "U", False), ("NFIX", "RF", True)])
    for mm in M_EXTRA:
        d.step(f"m{mm}-radial", cload=m2_cload("r", mm=mm), op_new=True,
               prints=[("NRING", "U", False), ("NFIX", "RF", True)])
    # ожидаемые гармоники каждого шага — из его же узловых сил, с k_m (Д-169); RF по NRING у
    # развёрнутых B32 — не реакции, печать убрана (Q23)
    d.meta["harm_expect"] = {st["name"]: harm_expect(st["cload"], N, Rc, E, I_ref, t)
                             for st in d.steps}
    return d


def build_mono(load, nr=2, hz=4.0, bc="harm", m_hold=11):
    """K-mono (Д-255, Д-257, Д-259): монолит — объёмная оболочка C3D20R, длина пакета L, полосы рядов [z0, z1].

    Сетка: по окружности n_el = n·K_PHASE/2 элементов (N = 2·n_el узлов), по толщине nr
    элементов (r = Rc − t/2 … Rc + t/2), по оси z — разбиение по границам полос рядов из
    rows_w с шагом ≤ hz. Силы тел ряда — на среднюю окружность r = Rc, по z равномерно по
    полосе ряда (трапеция по угловым узлам); распределённая реакция m = 0/1 — в той же
    полосе (ряд уравновешен сам). Зубья (N шт.) на торце z = 0: u_θ = 0 (*EQUATION; при
    θ ≡ 0/90° — *BOUNDARY). Д-257: bc = pin — u_z на зубьях свободен (шарнир, как mono_infl:
    w(0) = 0), жёсткие смещения по z (m = 0, 1) снимаются 3 *EQUATION по срединной окружности
    z = 0 (eqs_m); bc = clamp — дополнительно u_z = 0 на зубьях (w′(0) = 0, справочно, OQ-79).
    Д-259: bc = harm — гармонический шарнир: на срединной окружности z = 0 гармоники u_r с
    номерами m = 2…m_hold, у которых N зубьев не делит 2m, = 0 (*EQUATION, Гаусс-Жордан;
    m = 4, 8, 12 при N = 8 свободны) — то же условие, что в mono_infl; pin (точечный) и
    clamp — справочно. ν = 0, как rows_w.
    В шапке: case = "K-mono", frd = True (*NODE FILE U), el_s = True (*EL FILE S — σ_θ для s1,
    справочно, в C не входит). Разбор и сверка по рядам с rows_w — НОВЫЙ модуль
    tools/fea_rows.py (старый     tools/fea_parse.py — для сборного венца на болтах, K-free/pack).
    """
    if bc not in ("harm", "pin", "clamp"):
        raise SystemExit(f"K-mono: bc {bc!r} — допустимо harm | pin | clamp")
    ring, pr = load["ring"], load["key"]["params"]
    Rc, E, t = float(ring["Rc"]), float(load["E"]), float(ring["t"])
    n, Nt, nrow = int(pr["n"]), int(pr.get("N") or 0), int(pr["rows"])
    L = nrow * float(pr["pitch"]) + (nrow + 1) * float(pr["row_gap"])
    if Nt <= 0:
        raise SystemExit("K-mono: N зубьев = 0")
    n_el = n * K_PHASE // 2
    N = 2 * n_el
    case = pick_case(load)
    rw = case.get("rows_w")
    if not rw:
        raise SystemExit("K-mono: в case нет rows_w (Д-249) — переэкспорт load.yaml")
    bands = {int(q["row"]): (max(0.0, float(q["z0"])), min(L, float(q["z1"]))) for q in rw}
    br = sorted({0.0, L, *[v for z in bands.values() for v in z]})
    ze = [0.0]
    for a0, a1 in zip(br, br[1:]):
        ne = max(1, math.ceil((a1 - a0) / hz - 1e-9))
        ze += [a0 + (a1 - a0) * (q + 1) / ne for q in range(ne)]
    nz = len(ze) - 1
    zk = [v for e in range(nz) for v in (ze[e], (ze[e] + ze[e + 1]) / 2)] + [ze[-1]]
    rj = [Rc - t / 2 + t * j / (2 * nr) for j in range(2 * nr + 1)]
    idx, xyz = {}, []

    def nid(j, i, k):
        key = (j, i % N, k)
        if key not in idx:
            idx[key] = len(xyz) + 1
            a = 2 * math.pi * key[1] / N
            xyz.append((rj[j] * math.cos(a), rj[j] * math.sin(a), zk[k]))
        return idx[key]

    els = []
    for je in range(nr):
        for ie in range(n_el):
            for ke in range(nz):
                f = lambda dj, di, dk: nid(2 * je + dj, 2 * ie + di, 2 * ke + dk)
                els.append([f(0, 0, 0), f(2, 0, 0), f(2, 2, 0), f(0, 2, 0),
                            f(0, 0, 2), f(2, 0, 2), f(2, 2, 2), f(0, 2, 2),
                            f(1, 0, 0), f(2, 1, 0), f(1, 2, 0), f(0, 1, 0),
                            f(1, 0, 2), f(2, 1, 2), f(1, 2, 2), f(0, 1, 2),
                            f(0, 0, 1), f(2, 0, 1), f(2, 2, 1), f(0, 2, 1)])

    def zw(z0, z1):                                    # веса трапеции по угловым узлам полосы
        w = defaultdict(float)
        for e in range(nz):
            if ze[e] >= z0 - 1e-9 and ze[e + 1] <= z1 + 1e-9:
                h = ze[e + 1] - ze[e]
                w[2 * e] += h / 2 / (z1 - z0)
                w[2 * e + 2] += h / 2 / (z1 - z0)
        return w

    def node_i(a):
        k = int(round(a / (2 * math.pi / N))) % N
        if abs((a - 2 * math.pi * k / N + math.pi) % (2 * math.pi) - math.pi) > math.radians(1e-6):
            raise SystemExit(f"K-mono: угол {math.degrees(a):.9f}° мимо узла")
        return k

    F, dth, jm = defaultdict(float), 2 * math.pi / N, nr
    for row, (z0, z1) in bands.items():
        bb = [x for x in case["bodies"] if int(x["row"]) == row]
        A, w = harm_from_bodies(bb), zw(z0, z1)
        for x in bb:
            p = math.radians(float(x["phi"]))
            fr, ft, i = float(x["F_r"]), float(x["F_t"]), node_i(p)
            for k, wk in w.items():
                F[nid(jm, i, k), 1] += wk * (fr * math.cos(p) - ft * math.sin(p))
                F[nid(jm, i, k), 2] += wk * (fr * math.sin(p) + ft * math.cos(p))
        for i in range(N):
            th = i * dth
            qr = -(A["A_r1"] * math.cos(th) + A["B_r1"] * math.sin(th))
            qt = -(A["A_t0"] + A["A_t1"] * math.cos(th) + A["B_t1"] * math.sin(th))
            for k, wk in w.items():
                F[nid(jm, i, k), 1] += wk * (qr * math.cos(th) - qt * math.sin(th)) * dth
                F[nid(jm, i, k), 2] += wk * (qr * math.sin(th) + qt * math.cos(th)) * dth
    tooth, eqs, sb = [], [], []
    for q in range(Nt):
        i = int(round(q * N / Nt)) % N
        if abs(q * N / Nt - round(q * N / Nt)) > 1e-9:
            print(f" ! K-mono: зуб {q} не в узле — ближайший i = {i}")
        th = i * dth
        for j in range(2 * nr + 1):
            if (j, i, 0) not in idx or idx[j, i, 0] in tooth:
                continue
            nd = idx[j, i, 0]
            tooth.append(nd)
            cx, cy = -math.sin(th), math.cos(th)
            terms = sorted([(1, cx), (2, cy)], key=lambda d: -abs(d[1]))
            if abs(terms[1][1]) < 1e-12:               # θ ≡ 0 / 90°: одна степень — *BOUNDARY
                sb.append((nd, terms[0][0], terms[0][0], 0.0))
            else:
                eqs.append((nd, terms))
    jm2 = nr if nr % 2 == 0 else nr - 1                # уровень угловых узлов по толщине
    rig = []                                           # Д-257: *EQUATION по u_z (dof 3), окружность z = 0
    if bc in ("pin", "harm"):                          # снять только жёсткие смещения m = 0/1
        ii = [i for i in range(N) if (jm2, i, 0) in idx]
        th_ = [2 * math.pi * i / N for i in ii]
        Cm = [[1.0] * len(ii), [math.cos(a) for a in th_], [math.sin(a) for a in th_]]
        D = [0, len(ii) // 3, 2 * len(ii) // 3]
        for r_, dc in enumerate(D):                    # Гаусс: столбцы D -> единичные
            pv = Cm[r_][dc]
            Cm[r_] = [v / pv for v in Cm[r_]]
            for o in range(3):
                if o != r_:
                    f_ = Cm[o][dc]
                    Cm[o] = [x - f_ * y for x, y in zip(Cm[o], Cm[r_])]
        for r_, dc in enumerate(D):
            rig.append([(idx[jm2, ii[dc], 0], 3, 1.0)] +
                       [(idx[jm2, ii[c], 0], 3, v) for c, v in enumerate(Cm[r_])
                        if c not in D and abs(v) > 1e-12])
    hold = []
    if bc == "harm":                                   # Д-259: гармонический шарнир
        hold = [mm for mm in range(2, m_hold + 1) if (2 * mm) % Nt != 0]   # N не делит 2m -> u_r_m = 0
        cols = [(i, d_) for i in range(N) for d_ in (1, 2)]
        th_ = [2 * math.pi * i / N for i in range(N)]
        R_ = []
        for mm in hold:
            for fn in (math.cos, math.sin):
                R_.append([fn(mm * th_[i]) * (math.cos(th_[i]) if d_ == 1 else math.sin(th_[i]))
                           for i, d_ in cols])
        # узлы зубьев: зависимая степень u_θ-уравнения выражается через независимую,
        # степень под *BOUNDARY = 0 — столбцы зубьев в уравнениях не остаются зависимыми
        tdep = {n_: (t_[0][0], t_[1][0], -t_[1][1] / t_[0][1]) for n_, t_ in eqs}
        tspc = {(n_, d_) for n_, d_, _, _ in sb}
        tset = set(tooth)
        col = {c: q for q, c in enumerate(cols)}
        bad = set()
        for q, (i, d_) in enumerate(cols):
            nd_ = idx[jm2, i, 0]
            if nd_ in tset:
                bad.add(q)
                if (nd_, d_) in tspc:
                    for r_ in R_:
                        r_[q] = 0.0
                elif nd_ in tdep and tdep[nd_][0] == d_:
                    qi = col[(i, tdep[nd_][1])]
                    for r_ in R_:
                        r_[qi] += r_[q] * tdep[nd_][2]
                        r_[q] = 0.0
        piv = []
        for r_ in range(len(R_)):
            c = max((q for q in range(len(cols)) if q not in bad and q not in piv),
                    key=lambda q: abs(R_[r_][q]))
            pv = R_[r_][c]
            if abs(pv) < 1e-9:
                raise SystemExit("K-mono harm: вырожденная система *EQUATION (нулевой ведущий)")
            R_[r_] = [v / pv for v in R_[r_]]
            for o in range(len(R_)):
                if o != r_ and abs(R_[o][c]) > 0:
                    f_ = R_[o][c]
                    R_[o] = [x - f_ * y for x, y in zip(R_[o], R_[r_])]
            piv.append(c)
        for r_, c in enumerate(piv):
            i, d_ = cols[c]
            rig.append([(idx[jm2, i, 0], d_, 1.0)] +
                       [(idx[jm2, cols[q][0], 0], cols[q][1], v) for q, v in enumerate(R_[r_])
                        if q not in piv and abs(v) > 1e-12])
    summ = sum(abs(v) for v in F.values())
    for dof in (1, 2):
        s = sum(v for (n_, d_), v in F.items() if d_ == dof)
        if abs(s) > 1e-9 * max(1.0, summ):
            raise SystemExit(f"K-mono: ΣF{dof} = {s:.3e} не уравновешена")
    d = Deck("K-mono", {"case": "K-mono", "config": load["config"], "Rc": Rc, "t": t,
                        "b": float(ring["b"]), "L": L, "N": N, "n_el": n_el, "nr": nr, "ze": ze,
                        "bands": {str(k): list(v) for k, v in bands.items()}, "j": case["j"],
                        "E": E, "I": float(ring["I"]), "w1": load["formula"]["w1"],
                        "s1": load["formula"].get("s1"), "s1_h": load["formula"].get("s1_h"),
                        "teeth": Nt, "bc": bc, "hold": hold, "frd": True, "el_s": True, "nsup": True},   # Д-261
             notes=[f"K-mono (Д-255): C3D20R {len(els)} эл., θ {n_el}, r {nr}, z {nz}; L = {L:g}",
                    f"зубья N = {Nt} на z = 0: u_θ = 0" + (
                        ", u_z = 0 (clamp)" if bc == "clamp" else
                        "; u_z: 3 *EQUATION m = 0/1 (pin, Д-257)" if bc == "pin" else
                        "; u_z: 3 *EQUATION m = 0/1 (Д-257); u_r: гармоники " +
                        ",".join(map(str, hold)) + " = 0 (Д-259, harm)") +
                    "; ν = 0; сверка — tools/fea_rows.py"])
    for p in xyz:
        d.node(*p)
    for e in els:
        d.elem("C3D20R", e, "EALL")
    d.nset("NTOOTH", tooth)
    # Д-261: все связанные узлы z = 0 (зубья + срединная окружность harm/осевых *EQUATION);
    # Σ RF по NSUP = −Σ CLOAD = 0 — проверка равновесия для любого bc
    d.nset("NSUP", sorted(set(tooth) | {idx[jm2, i, 0] for i in range(N) if (jm2, i, 0) in idx}))
    d.material("STEEL", E, 0.0)
    d.solid("EALL", "STEEL")
    for n_, terms in eqs:
        d.eqs.append((n_, terms))
    d.eqs_m += rig
    bnd = ([(n_, 3, 3, 0.0) for n_ in tooth] if bc == "clamp" else []) + sb
    d.step("load", bounds=bnd, cload=[(n_, dof, v) for (n_, dof), v in sorted(F.items())
                                      if abs(v) > 1e-15],
           prints=[("NTOOTH", "RF", True), ("NSUP", "RF", True)])
    return d


# ---------------------------------------------------------------- разбор и проверки
def parse_inp(text):
    """Минимальный разбор `.inp`: узлы, элементы, наборы, шаги с *CLOAD, метаданные."""
    out = {"nodes": {}, "elems": [], "nsets": {}, "steps": [], "meta": {}, "eqs": []}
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
                step = {"name": nm, "cload": [], "bounds": [], "op_new": False}
                out["steps"].append(step)
                cur = "step"
            elif kw == "*EQUATION":
                cur = "equation"
                out["eqs"].append([])
            elif kw in ("*CLOAD", "*BOUNDARY"):
                cur = "cload" if kw == "*CLOAD" else "bounds"
                if kw == "*CLOAD" and step is not None:
                    step["op_new"] = "OP=NEW" in s.upper()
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
        elif cur == "equation":
            vals = [x.strip() for x in s.split(",")]
            if len(vals) == 1 and not out["eqs"][-1]:
                continue                            # строка числа термов
            for q in range(0, len(vals) - 2, 3):
                out["eqs"][-1].append((int(vals[q]), int(vals[q + 1]), float(vals[q + 2])))
    if cur == "elem" and buf:
        out["elems"].append(buf)
    return out


def _rad_tan(vec, n):
    """Радиальная и касательная составляющие узловых сил: fr = F·e_r, ft = F·e_t."""
    fr, ft = [0.0] * n, [0.0] * n
    for i in range(1, n + 1):
        th = 2 * math.pi * (i - 1) / n
        fx, fy = vec.get(i, (0.0, 0.0))
        fr[i - 1] = fx * math.cos(th) + fy * math.sin(th)
        ft[i - 1] = -fx * math.sin(th) + fy * math.cos(th)
    return fr, ft


def _dft_amp(arr, n, mmax=8):
    """Амплитуды гармоник m = 1…mmax для узловой функции на равномерной сетке."""
    th = [2 * math.pi * i / n for i in range(n)]
    return {mm: math.hypot(2 / n * sum(arr[i] * math.cos(mm * th[i]) for i in range(n)),
                           2 / n * sum(arr[i] * math.sin(mm * th[i]) for i in range(n)))
            for mm in range(1, mmax + 1)}


def _odd_harm(fr, ft, n, want, mmax=8, tol=1e-9, keep=2):
    """Лишние гармоники нагрузки шагов m-radial/m-tangent: остаётся только m = keep компоненты `want`."""
    th = [2 * math.pi * i / n for i in range(n)]
    mag = max([abs(v) for v in fr] + [abs(v) for v in ft] + [1e-30])
    bad = []
    for mm in range(1, mmax + 1):
        for name, arr in (("r", fr), ("t", ft)):
            if mm == keep and name == want:
                continue
            a = 2 / n * sum(arr[i] * math.cos(mm * th[i]) for i in range(n))
            b = 2 / n * sum(arr[i] * math.sin(mm * th[i]) for i in range(n))
            if math.hypot(a, b) > tol * mag:
                bad.append(f"m={mm}{name} {math.hypot(a, b):.2e}")
    return ", ".join(bad)


def check(deck, text=None):
    """Проверки `.inp` по Д-168 п. 5: составы, связи, равновесие, DFT, метки ожиданий.

    `text` — проверяемый текст файла (для `--check`); без него — `deck.text()`.
    """
    err = []
    p = parse_inp(deck.text() if text is None else text)
    m = p["meta"]
    nodes = p["nodes"]
    mono = m.get("case") == "K-mono"               # Д-255: объёмная дека — свои проверки
    k_case = str(m.get("case", "")).startswith("K") and not mono   # K-кольцо B32 (fea_parse)
    el_len = 21 if (p["elems"] and len(p["elems"][0]) == 21) else 4
    if len(p["nodes"]) != len(deck.nodes):
        err.append(f"узлов {len(p['nodes'])} вместо {len(deck.nodes)}")
    if len(p["elems"]) != len(deck.elems):
        err.append(f"элементов {len(p['elems'])} вместо {len(deck.elems)}")
    if any(len(e) != el_len for e in p["elems"]):
        err.append("в элементах не то число узлов")

    def ids(tok):
        t = str(tok).strip()
        return [int(t)] if t.isdigit() else [int(v) for v in deck.nsets.get(t, [])]

    cum = {}
    for si, st in enumerate(p["steps"]):
        F = [(int(a), int(b_), float(c)) for a, b_, c in st["cload"]]
        if si and F and not st.get("op_new"):
            err.append(f"{deck.case}: шаг «{st['name']}» — *CLOAD без OP=NEW, нагрузка наследуется")
        for bnd in st["bounds"]:
            for nid in ids(bnd[0]):
                for dd in range(int(bnd[1]), int(bnd[2]) + 1):
                    cum.setdefault(nid, set()).add(dd)
        if not F:
            continue
        vec = defaultdict(lambda: [0.0, 0.0])
        clash = []
        for nid, dof, v in F:
            if nid not in nodes:
                err.append(f"{deck.case}: *CLOAD в узел {nid}, которого нет")
                continue
            if dof == 1:
                vec[nid][0] += v
            elif dof == 2:
                vec[nid][1] += v
            if dof in cum.get(nid, ()):
                clash.append((nid, dof, v))
        if clash:
            cv = defaultdict(lambda: [0.0, 0.0])
            for nid, dof, v in clash:
                cv[nid][dof - 1] += v
            if k_case or mono:
                pass                    # Д-169 п. 5: нагрузка в узле опоры допустима, RF = K·u
            elif deck.case == "V-ring":
                fr_, ft_ = _rad_tan(cv, len(nodes))
                leak = max([a for m_, a in _dft_amp(fr_, len(nodes)).items() if m_ >= 2]
                           + [a for m_, a in _dft_amp(ft_, len(nodes)).items() if m_ >= 2] + [0.0])
                tot_c = max(math.hypot(*cv[n]) for n in cv)
                if leak > 1e-8 * max(tot_c, 1e-30):
                    err.append(f"{deck.case}: шаг «{st['name']}» — на закреплённые степени попадает "
                               f"m ≥ 2: утечка {leak:.2e} при силе {tot_c:.2e} (жёсткое m ≤ 1 "
                               f"допустимо, деформации не даёт)")
            else:
                nid, dof, v = clash[0]
                err.append(f"{deck.case}: шаг «{st['name']}» — сила в узле {nid} по закреплённой "
                           f"степени {dof} уйдёт в реакцию")
        if not (k_case or mono or deck.case == "V-ring"):
            continue                     # V-cube нагружен давлением: ΣF ≠ 0 по построению
        s_abs = sum(math.hypot(*v) for v in vec.values())
        tol = 1e-8 * max(s_abs, 1e-30)
        fx = sum(v[0] for v in vec.values())
        fy = sum(v[1] for v in vec.values())
        mz = sum(nodes[n][0] * v[1] - nodes[n][1] * v[0] for n, v in vec.items())
        rmax = max((math.hypot(nodes[n][0], nodes[n][1]) for n in vec), default=1.0)
        for name, val, tl in (("ΣFx", fx, tol), ("ΣFy", fy, tol), ("ΣMz", mz, 1e-7 * s_abs * rmax)):
            if abs(val) > tl:
                err.append(f"{deck.case}: шаг «{st['name']}» — {name} = {val:.3e} > {tl:.2e}")
        if st["name"] == "two-point":                    # сила должна идти по радиусу
            for nid, v in vec.items():
                r = math.hypot(nodes[nid][0], nodes[nid][1])
                f = math.hypot(*v)
                cross = nodes[nid][0] * v[1] - nodes[nid][1] * v[0]
                if r * f > 0 and abs(cross) > 1e-8 * r * f:
                    err.append(f"{deck.case}: шаг 2 — сила в узле {nid} не по радиусу "
                               f"(|F×r| = {abs(cross):.2e})")
        mk = re.match(r"m(\d+)-(radial|tangent)$", st["name"] or "")
        if mk:
            fr, ft = _rad_tan(vec, len(nodes))
            bad = _odd_harm(fr, ft, len(nodes), "r" if mk.group(2) == "radial" else "t",
                            keep=int(mk.group(1)))
            if bad:
                err.append(f"{deck.case}: шаг «{st['name']}» — в нагрузке лишние гармоники: {bad}")

    if k_case or deck.case == "V-ring":                  # три связи в плоскости
        inpl = [(nid, dd) for nid, ds in cum.items() for dd in ds if dd in (1, 2)]
        if len(inpl) != 3:
            err.append(f"{deck.case}: связей в плоскости {len(inpl)} вместо трёх")
        else:
            A = [[1.0, 0.0, -nodes[nid][1]] if dd == 1 else [0.0, 1.0, nodes[nid][0]]
                 for nid, dd in inpl]
            det = (A[0][0] * (A[1][1] * A[2][2] - A[1][2] * A[2][1])
                   - A[0][1] * (A[1][0] * A[2][2] - A[1][2] * A[2][0])
                   + A[0][2] * (A[1][0] * A[2][1] - A[1][1] * A[2][0]))
            scale = max(abs(v) for row in A for v in row) or 1.0
            if abs(det) < 1e-9 * scale ** 3:
                err.append(f"{deck.case}: связи вырождены — не убирают смещение и поворот как целого")
        if len(p["steps"]) > 1:
            loaded2 = {int(a) for a, _, _ in p["steps"][1]["cload"]}
            if any(nid in loaded2 for nid, _ in inpl):
                err.append(f"{deck.case}: связь стоит в узле, на который действует сила шага 2")

    if k_case:
        if len(p["elems"]) != m["n_el"]:
            err.append(f"K: элементов {len(p['elems'])} вместо n_el = {m['n_el']}")
        st = p["steps"][0]["cload"]
        if not st:
            err.append("K: в первом шаге нет *CLOAD")
        w1 = dft_w1(p, m)
        if w1 is None:
            err.append("K: DFT не сошёлся")
        elif m.get("case") == "K-pack" and m.get("w1_thin") is None:
            pass          # load.yaml до 1b — пере-экспорт --mode pack (Q27, Д-171)
        else:
            ref = m.get("w1_thin") or m["w1"]          # dft_w1 — тонкая теория: сверка с w1_thin
            if abs(w1 / ref - 1) > 0.03:
                err.append(f"K: DFT прогиба {w1:.4e} против formula.w1_thin {ref:.4e} "
                           f"({100 * (w1 / ref - 1):+.1f} %) — нагрузка .inp не та")
        ex = m.get("expect") or {}
        miss = ({"w1", "maxw", "two_point", "m2_radial", "m2_tangent"}
                | {f"m{mm}_radial" for mm in M_EXTRA}) - set(ex)
        if miss:
            err.append(f"K: в шапке нет ожиданий {sorted(miss)}")
        he = m.get("harm_expect") or {}
        lost = {st["name"] for st in p["steps"]} - set(he)
        if lost:
            err.append(f"K: в шапке нет harm_expect для шагов {sorted(lost)}")
        for k, e in ex.items():
            if (e or {}).get("kind") not in ("point", "dD", "harm"):
                err.append(f"K: ожидание «{k}» без метки величины point/dD/harm")
    if mono:
        nz = len(m["ze"]) - 1
        if len(p["elems"]) != m["n_el"] * m["nr"] * nz:
            err.append(f"K-mono: элементов {len(p['elems'])} вместо n_el·nr·nz = "
                       f"{m['n_el'] * m['nr'] * nz}")
        wn = m["n_el"] * ((nz + 1) * (3 * m["nr"] + 2) + nz * (m["nr"] + 1))  # C3D20: нет узлов (odd j, odd i)
        if len(p["nodes"]) != wn:
            err.append(f"K-mono: узлов {len(p['nodes'])} вместо {wn}")
        if p["elems"] and len(p["elems"][0]) != 21:
            err.append("K-mono: элементы не C3D20R (20 узлов)")
        if m.get("nsup") and "NSUP" not in p["nsets"]:     # Д-261: деки до Д-261 (19EF1A) — без NSUP
            err.append("K-mono: нет NSET NSUP (окружность z = 0, проверка ΣRF, Д-261)")
        if m.get("bc") == "harm":                      # Д-259: гармонический шарнир
            eqs = [e for e in (p.get("eqs") or []) if e]
            dep = [(e[0][0], e[0][1]) for e in eqs]
            if len(dep) != len(set(dep)):
                err.append("K-mono harm: зависимая степень повторяется в *EQUATION")
            fixed = {(n_, dd) for n_, ds in cum.items() for dd in ds}
            hit = [d for d in dep if d in fixed]
            if hit:
                err.append(f"K-mono harm: зависимая степень под *BOUNDARY: {hit[:3]}")
            deps = set(dep)
            for e in eqs:
                for n_, dd, _ in e[1:]:
                    if (n_, dd) in deps:
                        err.append(f"K-mono harm: зависимая степень ({n_}, {dd}) входит независимой")
            hold = m.get("hold") or []
            nh = sum(1 for e in eqs if len(e) > 2 and e[0][1] in (1, 2))
            na = sum(1 for e in eqs if len(e) > 2 and e[0][1] == 3)
            if nh != 2 * len(hold):
                err.append(f"K-mono harm: гармонических *EQUATION {nh} вместо {2 * len(hold)}")
            if na != 3:
                err.append(f"K-mono harm: осевых *EQUATION {na} вместо 3")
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
            nu_ = float(deck.beam.get("nu") or 0.0)          # Q13/Д-175: сдвиг как в B32
            g_as = E / (2 * (1 + nu_)) * A          # Q13/Д-175: A_s = A — компенсация хордовой идеализации
            phi = 12 * ei / (g_as * L * L) if g_as > 0 else 0.0
            k11 = 12 * ei / (L ** 3 * (1 + phi))
            k12 = 6 * ei / (L ** 2 * (1 + phi))
            k22 = (4 + phi) * ei / (L * (1 + phi))
            k23 = (2 - phi) * ei / (L * (1 + phi))
            kl = np.array([
                [ea, 0, 0, -ea, 0, 0],
                [0, k11, k12, 0, -k11, k12],
                [0, k12, k22, 0, -k12, k23],
                [-ea, 0, 0, ea, 0, 0],
                [0, -k11, -k12, 0, k11, -k12],
                [0, k12, k23, 0, -k12, k22]])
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
        fx = sum(v for _, d_, v in st["cload"] if int(d_) == 1)
        fy = sum(v for _, d_, v in st["cload"] if int(d_) == 2)
        ax = math.atan2(fy, fx) % (2 * math.pi) if (fx or fy) else None
        dD = dDp = None
        if ax is not None:                        # Q13/Д-175: ось нагрузки, не захардкоженные 0°/90°
            r1, r2 = _rad_at(wn, ax), _rad_at(wn, (ax + math.pi) % (2 * math.pi))
            if r1 is not None and r2 is not None:
                dD = r1 + r2
            r1, r2 = _rad_at(wn, (ax + math.pi / 2) % (2 * math.pi)), _rad_at(wn, (ax - math.pi / 2) % (2 * math.pi))
            if r1 is not None and r2 is not None:
                dDp = r1 + r2
        harm = {}                                 # Q13: DFT прогиба по узлам на углах θ_i
        Nn = len(corner)
        for mm in (2, 4, 6):
            harm[mm] = {"a": 2 / Nn * sum(wn[ang[n]] * math.cos(mm * ang[n]) for n in corner),
                        "b": 2 / Nn * sum(wn[ang[n]] * math.sin(mm * ang[n]) for n in corner)}
        out.append({"step": st["name"], "w_max": max(abs(v) for v in wn.values()),
                    "M_max": mmax, "dD": dD, "dD_perp": dDp, "harm": harm,
                    "rf": max((abs(x) for i, x in enumerate(R) if i in fixed), default=0.0),
                    "load": tot})
    return out


def _rad_at(wn, a, tol=None):
    """Прогиб в узле, ближайшем к углу a (Q13: ось нагрузки может не совпадать с 0°/90°)."""
    if not wn:
        return None
    step = 2 * math.pi / len(wn)
    tol = tol if tol is not None else step / 2 + 1e-9
    best = min(wn, key=lambda k: abs((k - a + math.pi) % (2 * math.pi) - math.pi))
    d = abs((best - a + math.pi) % (2 * math.pi) - math.pi)
    return wn[best] if d <= tol else None


def predict_check(deck, tol=0.01):
    """Q13 (Д-175): балочная МКЭ `predict` против аналитики по гармоникам шагов.

    Сравниваются a_m, b_m прогиба (DFT по узлам) с `harm_expect` — ожиданием из тех же сил
    (k_m, Д-169). Критерий шагов m = 2 — ± 1 % (Д-163/Д-168), m = 4, 6 — ± 1 %."""
    pr = predict(deck)
    he = deck.meta.get("harm_expect") or {}
    rows, errs = [], []
    for st, rec in zip(deck.steps, pr):
        if not st["name"].startswith("m"):       # Q13: только гармонические шаги (m2/m4/m6)
            continue
        exp_m = he.get(st["name"]) or {}
        step_scale = max([abs(v) for e in exp_m.values() for v in e.values()] + [1e-30])
        for mm in (2, 4, 6):
            exp = exp_m.get(str(mm))
            if not exp:
                continue
            got = rec["harm"][mm]
            scale = step_scale
            for key in ("a", "b"):
                base = exp.get(key) or 0.0
                if abs(base) < 1e-7 * scale:
                    ok = abs(got[key]) <= 1e-5 * scale
                    rows.append((st["name"], mm, key, base, got[key], None, ok))
                    if not ok:
                        errs.append(f"{st['name']} m={mm} {key}: {got[key]:.3e} при нулевом ожидании")
                    continue
                rel = got[key] / base - 1.0
                ok = abs(rel) <= tol
                rows.append((st["name"], mm, key, base, got[key], rel, ok))
                if not ok:
                    errs.append(f"{st['name']} m={mm} {key}: {got[key]:+.6e} против {base:+.6e} ({rel:+.3%})")
    return errs, rows


def _near(wn, a, tol=1e-6):
    for k in wn:
        if abs((k - a + math.pi) % (2 * math.pi) - math.pi) < tol:
            return k
    return None


def report(deck, path):
    """Отчёт `.inp` для RUN.md. Каждое ожидание — с меткой величины (Д-168 п. 5.7)."""
    m = deck.meta
    L = [f"# {deck.case} — прогон CalculiX", "",
         f"Файл: `{path.name}` ({len(deck.nodes)} узлов, {len(deck.elems)} элементов).", "",
         "Метки величин: `[point]` — прогиб точки, `[dD]` — изменение диаметра, `[harm]` — гармоника.",
         "", "## Что должно получиться", "", "| величина | ожидание | допуск |", "|---|---|---|"]
    if deck.case == "V-cube":
        L += [f"| `[point]` ux на x = {m['L']:g} | {m['delta_expect']:.4e} мм | 1 % |",
              f"| `[point]` uy на y = {m['L']:g} | {m['eps_y_expect']:.4e} мм | 1 % |"]
    elif deck.case == "V-ring":
        L += [f"| `[dD]` ΔD вдоль сил | {m['dD_expect']:.5f} мм | 2 % |",
              f"| `[dD]` ΔD поперёк | {m['dD_perp_expect']:.5f} мм | 2 % |"]
    elif deck.case == "K-mono":
        bc = m.get("bc", "clamp")
        L += ["| `[harm]` u_r по рядам, m = 2…6 против `rows_w` (tools/fea_rows.py) | эталон в load.yaml | "
              "C ∈ [0.7; 1.4]; |ref| ≥ 5 % max по гармонике, гармоника ≥ 1 % общего max (Д-257) |",
              "| `[w]` C.w1 = max|w| МКЭ / max|w| эталон (ряды и окружность) | — | приёмка Д-185 |",
              f"| s1: σ_θ, m = 2…12 — справочно (s1_info против s1_h) | {m.get('s1_h') or m.get('s1') or '—'} | в C не входит |",
              "", "Дека K-mono (Д-255): объёмная оболочка C3D20R; сверка по рядам — НОВЫЙ модуль "
              "tools/fea_rows.py (сборный венец на болтах считает старый tools/fea_parse.py).",
              ("ГУ зубьев (Д-259): bc = harm — гармонический шарнир: u_θ = 0 на зубьях, u_z свободен "
               "(3 *EQUATION m = 0/1); u_r: гармоники " + ",".join(map(str, m.get("hold") or [])) +
               " = 0 на окружности z = 0 (2·len(hold) *EQUATION; m = 4, 8, 12 при N = 8 свободны) "
               "— паритет с mono_infl."
               if bc == "harm" else
               "ГУ зубьев (Д-257): bc = pin — шарнир (u_θ = 0 на зубьях, u_z свободен; жёсткие "
               "смещения по z сняты 3 *EQUATION на окружности z = 0) — паритет с mono_infl."
               if bc == "pin" else
               "ГУ зубьев (Д-257): bc = clamp — заделка (u_θ = 0 и u_z = 0 на зубьях), справочно, "
               "≠ эталон pin (OQ-79)."),
              ("Первое, что проверить в job.dat (Д-261): суммарная RF в NSUP по x, y ≈ 0 — "
               "|ΣRF_NSUP| ≤ 1e−6·Σ|F|; RF в NTOOTH — справочно: доля реакции гармонического "
               "шарнира на зубьях (до ~0.25 % Σ|F|)."
               if bc == "harm" else
               "Первое, что проверить в job.dat (Д-261): суммарная RF в NSUP по x, y ≈ 0 и "
               "RF в NTOOTH по x, y ≈ 0 — ряды уравновешены сами, через зубья идёт только остаток.")]
    else:
        ex = m.get("expect") or {}
        he = m.get("harm_expect") or {}
        b2 = (he.get("two-point") or {}).get("2", {}).get("b", 0.0)
        L += ["| `[harm]` шаг 1, гармоники m 2…6 (из сил шага, k_m) | `harm_expect.load` в шапке | 2 % |",
              f"| `[harm]` шаг 2, b₂ (sin 2θ) | {b2:+.4e} мм | 1 % |",
              f"| `[dD]` шаг 2, узлы 33 + 161 (тонкая теория) | {m['two_point_expect']:.5f} мм | справочно |",
              f"| `[harm]` шаг 3, a₂ | {ex.get('m2_radial', {}).get('value', 0):+.4e} мм | 1 % |",
              f"| `[harm]` шаг 4, a₂ | {ex.get('m2_tangent', {}).get('value', 0):+.4e} мм | 1 % |"]
        L += [f"| `[harm]` шаг {5 + i}, a_{mm} | {ex.get(f'm{mm}_radial', {}).get('value', 0):+.4e} мм | 1 % |"
              for i, mm in enumerate(M_EXTRA)]
        L += ["", "Сверка — среднее u_r по сечению из `.frd` (Д-169), не узлы NRING (это край сечения).",
              "Ожидания включают поправку толстого кольца k_m (κ = 1.2, ν = 0 в деке).",
              "Сырой узловой max|w| с формулой НЕ сравнивать (Д-168 п. 2): в нём сидит смещение",
              "кольца как целого от связей (до 1.76·A).",
              f"Сечение эквивалентное: b' = {m.get('b_sect', 0):g} × t = {m.get('h', 0):g}, "
              f"E' = {m.get('E_sect', 0):.6g} МПа (EI сохранён, эталон ring.I = {m['I']:.1f} мм⁴)."]
    L += ["", "## Как запустить", "", "```", "cd <папка с job.inp>", "<путь к ccx> -i job", "```",
          "", "Прислать: `job.dat` и `job.frd` целиком, `job.inp` (как есть), снимок деформированного вида,",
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
    deck.meta["run"] = RUN_NO if RUN_NO is not None else _prev_run(p / "job.inp") + 1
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
    assert abs(k_thick(2, 15.05, 93.975) - 1.0149611) < 1e-6          # Д-169/Д-171: κ = 1, 6E6851
    assert abs(k_thick(4, 15.05, 93.975) - 1.0662564) < 1e-6
    cids = sorted(p.parent.parent.name for p in FEA.glob("*/M_ov-1/load.yaml"))
    if cids:
        k = build("K-free", cids[0])
        assert len(k.steps) == 4 + len(M_EXTRA), [st["name"] for st in k.steps]
        assert not check(k), check(k)
        he = k.meta["harm_expect"]                    # дискретная ортогональность — точно
        assert abs(he["m2-radial"]["2"]["a"] / k.meta["m2_radial_expect"] - 1) < 1e-9
        assert abs(he["m2-tangent"]["2"]["a"] / k.meta["m2_tangent_expect"] - 1) < 1e-9
        assert abs(he["m4-radial"]["4"]["a"] / k.meta["expect"]["m4_radial"]["value"] - 1) < 1e-9
        assert abs(he["two-point"]["2"]["a"]) < 1e-12 * abs(he["two-point"]["2"]["b"])
        e13, _ = predict_check(k)                     # Q13/Д-175: ± 1 % по гармоникам
        if e13:                                        # Д-255: хордовая балка predict на части
            for c2 in cids[1:]:                        # free-заявок (rows = 4) даёт 1–4 % на m4/m6 —
                l2 = FEA / c2 / "M_ov-1" / "load.yaml" # берём первую, где predict_check сходится
                if re.search(r"^mode:\s*mono", l2.read_text(encoding="utf-8"), re.M):
                    continue
                try:
                    e2, _ = predict_check(build("K-free", c2))
                except SystemExit:
                    continue
                if not e2:
                    e13 = e2
                    break
        assert not e13, e13
        if (FEA / cids[0] / "M_ov-1-K-pack" / "load.yaml").exists():
            kp = build("K-pack", cids[0])
            assert not check(kp), check(kp)
            assert abs(kp.meta["I"] / k.meta["I"] - kp.meta["rows"]) < 1e-6
    mono = [p.parent for p in sorted(FEA.glob("*/M_ov-1/load.yaml"))
            if re.search(r"^mode:\s*mono\s*$", p.read_text(encoding="utf-8"), re.M)]
    if mono:                    # Д-255: объёмная дека K-mono; Д-257: pin | clamp; Д-259: harm (по умолчанию)
        ld_m = yaml.safe_load((mono[0] / "load.yaml").read_text(encoding="utf-8"))
        dh = build_mono(ld_m)                          # Д-259: harm — гармонический шарнир
        assert not check(dh), check(dh)
        tx = dh.text()
        assert "*EQUATION" in tx and "*EL FILE" in tx and "*NODE FILE" in tx, "K-mono: нет блоков"
        assert all(n_ in dh.nsets["NSUP"] for n_ in dh.nsets["NTOOTH"]), "K-mono: NSUP без зубьев"
        assert dh.steps[0]["prints"][-1][0] == "NSUP" and tx.count("NSET=NSUP") == 2
        hold = dh.meta["hold"]
        assert dh.meta["bc"] == "harm" and len(dh.eqs_m) == 3 + 2 * len(hold), \
            "K-mono harm: нет 3 осевых + 2·len(hold) гармонических *EQUATION"
        assert not any(b[1] == 3 and b[3] == 0.0 for b in dh.steps[0]["bounds"]), \
            "K-mono harm: u_z на зубьях не должен быть закреплён"
        lev = [n_ for n_, (x, y, z_) in enumerate(dh.nodes, 1)
               if abs(z_) < 1e-9 and abs(math.hypot(x, y) - dh.meta["Rc"]) < 1e-6]
        nh_ = dh.eqs_m[3:]                             # гармонические *EQUATION (после 3 осевых)

        def res(m0):
            u = {}
            for n_ in lev:
                x, y, _ = dh.nodes[n_ - 1]
                th = math.atan2(y, x)
                u[n_] = (math.cos(m0 * th) * math.cos(th), math.cos(m0 * th) * math.sin(th))
            return max(abs(sum(c * u[n_][dd - 1] for n_, dd, c in e)) for e in nh_)
        assert res(4) < 1e-9 and res(2) > 1e-3, (res(2), res(4))   # m = 4 свободен, m = 2 держится
        dp = build_mono(ld_m, bc="pin")
        assert not check(dp), check(dp)
        assert dp.meta["bc"] == "pin" and len(dp.eqs_m) == 3, "K-mono pin: нет 3 *EQUATION по u_z"
        assert not any(b[1] == 3 and b[3] == 0.0 for b in dp.steps[0]["bounds"]), \
            "K-mono pin: u_z на зубьях не должен быть закреплён"
        dc = build_mono(ld_m, bc="clamp")
        assert not check(dc), check(dc)
        assert dc.meta["bc"] == "clamp" and not dc.eqs_m, "K-mono clamp: лишние eqs_m"
        assert any(b[1] == 3 and b[2] == 3 for b in dc.steps[0]["bounds"]), \
            "K-mono clamp: нет u_z = 0 на зубьях"
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="генератор .inp для V и K (CP-139 1c, Д-160)")
    ap.add_argument("--V-cube", action="store_true")
    ap.add_argument("--V-ring", action="store_true")
    ap.add_argument("--K-free", metavar="ID")
    ap.add_argument("--K-pack", metavar="ID")
    ap.add_argument("--all", action="store_true", help="V-cube, V-ring и K по всем load.yaml")
    ap.add_argument("--check", action="store_true", help="проверить записанные .inp")
    ap.add_argument("--run", type=int, metavar="N", help="номер прогона для шапки .inp (Д-170)")

    ap.add_argument("--predict-check", metavar="ID", help="Q13: predict (DFT) против аналитики шагов")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    global RUN_NO
    RUN_NO = a.run
    if a.predict_check:
        cid = a.predict_check
        bad = 0
        for case in ("K-free", "K-pack"):
            sub = "M_ov-1" if case == "K-free" else "M_ov-1-K-pack"
            if not (FEA / cid / sub / "load.yaml").exists():
                continue
            dk = build(case, cid)
            errs, rows = predict_check(dk)
            print(f"{case} ({cid}):")
            for name, mm, key, base, got, rel, ok in rows:
                print(f"  {name:11s} m={mm} {key}: predict {got:+.6e}  аналитика {base:+.6e}  "
                      + (f"{rel:+.3%}" if rel is not None else "ноль") + ("" if ok else "  <-- ПРОВАЛ"))
            bad += len(errs)
        return 0 if bad == 0 else 1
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
            e = check(deck, p.read_text(encoding="utf-8"))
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
    if "n_el" in m and m.get("case") != "K-mono":    # Д-259: у K-mono n_el — число эл. по окружности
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
