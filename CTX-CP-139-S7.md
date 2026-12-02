# КОНТЕКСТ — CP-139: разбор S7 (прогон 2), профиль по ширине, compare() v3 — сверка с моделью

- Профиль: `cp139` (пол по INS-91B §10, Д-146)
- База: `222337b`
- Задача: `—`
- Собрано: `python3 tools/ctx_local.py --profile cp139`
- Правило: файлы ниже — дословные, с sha256; при расхождении хэша контекст недействителен.

### FILE: tools/fea_inp.py
<!-- sha256 c2506da57d39e472f0b197aa588105f72879859ddcec024a903673cad6e7db3c | 46550 байт | 904 строк -->
```python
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
                L += [_line(c, fmt=".10g") for c in st["cload"]]
            if st["dload"]:
                L.append("*DLOAD")
                L += [f"{int(c[0])}, {c[1]}, {float(c[2]):.6g}" for c in st["dload"]]
            for nset, qty, totals in st["prints"]:
                kw = f"*NODE PRINT, NSET={nset}"
                L.append(kw + (", TOTALS=YES" if totals else ""))
                L.append(qty)
            # K-деки: результаты по всем узлам модели в .frd (для профилей по ширине)
            if self.meta.get("two_point_expect") is not None:
                L.append("*NODE FILE")
                L.append("U")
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
    """K: кольцо Rc, N_el = n·K_PHASE/2 элементов B32, силы тел + реакция m = 1.

    Сечение — эквивалентное (Д-168 п. 3): b′ = 5t, E′ = k·E, k = b_eff/b′; при ν = 0 EI, EA и GA
    сохраняются тождественно, элемент выходит 4.61 × t × 5t (класс V-ring), а не 4.61 × 3.01 × 2500.
    Шаги: 1 — тела, 2 — две силы 1 Н по диагонали (45°/225°), 3 — радиальная m = 2, 4 — касательная m = 2.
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
    m2r = Rc ** 3 / (9 * E * I_ref)                        # шаг 3: w = +m2r·cos 2θ
    m2t = -Rc ** 3 / (18 * E * I_ref)                      # шаг 4: w = +m2t·cos 2θ
    d = Deck(f"K-{variant}", {"case": f"K-{variant}", "config": load["config"], "Rc": Rc,
                              "n_el": n_el, "N": N, "h": t, "width": b_eff, "I": I_ref, "E": E,
                              "b_sect": b_s, "E_sect": E_s, "k_sect": k_s, "I_sect": I_s,
                              "rows": rows, "j": case["j"], "tags": case.get("tags") or [],
                              "w1": load["formula"]["w1"], "M1": load["formula"].get("M1"),
                              "w_ring": load["formula"]["W"], "two_point_expect": two,
                              "m2_radial_expect": m2r, "m2_tangent_expect": m2t},
                 notes=[f"кольцо Rc = {Rc:g}, {n_el} элементов B32 (шаг {360 / n_el:g}°), ν = 0",
                        f"сечение эквивалентное: b' = {b_s:g} × t = {t:g}, E' = {E_s:.6g} МПа "
                        f"(k = {k_s:.4g}); эталон ring.I = {I_ref:.1f} мм⁴",
                        f"случай j = {case['j']}, тел: {len(bodies)}",
                        f"шаг 2 [dD]: ΔD = {two:.5f} мм (узлы 33 + 161)",
                        f"шаг 3 [harm]: w(θ) = {m2r:+.5e}·cos 2θ, шаг 4 [harm]: {m2t:+.5e}·cos 2θ"])
    d.meta["expect"] = {
        "w1": {"value": load["formula"]["w1"], "kind": "harm"},
        "M1": {"value": load["formula"].get("M1"), "kind": "harm"},
        "maxw": {"value": load["formula"]["w1"], "kind": "point"},
        "two_point": {"value": two, "kind": "dD"},
        "m2_radial": {"value": m2r, "kind": "harm"},
        "m2_tangent": {"value": m2t, "kind": "harm"},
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
    d.material("STEEL", E_s, 0.0)
    d.bsec("EALL", "STEEL", (b_s, t))
    d.beam = {"E": E_s, "A": b_s * t, "I": I_s}          # E_s·I_s ≡ E·I_ref

    def m2_cload(kind, q0=1.0):
        """Нагрузка гармоники m = 2: радиальная q_r = q0·cos 2θ или касательная q_t = q0·sin 2θ."""
        out = []
        for i in range(N):
            th = 2 * math.pi * i / N
            fr, ft = (q0 * math.cos(2 * th), 0.0) if kind == "r" else (0.0, q0 * math.sin(2 * th))
            fx = (fr * math.cos(th) - ft * math.sin(th)) * dth
            fy = (fr * math.sin(th) + ft * math.cos(th)) * dth
            if abs(fx) > 1e-14:
                out.append((i + 1, 1, fx))
            if abs(fy) > 1e-14:
                out.append((i + 1, 2, fy))
        return out

    d.step("load",
           bounds=[("NRING", 3, 3, 0.0), (1, 1, 2, 0.0), (n90, 1, 1, 0.0)],
           cload=cload, prints=[("NRING", "U", False), ("NRING", "RF", True), ("NFIX", "RF", True)])
    s = 0.7071067811865476                        # 45°: силы вдоль диагонали, иначе пара сил — момент 1.414·R
    d.step("two-point", cload=[(N // 8 + 1, 1, s), (N // 8 + 1, 2, s),
                                      (5 * N // 8 + 1, 1, -s), (5 * N // 8 + 1, 2, -s)], op_new=True,
           prints=[("NRING", "U", False), ("NFIX", "RF", True)])
    d.step("m2-radial", cload=m2_cload("r"), op_new=True,
           prints=[("NRING", "U", False), ("NFIX", "RF", True)])
    d.step("m2-tangent", cload=m2_cload("t"), op_new=True,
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
                step = {"name": nm, "cload": [], "bounds": [], "op_new": False}
                out["steps"].append(step)
                cur = "step"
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


def _odd_harm(fr, ft, n, want, mmax=8, tol=1e-9):
    """Лишние гармоники нагрузки шагов 3/4: должна остаться только m = 2 компоненты `want`."""
    th = [2 * math.pi * i / n for i in range(n)]
    mag = max([abs(v) for v in fr] + [abs(v) for v in ft] + [1e-30])
    bad = []
    for mm in range(1, mmax + 1):
        for name, arr in (("r", fr), ("t", ft)):
            if mm == 2 and name == want:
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
    k_case = str(m.get("case", "")).startswith("K")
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
            if k_case or deck.case == "V-ring":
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
        if not (k_case or deck.case == "V-ring"):
            continue                     # V-cube нагружен давлением: ΣF ≠ 0 по построению
        s_abs = sum(math.hypot(*v) for v in vec.values())
        tol = 1e-8 * max(s_abs, 1e-30)
        fx = sum(v[0] for v in vec.values())
        fy = sum(v[1] for v in vec.values())
        mz = sum(nodes[n][0] * v[1] - nodes[n][1] * v[0] for n, v in vec.items())
        rmax = max((math.hypot(nodes[n][0], nodes[n][1]) for n in vec), default=1.0)
        for name, val, tl in (("ΣFx", fx, tol), ("ΣFy", fy, tol), ("ΣMz", mz, 1e-8 * s_abs * rmax)):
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
        if st["name"] in ("m2-radial", "m2-tangent"):
            fr, ft = _rad_tan(vec, len(nodes))
            bad = _odd_harm(fr, ft, len(nodes), "r" if st["name"] == "m2-radial" else "t")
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
        elif m.get("case") == "K-pack":
            pass          # formula.w1 в пакетном load.yaml — от free-записи (Q11): не эталон
        elif abs(w1 / m["w1"] - 1) > 0.03:
            err.append(f"K: DFT прогиба {w1:.4e} против formula.w1 {m['w1']:.4e} "
                       f"({100 * (w1 / m['w1'] - 1):+.1f} %) — нагрузка .inp не та")
        ex = m.get("expect") or {}
        miss = {"w1", "maxw", "two_point", "m2_radial", "m2_tangent"} - set(ex)
        if miss:
            err.append(f"K: в шапке нет ожиданий {sorted(miss)}")
        for k, e in ex.items():
            if (e or {}).get("kind") not in ("point", "dD", "harm"):
                err.append(f"K: ожидание «{k}» без метки величины point/dD/harm")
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
    else:
        ex = m.get("expect") or {}
        L += [f"| `[harm]` шаг 1, гармоники m 2…6 | w1 = {m['w1']:.4e} мм | 2 % |",
              f"| `[harm]` шаг 1, max\\|M\\| | {m['M1']:.4f} Н·мм | 5 % |",
              f"| `[dD]` шаг 2, узлы 33 + 161 | {m['two_point_expect']:.5f} мм | 1 % |",
              f"| `[harm]` шаг 3, w = {ex.get('m2_radial', {}).get('value', 0):+.4e}·cos 2θ | по m = 2 | 1 % |",
              f"| `[harm]` шаг 4, w = {ex.get('m2_tangent', {}).get('value', 0):+.4e}·cos 2θ | по m = 2 | 1 % |"]
        L += ["", "Сырой узловой max|w| с формулой НЕ сравнивать (Д-168 п. 2): в нём сидит смещение",
              "кольца как целого от связей (до 1.76·A). Сверка — по гармоникам и по полю на сетке 72.",
              f"Сечение эквивалентное: b' = {m.get('b_sect', 0):g} × t = {m.get('h', 0):g}, "
              f"E' = {m.get('E_sect', 0):.6g} МПа (EI сохранён, эталон ring.I = {m['I']:.1f} мм⁴)."]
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
        assert len(k.steps) == 4, [st["name"] for st in k.steps]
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
```

### FILE: tools/fea_parse.py
<!-- sha256 7aa33b71801e3168256648fcb907ad43b8fccf2c50e1eb366297da9bda1a500e | 19909 байт | 494 строк -->
```python
"""fea_parse — разбор результатов CalculiX (.dat) (CP-139, пункты 1d-1/1d-2).

1d-1: .dat -> result.yaml: перемещения по узлам, реакции, равновесие, вердикт.
1d-2: сверка с ожиданиями деки (шапка `** fea_inp {...}`) по гармоникам.

Единицы: мм, Н, МПа. Реакции — узлы NFIX, перемещения — NRING.

Правила (Д-168):
  * max|RF| / sum|F| <= 1e-3, иначе шаг помечается `returned` (разбор без сверки);
  * суммарный момент реакций sum Mz сравнивается с приложенным (допуск 1e-8*sum|F|*rmax);
  * гармоники m >= 2 на закреплённых узлах — ошибка постановки (жёсткое смещение m <= 1
    деформаций не даёт).

Запуск:
  python tools/fea_parse.py --inp <job.inp> --dat <job.dat> [-o result.yaml] [--json]
  python tools/fea_parse.py --self-test
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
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
                steps.append({"cloads": []})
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


def analyze(inp, dat_path, name=None):
    steps_dat = parse_dat(dat_path)
    nodes = inp["nodes"]
    ring = inp["sets"].get("NRING") or sorted(nodes)
    fix = inp["sets"].get("NFIX") or []
    inp_steps = inp["steps"] or [{} for _ in steps_dat]
    names = ["load", "two-point", "m2-radial", "m2-tangent"]

    out = {"case": name or inp["header"].get("case") or Path(dat_path).stem,
           "steps": [], "header": inp["header"]}

    for i, st in enumerate(steps_dat):
        rec = {"index": i + 1, "t": st["t"],
               "name": names[i] if i < len(names) else f"step{i + 1}",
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
        if rf:
            rmax = max(math.hypot(fx, fy) for fx, fy, _ in rf.values())
            rmz = sum(x * fy - y * fx for nid, (fx, fy, _) in rf.items()
                      for x, y, _ in [nodes.get(nid, (0.0, 0.0, 0.0))])
            leak = rmax / ssum if ssum else float("inf")
            rec["reaction"] = {"max_abs_RF": rmax, "sum_Mz": rmz, "leak": leak,
                              "verdict": "ok" if leak <= LEAK_TOL else "returned",
                              "n_nodes": len(rf)}
            rec["reaction"]["mom_balance"] = rmz + smz
            rmax_geo = max(math.hypot(*nodes[n][:2]) for n in nodes) if nodes else 1.0
            rec["reaction"]["mom_tol"] = 1e-8 * ssum * rmax_geo
            rec["reaction"]["mom_ok"] = abs(rmz + smz) <= rec["reaction"]["mom_tol"]
        if st["total"]:
            rec["total_force"] = list(st["total"])
        out["steps"].append(rec)

    return out


def _u_rad(st, nodes, nid):
    ux, uy, _ = st.get("u", {}).get(nid, (0.0, 0.0, 0.0))
    t = _theta(nodes, nid)
    return ux * math.cos(t) + uy * math.sin(t)


def compare(rec, header, inp=None):
    """Сверка по шагам: знаковая компонента m=2 и A2 (вместо dD по узлам).

    Ось нагрузки 45° => шаг 2 — синусная компонента (b2), шаги 3/4 — косинусная (a2).
    `dD` по узлам 33/161 убран: он загрязнён m=1 от двух закреплённых точек;
    вместо него `dD_m2 = 2*A2` (чисто m=2).
    """
    E, I, Rc = header.get("E"), header.get("I"), header.get("Rc")
    base = Rc ** 3 / (E * I) if (E and I and Rc) else None
    if not base:
        return {"note": "нет Rc/E/I в шапке деки — сверка невозможна"}

    ref2_a2 = 2 * base / (9 * math.pi)
    scale = base / 6.9565e-4
    refs = {2: {"comp": "b", "ref": +ref2_a2, "tol": 0.01},
            3: {"comp": "a", "ref": +7.7294e-5 * scale, "tol": 0.01},
            4: {"comp": "a", "ref": -3.8647e-5 * scale, "tol": 0.01}}
    if header.get("two_point_expect"):
        refs[2]["dD"] = header["two_point_expect"]

    out = {}
    for st in rec["steps"]:
        idx = st["index"]
        r = refs.get(idx)
        if not r:
            continue
        verdict = (st.get("reaction") or {}).get("verdict")
        warn = None
        if verdict and verdict != "ok":
            # остаток реакции может быть артефактом набора печати: если *CLOAD
            # самоуравновешена, шаг не отбрасывается, а помечается
            cl = ((inp or {}).get("steps") or [])
            loads = cl[idx - 1]["cloads"] if 0 < idx <= len(cl) else []
            sa = sum(abs(f) for _, _, f in loads)
            bal = math.sqrt(sum(sum(f for _, d, f in loads if d == k) ** 2 for k in (1, 2, 3)))
            if loads and sa > 0 and bal / sa < 1e-6:
                warn = "print_set"
            else:
                out[idx] = {"skipped": verdict, "leak": st["reaction"]["leak"]}
                continue
        hh = st.get("harm") or {}
        got_m = hh.get("2") or hh.get(2)
        if not got_m:
            out[idx] = {"skipped": "нет гармоники m=2"}
            continue
        a2, b2 = got_m["a"], got_m["b"]
        A2 = math.hypot(a2, b2)
        val = b2 if r["comp"] == "b" else a2
        ratio = val / r["ref"] if r["ref"] else None
        rec_i = {"comp": r["comp"], "ref": r["ref"], "got": val, "ratio": ratio,
                 "A2": A2, "a2_comp": a2, "b2_comp": b2,
                 "axis_deg": 0.5 * math.degrees(math.atan2(b2, a2)),
                 "dD_m2": 2 * A2}
        if "dD" in r:
            rec_i["dD"] = {"ref": r["dD"], "got": 2 * A2,
                           "ratio": 2 * A2 / r["dD"], "note": "m=2 filtered (2*A2)"}
        if warn:
            rec_i["warn"] = warn
            rec_i["leak"] = st["reaction"]["leak"]
        rec_i["ok"] = bool(ratio is not None and abs(ratio - 1.0) <= r["tol"])
        out[idx] = rec_i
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
    print("fea_parse.self_test: OK")
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="Разбор .dat CalculiX (CP-139 1d)")
    ap.add_argument("--inp")
    ap.add_argument("--dat")
    ap.add_argument("-o", "--out")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return 0 if self_test() else 1
    if not (a.inp and a.dat):
        ap.error("нужны --inp и --dat (или --self-test)")
    inp = parse_inp(a.inp)
    res = analyze(inp, a.dat)
    res["compare"] = compare(res, res["header"], inp)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1, default=float))
    else:
        report(res)
    if a.out:
        clean = dict(res)
        clean["steps"] = [{k: v for k, v in st.items() if k != "u"} for st in res["steps"]]
        Path(a.out).write_text(to_yaml(clean) + "\n", encoding="utf-8")
        print(f"\n-> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/S6/result-K-free.yaml
<!-- sha256 3af7795d57a298ddb7ebf4dbc27332b38e114de451e9e64d798f169a35c21a26 | 29878 байт | 730 строк -->
```yaml
case: "K-free"
steps:
  - index: 1
    t: 1
    name: "load"
    u:
      1: (5.169879e-26, -1.058791e-22, 0.0)
      2: (-4.933907e-06, -6.186215e-08, 0.0)
      3: (-9.754844e-06, -2.153136e-07, 0.0)
      4: (-1.407165e-05, -4.767573e-07, 0.0)
      5: (-1.826937e-05, -8.185545e-07, 0.0)
      6: (-2.195485e-05, -1.218425e-06, 0.0)
      7: (-2.551763e-05, -1.687062e-06, 0.0)
      8: (-2.85712e-05, -2.164425e-06, 0.0)
      9: (-3.150074e-05, -2.699147e-06, -1.058791e-22)
      10: (-3.393473e-05, -3.195422e-06, 2.117582e-22)
      11: (-3.624456e-05, -3.737761e-06, 0.0)
      12: (-3.807122e-05, -4.194848e-06, 2.117582e-22)
      13: (-3.977477e-05, -4.687189e-06, 0.0)
      14: (-4.101893e-05, -5.051666e-06, 2.117582e-22)
      15: (-4.214355e-05, -5.441359e-06, 1.058791e-22)
      16: (-4.284464e-05, -5.666878e-06, -2.117582e-22)
      17: (-4.343237e-05, -5.909142e-06, 0.0)
      18: (-4.364206e-05, -5.959129e-06, 0.0)
      19: (-4.374434e-05, -6.01813e-06, 0.0)
      20: (-4.350206e-05, -5.854464e-06, 0.0)
      21: (-4.315846e-05, -5.692621e-06, 0.0)
      22: (-4.251356e-05, -5.286674e-06, 0.0)
      23: (-4.177562e-05, -4.87732e-06, -1.058791e-22)
      24: (-4.079065e-05, -4.21381e-06, 0.0)
      25: (-3.972304e-05, -3.544249e-06, 0.0)
      26: (-3.846938e-05, -2.623296e-06, 0.0)
      27: (-3.714201e-05, -1.694152e-06, -5.293956e-23)
      28: (-3.566894e-05, -5.066722e-07, 0.0)
      29: (-3.412981e-05, 6.907729e-07, 0.0)
      30: (-3.249218e-05, 2.141326e-06, 0.0)
      31: (-3.079794e-05, 3.601047e-06, 5.293956e-23)
      32: (-2.906068e-05, 5.293563e-06, 0.0)
      33: (-2.727752e-05, 6.991233e-06, 0.0)
      34: (-2.550917e-05, 8.885668e-06, 0.0)
      35: (-2.37031e-05, 1.078142e-05, -2.646978e-23)
      36: (-2.194458e-05, 1.28589e-05, 0.0)
      37: (-2.015418e-05, 1.493465e-05, 0.0)
      38: (-1.844712e-05, 1.716319e-05, 0.0)
      39: (-1.671499e-05, 1.938385e-05, 0.0)
      40: (-1.510668e-05, 2.171159e-05, -1.323489e-23)
      41: (-1.348072e-05, 2.402196e-05, 0.0)
      42: (-1.201694e-05, 2.637746e-05, 0.0)
      43: (-1.053967e-05, 2.870765e-05, 0.0)
      44: (-9.238136e-06, 3.105446e-05, 0.0)
      45: (-7.924639e-06, 3.33701e-05, -2.646978e-23)
      46: (-6.800122e-06, 3.566033e-05, 0.0)
      47: (-5.665406e-06, 3.791059e-05, -5.293956e-23)
      48: (-4.734246e-06, 4.007668e-05, -1.058791e-22)
      49: (-3.794478e-06, 4.219075e-05, 0.0)
      50: (-3.066593e-06, 4.41471e-05, 0.0)
      51: (-2.328631e-06, 4.604247e-05, -5.293956e-23)
      52: (-1.792372e-06, 4.775132e-05, -1.058791e-22)
      53: (-1.242184e-06, 4.939371e-05, 0.0)
      54: (-8.802744e-07, 5.080925e-05, 0.0)
      55: (-5.00377e-07, 5.215031e-05, 1.058791e-22)
      56: (-2.943818e-07, 5.320872e-05, 2.117582e-22)
      57: (-6.580193e-08, 5.418192e-05, 1.058791e-22)
      58: (1.196219e-08, 5.480481e-05, 0.0)
      59: (1.193261e-07, 5.533599e-05, 0.0)
      60: (1.069411e-07, 5.550218e-05, 0.0)
      61: (1.324958e-07, 5.557496e-05, 0.0)
      62: (7.382654e-08, 5.525904e-05, 0.0)
      63: (6.17024e-08, 5.484574e-05, -1.058791e-22)
      64: (2.940441e-09, 5.40065e-05, -2.117582e-22)
      65: (-2.646978e-23, 5.306383e-05, 1.058791e-22)
      66: (-2.874134e-09, 5.164953e-05, -2.117582e-22)
      67: (6.035638e-08, 5.013087e-05, 0.0)
      68: (1.653676e-07, 4.815093e-05, 2.117582e-22)
      69: (3.466847e-07, 4.607103e-05, 0.0)
      70: (6.153294e-07, 4.353356e-05, 0.0)
      71: (9.704648e-07, 4.08986e-05, 0.0)
      72: (1.460569e-06, 3.779787e-05, 0.0)
      73: (2.047916e-06, 3.460047e-05, 1.058791e-22)
      74: (2.825439e-06, 3.092322e-05, -2.117582e-22)
      75: (3.710195e-06, 2.715524e-05, 0.0)
      76: (4.822303e-06, 2.294692e-05, 2.117582e-22)
      77: (6.05005e-06, 1.865903e-05, 0.0)
      78: (7.544438e-06, 1.396444e-05, 0.0)
      79: (9.162353e-06, 9.199764e-06, 0.0)
      80: (1.108737e-05, 4.051016e-06, 0.0)
      81: (1.314419e-05, -1.16014e-06, 0.0)
      82: (1.55539e-05, -6.737316e-06, 0.0)
      83: (1.810156e-05, -1.236446e-05, 0.0)
      84: (2.101886e-05, -1.829443e-05, 0.0)
      85: (2.407692e-05, -2.42582e-05, -1.058791e-22)
      86: (2.752203e-05, -3.04675e-05, -2.117582e-22)
      87: (3.111006e-05, -3.669607e-05, -1.058791e-22)
      88: (3.510246e-05, -4.312425e-05, 2.117582e-22)
      89: (3.924008e-05, -4.955915e-05, -3.176374e-22)
      90: (4.380338e-05, -5.615315e-05, -2.117582e-22)
      91: (4.851083e-05, -6.273806e-05, 0.0)
      92: (5.362903e-05, -6.940854e-05, 1.058791e-22)
      93: (5.888676e-05, -7.605177e-05, -5.293956e-23)
      94: (6.454034e-05, -8.271423e-05, -1.058791e-22)
      95: (7.032772e-05, -8.933395e-05, 5.293956e-23)
      96: (7.64966e-05, -9.591885e-05, 0.0)
      97: (8.279372e-05, -0.0001024474, 0.0)
      98: (8.945996e-05, -0.0001088945, -5.293956e-23)
      99: (9.624567e-05, -0.0001152706, 0.0)
      100: (0.000103353, -0.0001214995, 5.293956e-23)
      101: (0.0001105669, -0.0001276415, 0.0)
      102: (0.0001180543, -0.0001335805, 2.646978e-23)
      103: (0.0001256357, -0.0001394194, 0.0)
      104: (0.0001334448, -0.000145013, 6.617445e-24)
      105: (0.0001413355, -0.0001504965, -6.617445e-24)
      106: (0.0001494114, -0.0001557002, 0.0)
      107: (0.0001575533, -0.0001607839, 0.0)
      108: (0.0001658091, -0.0001655486, 5.293956e-23)
      109: (0.0001741124, -0.0001701841, -2.646978e-23)
      110: (0.0001824602, -0.0001744715, 1.058791e-22)
      111: (0.0001908378, -0.0001786231, 5.293956e-23)
      112: (0.0001991956, -0.0001824111, 0.0)
      113: (0.0002075668, -0.0001860597, 5.293956e-23)
      114: (0.0002158592, -0.0001893386, 0.0)
      115: (0.0002241468, -0.000192476, 0.0)
      116: (0.0002322787, -0.0001952404, -1.058791e-22)
      117: (0.0002403865, -0.000197863, 0.0)
      118: (0.0002482677, -0.0002001195, 0.0)
      119: (0.000256107, -0.0002022361, 0.0)
      120: (0.0002636572, -0.0002040046, -2.117582e-22)
      121: (0.0002711495, -0.0002056375, 1.058791e-22)
      122: (0.000278298, -0.0002069484, -2.117582e-22)
      123: (0.0002853732, -0.0002081296, 0.0)
      124: (0.0002920468, -0.0002090207, -2.117582e-22)
      125: (0.0002986323, -0.0002097897, -1.058791e-22)
      126: (0.0003047672, -0.0002103078, -2.117582e-22)
      127: (0.0003108016, -0.0002107128, -1.058791e-22)
      128: (0.0003163469, -0.0002109119, 0.0)
      129: (0.0003217812, -0.0002110084, 0.0)
      130: (0.0003266989, -0.0002109482, 0.0)
      131: (0.0003314976, -0.0002107966, 0.0)
      132: (0.0003357626, -0.00021054, 2.117582e-22)
      133: (0.0003399028, -0.0002102039, 0.0)
      134: (0.0003435028, -0.0002098154, -2.117582e-22)
      135: (0.0003469746, -0.0002093595, 0.0)
      136: (0.0003499097, -0.0002089032, 0.0)
      137: (0.0003527153, -0.0002083916, -1.058791e-22)
      138: (0.0003549973, -0.0002079298, 0.0)
      139: (0.0003571506, -0.0002074243, 0.0)
      140: (0.0003588021, -0.0002070158, 2.117582e-22)
      141: (0.0003603276, -0.0002065743, 0.0)
      142: (0.0003613813, -0.0002062725, 2.117582e-22)
      143: (0.0003623132, -0.0002059479, 0.0)
      144: (0.0003628103, -0.0002058005, 0.0)
      145: (0.0003631915, -0.0002056392, 0.0)
      146: (0.0003631807, -0.0002056865, 2.117582e-22)
      147: (0.0003630612, -0.0002057275, -1.058791e-22)
      148: (0.0003625972, -0.0002060017, 2.117582e-22)
      149: (0.000362033, -0.0002062759, 0.0)
      150: (0.0003611757, -0.0002068009, -2.117582e-22)
      151: (0.000360227, -0.0002073305, 1.058791e-22)
      152: (0.0003590391, -0.0002081207, -2.117582e-22)
      153: (0.0003577694, -0.0002089186, -1.058791e-22)
      154: (0.0003563155, -0.0002099795, 0.0)
      155: (0.0003547898, -0.0002110497, 0.0)
      156: (0.0003531348, -0.0002123773, 0.0)
      157: (0.000351418, -0.000213714, 5.293956e-23)
      158: (0.0003496262, -0.0002152954, 1.058791e-22)
      159: (0.0003477822, -0.0002168841, 0.0)
      160: (0.000345915, -0.0002186973, 0.0)
      161: (0.000344005, -0.0002205148, 0.0)
      162: (0.0003421205, -0.0002225301, 5.293956e-23)
      163: (0.0003402017, -0.000224545, 2.646978e-23)
      164: (0.000338353, -0.0002267249, 0.0)
      165: (0.0003364777, -0.0002288987, 0.0)
      166: (0.0003347122, -0.0002311992, -1.323489e-23)
      167: (0.0003329266, -0.0002334867, 0.0)
      168: (0.0003312849, -0.0002358582, 0.0)
      169: (0.0003296283, -0.0002382089, -1.323489e-23)
      170: (0.0003281436, -0.0002405971, 0.0)
      171: (0.000326648, -0.0002429563, 2.646978e-23)
      172: (0.0003253451, -0.0002453038, -5.293956e-23)
      173: (0.000324034, -0.0002476135, 0.0)
      174: (0.0003229297, -0.0002498606, 0.0)
      175: (0.0003218183, -0.0002520609, 0.0)
      176: (0.0003209206, -0.0002541471, 0.0)
      177: (0.0003200152, -0.0002561774, 0.0)
      178: (0.0003193234, -0.0002580423, -1.058791e-22)
      179: (0.000318622, -0.0002598425, 0.0)
      180: (0.0003181266, -0.0002614276, -1.058791e-22)
      181: (0.0003176183, -0.0002629395, 0.0)
      182: (0.0003173019, -0.0002641888, -2.117582e-22)
      183: (0.0003169678, -0.0002653573, 1.058791e-22)
      184: (0.0003168048, -0.000266219, 0.0)
      185: (0.0003166181, -0.0002669932, 1.058791e-22)
      186: (0.000316576, -0.0002674205, 2.117582e-22)
      187: (0.0003165029, -0.0002677546, 1.058791e-22)
      188: (0.0003165426, -0.0002677067, -2.117582e-22)
      189: (0.000316543, -0.0002675612, 0.0)
      190: (0.0003166197, -0.0002670044, -2.117582e-22)
      191: (0.0003166482, -0.0002663467, 0.0)
      192: (0.0003167128, -0.0002652548, 0.0)
      193: (0.0003167194, -0.0002640604, 0.0)
      194: (0.0003167191, -0.0002624155, 2.117582e-22)
      195: (0.0003166508, -0.0002606683, 0.0)
      196: (0.0003165306, -0.0002584612, 2.117582e-22)
      197: (0.0003163321, -0.0002561537, 0.0)
      198: (0.0003160358, -0.0002533846, 0.0)
      199: (0.000315651, -0.0002505183, -1.058791e-22)
      200: (0.0003151226, -0.0002471961, -2.117582e-22)
      201: (0.0003144959, -0.0002437819, 0.0)
      202: (0.0003136808, -0.0002399248, 0.0)
      203: (0.0003127582, -0.0002359823, 1.058791e-22)
      204: (0.0003116046, -0.0002316175, -2.117582e-22)
      205: (0.0003103346, -0.0002271756, 0.0)
      206: (0.0003087942, -0.0002223383, 0.0)
      207: (0.00030713, -0.0002174338, 0.0)
      208: (0.0003051599, -0.0002121675, 0.0)
      209: (0.0003030594, -0.0002068452, 0.0)
      210: (0.0003006225, -0.0002012003, 0.0)
      211: (0.0002980499, -0.0001955122, 1.058791e-22)
      212: (0.0002951161, -0.000189546, 0.0)
      213: (0.000292043, -0.0001835498, 0.0)
      214: (0.0002885897, -0.0001773243, 0.0)
      215: (0.0002849953, -0.0001710832, -1.058791e-22)
      216: (0.0002810094, -0.0001646651, 0.0)
      217: (0.0002768822, -0.0001582463, 1.058791e-22)
      218: (0.0002723583, -0.0001517052, 0.0)
      219: (0.0002676949, -0.0001451787, 5.293956e-23)
      220: (0.0002626386, -0.0001385861, 1.058791e-22)
      221: (0.0002574458, -0.0001320234, -5.293956e-23)
      222: (0.0002518708, -0.0001254516, 0.0)
      223: (0.0002461649, -0.0001189245, 0.0)
      224: (0.0002400956, -0.0001124447, 0.0)
      225: (0.0002339027, -0.0001060246, 0.0)
      226: (0.0002273725, -9.970592e-05, 0.0)
      227: (0.0002207277, -9.346096e-05, -2.646978e-23)
      228: (0.0002137791, -8.736897e-05, 0.0)
      229: (0.0002067267, -8.136401e-05, -1.323489e-23)
      230: (0.0001994113, -7.555978e-05, -1.323489e-23)
      231: (0.0001920039, -6.985507e-05, 0.0)
      232: (0.0001843805, -6.43936e-05, 0.0)
      233: (0.0001766789, -5.904212e-05, 0.0)
      234: (0.0001688131, -5.397186e-05, 0.0)
      235: (0.0001608841, -4.902107e-05, 0.0)
      236: (0.0001528476, -4.438154e-05, 0.0)
      237: (0.0001447638, -3.986908e-05, 0.0)
      238: (0.0001366328, -3.569219e-05, 0.0)
      239: (0.0001284712, -3.164844e-05, -5.293956e-23)
      240: (0.0001203253, -2.795594e-05, 1.058791e-22)
      241: (0.0001121655, -2.440058e-05, 0.0)
      242: (0.0001040856, -2.120495e-05, 1.058791e-22)
      243: (9.600938e-05, -1.814834e-05, -5.293956e-23)
      244: (8.807728e-05, -1.545149e-05, 0.0)
      245: (8.0166e-05, -1.289362e-05, 0.0)
      246: (7.246171e-05, -1.068763e-05, -2.117582e-22)
      247: (6.479506e-05, -8.618924e-06, 0.0)
      248: (5.739557e-05, -6.885977e-06, 2.117582e-22)
      249: (5.004973e-05, -5.28637e-06, -1.058791e-22)
      250: (4.302788e-05, -3.998945e-06, 0.0)
      251: (3.607463e-05, -2.83942e-06, -1.058791e-22)
      252: (2.949652e-05, -1.961629e-06, 0.0)
      253: (2.300074e-05, -1.204538e-06, 1.058791e-22)
      254: (1.692502e-05, -6.923038e-07, -2.117582e-22)
      255: (1.094361e-05, -2.922154e-07, 0.0)
      256: (5.41948e-06, -9.496345e-08, 0.0)
    w_abs_max: 0.000417381
    w_rad:
      min: -0.000321781
      max: 0.000308192
      dD: 0.000629974
      at_max: 129
      theta_max_deg: 180
    harm:
      a0: 4.02224e-07
      1:
        a: 0.000158991
        b: -0.000105505
        amp: 0.000190812
        phase_deg: -33.568
      2:
        a: -0.000159533
        b: -5.27468e-05
        amp: 0.000168027
        phase_deg: -161.704
      3:
        a: 1.87847e-06
        b: 3.59741e-09
        amp: 1.87847e-06
        phase_deg: 0.109726
      4:
        a: -1.53962e-06
        b: 2.91322e-12
        amp: 1.53962e-06
        phase_deg: 180
      5:
        a: 1.87434e-08
        b: 5.84413e-12
        amp: 1.87434e-08
        phase_deg: 0.0178646
      6:
        a: -1.31418e-07
        b: -6.48325e-10
        amp: 1.31419e-07
        phase_deg: -179.717
      7:
        a: 1.12943e-09
        b: -5.45509e-13
        amp: 1.12943e-09
        phase_deg: -0.0276736
      8:
        a: -2.53199e-08
        b: 1.04707e-12
        amp: 2.53199e-08
        phase_deg: 179.998
      9:
        a: 1.43662e-10
        b: -1.58077e-12
        amp: 1.43671e-10
        phase_deg: -0.630423
      10:
        a: -7.93096e-09
        b: -8.56401e-11
        amp: 7.93143e-09
        phase_deg: -179.381
      11:
        a: 3.19192e-11
        b: -8.813e-13
        amp: 3.19314e-11
        phase_deg: -1.58155
      12:
        a: -2.89083e-09
        b: -8.34007e-13
        amp: 2.89083e-09
        phase_deg: -179.983
    applied:
      sum_abs_F: 19.6235
      sum_Mz: 7.86734e-05
      n_loads: 510
    reaction:
      max_abs_RF: 0.747387
      sum_Mz: 32.8494
      leak: 0.0380863
      verdict: "returned"
      n_nodes: 2
      mom_balance: 32.8495
      mom_tol: 1.84412e-05
      mom_ok: false
    total_force:
      - -0.361903
      - 0.641574
      - -1.45254e-10
  - index: 2
    t: 2
    name: "two-point"
    u:
      1: (6.462349e-27, 1.058791e-22, 0.0)
      2: (3.031378e-06, 7.746314e-08, -6.617445e-24)
      3: (6.073827e-06, 1.553067e-07, 0.0)
      4: (9.154497e-06, 3.852316e-07, 0.0)
      5: (1.223859e-05, 6.158773e-07, 0.0)
      6: (1.531993e-05, 9.984373e-07, 5.293956e-23)
      7: (1.839677e-05, 1.380889e-06, -2.646978e-23)
      8: (2.142857e-05, 1.90954e-06, -5.293956e-23)
      9: (2.444781e-05, 2.436036e-06, -2.646978e-23)
      10: (2.737908e-05, 3.097063e-06, 0.0)
      11: (3.028976e-05, 3.752636e-06, -5.293956e-23)
      12: (3.306923e-05, 4.525084e-06, 1.058791e-22)
      13: (3.582025e-05, 5.287508e-06, 5.293956e-23)
      14: (3.839758e-05, 6.142946e-06, 1.058791e-22)
      15: (4.093891e-05, 6.982524e-06, 5.293956e-23)
      16: (4.326519e-05, 7.884803e-06, -1.058791e-22)
      17: (4.554841e-05, 8.764126e-06, 0.0)
      18: (4.757702e-05, 9.669592e-06, -1.058791e-22)
      19: (4.955613e-05, 1.054377e-05, 0.0)
      20: (5.124377e-05, 1.140107e-05, 0.0)
      21: (5.287624e-05, 1.22176e-05, 0.0)
      22: (5.418362e-05, 1.296804e-05, 0.0)
      23: (5.54311e-05, 1.366712e-05, 0.0)
      24: (5.632392e-05, 1.424465e-05, 0.0)
      25: (5.715319e-05, 1.47592e-05, 0.0)
      26: (5.760297e-05, 1.509102e-05, -2.117582e-22)
      27: (5.798677e-05, 1.534731e-05, -1.058791e-22)
      28: (5.797167e-05, 1.535402e-05, 0.0)
      29: (5.788946e-05, 1.527176e-05, 0.0)
      30: (5.739505e-05, 1.486776e-05, -2.117582e-22)
      31: (5.683376e-05, 1.43608e-05, -1.058791e-22)
      32: (5.585399e-05, 1.345528e-05, 0.0)
      33: (5.480923e-05, 1.243224e-05, -1.058791e-22)
      34: (5.335244e-05, 1.093542e-05, 2.117582e-22)
      35: (5.184109e-05, 9.313564e-06, -1.058791e-22)
      36: (4.999583e-05, 7.21457e-06, 0.0)
      37: (4.811352e-05, 4.991881e-06, 1.058791e-22)
      38: (4.59769e-05, 2.301728e-06, 0.0)
      39: (4.382014e-05, -5.092738e-07, -1.058791e-22)
      40: (4.148369e-05, -3.7709e-06, 2.117582e-22)
      41: (3.914284e-05, -7.148851e-06, 0.0)
      42: (3.669193e-05, -1.095464e-05, 0.0)
      43: (3.425163e-05, -1.487063e-05, 0.0)
      44: (3.176445e-05, -1.918608e-05, -2.117582e-22)
      45: (2.930166e-05, -2.360438e-05, -1.058791e-22)
      46: (2.684977e-05, -2.838888e-05, 0.0)
      47: (2.443501e-05, -3.326766e-05, 0.0)
      48: (2.208204e-05, -3.847517e-05, -1.058791e-22)
      49: (1.977753e-05, -4.376759e-05, -5.293956e-23)
      50: (1.757969e-05, -4.934802e-05, 1.058791e-22)
      51: (1.544019e-05, -5.500277e-05, 0.0)
      52: (1.344544e-05, -6.090198e-05, 0.0)
      53: (1.151752e-05, -6.686444e-05, 0.0)
      54: (9.766051e-06, -7.302599e-05, 1.058791e-22)
      55: (8.088624e-06, -7.923909e-05, -5.293956e-23)
      56: (6.612595e-06, -8.56048e-05, 1.058791e-22)
      57: (5.2161e-06, -9.201003e-05, 0.0)
      58: (4.039583e-06, -9.852032e-05, 0.0)
      59: (2.946821e-06, -0.0001050579, 0.0)
      60: (2.086476e-06, -0.0001116536, -5.293956e-23)
      61: (1.312548e-06, -0.0001182642, -1.323489e-23)
      62: (7.772149e-07, -0.0001248862, 2.646978e-23)
      63: (3.295899e-07, -0.0001315112, 6.617445e-24)
      64: (1.210339e-07, -0.0001381022, 6.617445e-24)
      65: (0.0, -0.0001446843, 1.654361e-24)
      66: (1.131322e-07, -0.0001511892, 1.323489e-23)
      67: (3.123406e-07, -0.0001576736, 1.323489e-23)
      68: (7.355974e-07, -0.0001640398, 2.646978e-23)
      69: (1.242301e-06, -0.0001703746, 0.0)
      70: (1.958343e-06, -0.000176553, -5.293956e-23)
      71: (2.753958e-06, -0.0001826898, 0.0)
      72: (3.740054e-06, -0.0001886351, -5.293956e-23)
      73: (4.800851e-06, -0.0001945292, 0.0)
      74: (6.029351e-06, -0.0002002009, 0.0)
      75: (7.326654e-06, -0.0002058125, 0.0)
      76: (8.765779e-06, -0.0002111741, 0.0)
      77: (1.026718e-05, -0.000216468, 0.0)
      78: (1.188189e-05, -0.0002214889, 0.0)
      79: (1.355143e-05, -0.0002264352, 0.0)
      80: (1.530345e-05, -0.0002310899, 1.058791e-22)
      81: (1.710246e-05, -0.0002356643, -5.293956e-23)
      82: (1.895167e-05, -0.0002399329, 0.0)
      83: (2.083967e-05, -0.0002441163, -1.058791e-22)
      84: (2.274437e-05, -0.0002479842, 0.0)
      85: (2.467927e-05, -0.0002517637, -1.058791e-22)
      86: (2.659729e-05, -0.0002552225, 0.0)
      87: (2.853669e-05, -0.0002585905, 0.0)
      88: (3.042525e-05, -0.0002616374, 0.0)
      89: (3.232651e-05, -0.0002645922, 0.0)
      90: (3.414412e-05, -0.0002672297, 2.117582e-22)
      91: (3.596579e-05, -0.000269775, 0.0)
      92: (3.767161e-05, -0.0002720113, 2.117582e-22)
      93: (3.937333e-05, -0.0002741562, 0.0)
      94: (4.092904e-05, -0.0002760043, 0.0)
      95: (4.247261e-05, -0.0002777631, 0.0)
      96: (4.3842e-05, -0.000279241, 0.0)
      97: (4.519183e-05, -0.0002806325, -1.058791e-22)
      98: (4.634192e-05, -0.0002817625, -2.117582e-22)
      99: (4.74657e-05, -0.0002828099, 0.0)
      100: (4.836714e-05, -0.0002836186, 0.0)
      101: (4.923618e-05, -0.0002843492, 0.0)
      102: (4.986358e-05, -0.0002848663, 0.0)
      103: (5.04534e-05, -0.0002853106, 0.0)
      104: (5.078596e-05, -0.0002855691, 2.117582e-22)
      105: (5.107657e-05, -0.0002857605, 1.058791e-22)
      106: (5.109832e-05, -0.0002857956, 0.0)
      107: (5.107463e-05, -0.0002857698, 0.0)
      108: (5.077459e-05, -0.0002856185, 0.0)
      109: (5.042665e-05, -0.0002854128, 0.0)
      110: (4.979921e-05, -0.0002851133, 0.0)
      111: (4.912243e-05, -0.0002847661, 0.0)
      112: (4.816742e-05, -0.0002843568, 0.0)
      113: (4.716271e-05, -0.0002839067, -5.293956e-23)
      114: (4.588553e-05, -0.0002834262, 1.058791e-22)
      115: (4.455928e-05, -0.0002829114, 0.0)
      116: (4.297085e-05, -0.000282397, 1.058791e-22)
      117: (4.133504e-05, -0.0002818548, 5.293956e-23)
      118: (3.945173e-05, -0.0002813424, -1.058791e-22)
      119: (3.752371e-05, -0.0002808083, -5.293956e-23)
      120: (3.536711e-05, -0.0002803314, 0.0)
      121: (3.316945e-05, -0.0002798384, 5.293956e-23)
      122: (3.076641e-05, -0.0002794276, 5.293956e-23)
      123: (2.832687e-05, -0.0002790056, 0.0)
      124: (2.570891e-05, -0.0002786879, -5.293956e-23)
      125: (2.305979e-05, -0.0002783633, 2.646978e-23)
      126: (2.026292e-05, -0.0002781612, 2.646978e-23)
      127: (1.744099e-05, -0.0002779557, 1.323489e-23)
      128: (1.450517e-05, -0.0002778872, 0.0)
      129: (1.155103e-05, -0.0002778176, -1.654361e-24)
      130: (8.519656e-06, -0.0002778951, 0.0)
      131: (5.477207e-06, -0.0002779729, -6.617445e-24)
      132: (2.396537e-06, -0.0002782029, 0.0)
      133: (-6.875534e-07, -0.0002784335, -1.323489e-23)
      134: (-3.768897e-06, -0.0002788161, 0.0)
      135: (-6.845741e-06, -0.0002791985, 0.0)
      136: (-9.877532e-06, -0.0002797272, 0.0)
      137: (-1.289677e-05, -0.0002802537, 0.0)
      138: (-1.582804e-05, -0.0002809147, -1.058791e-22)
      139: (-1.873872e-05, -0.0002815703, 5.293956e-23)
      140: (-2.15182e-05, -0.0002823427, 1.058791e-22)
      141: (-2.426922e-05, -0.0002831051, 5.293956e-23)
      142: (-2.684654e-05, -0.0002839606, 1.058791e-22)
      143: (-2.938787e-05, -0.0002848001, 0.0)
      144: (-3.171416e-05, -0.0002857024, 0.0)
      145: (-3.399737e-05, -0.0002865817, 0.0)
      146: (-3.602598e-05, -0.0002874872, -1.058791e-22)
      147: (-3.80051e-05, -0.0002883614, -1.058791e-22)
      148: (-3.969274e-05, -0.0002892187, -2.117582e-22)
      149: (-4.13252e-05, -0.0002900352, 0.0)
      150: (-4.263258e-05, -0.0002907857, -2.117582e-22)
      151: (-4.388006e-05, -0.0002914847, -1.058791e-22)
      152: (-4.477289e-05, -0.0002920623, 0.0)
      153: (-4.560216e-05, -0.0002925768, -1.058791e-22)
      154: (-4.605193e-05, -0.0002929086, 2.117582e-22)
      155: (-4.643573e-05, -0.0002931649, 1.058791e-22)
      156: (-4.642063e-05, -0.0002931716, 0.0)
      157: (-4.633842e-05, -0.0002930894, 0.0)
      158: (-4.584402e-05, -0.0002926854, -2.117582e-22)
      159: (-4.528273e-05, -0.0002921784, -1.058791e-22)
      160: (-4.430296e-05, -0.0002912729, 0.0)
      161: (-4.32582e-05, -0.0002902499, 1.058791e-22)
      162: (-4.18014e-05, -0.000288753, -2.117582e-22)
      163: (-4.029005e-05, -0.0002871312, 0.0)
      164: (-3.84448e-05, -0.0002850322, -2.117582e-22)
      165: (-3.656249e-05, -0.0002828095, -1.058791e-22)
      166: (-3.442587e-05, -0.0002801194, -2.117582e-22)
      167: (-3.22691e-05, -0.0002773083, 0.0)
      168: (-2.993265e-05, -0.0002740467, 0.0)
      169: (-2.75918e-05, -0.0002706688, -1.058791e-22)
      170: (-2.51409e-05, -0.000266863, 0.0)
      171: (-2.27006e-05, -0.000262947, 1.058791e-22)
      172: (-2.021342e-05, -0.0002586315, -2.117582e-22)
      173: (-1.775063e-05, -0.0002542132, 0.0)
      174: (-1.529874e-05, -0.0002494287, 0.0)
      175: (-1.288397e-05, -0.00024455, 0.0)
      176: (-1.0531e-05, -0.0002393425, 0.0)
      177: (-8.226498e-06, -0.00023405, -5.293956e-23)
      178: (-6.028658e-06, -0.0002284696, -1.058791e-22)
      179: (-3.889153e-06, -0.0002228148, -5.293956e-23)
      180: (-1.894409e-06, -0.0002169156, 0.0)
      181: (3.351702e-08, -0.0002109532, 5.293956e-23)
      182: (1.784983e-06, -0.0002047916, 1.058791e-22)
      183: (3.46241e-06, -0.0001985785, 5.293956e-23)
      184: (4.938439e-06, -0.0001922128, 0.0)
      185: (6.334935e-06, -0.0001858076, 2.646978e-23)
      186: (7.511451e-06, -0.0001792973, -5.293956e-23)
      187: (8.604214e-06, -0.0001727597, 0.0)
      188: (9.464558e-06, -0.0001661641, 5.293956e-23)
      189: (1.023849e-05, -0.0001595534, -1.323489e-23)
      190: (1.077382e-05, -0.0001529314, 0.0)
      191: (1.122144e-05, -0.0001463064, 6.617445e-24)
      192: (1.143e-05, -0.0001397154, 0.0)
      193: (1.155103e-05, -0.0001331333, 1.654361e-24)
      194: (1.14379e-05, -0.0001266284, 0.0)
      195: (1.123869e-05, -0.000120144, 0.0)
      196: (1.081544e-05, -0.0001137778, 0.0)
      197: (1.030873e-05, -0.000107443, 0.0)
      198: (9.592691e-06, -0.0001012646, -5.293956e-23)
      199: (8.797076e-06, -9.512785e-05, 2.646978e-23)
      200: (7.810981e-06, -8.918248e-05, 0.0)
      201: (6.750183e-06, -8.328839e-05, 0.0)
      202: (5.521683e-06, -7.761677e-05, 0.0)
      203: (4.22438e-06, -7.200514e-05, 5.293956e-23)
      204: (2.785255e-06, -6.664349e-05, 1.058791e-22)
      205: (1.283855e-06, -6.134965e-05, 5.293956e-23)
      206: (-3.308568e-07, -5.632871e-05, 0.0)
      207: (-2.000396e-06, -5.13824e-05, 0.0)
      208: (-3.752412e-06, -4.672768e-05, 0.0)
      209: (-5.551427e-06, -4.215328e-05, 0.0)
      210: (-7.400637e-06, -3.788477e-05, -1.058791e-22)
      211: (-9.288631e-06, -3.370137e-05, 0.0)
      212: (-1.119334e-05, -2.983344e-05, 2.117582e-22)
      213: (-1.312824e-05, -2.605397e-05, -1.058791e-22)
      214: (-1.504626e-05, -2.259511e-05, 0.0)
      215: (-1.698566e-05, -1.92271e-05, -1.058791e-22)
      216: (-1.887422e-05, -1.618024e-05, 0.0)
      217: (-2.077547e-05, -1.322547e-05, -1.058791e-22)
      218: (-2.259308e-05, -1.058791e-05, 0.0)
      219: (-2.441475e-05, -8.042644e-06, 0.0)
      220: (-2.612057e-05, -5.806362e-06, 0.0)
      221: (-2.782229e-05, -3.661396e-06, -1.058791e-22)
      222: (-2.937801e-05, -1.813337e-06, -2.117582e-22)
      223: (-3.092157e-05, -5.450373e-08, 0.0)
      224: (-3.229097e-05, 1.423342e-06, -2.117582e-22)
      225: (-3.364079e-05, 2.814829e-06, -1.058791e-22)
      226: (-3.479088e-05, 3.944849e-06, 2.117582e-22)
      227: (-3.591466e-05, 4.992321e-06, 0.0)
      228: (-3.681611e-05, 5.800963e-06, 2.117582e-22)
      229: (-3.768515e-05, 6.531564e-06, 1.058791e-22)
      230: (-3.831255e-05, 7.04872e-06, -2.117582e-22)
      231: (-3.890236e-05, 7.492957e-06, -1.058791e-22)
      232: (-3.923493e-05, 7.751448e-06, -2.117582e-22)
      233: (-3.952554e-05, 7.942869e-06, 0.0)
      234: (-3.954729e-05, 7.977973e-06, 0.0)
      235: (-3.952359e-05, 7.95218e-06, 0.0)
      236: (-3.922356e-05, 7.80088e-06, 2.117582e-22)
      237: (-3.887562e-05, 7.595205e-06, 1.058791e-22)
      238: (-3.824818e-05, 7.295673e-06, 0.0)
      239: (-3.757139e-05, 6.94843e-06, -1.058791e-22)
      240: (-3.661638e-05, 6.539226e-06, 0.0)
      241: (-3.561168e-05, 6.089055e-06, 0.0)
      242: (-3.43345e-05, 5.608557e-06, 0.0)
      243: (-3.300825e-05, 5.093768e-06, 0.0)
      244: (-3.141982e-05, 4.579393e-06, 0.0)
      245: (-2.978401e-05, 4.03717e-06, 0.0)
      246: (-2.790069e-05, 3.524811e-06, 0.0)
      247: (-2.597268e-05, 2.990666e-06, 0.0)
      248: (-2.381607e-05, 2.513819e-06, 0.0)
      249: (-2.161841e-05, 2.020788e-06, 0.0)
      250: (-1.921538e-05, 1.610011e-06, 0.0)
      251: (-1.677584e-05, 1.188026e-06, -2.646978e-23)
      252: (-1.415787e-05, 8.703049e-07, 0.0)
      253: (-1.150876e-05, 5.456303e-07, -2.646978e-23)
      254: (-8.711882e-06, 3.436141e-07, 2.646978e-23)
      255: (-5.889952e-06, 1.380574e-07, 1.323489e-23)
      256: (-2.954137e-06, 6.956135e-08, -1.323489e-23)
    w_abs_max: 0.000296824
    w_rad:
      min: -0.000238143
      max: 0.000242011
      dD: 0.000480154
      at_max: 166
      theta_max_deg: -127.969
    harm:
      a0: 1.13584e-07
      1:
        a: 5.77552e-06
        b: -0.000138909
        amp: 0.000139029
        phase_deg: -87.6191
      2:
        a: 2.5195e-13
        b: 0.000133454
        amp: 0.000133454
        phase_deg: 90
      3:
        a: -2.43867e-12
        b: -1.70519e-12
        amp: 2.9757e-12
        phase_deg: -145.038
      4:
        a: -6.19069e-06
        b: 1.17322e-12
        amp: 6.19069e-06
        phase_deg: 180
      5:
        a: -1.45506e-13
        b: 2.9811e-12
        amp: 2.98465e-12
        phase_deg: 92.7944
      6:
        a: -8.92013e-13
        b: -1.16711e-06
        amp: 1.16711e-06
        phase_deg: -90
      7:
        a: 5.52938e-14
        b: -8.31196e-13
        amp: 8.33033e-13
        phase_deg: -86.1941
      8:
        a: 3.6471e-07
        b: 2.5443e-12
        amp: 3.6471e-07
        phase_deg: 0.000399709
      9:
        a: -8.82059e-13
        b: -1.19615e-12
        amp: 1.4862e-12
        phase_deg: -126.406
      10:
        a: -5.22523e-13
        b: 1.48893e-07
        amp: 1.48893e-07
        phase_deg: 90.0002
      11:
        a: 1.13326e-12
        b: 3.01875e-13
        amp: 1.17278e-12
        phase_deg: 14.916
      12:
        a: -7.16405e-08
        b: 5.33817e-13
        amp: 7.16405e-08
        phase_deg: 180
    applied:
      sum_abs_F: 2.82843
      sum_Mz: 0
      n_loads: 4
    reaction:
      max_abs_RF: 4.9516e-09
      sum_Mz: -2.14767e-07
      leak: 1.75066e-09
      verdict: "ok"
      n_nodes: 2
      mom_balance: -2.14767e-07
      mom_tol: 2.65802e-06
      mom_ok: true
    total_force:
      - 6.88112e-10
      - 2.6533e-09
      - 9.71707e-10
header:
  E: 210000
  I: 5681.44
  M1: 26.6915
  N: 256
  Rc: 93.975
  case: "K-free"
  config: "PTK-032-R7X20-22M6P2-6E6851"
  h: 3.01
  j: 0
  n_el: 128
  rows: 4
  tags:
    - "j_W"
    - "j_M"
  two_point_expect: 0.00010349
  w1: 6.28621e-05
  w_ring: 0.090371
  width: 2500
compare:
  2:
    a2:
      ref: 4.92036e-05
      got: 0.000133454
      ratio: 2.71228
    a2_comp: 2.5195e-13
    b2_comp: 0.000133454
    sign: "+"
    dD:
      ref: 0.00010349
      got: 0.000283373
      ratio: 2.73817
      nodes:
        - 33
        - 161
    ok: false
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/S6/result-K-pack.yaml
<!-- sha256 e68642e29c5d2b4f81fc6b44c45bd21817a9f7d441619f4ccbd172f0c15dd2a8 | 29810 байт | 730 строк -->
```yaml
case: "K-pack"
steps:
  - index: 1
    t: 1
    name: "load"
    u:
      1: (-3.231174e-27, 8.271806e-25, 2.067952e-25)
      2: (-1.8579e-08, 9.482674e-09, -2.067952e-25)
      3: (-3.275918e-08, 1.848765e-08, 0.0)
      4: (-2.153072e-08, 2.942443e-08, 0.0)
      5: (-5.25796e-09, 4.038239e-08, 0.0)
      6: (3.6651e-08, 5.577746e-08, 0.0)
      7: (8.308089e-08, 7.161939e-08, 0.0)
      8: (1.489722e-07, 9.346499e-08, 0.0)
      9: (2.176988e-07, 1.158811e-07, -5.169879e-26)
      10: (2.951374e-07, 1.429993e-07, 0.0)
      11: (3.746658e-07, 1.707732e-07, 1.033976e-25)
      12: (4.654193e-07, 2.059382e-07, 0.0)
      13: (5.584635e-07, 2.42049e-07, 0.0)
      14: (6.608297e-07, 2.862018e-07, 0.0)
      15: (7.645939e-07, 3.312426e-07, 0.0)
      16: (8.69882e-07, 3.825622e-07, 6.462349e-27)
      17: (9.746385e-07, 4.341473e-07, 0.0)
      18: (1.069566e-06, 4.864028e-07, -2.584939e-26)
      19: (1.163223e-06, 5.385074e-07, 0.0)
      20: (1.250174e-06, 5.93002e-07, 5.169879e-26)
      21: (1.336245e-06, 6.474252e-07, 0.0)
      22: (1.415038e-06, 7.033165e-07, 0.0)
      23: (1.492358e-06, 7.586929e-07, 0.0)
      24: (1.556586e-06, 8.112553e-07, 1.033976e-25)
      25: (1.617857e-06, 8.621366e-07, 0.0)
      26: (1.657627e-06, 9.01694e-07, 0.0)
      27: (1.694214e-06, 9.389571e-07, -1.033976e-25)
      28: (1.714771e-06, 9.674212e-07, 0.0)
      29: (1.733036e-06, 9.938297e-07, 0.0)
      30: (1.737599e-06, 1.011055e-06, 0.0)
      31: (1.73987e-06, 1.025827e-06, -1.033976e-25)
      32: (1.726121e-06, 1.027054e-06, 0.0)
      33: (1.709319e-06, 1.024608e-06, 1.033976e-25)
      34: (1.672287e-06, 9.999289e-07, 0.0)
      35: (1.632559e-06, 9.712395e-07, 0.0)
      36: (1.579927e-06, 9.258157e-07, -2.067952e-25)
      37: (1.525868e-06, 8.771958e-07, -1.033976e-25)
      38: (1.463434e-06, 8.142123e-07, -2.067952e-25)
      39: (1.400037e-06, 7.481019e-07, 0.0)
      40: (1.328661e-06, 6.654773e-07, 2.067952e-25)
      41: (1.25612e-06, 5.788923e-07, -5.169879e-26)
      42: (1.174611e-06, 4.692357e-07, 0.0)
      43: (1.092569e-06, 3.558728e-07, 5.169879e-26)
      44: (1.008477e-06, 2.288447e-07, 0.0)
      45: (9.250549e-07, 9.965558e-08, 0.0)
      46: (8.440229e-07, -3.730493e-08, 5.169879e-26)
      47: (7.641518e-07, -1.757468e-07, 0.0)
      48: (6.875707e-07, -3.21213e-07, -2.584939e-26)
      49: (6.121003e-07, -4.684904e-07, 0.0)
      50: (5.399151e-07, -6.266803e-07, 6.462349e-27)
      51: (4.692669e-07, -7.859109e-07, 1.29247e-26)
      52: (4.057604e-07, -9.44031e-07, 0.0)
      53: (3.444382e-07, -1.101196e-06, 0.0)
      54: (2.92157e-07, -1.249343e-06, 0.0)
      55: (2.421484e-07, -1.395549e-06, -5.169879e-26)
      56: (2.00477e-07, -1.530671e-06, -1.033976e-25)
      57: (1.608019e-07, -1.663982e-06, -5.169879e-26)
      58: (1.286041e-07, -1.789135e-06, 0.0)
      59: (9.832458e-08, -1.911703e-06, 0.0)
      60: (7.497553e-08, -2.01505e-06, -2.067952e-25)
      61: (5.343319e-08, -2.114055e-06, 1.033976e-25)
      62: (3.73653e-08, -2.187528e-06, 0.0)
      63: (2.268858e-08, -2.256044e-06, 0.0)
      64: (1.089775e-08, -2.2991e-06, -2.067952e-25)
      65: (-8.271806e-25, -2.337773e-06, 1.033976e-25)
      66: (-9.48261e-09, -2.356355e-06, 2.067952e-25)
      67: (-1.848749e-08, -2.370539e-06, -1.033976e-25)
      68: (-2.9424e-08, -2.359314e-06, 0.0)
      69: (-4.038164e-08, -2.343046e-06, -1.033976e-25)
      70: (-5.577619e-08, -2.301141e-06, 0.0)
      71: (-7.161754e-08, -2.254716e-06, 0.0)
      72: (-9.346232e-08, -2.188829e-06, -1.033976e-25)
      73: (-1.158776e-07, -2.120108e-06, 0.0)
      74: (-1.429946e-07, -2.042674e-06, 1.033976e-25)
      75: (-1.707673e-07, -1.963151e-06, 0.0)
      76: (-2.059308e-07, -1.872403e-06, -1.033976e-25)
      77: (-2.420402e-07, -1.779364e-06, 0.0)
      78: (-2.861912e-07, -1.677004e-06, 0.0)
      79: (-3.3123e-07, -1.573245e-06, -1.29247e-26)
      80: (-3.825476e-07, -1.467962e-06, 6.462349e-27)
      81: (-4.341305e-07, -1.363211e-06, 0.0)
      82: (-4.863836e-07, -1.268289e-06, 0.0)
      83: (-5.384858e-07, -1.174638e-06, -2.584939e-26)
      84: (-5.929778e-07, -1.087692e-06, 0.0)
      85: (-6.473983e-07, -1.001626e-06, 0.0)
      86: (-7.032867e-07, -9.228384e-07, 1.033976e-25)
      87: (-7.586603e-07, -8.455234e-07, -5.169879e-26)
      88: (-8.112196e-07, -7.813004e-07, 1.033976e-25)
      89: (-8.620979e-07, -7.200343e-07, 0.0)
      90: (-9.016522e-07, -6.802684e-07, 0.0)
      91: (-9.389121e-07, -6.436864e-07, 0.0)
      92: (-9.67373e-07, -6.23133e-07, 0.0)
      93: (-9.937783e-07, -6.048723e-07, 1.033976e-25)
      94: (-1.011001e-06, -6.003133e-07, 0.0)
      95: (-1.025769e-06, -5.980454e-07, -1.033976e-25)
      96: (-1.026993e-06, -6.117981e-07, 0.0)
      97: (-1.024544e-06, -6.286035e-07, 0.0)
      98: (-9.99862e-07, -6.656386e-07, 0.0)
      99: (-9.711696e-07, -7.053692e-07, 0.0)
      100: (-9.257429e-07, -7.580036e-07, -2.067952e-25)
      101: (-8.771202e-07, -8.120644e-07, -1.033976e-25)
      102: (-8.141341e-07, -8.745004e-07, 0.0)
      103: (-7.480212e-07, -9.378999e-07, 0.0)
      104: (-6.653943e-07, -1.009277e-06, 0.0)
      105: (-5.788071e-07, -1.08182e-06, 0.0)
      106: (-4.691484e-07, -1.16333e-06, 0.0)
      107: (-3.557836e-07, -1.245374e-06, 0.0)
      108: (-2.28754e-07, -1.329466e-06, 0.0)
      109: (-9.956326e-08, -1.412889e-06, 0.0)
      110: (3.739844e-08, -1.493922e-06, -5.169879e-26)
      111: (1.758414e-07, -1.573794e-06, -2.584939e-26)
      112: (3.213084e-07, -1.650375e-06, 2.584939e-26)
      113: (4.685864e-07, -1.725846e-06, 0.0)
      114: (6.267767e-07, -1.798031e-06, 0.0)
      115: (7.860075e-07, -1.868679e-06, 0.0)
      116: (9.441274e-07, -1.932186e-06, 5.169879e-26)
      117: (1.101292e-06, -1.993508e-06, 0.0)
      118: (1.249439e-06, -2.045789e-06, 0.0)
      119: (1.395644e-06, -2.095798e-06, -5.169879e-26)
      120: (1.530764e-06, -2.137469e-06, 1.033976e-25)
      121: (1.664074e-06, -2.177143e-06, 0.0)
      122: (1.789225e-06, -2.209341e-06, 1.033976e-25)
      123: (1.911792e-06, -2.23962e-06, 5.169879e-26)
      124: (2.015137e-06, -2.262969e-06, 0.0)
      125: (2.11414e-06, -2.284511e-06, 0.0)
      126: (2.187611e-06, -2.300579e-06, 2.067952e-25)
      127: (2.256124e-06, -2.315255e-06, -1.033976e-25)
      128: (2.299177e-06, -2.327046e-06, 0.0)
      129: (2.337847e-06, -2.337944e-06, 0.0)
      130: (2.356426e-06, -2.347427e-06, 0.0)
      131: (2.370607e-06, -2.356431e-06, 1.033976e-25)
      132: (2.359379e-06, -2.367368e-06, 0.0)
      133: (2.343107e-06, -2.378326e-06, 1.033976e-25)
      134: (2.301199e-06, -2.393721e-06, 0.0)
      135: (2.25477e-06, -2.409563e-06, 0.0)
      136: (2.188879e-06, -2.431408e-06, -1.033976e-25)
      137: (2.120154e-06, -2.453824e-06, 0.0)
      138: (2.042717e-06, -2.480942e-06, 1.033976e-25)
      139: (1.963189e-06, -2.508716e-06, -5.169879e-26)
      140: (1.872437e-06, -2.54388e-06, 0.0)
      141: (1.779395e-06, -2.579991e-06, 0.0)
      142: (1.67703e-06, -2.624143e-06, 5.169879e-26)
      143: (1.573267e-06, -2.669183e-06, 0.0)
      144: (1.467981e-06, -2.720502e-06, 0.0)
      145: (1.363226e-06, -2.772087e-06, 0.0)
      146: (1.268299e-06, -2.824342e-06, -2.584939e-26)
      147: (1.174644e-06, -2.876446e-06, 0.0)
      148: (1.087695e-06, -2.93094e-06, 0.0)
      149: (1.001625e-06, -2.985362e-06, -5.169879e-26)
      150: (9.228338e-07, -3.041252e-06, 0.0)
      151: (8.455152e-07, -3.096628e-06, 5.169879e-26)
      152: (7.812887e-07, -3.14919e-06, -1.033976e-25)
      153: (7.200191e-07, -3.20007e-06, 0.0)
      154: (6.8025e-07, -3.239627e-06, 0.0)
      155: (6.436647e-07, -3.276889e-06, 0.0)
      156: (6.231082e-07, -3.305352e-06, 0.0)
      157: (6.048445e-07, -3.33176e-06, 0.0)
      158: (6.002828e-07, -3.348985e-06, 2.067952e-25)
      159: (5.98012e-07, -3.363755e-06, 1.033976e-25)
      160: (6.117623e-07, -3.364982e-06, 0.0)
      161: (6.285651e-07, -3.362535e-06, -1.033976e-25)
      162: (6.655979e-07, -3.337855e-06, 0.0)
      163: (7.053263e-07, -3.309165e-06, 0.0)
      164: (7.579587e-07, -3.263741e-06, 0.0)
      165: (8.120175e-07, -3.215121e-06, 0.0)
      166: (8.744517e-07, -3.152137e-06, 0.0)
      167: (9.378496e-07, -3.086026e-06, 1.033976e-25)
      168: (1.009226e-06, -3.003401e-06, 2.067952e-25)
      169: (1.081767e-06, -2.916816e-06, 0.0)
      170: (1.163276e-06, -2.807159e-06, -1.033976e-25)
      171: (1.245318e-06, -2.693796e-06, 1.550964e-25)
      172: (1.32941e-06, -2.566768e-06, 0.0)
      173: (1.412832e-06, -2.437579e-06, 0.0)
      174: (1.493864e-06, -2.300619e-06, 0.0)
      175: (1.573735e-06, -2.162177e-06, 0.0)
      176: (1.650316e-06, -2.016712e-06, 0.0)
      177: (1.725786e-06, -1.869435e-06, 0.0)
      178: (1.797971e-06, -1.711246e-06, -6.462349e-27)
      179: (1.868619e-06, -1.552016e-06, 1.29247e-26)
      180: (1.932125e-06, -1.393896e-06, 0.0)
      181: (1.993447e-06, -1.236733e-06, -2.584939e-26)
      182: (2.045728e-06, -1.088586e-06, 0.0)
      183: (2.095736e-06, -9.42381e-07, 0.0)
      184: (2.137407e-06, -8.072609e-07, 1.033976e-25)
      185: (2.177082e-06, -6.739509e-07, -5.169879e-26)
      186: (2.20928e-06, -5.487992e-07, 1.033976e-25)
      187: (2.239559e-06, -4.262318e-07, -5.169879e-26)
      188: (2.262908e-06, -3.228869e-07, 0.0)
      189: (2.28445e-06, -2.238827e-07, 1.033976e-25)
      190: (2.300518e-06, -1.50411e-07, 0.0)
      191: (2.315194e-06, -8.189689e-08, 0.0)
      192: (2.326985e-06, -3.884202e-08, 0.0)
      193: (2.337883e-06, -1.709205e-10, 2.067952e-25)
      194: (2.347366e-06, 1.840989e-08, -2.067952e-25)
      195: (2.356371e-06, 3.259201e-08, 0.0)
      196: (2.367307e-06, 2.136604e-08, 0.0)
      197: (2.378265e-06, 5.09587e-09, -1.033976e-25)
      198: (2.39366e-06, -3.681001e-08, -2.067952e-25)
      199: (2.409501e-06, -8.323672e-08, 0.0)
      200: (2.431346e-06, -1.491244e-07, 0.0)
      201: (2.453762e-06, -2.178473e-07, 0.0)
      202: (2.480879e-06, -2.95282e-07, 1.033976e-25)
      203: (2.508652e-06, -3.748062e-07, 5.169879e-26)
      204: (2.543816e-06, -4.655554e-07, 0.0)
      205: (2.579925e-06, -5.585951e-07, 2.584939e-26)
      206: (2.624077e-06, -6.609566e-07, 5.169879e-26)
      207: (2.669116e-06, -7.647162e-07, 0.0)
      208: (2.720433e-06, -8.699995e-07, 1.29247e-26)
      209: (2.772017e-06, -9.74751e-07, 0.0)
      210: (2.82427e-06, -1.069674e-06, 0.0)
      211: (2.876372e-06, -1.163326e-06, 2.584939e-26)
      212: (2.930864e-06, -1.250271e-06, 0.0)
      213: (2.985285e-06, -1.336338e-06, 5.169879e-26)
      214: (3.041174e-06, -1.415126e-06, -1.033976e-25)
      215: (3.096547e-06, -1.492441e-06, -5.169879e-26)
      216: (3.149107e-06, -1.556664e-06, -1.033976e-25)
      217: (3.199985e-06, -1.61793e-06, -5.169879e-26)
      218: (3.239539e-06, -1.657695e-06, 0.0)
      219: (3.276799e-06, -1.694277e-06, 1.033976e-25)
      220: (3.305259e-06, -1.71483e-06, 2.067952e-25)
      221: (3.331664e-06, -1.733091e-06, 0.0)
      222: (3.348886e-06, -1.737649e-06, 0.0)
      223: (3.363654e-06, -1.739916e-06, 0.0)
      224: (3.364877e-06, -1.726163e-06, 0.0)
      225: (3.362428e-06, -1.709357e-06, 0.0)
      226: (3.337745e-06, -1.672321e-06, 0.0)
      227: (3.309052e-06, -1.63259e-06, 0.0)
      228: (3.263624e-06, -1.579955e-06, 0.0)
      229: (3.215001e-06, -1.525893e-06, 0.0)
      230: (3.152013e-06, -1.463456e-06, -2.067952e-25)
      231: (3.085899e-06, -1.400056e-06, 1.033976e-25)
      232: (3.003271e-06, -1.328678e-06, 0.0)
      233: (2.916683e-06, -1.256134e-06, -5.169879e-26)
      234: (2.807023e-06, -1.174623e-06, 0.0)
      235: (2.693657e-06, -1.092579e-06, -5.169879e-26)
      236: (2.566626e-06, -1.008485e-06, 0.0)
      237: (2.437434e-06, -9.250615e-07, 0.0)
      238: (2.30047e-06, -8.440281e-07, 0.0)
      239: (2.162026e-06, -7.641557e-07, 0.0)
      240: (2.016557e-06, -6.875735e-07, 0.0)
      241: (1.869278e-06, -6.121022e-07, 0.0)
      242: (1.711086e-06, -5.399163e-07, -1.29247e-26)
      243: (1.551854e-06, -4.692674e-07, 0.0)
      244: (1.393732e-06, -4.057604e-07, 5.169879e-26)
      245: (1.236566e-06, -3.444379e-07, 2.584939e-26)
      246: (1.088418e-06, -2.921564e-07, 0.0)
      247: (9.422113e-07, -2.421476e-07, 5.169879e-26)
      248: (8.070898e-07, -2.004762e-07, -1.033976e-25)
      249: (6.737786e-07, -1.60801e-07, 5.169879e-26)
      250: (5.486261e-07, -1.286033e-07, 0.0)
      251: (4.260581e-07, -9.83239e-08, -5.169879e-26)
      252: (3.227129e-07, -7.497499e-08, -2.067952e-25)
      253: (2.237086e-07, -5.34328e-08, 0.0)
      254: (1.502372e-07, -3.736504e-08, 0.0)
      255: (8.172368e-08, -2.268846e-08, -1.033976e-25)
      256: (3.866989e-08, -1.08977e-08, 0.0)
    w_abs_max: 3.78701e-06
    w_rad:
      min: -2.36701e-06
      max: 3.58629e-06
      dD: 5.9533e-06
      at_max: 225
      theta_max_deg: -45
    harm:
      a0: 4.02224e-07
      1:
        a: 1.16894e-06
        b: -1.16897e-06
        amp: 1.65315e-06
        phase_deg: -45.0008
      2:
        a: -6.06717e-11
        b: 3.03379e-11
        amp: 6.78339e-11
        phase_deg: 153.433
      3:
        a: -1.23779e-11
        b: 1.76832e-14
        amp: 1.23779e-11
        phase_deg: 179.918
      4:
        a: -1.5442e-06
        b: 5.0845e-12
        amp: 1.5442e-06
        phase_deg: 180
      5:
        a: -8.5178e-13
        b: -8.6327e-15
        amp: 8.51824e-13
        phase_deg: -179.419
      6:
        a: -5.34159e-13
        b: 5.38242e-14
        amp: 5.36863e-13
        phase_deg: 174.246
      7:
        a: -2.96004e-13
        b: -2.00823e-15
        amp: 2.9601e-13
        phase_deg: -179.611
      8:
        a: -2.53363e-08
        b: -2.08983e-13
        amp: 2.53363e-08
        phase_deg: -180
      9:
        a: -1.05693e-13
        b: 2.81517e-14
        amp: 1.09378e-13
        phase_deg: 165.085
      10:
        a: -4.64623e-14
        b: 2.20936e-14
        amp: 5.14477e-14
        phase_deg: 154.568
      11:
        a: -5.17145e-14
        b: 2.20882e-14
        amp: 5.62341e-14
        phase_deg: 156.872
      12:
        a: -2.89286e-09
        b: -1.219e-13
        amp: 2.89286e-09
        phase_deg: -179.998
    applied:
      sum_abs_F: 53.2614
      sum_Mz: 0.000330059
      n_loads: 512
    reaction:
      max_abs_RF: 0.778537
      sum_Mz: 64.9962
      leak: 0.0146173
      verdict: "returned"
      n_nodes: 2
      mom_balance: 64.9965
      mom_tol: 5.00524e-05
      mom_ok: false
    total_force:
      - 0.351701
      - 1.04334
      - 1.17622e-10
  - index: 2
    t: 2
    name: "two-point"
    u:
      1: (1.615587e-27, 0.0, 0.0)
      2: (7.866796e-07, 2.025095e-08, -4.135903e-25)
      3: (1.576136e-06, 4.023686e-08, 0.0)
      4: (2.374724e-06, 9.998612e-08, 1.654361e-24)
      5: (3.174194e-06, 1.595561e-07, 1.654361e-24)
      6: (3.972058e-06, 2.587576e-07, 0.0)
      7: (4.768841e-06, 3.575744e-07, -1.654361e-24)
      8: (5.552963e-06, 4.944405e-07, -3.308722e-24)
      9: (6.334008e-06, 6.304128e-07, 0.0)
      10: (7.09121e-06, 8.013023e-07, 0.0)
      11: (7.843344e-06, 9.704772e-07, -3.308722e-24)
      12: (8.560408e-06, 1.169885e-06, -6.617445e-24)
      13: (9.270455e-06, 1.36644e-06, 0.0)
      14: (9.934439e-06, 1.586942e-06, -6.617445e-24)
      15: (1.058954e-05, 1.803137e-06, 3.308722e-24)
      16: (1.118791e-05, 2.035337e-06, 0.0)
      17: (1.177565e-05, 2.261462e-06, 0.0)
      18: (1.229651e-05, 2.494053e-06, 0.0)
      19: (1.280515e-05, 2.718493e-06, 0.0)
      20: (1.32375e-05, 2.938217e-06, 0.0)
      21: (1.365621e-05, 3.147425e-06, -6.617445e-24)
      22: (1.39901e-05, 3.339173e-06, 0.0)
      23: (1.43092e-05, 3.517768e-06, -6.617445e-24)
      24: (1.453602e-05, 3.664586e-06, 0.0)
      25: (1.474715e-05, 3.795353e-06, 0.0)
      26: (1.48598e-05, 3.878605e-06, 0.0)
      27: (1.495617e-05, 3.94268e-06, 6.617445e-24)
      28: (1.49493e-05, 3.942095e-06, 1.323489e-23)
      29: (1.492588e-05, 3.918984e-06, 6.617445e-24)
      30: (1.479605e-05, 3.81277e-06, -1.323489e-23)
      31: (1.464974e-05, 3.680545e-06, 6.617445e-24)
      32: (1.439568e-05, 3.445643e-06, -1.323489e-23)
      33: (1.412561e-05, 3.1811e-06, -6.617445e-24)
      34: (1.37497e-05, 2.79476e-06, 1.323489e-23)
      35: (1.336041e-05, 2.376913e-06, 0.0)
      36: (1.288514e-05, 1.836167e-06, -1.323489e-23)
      37: (1.240088e-05, 1.264262e-06, -6.617445e-24)
      38: (1.185093e-05, 5.716788e-07, 0.0)
      39: (1.129623e-05, -1.513382e-07, 0.0)
      40: (1.069492e-05, -9.909502e-07, 0.0)
      41: (1.00928e-05, -1.859852e-06, 0.0)
      42: (9.461943e-06, -2.839708e-06, 1.323489e-23)
      43: (8.834036e-06, -3.847309e-06, 0.0)
      44: (8.193638e-06, -4.958754e-06, 0.0)
      45: (7.559649e-06, -6.096092e-06, 6.617445e-24)
      46: (6.928083e-06, -7.328867e-06, 0.0)
      47: (6.30612e-06, -8.585375e-06, 6.617445e-24)
      48: (5.699759e-06, -9.927795e-06, 0.0)
      49: (5.105845e-06, -1.129159e-05, 0.0)
      50: (4.539192e-06, -1.273088e-05, -6.617445e-24)
      51: (3.98746e-06, -1.418889e-05, 0.0)
      52: (3.472925e-06, -1.571121e-05, 0.0)
      53: (2.975436e-06, -1.724945e-05, -3.308722e-24)
      54: (2.523446e-06, -1.884032e-05, 6.617445e-24)
      55: (2.090313e-06, -2.044417e-05, -3.308722e-24)
      56: (1.709243e-06, -2.208862e-05, 6.617445e-24)
      57: (1.348407e-06, -2.374303e-05, 0.0)
      58: (1.044557e-06, -2.542569e-05, -3.308722e-24)
      59: (7.620004e-07, -2.711525e-05, 0.0)
      60: (5.397603e-07, -2.882081e-05, 0.0)
      61: (3.394821e-07, -3.053017e-05, 0.0)
      62: (2.012219e-07, -3.224336e-05, 1.654361e-24)
      63: (8.52482e-08, -3.395732e-05, 0.0)
      64: (3.150378e-08, -3.566326e-05, 0.0)
      65: (-5.293956e-23, -3.736697e-05, 1.033976e-25)
      66: (2.952605e-08, -3.905129e-05, -8.271806e-25)
      67: (8.09313e-08, -4.073048e-05, 8.271806e-25)
      68: (1.907954e-07, -4.237953e-05, 0.0)
      69: (3.218807e-07, -4.402068e-05, -1.654361e-24)
      70: (5.076406e-07, -4.56216e-05, -3.308722e-24)
      71: (7.136511e-07, -4.721206e-05, -1.654361e-24)
      72: (9.694526e-07, -4.875305e-05, -3.308722e-24)
      73: (1.244285e-06, -5.028116e-05, 0.0)
      74: (1.562983e-06, -5.175154e-05, -6.617445e-24)
      75: (1.899233e-06, -5.320686e-05, 0.0)
      76: (2.272596e-06, -5.459714e-05, 0.0)
      77: (2.661875e-06, -5.597038e-05, 3.308722e-24)
      78: (3.080811e-06, -5.727249e-05, 6.617445e-24)
      79: (3.513794e-06, -5.855583e-05, 0.0)
      80: (3.968353e-06, -5.976305e-05, -6.617445e-24)
      81: (4.434998e-06, -6.095005e-05, -3.308722e-24)
      82: (4.914745e-06, -6.20571e-05, -1.323489e-23)
      83: (5.404518e-06, -6.314271e-05, 0.0)
      84: (5.898596e-06, -6.414577e-05, 0.0)
      85: (6.400544e-06, -6.512655e-05, 0.0)
      86: (6.897961e-06, -6.602336e-05, 0.0)
      87: (7.401035e-06, -6.689728e-05, -6.617445e-24)
      88: (7.890641e-06, -6.768702e-05, 1.323489e-23)
      89: (8.383726e-06, -6.845354e-05, 0.0)
      90: (8.854703e-06, -6.913688e-05, 0.0)
      91: (9.326989e-06, -6.979694e-05, 6.617445e-24)
      92: (9.768691e-06, -7.037594e-05, 1.323489e-23)
      93: (1.020965e-05, -7.093189e-05, 0.0)
      94: (1.061209e-05, -7.140993e-05, 0.0)
      95: (1.101177e-05, -7.186544e-05, 0.0)
      96: (1.136551e-05, -7.224722e-05, 0.0)
      97: (1.171462e-05, -7.260716e-05, -6.617445e-24)
      98: (1.201108e-05, -7.289851e-05, 0.0)
      99: (1.230121e-05, -7.316896e-05, 0.0)
      100: (1.253276e-05, -7.337678e-05, -1.323489e-23)
      101: (1.275645e-05, -7.356482e-05, 6.617445e-24)
      102: (1.29165e-05, -7.369691e-05, 0.0)
      103: (1.306739e-05, -7.38105e-05, 6.617445e-24)
      104: (1.315057e-05, -7.387544e-05, 0.0)
      105: (1.322348e-05, -7.392333e-05, 0.0)
      106: (1.322569e-05, -7.393034e-05, -1.323489e-23)
      107: (1.321673e-05, -7.392182e-05, 0.0)
      108: (1.313516e-05, -7.388055e-05, 0.0)
      109: (1.30418e-05, -7.382538e-05, 6.617445e-24)
      110: (1.287508e-05, -7.374579e-05, 0.0)
      111: (1.269618e-05, -7.365395e-05, 0.0)
      112: (1.244435e-05, -7.35461e-05, 0.0)
      113: (1.218023e-05, -7.342767e-05, 0.0)
      114: (1.184479e-05, -7.330155e-05, 0.0)
      115: (1.14972e-05, -7.316653e-05, -3.308722e-24)
      116: (1.108109e-05, -7.303188e-05, -6.617445e-24)
      117: (1.065324e-05, -7.288994e-05, -3.308722e-24)
      118: (1.016082e-05, -7.275609e-05, 0.0)
      119: (9.657318e-06, -7.261645e-05, -3.308722e-24)
      120: (9.094321e-06, -7.24921e-05, 0.0)
      121: (8.521137e-06, -7.236335e-05, 0.0)
      122: (7.894652e-06, -7.225639e-05, -3.308722e-24)
      123: (7.2591e-06, -7.214628e-05, -1.654361e-24)
      124: (6.577416e-06, -7.206369e-05, 3.308722e-24)
      125: (5.887988e-06, -7.197901e-05, 1.654361e-24)
      126: (5.160554e-06, -7.192662e-05, 0.0)
      127: (4.426884e-06, -7.187298e-05, -8.271806e-25)
      128: (3.664165e-06, -7.185533e-05, -8.271806e-25)
      129: (2.896875e-06, -7.183706e-05, 0.0)
      130: (2.110195e-06, -7.185731e-05, 4.135903e-25)
      131: (1.320739e-06, -7.187729e-05, 4.135903e-25)
      132: (5.221506e-07, -7.193704e-05, 0.0)
      133: (-2.773193e-07, -7.199661e-05, 0.0)
      134: (-1.075184e-06, -7.209581e-05, 0.0)
      135: (-1.871966e-06, -7.219463e-05, 1.654361e-24)
      136: (-2.656088e-06, -7.23315e-05, 0.0)
      137: (-3.437133e-06, -7.246747e-05, -3.308722e-24)
      138: (-4.194335e-06, -7.263836e-05, 6.617445e-24)
      139: (-4.94647e-06, -7.280753e-05, 0.0)
      140: (-5.663533e-06, -7.300694e-05, 0.0)
      141: (-6.37358e-06, -7.32035e-05, 0.0)
      142: (-7.037564e-06, -7.3424e-05, 0.0)
      143: (-7.692661e-06, -7.364019e-05, 0.0)
      144: (-8.291037e-06, -7.387239e-05, 6.617445e-24)
      145: (-8.878774e-06, -7.409852e-05, 3.308722e-24)
      146: (-9.399639e-06, -7.433111e-05, 0.0)
      147: (-9.908275e-06, -7.455555e-05, 0.0)
      148: (-1.034062e-05, -7.477527e-05, -2.646978e-23)
      149: (-1.075934e-05, -7.498448e-05, 0.0)
      150: (-1.109323e-05, -7.517623e-05, 0.0)
      151: (-1.141232e-05, -7.535482e-05, 0.0)
      152: (-1.163915e-05, -7.550164e-05, 0.0)
      153: (-1.185027e-05, -7.563241e-05, -6.617445e-24)
      154: (-1.196293e-05, -7.571566e-05, 0.0)
      155: (-1.205929e-05, -7.577974e-05, 6.617445e-24)
      156: (-1.205243e-05, -7.577915e-05, 0.0)
      157: (-1.2029e-05, -7.575604e-05, -6.617445e-24)
      158: (-1.189918e-05, -7.564983e-05, 0.0)
      159: (-1.175286e-05, -7.55176e-05, 0.0)
      160: (-1.14988e-05, -7.52827e-05, 0.0)
      161: (-1.122874e-05, -7.501816e-05, 0.0)
      162: (-1.085283e-05, -7.463182e-05, -1.323489e-23)
      163: (-1.046353e-05, -7.421397e-05, -6.617445e-24)
      164: (-9.988264e-06, -7.367322e-05, 0.0)
      165: (-9.504003e-06, -7.310132e-05, -6.617445e-24)
      166: (-8.954054e-06, -7.240873e-05, 0.0)
      167: (-8.399354e-06, -7.168572e-05, -6.617445e-24)
      168: (-7.798045e-06, -7.084611e-05, -1.323489e-23)
      169: (-7.19593e-06, -6.99772e-05, 0.0)
      170: (-6.565068e-06, -6.899735e-05, 1.323489e-23)
      171: (-5.937161e-06, -6.798975e-05, -6.617445e-24)
      172: (-5.296763e-06, -6.68783e-05, 0.0)
      173: (-4.662775e-06, -6.574096e-05, -6.617445e-24)
      174: (-4.031208e-06, -6.450819e-05, -1.323489e-23)
      175: (-3.409245e-06, -6.325168e-05, 6.617445e-24)
      176: (-2.802884e-06, -6.190926e-05, -1.323489e-23)
      177: (-2.20897e-06, -6.054547e-05, 0.0)
      178: (-1.642318e-06, -5.910617e-05, -6.617445e-24)
      179: (-1.090585e-06, -5.764817e-05, 0.0)
      180: (-5.760501e-07, -5.612585e-05, 6.617445e-24)
      181: (-7.856131e-08, -5.45876e-05, -3.308722e-24)
      182: (3.734287e-07, -5.299673e-05, 6.617445e-24)
      183: (8.065616e-07, -5.139288e-05, 3.308722e-24)
      184: (1.187632e-06, -4.974843e-05, 6.617445e-24)
      185: (1.548468e-06, -4.809403e-05, 0.0)
      186: (1.852318e-06, -4.641136e-05, 0.0)
      187: (2.134874e-06, -4.472181e-05, 1.654361e-24)
      188: (2.357114e-06, -4.301625e-05, 0.0)
      189: (2.557393e-06, -4.130689e-05, 0.0)
      190: (2.695653e-06, -3.95937e-05, -1.654361e-24)
      191: (2.811627e-06, -3.787973e-05, 0.0)
      192: (2.865371e-06, -3.61738e-05, 0.0)
      193: (2.896875e-06, -3.447009e-05, 0.0)
      194: (2.867349e-06, -3.278577e-05, 0.0)
      195: (2.815943e-06, -3.110657e-05, 0.0)
      196: (2.706079e-06, -2.945753e-05, 0.0)
      197: (2.574994e-06, -2.781637e-05, 0.0)
      198: (2.389234e-06, -2.621545e-05, -3.308722e-24)
      199: (2.183224e-06, -2.462499e-05, -1.654361e-24)
      200: (1.927422e-06, -2.3084e-05, -3.308722e-24)
      201: (1.65259e-06, -2.15559e-05, 9.926167e-24)
      202: (1.333892e-06, -2.008551e-05, 6.617445e-24)
      203: (9.976419e-07, -1.86302e-05, 0.0)
      204: (6.242789e-07, -1.723991e-05, -6.617445e-24)
      205: (2.349995e-07, -1.586667e-05, 0.0)
      206: (-1.839358e-07, -1.456456e-05, 0.0)
      207: (-6.169196e-07, -1.328122e-05, 0.0)
      208: (-1.071478e-06, -1.207401e-05, 6.617445e-24)
      209: (-1.538123e-06, -1.0887e-05, 0.0)
      210: (-2.017871e-06, -9.779961e-06, -1.323489e-23)
      211: (-2.507643e-06, -8.694342e-06, -6.617445e-24)
      212: (-3.001721e-06, -7.691284e-06, 1.323489e-23)
      213: (-3.503669e-06, -6.710502e-06, -6.617445e-24)
      214: (-4.001087e-06, -5.813695e-06, 0.0)
      215: (-4.50416e-06, -4.939781e-06, 0.0)
      216: (-4.993766e-06, -4.15004e-06, 1.323489e-23)
      217: (-5.486851e-06, -3.383515e-06, -6.617445e-24)
      218: (-5.957828e-06, -2.700176e-06, 1.323489e-23)
      219: (-6.430114e-06, -2.04012e-06, 0.0)
      220: (-6.871817e-06, -1.46112e-06, 0.0)
      221: (-7.312779e-06, -9.051702e-07, -6.617445e-24)
      222: (-7.715217e-06, -4.271237e-07, 0.0)
      223: (-8.114891e-06, 2.83819e-08, 6.617445e-24)
      224: (-8.468634e-06, 4.101611e-07, 0.0)
      225: (-8.817743e-06, 7.701026e-07, 0.0)
      226: (-9.114203e-06, 1.061451e-06, 0.0)
      227: (-9.404334e-06, 1.331903e-06, 6.617445e-24)
      228: (-9.635887e-06, 1.539722e-06, 0.0)
      229: (-9.859572e-06, 1.72776e-06, 6.617445e-24)
      230: (-1.001963e-05, 1.859857e-06, 0.0)
      231: (-1.017051e-05, 1.973441e-06, 0.0)
      232: (-1.02537e-05, 2.038388e-06, 0.0)
      233: (-1.032661e-05, 2.086274e-06, 6.617445e-24)
      234: (-1.032881e-05, 2.093284e-06, 0.0)
      235: (-1.031985e-05, 2.084767e-06, 6.617445e-24)
      236: (-1.023829e-05, 2.043496e-06, -1.323489e-23)
      237: (-1.014493e-05, 1.98832e-06, 0.0)
      238: (-9.978205e-06, 1.90873e-06, 0.0)
      239: (-9.799309e-06, 1.816892e-06, -1.323489e-23)
      240: (-9.547473e-06, 1.709039e-06, -1.323489e-23)
      241: (-9.28336e-06, 1.590615e-06, 0.0)
      242: (-8.947913e-06, 1.464498e-06, -6.617445e-24)
      243: (-8.600326e-06, 1.329472e-06, 3.308722e-24)
      244: (-8.18421e-06, 1.194828e-06, 0.0)
      245: (-7.756362e-06, 1.052879e-06, 0.0)
      246: (-7.263943e-06, 9.19035e-07, 0.0)
      247: (-6.760444e-06, 7.793969e-07, 0.0)
      248: (-6.197446e-06, 6.550421e-07, 0.0)
      249: (-5.624263e-06, 5.262902e-07, 9.926167e-24)
      250: (-4.997778e-06, 4.193361e-07, -3.308722e-24)
      251: (-4.362226e-06, 3.09225e-07, -1.654361e-24)
      252: (-3.680541e-06, 2.266378e-07, 0.0)
      253: (-2.991113e-06, 1.419546e-07, 1.654361e-24)
      254: (-2.263679e-06, 8.955961e-08, -1.654361e-24)
      255: (-1.530009e-06, 3.591996e-08, 8.271806e-25)
      256: (-7.672906e-07, 1.827321e-08, 8.271806e-25)
    w_abs_max: 7.67333e-05
    w_rad:
      min: -6.16239e-05
      max: 6.2592e-05
      dD: 0.000124216
      at_max: 166
      theta_max_deg: -127.969
    harm:
      a0: 2.83963e-08
      1:
        a: 1.44844e-06
        b: -3.59185e-05
        amp: 3.59477e-05
        phase_deg: -87.6908
      2:
        a: -6.21829e-15
        b: 3.4548e-05
        amp: 3.4548e-05
        phase_deg: 90
      3:
        a: 5.6155e-14
        b: -3.53719e-13
        amp: 3.58148e-13
        phase_deg: -80.9792
      4:
        a: -1.55228e-06
        b: 3.32794e-14
        amp: 1.55228e-06
        phase_deg: 180
      5:
        a: -2.1918e-13
        b: 1.88683e-13
        amp: 2.89208e-13
        phase_deg: 139.276
      6:
        a: 5.11518e-14
        b: -2.92144e-07
        amp: 2.92144e-07
        phase_deg: -90
      7:
        a: 3.12414e-13
        b: 1.78629e-13
        amp: 3.59876e-13
        phase_deg: 29.7597
      8:
        a: 9.12456e-08
        b: 6.12578e-14
        amp: 9.12456e-08
        phase_deg: 3.84655e-05
      9:
        a: -2.00457e-13
        b: -4.86157e-13
        amp: 5.25863e-13
        phase_deg: -112.408
      10:
        a: 3.43167e-13
        b: 3.72446e-08
        amp: 3.72446e-08
        phase_deg: 89.9995
      11:
        a: -8.60631e-14
        b: 2.77398e-13
        amp: 2.90442e-13
        phase_deg: 107.237
      12:
        a: -1.79159e-08
        b: -1.7531e-13
        amp: 1.79159e-08
        phase_deg: -179.999
    applied:
      sum_abs_F: 2.82843
      sum_Mz: 0
      n_loads: 4
    reaction:
      max_abs_RF: 6.06084e-09
      sum_Mz: -1.68447e-07
      leak: 2.14283e-09
      verdict: "ok"
      n_nodes: 2
      mom_balance: -1.68447e-07
      mom_tol: 2.65802e-06
      mom_ok: true
    total_force:
      - 2.44882e-10
      - 3.34236e-09
      - 2.11707e-10
header:
  E: 210000
  I: 22725.8
  M1: 4.29867
  N: 256
  Rc: 93.975
  case: "K-pack"
  config: "PTK-032-R7X20-22M6P2-6E6851"
  h: 3.01
  j: 0
  n_el: 128
  rows: 4
  tags:
    - "j_W"
    - "j_M"
  two_point_expect: 2.58725e-05
  w1: 4.98088e-07
  w_ring: 0.000716055
  width: 10000
compare:
  2:
    a2:
      ref: 1.23009e-05
      got: 3.4548e-05
      ratio: 2.80857
    a2_comp: -6.21829e-15
    b2_comp: 3.4548e-05
    sign: "+"
    dD:
      ref: 2.58725e-05
      got: 7.32235e-05
      ratio: 2.83017
      nodes:
        - 33
        - 161
    ok: false
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/S6/out/K-free-job.dat
<!-- sha256 ac45c72dfcdd7486e719afa9882bb57d8e8e45611e6c876313b695173e033aaa | 28552 байт | 548 строк -->
```text

                        S T E P       1


                                INCREMENT     1


 displacements (vx,vy,vz) for set NRING and time  0.1000000E+01

         1  5.169879E-26 -1.058791E-22  0.000000E+00
         2 -4.933907E-06 -6.186215E-08  0.000000E+00
         3 -9.754844E-06 -2.153136E-07  0.000000E+00
         4 -1.407165E-05 -4.767573E-07  0.000000E+00
         5 -1.826937E-05 -8.185545E-07  0.000000E+00
         6 -2.195485E-05 -1.218425E-06  0.000000E+00
         7 -2.551763E-05 -1.687062E-06  0.000000E+00
         8 -2.857120E-05 -2.164425E-06  0.000000E+00
         9 -3.150074E-05 -2.699147E-06 -1.058791E-22
        10 -3.393473E-05 -3.195422E-06  2.117582E-22
        11 -3.624456E-05 -3.737761E-06  0.000000E+00
        12 -3.807122E-05 -4.194848E-06  2.117582E-22
        13 -3.977477E-05 -4.687189E-06  0.000000E+00
        14 -4.101893E-05 -5.051666E-06  2.117582E-22
        15 -4.214355E-05 -5.441359E-06  1.058791E-22
        16 -4.284464E-05 -5.666878E-06 -2.117582E-22
        17 -4.343237E-05 -5.909142E-06  0.000000E+00
        18 -4.364206E-05 -5.959129E-06  0.000000E+00
        19 -4.374434E-05 -6.018130E-06  0.000000E+00
        20 -4.350206E-05 -5.854464E-06  0.000000E+00
        21 -4.315846E-05 -5.692621E-06  0.000000E+00
        22 -4.251356E-05 -5.286674E-06  0.000000E+00
        23 -4.177562E-05 -4.877320E-06 -1.058791E-22
        24 -4.079065E-05 -4.213810E-06  0.000000E+00
        25 -3.972304E-05 -3.544249E-06  0.000000E+00
        26 -3.846938E-05 -2.623296E-06  0.000000E+00
        27 -3.714201E-05 -1.694152E-06 -5.293956E-23
        28 -3.566894E-05 -5.066722E-07  0.000000E+00
        29 -3.412981E-05  6.907729E-07  0.000000E+00
        30 -3.249218E-05  2.141326E-06  0.000000E+00
        31 -3.079794E-05  3.601047E-06  5.293956E-23
        32 -2.906068E-05  5.293563E-06  0.000000E+00
        33 -2.727752E-05  6.991233E-06  0.000000E+00
        34 -2.550917E-05  8.885668E-06  0.000000E+00
        35 -2.370310E-05  1.078142E-05 -2.646978E-23
        36 -2.194458E-05  1.285890E-05  0.000000E+00
        37 -2.015418E-05  1.493465E-05  0.000000E+00
        38 -1.844712E-05  1.716319E-05  0.000000E+00
        39 -1.671499E-05  1.938385E-05  0.000000E+00
        40 -1.510668E-05  2.171159E-05 -1.323489E-23
        41 -1.348072E-05  2.402196E-05  0.000000E+00
        42 -1.201694E-05  2.637746E-05  0.000000E+00
        43 -1.053967E-05  2.870765E-05  0.000000E+00
        44 -9.238136E-06  3.105446E-05  0.000000E+00
        45 -7.924639E-06  3.337010E-05 -2.646978E-23
        46 -6.800122E-06  3.566033E-05  0.000000E+00
        47 -5.665406E-06  3.791059E-05 -5.293956E-23
        48 -4.734246E-06  4.007668E-05 -1.058791E-22
        49 -3.794478E-06  4.219075E-05  0.000000E+00
        50 -3.066593E-06  4.414710E-05  0.000000E+00
        51 -2.328631E-06  4.604247E-05 -5.293956E-23
        52 -1.792372E-06  4.775132E-05 -1.058791E-22
        53 -1.242184E-06  4.939371E-05  0.000000E+00
        54 -8.802744E-07  5.080925E-05  0.000000E+00
        55 -5.003770E-07  5.215031E-05  1.058791E-22
        56 -2.943818E-07  5.320872E-05  2.117582E-22
        57 -6.580193E-08  5.418192E-05  1.058791E-22
        58  1.196219E-08  5.480481E-05  0.000000E+00
        59  1.193261E-07  5.533599E-05  0.000000E+00
        60  1.069411E-07  5.550218E-05  0.000000E+00
        61  1.324958E-07  5.557496E-05  0.000000E+00
        62  7.382654E-08  5.525904E-05  0.000000E+00
        63  6.170240E-08  5.484574E-05 -1.058791E-22
        64  2.940441E-09  5.400650E-05 -2.117582E-22
        65 -2.646978E-23  5.306383E-05  1.058791E-22
        66 -2.874134E-09  5.164953E-05 -2.117582E-22
        67  6.035638E-08  5.013087E-05  0.000000E+00
        68  1.653676E-07  4.815093E-05  2.117582E-22
        69  3.466847E-07  4.607103E-05  0.000000E+00
        70  6.153294E-07  4.353356E-05  0.000000E+00
        71  9.704648E-07  4.089860E-05  0.000000E+00
        72  1.460569E-06  3.779787E-05  0.000000E+00
        73  2.047916E-06  3.460047E-05  1.058791E-22
        74  2.825439E-06  3.092322E-05 -2.117582E-22
        75  3.710195E-06  2.715524E-05  0.000000E+00
        76  4.822303E-06  2.294692E-05  2.117582E-22
        77  6.050050E-06  1.865903E-05  0.000000E+00
        78  7.544438E-06  1.396444E-05  0.000000E+00
        79  9.162353E-06  9.199764E-06  0.000000E+00
        80  1.108737E-05  4.051016E-06  0.000000E+00
        81  1.314419E-05 -1.160140E-06  0.000000E+00
        82  1.555390E-05 -6.737316E-06  0.000000E+00
        83  1.810156E-05 -1.236446E-05  0.000000E+00
        84  2.101886E-05 -1.829443E-05  0.000000E+00
        85  2.407692E-05 -2.425820E-05 -1.058791E-22
        86  2.752203E-05 -3.046750E-05 -2.117582E-22
        87  3.111006E-05 -3.669607E-05 -1.058791E-22
        88  3.510246E-05 -4.312425E-05  2.117582E-22
        89  3.924008E-05 -4.955915E-05 -3.176374E-22
        90  4.380338E-05 -5.615315E-05 -2.117582E-22
        91  4.851083E-05 -6.273806E-05  0.000000E+00
        92  5.362903E-05 -6.940854E-05  1.058791E-22
        93  5.888676E-05 -7.605177E-05 -5.293956E-23
        94  6.454034E-05 -8.271423E-05 -1.058791E-22
        95  7.032772E-05 -8.933395E-05  5.293956E-23
        96  7.649660E-05 -9.591885E-05  0.000000E+00
        97  8.279372E-05 -1.024474E-04  0.000000E+00
        98  8.945996E-05 -1.088945E-04 -5.293956E-23
        99  9.624567E-05 -1.152706E-04  0.000000E+00
       100  1.033530E-04 -1.214995E-04  5.293956E-23
       101  1.105669E-04 -1.276415E-04  0.000000E+00
       102  1.180543E-04 -1.335805E-04  2.646978E-23
       103  1.256357E-04 -1.394194E-04  0.000000E+00
       104  1.334448E-04 -1.450130E-04  6.617445E-24
       105  1.413355E-04 -1.504965E-04 -6.617445E-24
       106  1.494114E-04 -1.557002E-04  0.000000E+00
       107  1.575533E-04 -1.607839E-04  0.000000E+00
       108  1.658091E-04 -1.655486E-04  5.293956E-23
       109  1.741124E-04 -1.701841E-04 -2.646978E-23
       110  1.824602E-04 -1.744715E-04  1.058791E-22
       111  1.908378E-04 -1.786231E-04  5.293956E-23
       112  1.991956E-04 -1.824111E-04  0.000000E+00
       113  2.075668E-04 -1.860597E-04  5.293956E-23
       114  2.158592E-04 -1.893386E-04  0.000000E+00
       115  2.241468E-04 -1.924760E-04  0.000000E+00
       116  2.322787E-04 -1.952404E-04 -1.058791E-22
       117  2.403865E-04 -1.978630E-04  0.000000E+00
       118  2.482677E-04 -2.001195E-04  0.000000E+00
       119  2.561070E-04 -2.022361E-04  0.000000E+00
       120  2.636572E-04 -2.040046E-04 -2.117582E-22
       121  2.711495E-04 -2.056375E-04  1.058791E-22
       122  2.782980E-04 -2.069484E-04 -2.117582E-22
       123  2.853732E-04 -2.081296E-04  0.000000E+00
       124  2.920468E-04 -2.090207E-04 -2.117582E-22
       125  2.986323E-04 -2.097897E-04 -1.058791E-22
       126  3.047672E-04 -2.103078E-04 -2.117582E-22
       127  3.108016E-04 -2.107128E-04 -1.058791E-22
       128  3.163469E-04 -2.109119E-04  0.000000E+00
       129  3.217812E-04 -2.110084E-04  0.000000E+00
       130  3.266989E-04 -2.109482E-04  0.000000E+00
       131  3.314976E-04 -2.107966E-04  0.000000E+00
       132  3.357626E-04 -2.105400E-04  2.117582E-22
       133  3.399028E-04 -2.102039E-04  0.000000E+00
       134  3.435028E-04 -2.098154E-04 -2.117582E-22
       135  3.469746E-04 -2.093595E-04  0.000000E+00
       136  3.499097E-04 -2.089032E-04  0.000000E+00
       137  3.527153E-04 -2.083916E-04 -1.058791E-22
       138  3.549973E-04 -2.079298E-04  0.000000E+00
       139  3.571506E-04 -2.074243E-04  0.000000E+00
       140  3.588021E-04 -2.070158E-04  2.117582E-22
       141  3.603276E-04 -2.065743E-04  0.000000E+00
       142  3.613813E-04 -2.062725E-04  2.117582E-22
       143  3.623132E-04 -2.059479E-04  0.000000E+00
       144  3.628103E-04 -2.058005E-04  0.000000E+00
       145  3.631915E-04 -2.056392E-04  0.000000E+00
       146  3.631807E-04 -2.056865E-04  2.117582E-22
       147  3.630612E-04 -2.057275E-04 -1.058791E-22
       148  3.625972E-04 -2.060017E-04  2.117582E-22
       149  3.620330E-04 -2.062759E-04  0.000000E+00
       150  3.611757E-04 -2.068009E-04 -2.117582E-22
       151  3.602270E-04 -2.073305E-04  1.058791E-22
       152  3.590391E-04 -2.081207E-04 -2.117582E-22
       153  3.577694E-04 -2.089186E-04 -1.058791E-22
       154  3.563155E-04 -2.099795E-04  0.000000E+00
       155  3.547898E-04 -2.110497E-04  0.000000E+00
       156  3.531348E-04 -2.123773E-04  0.000000E+00
       157  3.514180E-04 -2.137140E-04  5.293956E-23
       158  3.496262E-04 -2.152954E-04  1.058791E-22
       159  3.477822E-04 -2.168841E-04  0.000000E+00
       160  3.459150E-04 -2.186973E-04  0.000000E+00
       161  3.440050E-04 -2.205148E-04  0.000000E+00
       162  3.421205E-04 -2.225301E-04  5.293956E-23
       163  3.402017E-04 -2.245450E-04  2.646978E-23
       164  3.383530E-04 -2.267249E-04  0.000000E+00
       165  3.364777E-04 -2.288987E-04  0.000000E+00
       166  3.347122E-04 -2.311992E-04 -1.323489E-23
       167  3.329266E-04 -2.334867E-04  0.000000E+00
       168  3.312849E-04 -2.358582E-04  0.000000E+00
       169  3.296283E-04 -2.382089E-04 -1.323489E-23
       170  3.281436E-04 -2.405971E-04  0.000000E+00
       171  3.266480E-04 -2.429563E-04  2.646978E-23
       172  3.253451E-04 -2.453038E-04 -5.293956E-23
       173  3.240340E-04 -2.476135E-04  0.000000E+00
       174  3.229297E-04 -2.498606E-04  0.000000E+00
       175  3.218183E-04 -2.520609E-04  0.000000E+00
       176  3.209206E-04 -2.541471E-04  0.000000E+00
       177  3.200152E-04 -2.561774E-04  0.000000E+00
       178  3.193234E-04 -2.580423E-04 -1.058791E-22
       179  3.186220E-04 -2.598425E-04  0.000000E+00
       180  3.181266E-04 -2.614276E-04 -1.058791E-22
       181  3.176183E-04 -2.629395E-04  0.000000E+00
       182  3.173019E-04 -2.641888E-04 -2.117582E-22
       183  3.169678E-04 -2.653573E-04  1.058791E-22
       184  3.168048E-04 -2.662190E-04  0.000000E+00
       185  3.166181E-04 -2.669932E-04  1.058791E-22
       186  3.165760E-04 -2.674205E-04  2.117582E-22
       187  3.165029E-04 -2.677546E-04  1.058791E-22
       188  3.165426E-04 -2.677067E-04 -2.117582E-22
       189  3.165430E-04 -2.675612E-04  0.000000E+00
       190  3.166197E-04 -2.670044E-04 -2.117582E-22
       191  3.166482E-04 -2.663467E-04  0.000000E+00
       192  3.167128E-04 -2.652548E-04  0.000000E+00
       193  3.167194E-04 -2.640604E-04  0.000000E+00
       194  3.167191E-04 -2.624155E-04  2.117582E-22
       195  3.166508E-04 -2.606683E-04  0.000000E+00
       196  3.165306E-04 -2.584612E-04  2.117582E-22
       197  3.163321E-04 -2.561537E-04  0.000000E+00
       198  3.160358E-04 -2.533846E-04  0.000000E+00
       199  3.156510E-04 -2.505183E-04 -1.058791E-22
       200  3.151226E-04 -2.471961E-04 -2.117582E-22
       201  3.144959E-04 -2.437819E-04  0.000000E+00
       202  3.136808E-04 -2.399248E-04  0.000000E+00
       203  3.127582E-04 -2.359823E-04  1.058791E-22
       204  3.116046E-04 -2.316175E-04 -2.117582E-22
       205  3.103346E-04 -2.271756E-04  0.000000E+00
       206  3.087942E-04 -2.223383E-04  0.000000E+00
       207  3.071300E-04 -2.174338E-04  0.000000E+00
       208  3.051599E-04 -2.121675E-04  0.000000E+00
       209  3.030594E-04 -2.068452E-04  0.000000E+00
       210  3.006225E-04 -2.012003E-04  0.000000E+00
       211  2.980499E-04 -1.955122E-04  1.058791E-22
       212  2.951161E-04 -1.895460E-04  0.000000E+00
       213  2.920430E-04 -1.835498E-04  0.000000E+00
       214  2.885897E-04 -1.773243E-04  0.000000E+00
       215  2.849953E-04 -1.710832E-04 -1.058791E-22
       216  2.810094E-04 -1.646651E-04  0.000000E+00
       217  2.768822E-04 -1.582463E-04  1.058791E-22
       218  2.723583E-04 -1.517052E-04  0.000000E+00
       219  2.676949E-04 -1.451787E-04  5.293956E-23
       220  2.626386E-04 -1.385861E-04  1.058791E-22
       221  2.574458E-04 -1.320234E-04 -5.293956E-23
       222  2.518708E-04 -1.254516E-04  0.000000E+00
       223  2.461649E-04 -1.189245E-04  0.000000E+00
       224  2.400956E-04 -1.124447E-04  0.000000E+00
       225  2.339027E-04 -1.060246E-04  0.000000E+00
       226  2.273725E-04 -9.970592E-05  0.000000E+00
       227  2.207277E-04 -9.346096E-05 -2.646978E-23
       228  2.137791E-04 -8.736897E-05  0.000000E+00
       229  2.067267E-04 -8.136401E-05 -1.323489E-23
       230  1.994113E-04 -7.555978E-05 -1.323489E-23
       231  1.920039E-04 -6.985507E-05  0.000000E+00
       232  1.843805E-04 -6.439360E-05  0.000000E+00
       233  1.766789E-04 -5.904212E-05  0.000000E+00
       234  1.688131E-04 -5.397186E-05  0.000000E+00
       235  1.608841E-04 -4.902107E-05  0.000000E+00
       236  1.528476E-04 -4.438154E-05  0.000000E+00
       237  1.447638E-04 -3.986908E-05  0.000000E+00
       238  1.366328E-04 -3.569219E-05  0.000000E+00
       239  1.284712E-04 -3.164844E-05 -5.293956E-23
       240  1.203253E-04 -2.795594E-05  1.058791E-22
       241  1.121655E-04 -2.440058E-05  0.000000E+00
       242  1.040856E-04 -2.120495E-05  1.058791E-22
       243  9.600938E-05 -1.814834E-05 -5.293956E-23
       244  8.807728E-05 -1.545149E-05  0.000000E+00
       245  8.016600E-05 -1.289362E-05  0.000000E+00
       246  7.246171E-05 -1.068763E-05 -2.117582E-22
       247  6.479506E-05 -8.618924E-06  0.000000E+00
       248  5.739557E-05 -6.885977E-06  2.117582E-22
       249  5.004973E-05 -5.286370E-06 -1.058791E-22
       250  4.302788E-05 -3.998945E-06  0.000000E+00
       251  3.607463E-05 -2.839420E-06 -1.058791E-22
       252  2.949652E-05 -1.961629E-06  0.000000E+00
       253  2.300074E-05 -1.204538E-06  1.058791E-22
       254  1.692502E-05 -6.923038E-07 -2.117582E-22
       255  1.094361E-05 -2.922154E-07  0.000000E+00
       256  5.419480E-06 -9.496345E-08  0.000000E+00

 forces (fx,fy,fz) for set NFIX and time  0.1000000E+01

         1 -5.659497E-07 -1.234765E-02  9.602886E-10
        65 -3.619023E-01  6.539220E-01 -1.105543E-09

 total force (fx,fy,fz) for set NFIX and time  0.1000000E+01

       -3.619029E-01  6.415744E-01 -1.452544E-10

                        S T E P       2


                                INCREMENT     1


 displacements (vx,vy,vz) for set NRING and time  0.2000000E+01

         1  6.462349E-27  1.058791E-22  0.000000E+00
         2  3.031378E-06  7.746314E-08 -6.617445E-24
         3  6.073827E-06  1.553067E-07  0.000000E+00
         4  9.154497E-06  3.852316E-07  0.000000E+00
         5  1.223859E-05  6.158773E-07  0.000000E+00
         6  1.531993E-05  9.984373E-07  5.293956E-23
         7  1.839677E-05  1.380889E-06 -2.646978E-23
         8  2.142857E-05  1.909540E-06 -5.293956E-23
         9  2.444781E-05  2.436036E-06 -2.646978E-23
        10  2.737908E-05  3.097063E-06  0.000000E+00
        11  3.028976E-05  3.752636E-06 -5.293956E-23
        12  3.306923E-05  4.525084E-06  1.058791E-22
        13  3.582025E-05  5.287508E-06  5.293956E-23
        14  3.839758E-05  6.142946E-06  1.058791E-22
        15  4.093891E-05  6.982524E-06  5.293956E-23
        16  4.326519E-05  7.884803E-06 -1.058791E-22
        17  4.554841E-05  8.764126E-06  0.000000E+00
        18  4.757702E-05  9.669592E-06 -1.058791E-22
        19  4.955613E-05  1.054377E-05  0.000000E+00
        20  5.124377E-05  1.140107E-05  0.000000E+00
        21  5.287624E-05  1.221760E-05  0.000000E+00
        22  5.418362E-05  1.296804E-05  0.000000E+00
        23  5.543110E-05  1.366712E-05  0.000000E+00
        24  5.632392E-05  1.424465E-05  0.000000E+00
        25  5.715319E-05  1.475920E-05  0.000000E+00
        26  5.760297E-05  1.509102E-05 -2.117582E-22
        27  5.798677E-05  1.534731E-05 -1.058791E-22
        28  5.797167E-05  1.535402E-05  0.000000E+00
        29  5.788946E-05  1.527176E-05  0.000000E+00
        30  5.739505E-05  1.486776E-05 -2.117582E-22
        31  5.683376E-05  1.436080E-05 -1.058791E-22
        32  5.585399E-05  1.345528E-05  0.000000E+00
        33  5.480923E-05  1.243224E-05 -1.058791E-22
        34  5.335244E-05  1.093542E-05  2.117582E-22
        35  5.184109E-05  9.313564E-06 -1.058791E-22
        36  4.999583E-05  7.214570E-06  0.000000E+00
        37  4.811352E-05  4.991881E-06  1.058791E-22
        38  4.597690E-05  2.301728E-06  0.000000E+00
        39  4.382014E-05 -5.092738E-07 -1.058791E-22
        40  4.148369E-05 -3.770900E-06  2.117582E-22
        41  3.914284E-05 -7.148851E-06  0.000000E+00
        42  3.669193E-05 -1.095464E-05  0.000000E+00
        43  3.425163E-05 -1.487063E-05  0.000000E+00
        44  3.176445E-05 -1.918608E-05 -2.117582E-22
        45  2.930166E-05 -2.360438E-05 -1.058791E-22
        46  2.684977E-05 -2.838888E-05  0.000000E+00
        47  2.443501E-05 -3.326766E-05  0.000000E+00
        48  2.208204E-05 -3.847517E-05 -1.058791E-22
        49  1.977753E-05 -4.376759E-05 -5.293956E-23
        50  1.757969E-05 -4.934802E-05  1.058791E-22
        51  1.544019E-05 -5.500277E-05  0.000000E+00
        52  1.344544E-05 -6.090198E-05  0.000000E+00
        53  1.151752E-05 -6.686444E-05  0.000000E+00
        54  9.766051E-06 -7.302599E-05  1.058791E-22
        55  8.088624E-06 -7.923909E-05 -5.293956E-23
        56  6.612595E-06 -8.560480E-05  1.058791E-22
        57  5.216100E-06 -9.201003E-05  0.000000E+00
        58  4.039583E-06 -9.852032E-05  0.000000E+00
        59  2.946821E-06 -1.050579E-04  0.000000E+00
        60  2.086476E-06 -1.116536E-04 -5.293956E-23
        61  1.312548E-06 -1.182642E-04 -1.323489E-23
        62  7.772149E-07 -1.248862E-04  2.646978E-23
        63  3.295899E-07 -1.315112E-04  6.617445E-24
        64  1.210339E-07 -1.381022E-04  6.617445E-24
        65  0.000000E+00 -1.446843E-04  1.654361E-24
        66  1.131322E-07 -1.511892E-04  1.323489E-23
        67  3.123406E-07 -1.576736E-04  1.323489E-23
        68  7.355974E-07 -1.640398E-04  2.646978E-23
        69  1.242301E-06 -1.703746E-04  0.000000E+00
        70  1.958343E-06 -1.765530E-04 -5.293956E-23
        71  2.753958E-06 -1.826898E-04  0.000000E+00
        72  3.740054E-06 -1.886351E-04 -5.293956E-23
        73  4.800851E-06 -1.945292E-04  0.000000E+00
        74  6.029351E-06 -2.002009E-04  0.000000E+00
        75  7.326654E-06 -2.058125E-04  0.000000E+00
        76  8.765779E-06 -2.111741E-04  0.000000E+00
        77  1.026718E-05 -2.164680E-04  0.000000E+00
        78  1.188189E-05 -2.214889E-04  0.000000E+00
        79  1.355143E-05 -2.264352E-04  0.000000E+00
        80  1.530345E-05 -2.310899E-04  1.058791E-22
        81  1.710246E-05 -2.356643E-04 -5.293956E-23
        82  1.895167E-05 -2.399329E-04  0.000000E+00
        83  2.083967E-05 -2.441163E-04 -1.058791E-22
        84  2.274437E-05 -2.479842E-04  0.000000E+00
        85  2.467927E-05 -2.517637E-04 -1.058791E-22
        86  2.659729E-05 -2.552225E-04  0.000000E+00
        87  2.853669E-05 -2.585905E-04  0.000000E+00
        88  3.042525E-05 -2.616374E-04  0.000000E+00
        89  3.232651E-05 -2.645922E-04  0.000000E+00
        90  3.414412E-05 -2.672297E-04  2.117582E-22
        91  3.596579E-05 -2.697750E-04  0.000000E+00
        92  3.767161E-05 -2.720113E-04  2.117582E-22
        93  3.937333E-05 -2.741562E-04  0.000000E+00
        94  4.092904E-05 -2.760043E-04  0.000000E+00
        95  4.247261E-05 -2.777631E-04  0.000000E+00
        96  4.384200E-05 -2.792410E-04  0.000000E+00
        97  4.519183E-05 -2.806325E-04 -1.058791E-22
        98  4.634192E-05 -2.817625E-04 -2.117582E-22
        99  4.746570E-05 -2.828099E-04  0.000000E+00
       100  4.836714E-05 -2.836186E-04  0.000000E+00
       101  4.923618E-05 -2.843492E-04  0.000000E+00
       102  4.986358E-05 -2.848663E-04  0.000000E+00
       103  5.045340E-05 -2.853106E-04  0.000000E+00
       104  5.078596E-05 -2.855691E-04  2.117582E-22
       105  5.107657E-05 -2.857605E-04  1.058791E-22
       106  5.109832E-05 -2.857956E-04  0.000000E+00
       107  5.107463E-05 -2.857698E-04  0.000000E+00
       108  5.077459E-05 -2.856185E-04  0.000000E+00
       109  5.042665E-05 -2.854128E-04  0.000000E+00
       110  4.979921E-05 -2.851133E-04  0.000000E+00
       111  4.912243E-05 -2.847661E-04  0.000000E+00
       112  4.816742E-05 -2.843568E-04  0.000000E+00
       113  4.716271E-05 -2.839067E-04 -5.293956E-23
       114  4.588553E-05 -2.834262E-04  1.058791E-22
       115  4.455928E-05 -2.829114E-04  0.000000E+00
       116  4.297085E-05 -2.823970E-04  1.058791E-22
       117  4.133504E-05 -2.818548E-04  5.293956E-23
       118  3.945173E-05 -2.813424E-04 -1.058791E-22
       119  3.752371E-05 -2.808083E-04 -5.293956E-23
       120  3.536711E-05 -2.803314E-04  0.000000E+00
       121  3.316945E-05 -2.798384E-04  5.293956E-23
       122  3.076641E-05 -2.794276E-04  5.293956E-23
       123  2.832687E-05 -2.790056E-04  0.000000E+00
       124  2.570891E-05 -2.786879E-04 -5.293956E-23
       125  2.305979E-05 -2.783633E-04  2.646978E-23
       126  2.026292E-05 -2.781612E-04  2.646978E-23
       127  1.744099E-05 -2.779557E-04  1.323489E-23
       128  1.450517E-05 -2.778872E-04  0.000000E+00
       129  1.155103E-05 -2.778176E-04 -1.654361E-24
       130  8.519656E-06 -2.778951E-04  0.000000E+00
       131  5.477207E-06 -2.779729E-04 -6.617445E-24
       132  2.396537E-06 -2.782029E-04  0.000000E+00
       133 -6.875534E-07 -2.784335E-04 -1.323489E-23
       134 -3.768897E-06 -2.788161E-04  0.000000E+00
       135 -6.845741E-06 -2.791985E-04  0.000000E+00
       136 -9.877532E-06 -2.797272E-04  0.000000E+00
       137 -1.289677E-05 -2.802537E-04  0.000000E+00
       138 -1.582804E-05 -2.809147E-04 -1.058791E-22
       139 -1.873872E-05 -2.815703E-04  5.293956E-23
       140 -2.151820E-05 -2.823427E-04  1.058791E-22
       141 -2.426922E-05 -2.831051E-04  5.293956E-23
       142 -2.684654E-05 -2.839606E-04  1.058791E-22
       143 -2.938787E-05 -2.848001E-04  0.000000E+00
       144 -3.171416E-05 -2.857024E-04  0.000000E+00
       145 -3.399737E-05 -2.865817E-04  0.000000E+00
       146 -3.602598E-05 -2.874872E-04 -1.058791E-22
       147 -3.800510E-05 -2.883614E-04 -1.058791E-22
       148 -3.969274E-05 -2.892187E-04 -2.117582E-22
       149 -4.132520E-05 -2.900352E-04  0.000000E+00
       150 -4.263258E-05 -2.907857E-04 -2.117582E-22
       151 -4.388006E-05 -2.914847E-04 -1.058791E-22
       152 -4.477289E-05 -2.920623E-04  0.000000E+00
       153 -4.560216E-05 -2.925768E-04 -1.058791E-22
       154 -4.605193E-05 -2.929086E-04  2.117582E-22
       155 -4.643573E-05 -2.931649E-04  1.058791E-22
       156 -4.642063E-05 -2.931716E-04  0.000000E+00
       157 -4.633842E-05 -2.930894E-04  0.000000E+00
       158 -4.584402E-05 -2.926854E-04 -2.117582E-22
       159 -4.528273E-05 -2.921784E-04 -1.058791E-22
       160 -4.430296E-05 -2.912729E-04  0.000000E+00
       161 -4.325820E-05 -2.902499E-04  1.058791E-22
       162 -4.180140E-05 -2.887530E-04 -2.117582E-22
       163 -4.029005E-05 -2.871312E-04  0.000000E+00
       164 -3.844480E-05 -2.850322E-04 -2.117582E-22
       165 -3.656249E-05 -2.828095E-04 -1.058791E-22
       166 -3.442587E-05 -2.801194E-04 -2.117582E-22
       167 -3.226910E-05 -2.773083E-04  0.000000E+00
       168 -2.993265E-05 -2.740467E-04  0.000000E+00
       169 -2.759180E-05 -2.706688E-04 -1.058791E-22
       170 -2.514090E-05 -2.668630E-04  0.000000E+00
       171 -2.270060E-05 -2.629470E-04  1.058791E-22
       172 -2.021342E-05 -2.586315E-04 -2.117582E-22
       173 -1.775063E-05 -2.542132E-04  0.000000E+00
       174 -1.529874E-05 -2.494287E-04  0.000000E+00
       175 -1.288397E-05 -2.445500E-04  0.000000E+00
       176 -1.053100E-05 -2.393425E-04  0.000000E+00
       177 -8.226498E-06 -2.340500E-04 -5.293956E-23
       178 -6.028658E-06 -2.284696E-04 -1.058791E-22
       179 -3.889153E-06 -2.228148E-04 -5.293956E-23
       180 -1.894409E-06 -2.169156E-04  0.000000E+00
       181  3.351702E-08 -2.109532E-04  5.293956E-23
       182  1.784983E-06 -2.047916E-04  1.058791E-22
       183  3.462410E-06 -1.985785E-04  5.293956E-23
       184  4.938439E-06 -1.922128E-04  0.000000E+00
       185  6.334935E-06 -1.858076E-04  2.646978E-23
       186  7.511451E-06 -1.792973E-04 -5.293956E-23
       187  8.604214E-06 -1.727597E-04  0.000000E+00
       188  9.464558E-06 -1.661641E-04  5.293956E-23
       189  1.023849E-05 -1.595534E-04 -1.323489E-23
       190  1.077382E-05 -1.529314E-04  0.000000E+00
       191  1.122144E-05 -1.463064E-04  6.617445E-24
       192  1.143000E-05 -1.397154E-04  0.000000E+00
       193  1.155103E-05 -1.331333E-04  1.654361E-24
       194  1.143790E-05 -1.266284E-04  0.000000E+00
       195  1.123869E-05 -1.201440E-04  0.000000E+00
       196  1.081544E-05 -1.137778E-04  0.000000E+00
       197  1.030873E-05 -1.074430E-04  0.000000E+00
       198  9.592691E-06 -1.012646E-04 -5.293956E-23
       199  8.797076E-06 -9.512785E-05  2.646978E-23
       200  7.810981E-06 -8.918248E-05  0.000000E+00
       201  6.750183E-06 -8.328839E-05  0.000000E+00
       202  5.521683E-06 -7.761677E-05  0.000000E+00
       203  4.224380E-06 -7.200514E-05  5.293956E-23
       204  2.785255E-06 -6.664349E-05  1.058791E-22
       205  1.283855E-06 -6.134965E-05  5.293956E-23
       206 -3.308568E-07 -5.632871E-05  0.000000E+00
       207 -2.000396E-06 -5.138240E-05  0.000000E+00
       208 -3.752412E-06 -4.672768E-05  0.000000E+00
       209 -5.551427E-06 -4.215328E-05  0.000000E+00
       210 -7.400637E-06 -3.788477E-05 -1.058791E-22
       211 -9.288631E-06 -3.370137E-05  0.000000E+00
       212 -1.119334E-05 -2.983344E-05  2.117582E-22
       213 -1.312824E-05 -2.605397E-05 -1.058791E-22
       214 -1.504626E-05 -2.259511E-05  0.000000E+00
       215 -1.698566E-05 -1.922710E-05 -1.058791E-22
       216 -1.887422E-05 -1.618024E-05  0.000000E+00
       217 -2.077547E-05 -1.322547E-05 -1.058791E-22
       218 -2.259308E-05 -1.058791E-05  0.000000E+00
       219 -2.441475E-05 -8.042644E-06  0.000000E+00
       220 -2.612057E-05 -5.806362E-06  0.000000E+00
       221 -2.782229E-05 -3.661396E-06 -1.058791E-22
       222 -2.937801E-05 -1.813337E-06 -2.117582E-22
       223 -3.092157E-05 -5.450373E-08  0.000000E+00
       224 -3.229097E-05  1.423342E-06 -2.117582E-22
       225 -3.364079E-05  2.814829E-06 -1.058791E-22
       226 -3.479088E-05  3.944849E-06  2.117582E-22
       227 -3.591466E-05  4.992321E-06  0.000000E+00
       228 -3.681611E-05  5.800963E-06  2.117582E-22
       229 -3.768515E-05  6.531564E-06  1.058791E-22
       230 -3.831255E-05  7.048720E-06 -2.117582E-22
       231 -3.890236E-05  7.492957E-06 -1.058791E-22
       232 -3.923493E-05  7.751448E-06 -2.117582E-22
       233 -3.952554E-05  7.942869E-06  0.000000E+00
       234 -3.954729E-05  7.977973E-06  0.000000E+00
       235 -3.952359E-05  7.952180E-06  0.000000E+00
       236 -3.922356E-05  7.800880E-06  2.117582E-22
       237 -3.887562E-05  7.595205E-06  1.058791E-22
       238 -3.824818E-05  7.295673E-06  0.000000E+00
       239 -3.757139E-05  6.948430E-06 -1.058791E-22
       240 -3.661638E-05  6.539226E-06  0.000000E+00
       241 -3.561168E-05  6.089055E-06  0.000000E+00
       242 -3.433450E-05  5.608557E-06  0.000000E+00
       243 -3.300825E-05  5.093768E-06  0.000000E+00
       244 -3.141982E-05  4.579393E-06  0.000000E+00
       245 -2.978401E-05  4.037170E-06  0.000000E+00
       246 -2.790069E-05  3.524811E-06  0.000000E+00
       247 -2.597268E-05  2.990666E-06  0.000000E+00
       248 -2.381607E-05  2.513819E-06  0.000000E+00
       249 -2.161841E-05  2.020788E-06  0.000000E+00
       250 -1.921538E-05  1.610011E-06  0.000000E+00
       251 -1.677584E-05  1.188026E-06 -2.646978E-23
       252 -1.415787E-05  8.703049E-07  0.000000E+00
       253 -1.150876E-05  5.456303E-07 -2.646978E-23
       254 -8.711882E-06  3.436141E-07  2.646978E-23
       255 -5.889952E-06  1.380574E-07  1.323489E-23
       256 -2.954137E-06  6.956135E-08 -1.323489E-23

 forces (fx,fy,fz) for set NFIX and time  0.2000000E+01

         1 -4.207640E-09  2.610389E-09 -6.570692E-10
        65  4.895752E-09  4.290918E-11  1.628776E-09

 total force (fx,fy,fz) for set NFIX and time  0.2000000E+01

        6.881119E-10  2.653298E-09  9.717068E-10
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/S6/out/K-pack-job.dat
<!-- sha256 95bafac6a0a582fb4f480cef4a41535d02493ef584b6ed603f1619024a84d899 | 28552 байт | 548 строк -->
```text

                        S T E P       1


                                INCREMENT     1


 displacements (vx,vy,vz) for set NRING and time  0.1000000E+01

         1 -3.231174E-27  8.271806E-25  2.067952E-25
         2 -1.857900E-08  9.482674E-09 -2.067952E-25
         3 -3.275918E-08  1.848765E-08  0.000000E+00
         4 -2.153072E-08  2.942443E-08  0.000000E+00
         5 -5.257960E-09  4.038239E-08  0.000000E+00
         6  3.665100E-08  5.577746E-08  0.000000E+00
         7  8.308089E-08  7.161939E-08  0.000000E+00
         8  1.489722E-07  9.346499E-08  0.000000E+00
         9  2.176988E-07  1.158811E-07 -5.169879E-26
        10  2.951374E-07  1.429993E-07  0.000000E+00
        11  3.746658E-07  1.707732E-07  1.033976E-25
        12  4.654193E-07  2.059382E-07  0.000000E+00
        13  5.584635E-07  2.420490E-07  0.000000E+00
        14  6.608297E-07  2.862018E-07  0.000000E+00
        15  7.645939E-07  3.312426E-07  0.000000E+00
        16  8.698820E-07  3.825622E-07  6.462349E-27
        17  9.746385E-07  4.341473E-07  0.000000E+00
        18  1.069566E-06  4.864028E-07 -2.584939E-26
        19  1.163223E-06  5.385074E-07  0.000000E+00
        20  1.250174E-06  5.930020E-07  5.169879E-26
        21  1.336245E-06  6.474252E-07  0.000000E+00
        22  1.415038E-06  7.033165E-07  0.000000E+00
        23  1.492358E-06  7.586929E-07  0.000000E+00
        24  1.556586E-06  8.112553E-07  1.033976E-25
        25  1.617857E-06  8.621366E-07  0.000000E+00
        26  1.657627E-06  9.016940E-07  0.000000E+00
        27  1.694214E-06  9.389571E-07 -1.033976E-25
        28  1.714771E-06  9.674212E-07  0.000000E+00
        29  1.733036E-06  9.938297E-07  0.000000E+00
        30  1.737599E-06  1.011055E-06  0.000000E+00
        31  1.739870E-06  1.025827E-06 -1.033976E-25
        32  1.726121E-06  1.027054E-06  0.000000E+00
        33  1.709319E-06  1.024608E-06  1.033976E-25
        34  1.672287E-06  9.999289E-07  0.000000E+00
        35  1.632559E-06  9.712395E-07  0.000000E+00
        36  1.579927E-06  9.258157E-07 -2.067952E-25
        37  1.525868E-06  8.771958E-07 -1.033976E-25
        38  1.463434E-06  8.142123E-07 -2.067952E-25
        39  1.400037E-06  7.481019E-07  0.000000E+00
        40  1.328661E-06  6.654773E-07  2.067952E-25
        41  1.256120E-06  5.788923E-07 -5.169879E-26
        42  1.174611E-06  4.692357E-07  0.000000E+00
        43  1.092569E-06  3.558728E-07  5.169879E-26
        44  1.008477E-06  2.288447E-07  0.000000E+00
        45  9.250549E-07  9.965558E-08  0.000000E+00
        46  8.440229E-07 -3.730493E-08  5.169879E-26
        47  7.641518E-07 -1.757468E-07  0.000000E+00
        48  6.875707E-07 -3.212130E-07 -2.584939E-26
        49  6.121003E-07 -4.684904E-07  0.000000E+00
        50  5.399151E-07 -6.266803E-07  6.462349E-27
        51  4.692669E-07 -7.859109E-07  1.292470E-26
        52  4.057604E-07 -9.440310E-07  0.000000E+00
        53  3.444382E-07 -1.101196E-06  0.000000E+00
        54  2.921570E-07 -1.249343E-06  0.000000E+00
        55  2.421484E-07 -1.395549E-06 -5.169879E-26
        56  2.004770E-07 -1.530671E-06 -1.033976E-25
        57  1.608019E-07 -1.663982E-06 -5.169879E-26
        58  1.286041E-07 -1.789135E-06  0.000000E+00
        59  9.832458E-08 -1.911703E-06  0.000000E+00
        60  7.497553E-08 -2.015050E-06 -2.067952E-25
        61  5.343319E-08 -2.114055E-06  1.033976E-25
        62  3.736530E-08 -2.187528E-06  0.000000E+00
        63  2.268858E-08 -2.256044E-06  0.000000E+00
        64  1.089775E-08 -2.299100E-06 -2.067952E-25
        65 -8.271806E-25 -2.337773E-06  1.033976E-25
        66 -9.482610E-09 -2.356355E-06  2.067952E-25
        67 -1.848749E-08 -2.370539E-06 -1.033976E-25
        68 -2.942400E-08 -2.359314E-06  0.000000E+00
        69 -4.038164E-08 -2.343046E-06 -1.033976E-25
        70 -5.577619E-08 -2.301141E-06  0.000000E+00
        71 -7.161754E-08 -2.254716E-06  0.000000E+00
        72 -9.346232E-08 -2.188829E-06 -1.033976E-25
        73 -1.158776E-07 -2.120108E-06  0.000000E+00
        74 -1.429946E-07 -2.042674E-06  1.033976E-25
        75 -1.707673E-07 -1.963151E-06  0.000000E+00
        76 -2.059308E-07 -1.872403E-06 -1.033976E-25
        77 -2.420402E-07 -1.779364E-06  0.000000E+00
        78 -2.861912E-07 -1.677004E-06  0.000000E+00
        79 -3.312300E-07 -1.573245E-06 -1.292470E-26
        80 -3.825476E-07 -1.467962E-06  6.462349E-27
        81 -4.341305E-07 -1.363211E-06  0.000000E+00
        82 -4.863836E-07 -1.268289E-06  0.000000E+00
        83 -5.384858E-07 -1.174638E-06 -2.584939E-26
        84 -5.929778E-07 -1.087692E-06  0.000000E+00
        85 -6.473983E-07 -1.001626E-06  0.000000E+00
        86 -7.032867E-07 -9.228384E-07  1.033976E-25
        87 -7.586603E-07 -8.455234E-07 -5.169879E-26
        88 -8.112196E-07 -7.813004E-07  1.033976E-25
        89 -8.620979E-07 -7.200343E-07  0.000000E+00
        90 -9.016522E-07 -6.802684E-07  0.000000E+00
        91 -9.389121E-07 -6.436864E-07  0.000000E+00
        92 -9.673730E-07 -6.231330E-07  0.000000E+00
        93 -9.937783E-07 -6.048723E-07  1.033976E-25
        94 -1.011001E-06 -6.003133E-07  0.000000E+00
        95 -1.025769E-06 -5.980454E-07 -1.033976E-25
        96 -1.026993E-06 -6.117981E-07  0.000000E+00
        97 -1.024544E-06 -6.286035E-07  0.000000E+00
        98 -9.998620E-07 -6.656386E-07  0.000000E+00
        99 -9.711696E-07 -7.053692E-07  0.000000E+00
       100 -9.257429E-07 -7.580036E-07 -2.067952E-25
       101 -8.771202E-07 -8.120644E-07 -1.033976E-25
       102 -8.141341E-07 -8.745004E-07  0.000000E+00
       103 -7.480212E-07 -9.378999E-07  0.000000E+00
       104 -6.653943E-07 -1.009277E-06  0.000000E+00
       105 -5.788071E-07 -1.081820E-06  0.000000E+00
       106 -4.691484E-07 -1.163330E-06  0.000000E+00
       107 -3.557836E-07 -1.245374E-06  0.000000E+00
       108 -2.287540E-07 -1.329466E-06  0.000000E+00
       109 -9.956326E-08 -1.412889E-06  0.000000E+00
       110  3.739844E-08 -1.493922E-06 -5.169879E-26
       111  1.758414E-07 -1.573794E-06 -2.584939E-26
       112  3.213084E-07 -1.650375E-06  2.584939E-26
       113  4.685864E-07 -1.725846E-06  0.000000E+00
       114  6.267767E-07 -1.798031E-06  0.000000E+00
       115  7.860075E-07 -1.868679E-06  0.000000E+00
       116  9.441274E-07 -1.932186E-06  5.169879E-26
       117  1.101292E-06 -1.993508E-06  0.000000E+00
       118  1.249439E-06 -2.045789E-06  0.000000E+00
       119  1.395644E-06 -2.095798E-06 -5.169879E-26
       120  1.530764E-06 -2.137469E-06  1.033976E-25
       121  1.664074E-06 -2.177143E-06  0.000000E+00
       122  1.789225E-06 -2.209341E-06  1.033976E-25
       123  1.911792E-06 -2.239620E-06  5.169879E-26
       124  2.015137E-06 -2.262969E-06  0.000000E+00
       125  2.114140E-06 -2.284511E-06  0.000000E+00
       126  2.187611E-06 -2.300579E-06  2.067952E-25
       127  2.256124E-06 -2.315255E-06 -1.033976E-25
       128  2.299177E-06 -2.327046E-06  0.000000E+00
       129  2.337847E-06 -2.337944E-06  0.000000E+00
       130  2.356426E-06 -2.347427E-06  0.000000E+00
       131  2.370607E-06 -2.356431E-06  1.033976E-25
       132  2.359379E-06 -2.367368E-06  0.000000E+00
       133  2.343107E-06 -2.378326E-06  1.033976E-25
       134  2.301199E-06 -2.393721E-06  0.000000E+00
       135  2.254770E-06 -2.409563E-06  0.000000E+00
       136  2.188879E-06 -2.431408E-06 -1.033976E-25
       137  2.120154E-06 -2.453824E-06  0.000000E+00
       138  2.042717E-06 -2.480942E-06  1.033976E-25
       139  1.963189E-06 -2.508716E-06 -5.169879E-26
       140  1.872437E-06 -2.543880E-06  0.000000E+00
       141  1.779395E-06 -2.579991E-06  0.000000E+00
       142  1.677030E-06 -2.624143E-06  5.169879E-26
       143  1.573267E-06 -2.669183E-06  0.000000E+00
       144  1.467981E-06 -2.720502E-06  0.000000E+00
       145  1.363226E-06 -2.772087E-06  0.000000E+00
       146  1.268299E-06 -2.824342E-06 -2.584939E-26
       147  1.174644E-06 -2.876446E-06  0.000000E+00
       148  1.087695E-06 -2.930940E-06  0.000000E+00
       149  1.001625E-06 -2.985362E-06 -5.169879E-26
       150  9.228338E-07 -3.041252E-06  0.000000E+00
       151  8.455152E-07 -3.096628E-06  5.169879E-26
       152  7.812887E-07 -3.149190E-06 -1.033976E-25
       153  7.200191E-07 -3.200070E-06  0.000000E+00
       154  6.802500E-07 -3.239627E-06  0.000000E+00
       155  6.436647E-07 -3.276889E-06  0.000000E+00
       156  6.231082E-07 -3.305352E-06  0.000000E+00
       157  6.048445E-07 -3.331760E-06  0.000000E+00
       158  6.002828E-07 -3.348985E-06  2.067952E-25
       159  5.980120E-07 -3.363755E-06  1.033976E-25
       160  6.117623E-07 -3.364982E-06  0.000000E+00
       161  6.285651E-07 -3.362535E-06 -1.033976E-25
       162  6.655979E-07 -3.337855E-06  0.000000E+00
       163  7.053263E-07 -3.309165E-06  0.000000E+00
       164  7.579587E-07 -3.263741E-06  0.000000E+00
       165  8.120175E-07 -3.215121E-06  0.000000E+00
       166  8.744517E-07 -3.152137E-06  0.000000E+00
       167  9.378496E-07 -3.086026E-06  1.033976E-25
       168  1.009226E-06 -3.003401E-06  2.067952E-25
       169  1.081767E-06 -2.916816E-06  0.000000E+00
       170  1.163276E-06 -2.807159E-06 -1.033976E-25
       171  1.245318E-06 -2.693796E-06  1.550964E-25
       172  1.329410E-06 -2.566768E-06  0.000000E+00
       173  1.412832E-06 -2.437579E-06  0.000000E+00
       174  1.493864E-06 -2.300619E-06  0.000000E+00
       175  1.573735E-06 -2.162177E-06  0.000000E+00
       176  1.650316E-06 -2.016712E-06  0.000000E+00
       177  1.725786E-06 -1.869435E-06  0.000000E+00
       178  1.797971E-06 -1.711246E-06 -6.462349E-27
       179  1.868619E-06 -1.552016E-06  1.292470E-26
       180  1.932125E-06 -1.393896E-06  0.000000E+00
       181  1.993447E-06 -1.236733E-06 -2.584939E-26
       182  2.045728E-06 -1.088586E-06  0.000000E+00
       183  2.095736E-06 -9.423810E-07  0.000000E+00
       184  2.137407E-06 -8.072609E-07  1.033976E-25
       185  2.177082E-06 -6.739509E-07 -5.169879E-26
       186  2.209280E-06 -5.487992E-07  1.033976E-25
       187  2.239559E-06 -4.262318E-07 -5.169879E-26
       188  2.262908E-06 -3.228869E-07  0.000000E+00
       189  2.284450E-06 -2.238827E-07  1.033976E-25
       190  2.300518E-06 -1.504110E-07  0.000000E+00
       191  2.315194E-06 -8.189689E-08  0.000000E+00
       192  2.326985E-06 -3.884202E-08  0.000000E+00
       193  2.337883E-06 -1.709205E-10  2.067952E-25
       194  2.347366E-06  1.840989E-08 -2.067952E-25
       195  2.356371E-06  3.259201E-08  0.000000E+00
       196  2.367307E-06  2.136604E-08  0.000000E+00
       197  2.378265E-06  5.095870E-09 -1.033976E-25
       198  2.393660E-06 -3.681001E-08 -2.067952E-25
       199  2.409501E-06 -8.323672E-08  0.000000E+00
       200  2.431346E-06 -1.491244E-07  0.000000E+00
       201  2.453762E-06 -2.178473E-07  0.000000E+00
       202  2.480879E-06 -2.952820E-07  1.033976E-25
       203  2.508652E-06 -3.748062E-07  5.169879E-26
       204  2.543816E-06 -4.655554E-07  0.000000E+00
       205  2.579925E-06 -5.585951E-07  2.584939E-26
       206  2.624077E-06 -6.609566E-07  5.169879E-26
       207  2.669116E-06 -7.647162E-07  0.000000E+00
       208  2.720433E-06 -8.699995E-07  1.292470E-26
       209  2.772017E-06 -9.747510E-07  0.000000E+00
       210  2.824270E-06 -1.069674E-06  0.000000E+00
       211  2.876372E-06 -1.163326E-06  2.584939E-26
       212  2.930864E-06 -1.250271E-06  0.000000E+00
       213  2.985285E-06 -1.336338E-06  5.169879E-26
       214  3.041174E-06 -1.415126E-06 -1.033976E-25
       215  3.096547E-06 -1.492441E-06 -5.169879E-26
       216  3.149107E-06 -1.556664E-06 -1.033976E-25
       217  3.199985E-06 -1.617930E-06 -5.169879E-26
       218  3.239539E-06 -1.657695E-06  0.000000E+00
       219  3.276799E-06 -1.694277E-06  1.033976E-25
       220  3.305259E-06 -1.714830E-06  2.067952E-25
       221  3.331664E-06 -1.733091E-06  0.000000E+00
       222  3.348886E-06 -1.737649E-06  0.000000E+00
       223  3.363654E-06 -1.739916E-06  0.000000E+00
       224  3.364877E-06 -1.726163E-06  0.000000E+00
       225  3.362428E-06 -1.709357E-06  0.000000E+00
       226  3.337745E-06 -1.672321E-06  0.000000E+00
       227  3.309052E-06 -1.632590E-06  0.000000E+00
       228  3.263624E-06 -1.579955E-06  0.000000E+00
       229  3.215001E-06 -1.525893E-06  0.000000E+00
       230  3.152013E-06 -1.463456E-06 -2.067952E-25
       231  3.085899E-06 -1.400056E-06  1.033976E-25
       232  3.003271E-06 -1.328678E-06  0.000000E+00
       233  2.916683E-06 -1.256134E-06 -5.169879E-26
       234  2.807023E-06 -1.174623E-06  0.000000E+00
       235  2.693657E-06 -1.092579E-06 -5.169879E-26
       236  2.566626E-06 -1.008485E-06  0.000000E+00
       237  2.437434E-06 -9.250615E-07  0.000000E+00
       238  2.300470E-06 -8.440281E-07  0.000000E+00
       239  2.162026E-06 -7.641557E-07  0.000000E+00
       240  2.016557E-06 -6.875735E-07  0.000000E+00
       241  1.869278E-06 -6.121022E-07  0.000000E+00
       242  1.711086E-06 -5.399163E-07 -1.292470E-26
       243  1.551854E-06 -4.692674E-07  0.000000E+00
       244  1.393732E-06 -4.057604E-07  5.169879E-26
       245  1.236566E-06 -3.444379E-07  2.584939E-26
       246  1.088418E-06 -2.921564E-07  0.000000E+00
       247  9.422113E-07 -2.421476E-07  5.169879E-26
       248  8.070898E-07 -2.004762E-07 -1.033976E-25
       249  6.737786E-07 -1.608010E-07  5.169879E-26
       250  5.486261E-07 -1.286033E-07  0.000000E+00
       251  4.260581E-07 -9.832390E-08 -5.169879E-26
       252  3.227129E-07 -7.497499E-08 -2.067952E-25
       253  2.237086E-07 -5.343280E-08  0.000000E+00
       254  1.502372E-07 -3.736504E-08  0.000000E+00
       255  8.172368E-08 -2.268846E-08 -1.033976E-25
       256  3.866989E-08 -1.089770E-08  0.000000E+00

 forces (fx,fy,fz) for set NFIX and time  0.1000000E+01

         1  6.975155E-01  3.458180E-01  3.587813E-11
        65 -3.458145E-01  6.975190E-01  8.174351E-11

 total force (fx,fy,fz) for set NFIX and time  0.1000000E+01

        3.517010E-01  1.043337E+00  1.176216E-10

                        S T E P       2


                                INCREMENT     1


 displacements (vx,vy,vz) for set NRING and time  0.2000000E+01

         1  1.615587E-27  0.000000E+00  0.000000E+00
         2  7.866796E-07  2.025095E-08 -4.135903E-25
         3  1.576136E-06  4.023686E-08  0.000000E+00
         4  2.374724E-06  9.998612E-08  1.654361E-24
         5  3.174194E-06  1.595561E-07  1.654361E-24
         6  3.972058E-06  2.587576E-07  0.000000E+00
         7  4.768841E-06  3.575744E-07 -1.654361E-24
         8  5.552963E-06  4.944405E-07 -3.308722E-24
         9  6.334008E-06  6.304128E-07  0.000000E+00
        10  7.091210E-06  8.013023E-07  0.000000E+00
        11  7.843344E-06  9.704772E-07 -3.308722E-24
        12  8.560408E-06  1.169885E-06 -6.617445E-24
        13  9.270455E-06  1.366440E-06  0.000000E+00
        14  9.934439E-06  1.586942E-06 -6.617445E-24
        15  1.058954E-05  1.803137E-06  3.308722E-24
        16  1.118791E-05  2.035337E-06  0.000000E+00
        17  1.177565E-05  2.261462E-06  0.000000E+00
        18  1.229651E-05  2.494053E-06  0.000000E+00
        19  1.280515E-05  2.718493E-06  0.000000E+00
        20  1.323750E-05  2.938217E-06  0.000000E+00
        21  1.365621E-05  3.147425E-06 -6.617445E-24
        22  1.399010E-05  3.339173E-06  0.000000E+00
        23  1.430920E-05  3.517768E-06 -6.617445E-24
        24  1.453602E-05  3.664586E-06  0.000000E+00
        25  1.474715E-05  3.795353E-06  0.000000E+00
        26  1.485980E-05  3.878605E-06  0.000000E+00
        27  1.495617E-05  3.942680E-06  6.617445E-24
        28  1.494930E-05  3.942095E-06  1.323489E-23
        29  1.492588E-05  3.918984E-06  6.617445E-24
        30  1.479605E-05  3.812770E-06 -1.323489E-23
        31  1.464974E-05  3.680545E-06  6.617445E-24
        32  1.439568E-05  3.445643E-06 -1.323489E-23
        33  1.412561E-05  3.181100E-06 -6.617445E-24
        34  1.374970E-05  2.794760E-06  1.323489E-23
        35  1.336041E-05  2.376913E-06  0.000000E+00
        36  1.288514E-05  1.836167E-06 -1.323489E-23
        37  1.240088E-05  1.264262E-06 -6.617445E-24
        38  1.185093E-05  5.716788E-07  0.000000E+00
        39  1.129623E-05 -1.513382E-07  0.000000E+00
        40  1.069492E-05 -9.909502E-07  0.000000E+00
        41  1.009280E-05 -1.859852E-06  0.000000E+00
        42  9.461943E-06 -2.839708E-06  1.323489E-23
        43  8.834036E-06 -3.847309E-06  0.000000E+00
        44  8.193638E-06 -4.958754E-06  0.000000E+00
        45  7.559649E-06 -6.096092E-06  6.617445E-24
        46  6.928083E-06 -7.328867E-06  0.000000E+00
        47  6.306120E-06 -8.585375E-06  6.617445E-24
        48  5.699759E-06 -9.927795E-06  0.000000E+00
        49  5.105845E-06 -1.129159E-05  0.000000E+00
        50  4.539192E-06 -1.273088E-05 -6.617445E-24
        51  3.987460E-06 -1.418889E-05  0.000000E+00
        52  3.472925E-06 -1.571121E-05  0.000000E+00
        53  2.975436E-06 -1.724945E-05 -3.308722E-24
        54  2.523446E-06 -1.884032E-05  6.617445E-24
        55  2.090313E-06 -2.044417E-05 -3.308722E-24
        56  1.709243E-06 -2.208862E-05  6.617445E-24
        57  1.348407E-06 -2.374303E-05  0.000000E+00
        58  1.044557E-06 -2.542569E-05 -3.308722E-24
        59  7.620004E-07 -2.711525E-05  0.000000E+00
        60  5.397603E-07 -2.882081E-05  0.000000E+00
        61  3.394821E-07 -3.053017E-05  0.000000E+00
        62  2.012219E-07 -3.224336E-05  1.654361E-24
        63  8.524820E-08 -3.395732E-05  0.000000E+00
        64  3.150378E-08 -3.566326E-05  0.000000E+00
        65 -5.293956E-23 -3.736697E-05  1.033976E-25
        66  2.952605E-08 -3.905129E-05 -8.271806E-25
        67  8.093130E-08 -4.073048E-05  8.271806E-25
        68  1.907954E-07 -4.237953E-05  0.000000E+00
        69  3.218807E-07 -4.402068E-05 -1.654361E-24
        70  5.076406E-07 -4.562160E-05 -3.308722E-24
        71  7.136511E-07 -4.721206E-05 -1.654361E-24
        72  9.694526E-07 -4.875305E-05 -3.308722E-24
        73  1.244285E-06 -5.028116E-05  0.000000E+00
        74  1.562983E-06 -5.175154E-05 -6.617445E-24
        75  1.899233E-06 -5.320686E-05  0.000000E+00
        76  2.272596E-06 -5.459714E-05  0.000000E+00
        77  2.661875E-06 -5.597038E-05  3.308722E-24
        78  3.080811E-06 -5.727249E-05  6.617445E-24
        79  3.513794E-06 -5.855583E-05  0.000000E+00
        80  3.968353E-06 -5.976305E-05 -6.617445E-24
        81  4.434998E-06 -6.095005E-05 -3.308722E-24
        82  4.914745E-06 -6.205710E-05 -1.323489E-23
        83  5.404518E-06 -6.314271E-05  0.000000E+00
        84  5.898596E-06 -6.414577E-05  0.000000E+00
        85  6.400544E-06 -6.512655E-05  0.000000E+00
        86  6.897961E-06 -6.602336E-05  0.000000E+00
        87  7.401035E-06 -6.689728E-05 -6.617445E-24
        88  7.890641E-06 -6.768702E-05  1.323489E-23
        89  8.383726E-06 -6.845354E-05  0.000000E+00
        90  8.854703E-06 -6.913688E-05  0.000000E+00
        91  9.326989E-06 -6.979694E-05  6.617445E-24
        92  9.768691E-06 -7.037594E-05  1.323489E-23
        93  1.020965E-05 -7.093189E-05  0.000000E+00
        94  1.061209E-05 -7.140993E-05  0.000000E+00
        95  1.101177E-05 -7.186544E-05  0.000000E+00
        96  1.136551E-05 -7.224722E-05  0.000000E+00
        97  1.171462E-05 -7.260716E-05 -6.617445E-24
        98  1.201108E-05 -7.289851E-05  0.000000E+00
        99  1.230121E-05 -7.316896E-05  0.000000E+00
       100  1.253276E-05 -7.337678E-05 -1.323489E-23
       101  1.275645E-05 -7.356482E-05  6.617445E-24
       102  1.291650E-05 -7.369691E-05  0.000000E+00
       103  1.306739E-05 -7.381050E-05  6.617445E-24
       104  1.315057E-05 -7.387544E-05  0.000000E+00
       105  1.322348E-05 -7.392333E-05  0.000000E+00
       106  1.322569E-05 -7.393034E-05 -1.323489E-23
       107  1.321673E-05 -7.392182E-05  0.000000E+00
       108  1.313516E-05 -7.388055E-05  0.000000E+00
       109  1.304180E-05 -7.382538E-05  6.617445E-24
       110  1.287508E-05 -7.374579E-05  0.000000E+00
       111  1.269618E-05 -7.365395E-05  0.000000E+00
       112  1.244435E-05 -7.354610E-05  0.000000E+00
       113  1.218023E-05 -7.342767E-05  0.000000E+00
       114  1.184479E-05 -7.330155E-05  0.000000E+00
       115  1.149720E-05 -7.316653E-05 -3.308722E-24
       116  1.108109E-05 -7.303188E-05 -6.617445E-24
       117  1.065324E-05 -7.288994E-05 -3.308722E-24
       118  1.016082E-05 -7.275609E-05  0.000000E+00
       119  9.657318E-06 -7.261645E-05 -3.308722E-24
       120  9.094321E-06 -7.249210E-05  0.000000E+00
       121  8.521137E-06 -7.236335E-05  0.000000E+00
       122  7.894652E-06 -7.225639E-05 -3.308722E-24
       123  7.259100E-06 -7.214628E-05 -1.654361E-24
       124  6.577416E-06 -7.206369E-05  3.308722E-24
       125  5.887988E-06 -7.197901E-05  1.654361E-24
       126  5.160554E-06 -7.192662E-05  0.000000E+00
       127  4.426884E-06 -7.187298E-05 -8.271806E-25
       128  3.664165E-06 -7.185533E-05 -8.271806E-25
       129  2.896875E-06 -7.183706E-05  0.000000E+00
       130  2.110195E-06 -7.185731E-05  4.135903E-25
       131  1.320739E-06 -7.187729E-05  4.135903E-25
       132  5.221506E-07 -7.193704E-05  0.000000E+00
       133 -2.773193E-07 -7.199661E-05  0.000000E+00
       134 -1.075184E-06 -7.209581E-05  0.000000E+00
       135 -1.871966E-06 -7.219463E-05  1.654361E-24
       136 -2.656088E-06 -7.233150E-05  0.000000E+00
       137 -3.437133E-06 -7.246747E-05 -3.308722E-24
       138 -4.194335E-06 -7.263836E-05  6.617445E-24
       139 -4.946470E-06 -7.280753E-05  0.000000E+00
       140 -5.663533E-06 -7.300694E-05  0.000000E+00
       141 -6.373580E-06 -7.320350E-05  0.000000E+00
       142 -7.037564E-06 -7.342400E-05  0.000000E+00
       143 -7.692661E-06 -7.364019E-05  0.000000E+00
       144 -8.291037E-06 -7.387239E-05  6.617445E-24
       145 -8.878774E-06 -7.409852E-05  3.308722E-24
       146 -9.399639E-06 -7.433111E-05  0.000000E+00
       147 -9.908275E-06 -7.455555E-05  0.000000E+00
       148 -1.034062E-05 -7.477527E-05 -2.646978E-23
       149 -1.075934E-05 -7.498448E-05  0.000000E+00
       150 -1.109323E-05 -7.517623E-05  0.000000E+00
       151 -1.141232E-05 -7.535482E-05  0.000000E+00
       152 -1.163915E-05 -7.550164E-05  0.000000E+00
       153 -1.185027E-05 -7.563241E-05 -6.617445E-24
       154 -1.196293E-05 -7.571566E-05  0.000000E+00
       155 -1.205929E-05 -7.577974E-05  6.617445E-24
       156 -1.205243E-05 -7.577915E-05  0.000000E+00
       157 -1.202900E-05 -7.575604E-05 -6.617445E-24
       158 -1.189918E-05 -7.564983E-05  0.000000E+00
       159 -1.175286E-05 -7.551760E-05  0.000000E+00
       160 -1.149880E-05 -7.528270E-05  0.000000E+00
       161 -1.122874E-05 -7.501816E-05  0.000000E+00
       162 -1.085283E-05 -7.463182E-05 -1.323489E-23
       163 -1.046353E-05 -7.421397E-05 -6.617445E-24
       164 -9.988264E-06 -7.367322E-05  0.000000E+00
       165 -9.504003E-06 -7.310132E-05 -6.617445E-24
       166 -8.954054E-06 -7.240873E-05  0.000000E+00
       167 -8.399354E-06 -7.168572E-05 -6.617445E-24
       168 -7.798045E-06 -7.084611E-05 -1.323489E-23
       169 -7.195930E-06 -6.997720E-05  0.000000E+00
       170 -6.565068E-06 -6.899735E-05  1.323489E-23
       171 -5.937161E-06 -6.798975E-05 -6.617445E-24
       172 -5.296763E-06 -6.687830E-05  0.000000E+00
       173 -4.662775E-06 -6.574096E-05 -6.617445E-24
       174 -4.031208E-06 -6.450819E-05 -1.323489E-23
       175 -3.409245E-06 -6.325168E-05  6.617445E-24
       176 -2.802884E-06 -6.190926E-05 -1.323489E-23
       177 -2.208970E-06 -6.054547E-05  0.000000E+00
       178 -1.642318E-06 -5.910617E-05 -6.617445E-24
       179 -1.090585E-06 -5.764817E-05  0.000000E+00
       180 -5.760501E-07 -5.612585E-05  6.617445E-24
       181 -7.856131E-08 -5.458760E-05 -3.308722E-24
       182  3.734287E-07 -5.299673E-05  6.617445E-24
       183  8.065616E-07 -5.139288E-05  3.308722E-24
       184  1.187632E-06 -4.974843E-05  6.617445E-24
       185  1.548468E-06 -4.809403E-05  0.000000E+00
       186  1.852318E-06 -4.641136E-05  0.000000E+00
       187  2.134874E-06 -4.472181E-05  1.654361E-24
       188  2.357114E-06 -4.301625E-05  0.000000E+00
       189  2.557393E-06 -4.130689E-05  0.000000E+00
       190  2.695653E-06 -3.959370E-05 -1.654361E-24
       191  2.811627E-06 -3.787973E-05  0.000000E+00
       192  2.865371E-06 -3.617380E-05  0.000000E+00
       193  2.896875E-06 -3.447009E-05  0.000000E+00
       194  2.867349E-06 -3.278577E-05  0.000000E+00
       195  2.815943E-06 -3.110657E-05  0.000000E+00
       196  2.706079E-06 -2.945753E-05  0.000000E+00
       197  2.574994E-06 -2.781637E-05  0.000000E+00
       198  2.389234E-06 -2.621545E-05 -3.308722E-24
       199  2.183224E-06 -2.462499E-05 -1.654361E-24
       200  1.927422E-06 -2.308400E-05 -3.308722E-24
       201  1.652590E-06 -2.155590E-05  9.926167E-24
       202  1.333892E-06 -2.008551E-05  6.617445E-24
       203  9.976419E-07 -1.863020E-05  0.000000E+00
       204  6.242789E-07 -1.723991E-05 -6.617445E-24
       205  2.349995E-07 -1.586667E-05  0.000000E+00
       206 -1.839358E-07 -1.456456E-05  0.000000E+00
       207 -6.169196E-07 -1.328122E-05  0.000000E+00
       208 -1.071478E-06 -1.207401E-05  6.617445E-24
       209 -1.538123E-06 -1.088700E-05  0.000000E+00
       210 -2.017871E-06 -9.779961E-06 -1.323489E-23
       211 -2.507643E-06 -8.694342E-06 -6.617445E-24
       212 -3.001721E-06 -7.691284E-06  1.323489E-23
       213 -3.503669E-06 -6.710502E-06 -6.617445E-24
       214 -4.001087E-06 -5.813695E-06  0.000000E+00
       215 -4.504160E-06 -4.939781E-06  0.000000E+00
       216 -4.993766E-06 -4.150040E-06  1.323489E-23
       217 -5.486851E-06 -3.383515E-06 -6.617445E-24
       218 -5.957828E-06 -2.700176E-06  1.323489E-23
       219 -6.430114E-06 -2.040120E-06  0.000000E+00
       220 -6.871817E-06 -1.461120E-06  0.000000E+00
       221 -7.312779E-06 -9.051702E-07 -6.617445E-24
       222 -7.715217E-06 -4.271237E-07  0.000000E+00
       223 -8.114891E-06  2.838190E-08  6.617445E-24
       224 -8.468634E-06  4.101611E-07  0.000000E+00
       225 -8.817743E-06  7.701026E-07  0.000000E+00
       226 -9.114203E-06  1.061451E-06  0.000000E+00
       227 -9.404334E-06  1.331903E-06  6.617445E-24
       228 -9.635887E-06  1.539722E-06  0.000000E+00
       229 -9.859572E-06  1.727760E-06  6.617445E-24
       230 -1.001963E-05  1.859857E-06  0.000000E+00
       231 -1.017051E-05  1.973441E-06  0.000000E+00
       232 -1.025370E-05  2.038388E-06  0.000000E+00
       233 -1.032661E-05  2.086274E-06  6.617445E-24
       234 -1.032881E-05  2.093284E-06  0.000000E+00
       235 -1.031985E-05  2.084767E-06  6.617445E-24
       236 -1.023829E-05  2.043496E-06 -1.323489E-23
       237 -1.014493E-05  1.988320E-06  0.000000E+00
       238 -9.978205E-06  1.908730E-06  0.000000E+00
       239 -9.799309E-06  1.816892E-06 -1.323489E-23
       240 -9.547473E-06  1.709039E-06 -1.323489E-23
       241 -9.283360E-06  1.590615E-06  0.000000E+00
       242 -8.947913E-06  1.464498E-06 -6.617445E-24
       243 -8.600326E-06  1.329472E-06  3.308722E-24
       244 -8.184210E-06  1.194828E-06  0.000000E+00
       245 -7.756362E-06  1.052879E-06  0.000000E+00
       246 -7.263943E-06  9.190350E-07  0.000000E+00
       247 -6.760444E-06  7.793969E-07  0.000000E+00
       248 -6.197446E-06  6.550421E-07  0.000000E+00
       249 -5.624263E-06  5.262902E-07  9.926167E-24
       250 -4.997778E-06  4.193361E-07 -3.308722E-24
       251 -4.362226E-06  3.092250E-07 -1.654361E-24
       252 -3.680541E-06  2.266378E-07  0.000000E+00
       253 -2.991113E-06  1.419546E-07  1.654361E-24
       254 -2.263679E-06  8.955961E-08 -1.654361E-24
       255 -1.530009E-06  3.591996E-08  8.271806E-25
       256 -7.672906E-07  1.827321E-08  8.271806E-25

 forces (fx,fy,fz) for set NFIX and time  0.2000000E+01

         1 -4.989015E-09  3.441432E-09  3.015204E-10
        65  5.233897E-09 -9.906765E-11 -8.981360E-11

 total force (fx,fy,fz) for set NFIX and time  0.2000000E+01

        2.448823E-10  3.342365E-09  2.117068E-10
```

### FILE: egm/fea.py
<!-- sha256 b9761edf3d4351bab0f5b1c199e6d1c4454e42207fafafcd3576093af3e65028 | 26263 байт | 457 строк -->
```python
"""МКЭ в порядке расчётов — реестр проверок (CP-139, Д-155, Д-154 в ред.).

Формула калькулятора считает всегда. Реестр её не заменяет: ставит метку у предела и, при
limits.fea_apply, вносит поправку C = величина_МКЭ / величина_формулы.

Ключ — на пару (ограничитель, постановка): {limiter, form, params, coords, cat, hash}.
  params — размерные величины, от которых зависит расчёт: hash и метка «проверено»;
  coords — безразмерные координаты: область калибровки;
  cat    — категории (схема опоры, число опорных зубьев N): C переносится только внутри своей.
E и материал в ключ не входят: C — отношение откликов одной линейной задачи.

Источник истины — fea/<ID>/<Р>/result.yaml. fea/registry.yaml — производный индекс
(write_registry); check_registry сверяет его с result.yaml. calc читает result.yaml напрямую
(build_registry), поэтому устаревший индекс на числа не влияет.

Статусы (Д-155):
  проверено     — принятый прогон C с тем же hash;
  калибровано   — coords внутри области (покоординатно) >= 2 разных принятых прогонов C той же
                  формы и категории; C — обратные квадраты расстояний в нормированных coords;
  экстраполяция — прогоны есть, coords вне области: C не применяется;
  не проверено  — прогонов C нет или у предела нет постановки.
Прогон C с поправкой вне [C_MIN, C_MAX] — «модель неверна»: в область не входит.
V (решатель) и K (паритет кода) на числа не влияют: K вне допуска — ошибка в коде.
Шаг 2 (после первого C): поправка внутри ring_fit, чтобы подбор D под M_req видел её.
"""
import hashlib
import json
import math
from pathlib import Path

import yaml

from egm import ptk_force

FEA_REV = 1                     # версия схемы ключа; смена снимает все метки «проверено»
C_MIN, C_MAX = 0.7, 1.4         # Д-155 п. 4
KINDS = ("V", "K", "C")
RUN_STATUS = ("pending", "accepted", "returned", "rejected")
ST_OK, ST_CAL, ST_EXT, ST_NO = "проверено", "калибровано", "экстраполяция", "не проверено"
# метка предела в M_by -> (код поля, постановка); None — постановки ещё нет
LIMITERS = {
    "венец (овализация)": ("M_ov", "M_ov/1"),
    "сепаратор": ("M_sep", None),       # Р-3 после CP-137 и CAD пояса (OQ-46)
    "контакт": ("M_H", None),           # Герц аналитически, вне МКЭ
    "крепление": ("t_hold", None),      # Р-4 (зубья, CP-135/CP-136)
    "подшипник": ("M_B", None),         # каталог C0, вне МКЭ
    "обод": ("rim", None),              # OQ-48
}
QTY = {"M_ov/1": ("w1", "s1")}         # поправляемые величины постановки (на 1 Н·м)
QTY_K = {"M_ov/1": ("w1", "M1")}       # K — паритет кода (Д-155 п. 6): M1 = max|M| на 1 Н·м, Н·мм
K_TOL = 0.05                           # K вне ±5 % — ошибка в коде, не повод калибровать (Д-160)
REQ = ("run", "kind", "form", "config", "geom_sha", "key", "results", "formula", "status")
ROOT = Path(__file__).resolve().parents[1]
_REG = {}

GLOSS = {"fea": "CP-139 (Д-155): МКЭ-метки пределов {код: {status, run, C, key, applied}}",
         "calib_rev": "CP-139: ревизия калибровки — хэш принятых прогонов C; 0 — их нет"}
for _lbl, (_code, _form) in LIMITERS.items():
    GLOSS[f"fea.{_code}"] = f"метка предела «{_lbl}»; постановка {_form or 'не определена'}"
    GLOSS[f"fea.{_code}.status"] = "проверено | калибровано | экстраполяция | не проверено (Д-155)"
    GLOSS[f"fea.{_code}.run"] = "прогоны fea/<ID>/<Р>, давшие метку; null — нет"
    GLOSS[f"fea.{_code}.C"] = "поправка C = МКЭ/формула по величинам постановки; null — нет"
    GLOSS[f"fea.{_code}.key"] = "hash ключа (ограничитель, постановка); null — постановки нет"
    GLOSS[f"fea.{_code}.applied"] = "C применена (limits.fea_apply и статус проверено|калибровано)"
GLOSS["fea.M_ov.C.w1"] = "C прогиба венца на 1 Н·м"
GLOSS["fea.M_ov.C.s1"] = "C напряжения венца на 1 Н·м"


def _g(r, k):
    return r[k] if isinstance(r, dict) else getattr(r, k)


def _hash(form, params):
    raw = json.dumps({"form": form, "rev": FEA_REV, "p": params}, sort_keys=True,
                     ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha1(raw.encode("ascii")).hexdigest()[:10]


def ring_key(r, lim, mode=None):
    """M_ov/1: ключ овализации венца .01 по записи (PtkResult или строка ptk_configs)."""
    ro = _g(r, "ring_ov")
    t, b, Rc = float(ro["t"]), float(ro["b"]), float(ro["Rc"])
    mode = str(mode or ro.get("mode") or lim.ring_ov_mode)
    depth = (float(_g(r, "d_root")) - float(_g(r, "d_tip"))) / 2
    params = {"n": int(_g(r, "n")), "z": int(_g(r, "z")), "a_w": round(float(_g(r, "a_w")), 3),
              "R_sum": round(float(_g(r, "R_sum")), 3), "d_root": round(float(_g(r, "d_root")), 2),
              "t": round(t, 3), "b": round(b, 3), "mode": mode, "rows": int(lim.rows),
              "phases": [round(float(p), 3) for p in lim.row_phases] if mode == "pack" else [],
              "N": None}                                 # опорные зубья — CP-136
    coords = {"t_Rc": round(t / Rc, 5), "b_Rc": round(b / Rc, 5), "n": int(_g(r, "n")),
              "depth_t": round(depth / t, 5) if t else 0.0}
    return {"limiter": "M_ov", "form": "M_ov/1", "params": params, "coords": coords,
            "cat": {"mode": mode, "N": None}, "hash": _hash("M_ov/1", params)}


def check_run(d):
    """Проверка result.yaml -> список ошибок (пусто — годен)."""
    err = [f"нет поля {k}" for k in REQ if k not in d]
    if err:
        return err
    if d["kind"] not in KINDS:
        err.append(f"kind {d['kind']!r}: допустимы {KINDS}")
    if d["status"] not in RUN_STATUS:
        err.append(f"status {d['status']!r}: допустимы {RUN_STATUS}")
    key = d["key"] or {}
    if key.get("hash") != _hash(d["form"], key.get("params")):
        err.append("key.hash не совпадает с key.params — ключ правлен руками")
    qty = (QTY_K if d["kind"] == "K" else QTY if d["kind"] == "C" else {}).get(d["form"], ())
    for q in qty:
        f, m = (d["formula"] or {}).get(q), (d["results"] or {}).get(q)
        if not f or m is None:
            err.append(f"нет {q} в results/formula")
            continue
        c = (d.get("C") or {}).get(q)
        if c is None or abs(c - m / f) > 1e-3 * max(1.0, abs(m / f)):
            err.append(f"C.{q} = {c} не равно results/formula = {m / f:.4f}")
        if d["kind"] == "K" and d["status"] == "accepted" and abs(m / f - 1) > K_TOL:
            err.append(f"K: {q} МКЭ/формула = {m / f:.4f} вне ±{K_TOL:.0%} — ошибка в коде (Д-155)")
    return err


def calib_rev(runs):
    use = sorted([x["form"], x["hash"], json.dumps(x["C"], sort_keys=True)]
                 for x in runs if x["usable"])
    return hashlib.sha1(json.dumps(use).encode("ascii")).hexdigest()[:8] if use else "0"


def build_registry(base=None):
    """Индекс по fea/<ID>/<Р>/result.yaml; ошибка в любом прогоне — ValueError."""
    base = Path(base) if base else ROOT / "fea"
    runs = []
    for p in sorted(base.glob("*/*/result.yaml")) if base.exists() else []:
        d = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        e = check_run(d)
        if e:
            raise ValueError(f"{p}: {'; '.join(e)} (CP-139, Д-155)")
        c = {k: float(v) for k, v in (d.get("C") or {}).items()}
        in_c = bool(c) and all(C_MIN <= v <= C_MAX for v in c.values())
        runs.append({"run": d["run"], "path": p.parent.relative_to(base).as_posix(),
                     "kind": d["kind"], "form": d["form"], "config": d["config"],
                     "hash": d["key"]["hash"], "coords": d["key"].get("coords") or {},
                     "cat": d["key"].get("cat") or {}, "C": c, "status": d["status"],
                     "usable": d["kind"] == "C" and d["status"] == "accepted" and in_c,
                     "why": "" if in_c or d["kind"] != "C" else
                     f"C вне [{C_MIN}, {C_MAX}] — модель неверна, не калибровать"})
    return {"rev": FEA_REV, "calib_rev": calib_rev(runs), "runs": runs}


def write_registry(base=None):
    base = Path(base) if base else ROOT / "fea"
    base.mkdir(parents=True, exist_ok=True)
    txt = ("# fea/registry.yaml — производный индекс (CP-139, Д-155). НЕ ПРАВИТЬ:\n"
           "# python -m egm.fea --build; источник — fea/<ID>/<Р>/result.yaml\n")
    txt += yaml.safe_dump(build_registry(base), allow_unicode=True, sort_keys=False)
    (base / "registry.yaml").write_text(txt, encoding="utf-8")


def check_registry(base=None):
    """registry.yaml == build_registry -> список расхождений."""
    base = Path(base) if base else ROOT / "fea"
    reg, f = build_registry(base), base / "registry.yaml"
    if not f.exists():
        return [] if not reg["runs"] else ["fea/registry.yaml нет — python -m egm.fea --build"]
    if yaml.safe_load(f.read_text(encoding="utf-8")) != reg:
        return ["fea/registry.yaml устарел или правлен руками — python -m egm.fea --build"]
    return []


def registry(lim):
    p = Path(getattr(lim, "fea_dir", "") or "fea")
    p = p if p.is_absolute() else ROOT / p
    if str(p) not in _REG:
        _REG[str(p)] = build_registry(p)
    return _REG[str(p)]


def _inside(c, pts):
    for k, v in c.items():
        vs = [q.get(k) for q in pts]
        if v is None or any(x is None for x in vs):
            return False
        if not min(vs) - 1e-9 <= v <= max(vs) + 1e-9:
            return False
    return True


def _idw(c, use):
    keys = list(c)
    span = {k: (max(x["coords"][k] for x in use) - min(x["coords"][k] for x in use)) or 1.0
            for k in keys}
    acc, ws = {}, 0.0
    for x in use:
        d2 = sum(((c[k] - x["coords"][k]) / span[k]) ** 2 for k in keys)
        if d2 < 1e-18:
            return dict(x["C"])
        ws += 1.0 / d2
        for q, v in x["C"].items():
            acc[q] = acc.get(q, 0.0) + v / d2
    return {q: round(v / ws, 4) for q, v in acc.items()}


def status(key, reg):
    """Метка предела по ключу и реестру (Д-155)."""
    out = {"status": ST_NO, "run": None, "C": None, "key": key and key["hash"], "applied": False}
    if key is None:
        return out
    use = [x for x in reg["runs"] if x["usable"] and x["form"] == key["form"]
           and x["cat"] == key["cat"]]
    hit = [x for x in use if x["hash"] == key["hash"]]
    if hit:
        return {**out, "status": ST_OK, "run": hit[-1]["run"], "C": dict(hit[-1]["C"])}
    pts = [x["coords"] for x in use]
    if len({json.dumps(q, sort_keys=True) for q in pts}) >= 2 and _inside(key["coords"], pts):
        return {**out, "status": ST_CAL, "run": ", ".join(x["run"] for x in use),
                "C": _idw(key["coords"], use)}
    if use:
        return {**out, "status": ST_EXT, "run": ", ".join(x["run"] for x in use)}
    return out


def apply_ring(ro, C):
    """M_w / C_w1, M_s / C_s1; отклики w_k, s_k × C."""
    cw, cs = float(C.get("w1", 1.0)), float(C.get("s1", 1.0))
    fl = lambda x: math.floor(10 * x) / 10
    o = dict(ro)
    o["M_w"], o["M_s"] = fl(ro["M_w"] / cw), fl(ro["M_s"] / cs)
    o["w_k"], o["s_k"] = round(ro["w_k"] * cw, 5), round(ro["s_k"] * cs, 2)
    o["M_ov"], o["by"] = min((o["M_w"], "жёсткость"), (o["M_s"], "прочность"))
    return o


def ring_status(r, lim, reg=None):
    """-> (ring_ov с поправкой или без, метка M_ov)."""
    reg = registry(lim) if reg is None else reg
    st = status(ring_key(r, lim), reg)
    ro = _g(r, "ring_ov")
    if getattr(lim, "fea_apply", False) and st["status"] in (ST_OK, ST_CAL) and st["C"]:
        ro, st["applied"] = apply_ring(ro, st["C"]), True
    return ro, st


MARK = {ST_OK: "[✓]", ST_CAL: "[≈]", ST_EXT: "[⚠]", ST_NO: "[н/п]"}


def mark(r):
    """Суффикс метки у M в SPEC-10 по fea[код M_by]; без постановки — «не проверено»."""
    code = LIMITERS.get(str(_g(r, "M_by")), (None, None))[0]
    if not code:
        return ""
    d = (_g(r, "fea") or {}).get(code) or {}
    return " " + MARK.get(d.get("status"), MARK[ST_NO])


def marks(cand, have=None):
    """Метка у каждого предела из cand [(M, метка M_by)]; без постановки — «не проверено»."""
    out = {}
    for _, lbl in cand:
        code = LIMITERS.get(lbl, (lbl, None))[0]
        out[code] = (have or {}).get(code) or status(None, None)
    return out


def ring_load(r, lim, mode=None):
    """Экспорт нагрузки M_ov/1 (load.yaml): силы тел на венец, Н на 1 Н·м выходного момента пакета.

    Те же силы, что в ptk_force.ring_unit (общая ring_loads), положения генератора j_W (худший
    прогиб) и j_M (худший момент). φ — угол тела на венце; z_c — середина ряда от торца пакета.
    F_r — по радиусу наружу, F_t — по возрастанию φ (знак ring_unit; проверяет K-прогон).
    free — кольцо I = b·t³/12, силы ряда 1; pack — одно кольцо I·rows, силы всех рядов.
    harm — коэффициенты Фурье (Н/рад) для распределённой реакции K-прогона: она снимает
    m = 0 окружную (момент) и m = 1 (радиальную и окружную) — как отброшено в формуле."""
    ro = _g(r, "ring_ov")
    n, z = int(_g(r, "n")), int(_g(r, "z"))
    a, R = float(_g(r, "a_w")), float(_g(r, "R_sum"))
    mode = str(mode or ro.get("mode") or lim.ring_ov_mode)
    u1 = ptk_force.ring_unit(n, z, a, R, lim.rows, lim.row_phases, mode, lim.ring_harm)
    pitch = (float(_g(r, "width")) - (lim.rows + 1) * lim.row_gap) / lim.rows
    rows = [{"row": i + 1, "phase": float(p),
             "z_c": round(lim.row_gap * (i + 1) + pitch * (i + 0.5), 3)}
            for i, p in enumerate(lim.row_phases)]
    act = rows if mode == "pack" else rows[:1]
    cases = []
    for j in sorted({u1["j_W"], u1["j_M"]}):
        k, loads = ptk_force.ring_loads(n, z, a, R, lim.rows, j)
        bodies, fx, fy, tq = [], 0.0, 0.0, 0.0
        h = dict.fromkeys(("A_r0", "A_r1", "B_r1", "A_t0", "A_t1", "B_t1"), 0.0)
        for rw in act:
            for p, fr, ft in loads:
                q = (p + math.radians(rw["phase"])) % (2 * math.pi)
                Fr, Ft, c, s = k * fr, k * ft, math.cos(q), math.sin(q)
                bodies.append({"row": rw["row"], "z_c": rw["z_c"], "phi": round(math.degrees(q), 4),
                               "F_r": round(Fr, 6), "F_t": round(Ft, 6)})
                fx, fy, tq = fx + Fr * c - Ft * s, fy + Fr * s + Ft * c, tq + Ft
                h["A_r0"] += Fr / (2 * math.pi)
                h["A_r1"] += Fr * c / math.pi
                h["B_r1"] += Fr * s / math.pi
                h["A_t0"] += Ft / (2 * math.pi)
                h["A_t1"] += Ft * c / math.pi
                h["B_t1"] += Ft * s / math.pi
        cases.append({"j": j, "tags": [t for t in ("j_W", "j_M") if u1[t] == j],
                      "F_x": round(fx, 6), "F_y": round(fy, 6), "sum_F_t": round(tq, 6),
                      "harm": {kk: round(v, 6) for kk, v in h.items()}, "bodies": bodies})
    return {"form": "M_ov/1", "config": _g(r, "id"), "key": ring_key(r, lim, mode),
            "unit": "Н на 1 Н·м; мм; МПа", "E": lim.E_mod, "mode": mode,
            "ring": {k: ro[k] for k in ("Rc", "t", "b", "I")}, "rows": rows,
            "formula": _ring_formula(ro, u1, n, mode, lim),
            "cases": cases}


def _ring_formula(ro, u1, n, mode, lim):
    """Эталон K для mode экспорта (Д-160 ред. rev16.6), а не для mode записи ptk_configs.

    Формулы — `ptk.ring_ov`: w1 — прогиб (общий для рядов пакета), s1 — одно кольцо b × t
    (нужно только для C). M1 — момент в сечении балки K-модели: free — одно кольцо,
    pack — балка I·rows (`ring_unit` делит Mb на rows — умножаем обратно)."""
    t, b, Rc = float(ro["t"]), float(ro["b"]), float(ro["Rc"])
    I, A, Ws = b * t ** 3 / 12, b * t, b * t ** 2 / 6
    k = int(lim.rows) if mode == "pack" else 1
    w1 = Rc ** 3 * u1["W"] / (lim.E_mod * I)
    s1 = Rc * (u1["Mb"] + 2 * math.pi * u1["F"] / (12 * n)) / Ws + u1["N"] / A
    return {"w1": w1, "s1": s1, "W": u1["W"], "Mb": u1["Mb"],
            "M1": Rc * u1["Mb"] * k, "M1_ring": Rc * u1["Mb"], "beam_k": k}


def self_test():
    import tempfile
    from types import SimpleNamespace as NS
    lim = NS(rows=4, row_phases=(0, 90, 180, 270), ring_ov_mode="free", ring_harm=12,
             row_gap=1.0, E_mod=210000.0, fea_apply=False, fea_dir="")
    ro = {"mode": "free", "b": 20.0, "t": 14.05, "Rc": 94.475, "I": 4622.5, "w_k": 0.07839,
          "s_k": 46.41, "w_allow": 0.07, "sig_allow": 101.8, "M_w": 892.9, "M_s": 2193.4,
          "M_ov": 892.9, "by": "жёсткость"}
    r = {"id": "PTK-032-R7X20-22M5P2-00AD4E", "n": 32, "z": 33, "a_w": 1.4, "R_sum": 82.55,
         "d_root": 174.9, "d_tip": 169.3, "width": 105.0, "ring_ov": ro}
    rt = lambda t, Rc: {**r, "ring_ov": {**ro, "t": t, "Rc": Rc}}
    k0 = ring_key(r, lim)
    assert k0 == ring_key(dict(r), lim) and len(k0["hash"]) == 10
    assert abs(k0["coords"]["t_Rc"] - 0.14872) < 1e-5 and abs(k0["coords"]["depth_t"] - 0.19929) < 1e-5
    k194 = ring_key(rt(9.55, 92.225), lim)                       # Ø194
    km, kx = ring_key(rt(11.8, 93.35), lim), ring_key(rt(16.0, 95.45), lim)
    assert k194["hash"] != k0["hash"]
    assert status(None, None)["status"] == ST_NO
    with tempfile.TemporaryDirectory() as tmp:
        def put(name, key, C, kind="C", st="accepted"):
            d = {"run": name, "kind": kind, "form": "M_ov/1", "config": r["id"],
                 "geom_sha": "f8de311", "key": key, "results": {q: 2.0 * v for q, v in C.items()},
                 "formula": {q: 2.0 for q in C}, "C": C, "status": st}
            p = Path(tmp) / r["id"] / name
            p.mkdir(parents=True)
            (p / "result.yaml").write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
        e0 = build_registry(tmp)
        assert e0["runs"] == [] and e0["calib_rev"] == "0" and status(k0, e0)["status"] == ST_NO
        put("R1-a", k0, {"w1": 1.1, "s1": 0.9})
        reg = build_registry(tmp)
        s0 = status(k0, reg)
        assert s0["status"] == ST_OK and s0["C"]["w1"] == 1.1 and reg["calib_rev"] != "0"
        assert status(km, reg)["status"] == ST_EXT                # одна точка — не область
        put("R2-a", k194, {"w1": 1.3, "s1": 1.0})
        put("R9-bad", kx, {"w1": 1.6, "s1": 1.0})                 # вне 0.7…1.4
        pk = Path(tmp) / r["id"] / "K-x"                          # K не калибрует
        pk.mkdir(parents=True)
        (pk / "result.yaml").write_text(yaml.safe_dump(
            {"run": "K-x", "kind": "K", "form": "M_ov/1", "config": r["id"], "geom_sha": "f8de311",
             "key": kx, "results": {"w1": 2.0, "M1": 200.0}, "formula": {"w1": 2.0, "M1": 200.0},
             "C": {"w1": 1.0, "M1": 1.0}, "status": "accepted"}, allow_unicode=True), encoding="utf-8")
        reg = build_registry(tmp)
        sm = status(km, reg)
        assert sm["status"] == ST_CAL and 1.1 < sm["C"]["w1"] < 1.3
        assert status(kx, reg)["status"] == ST_EXT
        bad = [x for x in reg["runs"] if x["run"] == "R9-bad"][0]
        assert not bad["usable"] and "модель неверна" in bad["why"]
        d = {"run": "x", "kind": "C", "form": "M_ov/1", "config": "c", "geom_sha": "s",
             "key": {**k0, "hash": "0" * 10}, "results": {"w1": 2.2, "s1": 1.8},
             "formula": {"w1": 2.0, "s1": 2.0}, "C": {"w1": 1.2, "s1": 0.9}, "status": "accepted"}
        e = check_run(d)
        assert any("руками" in x for x in e) and any("C.w1" in x for x in e)
        dk = {"run": "K-neg", "kind": "K", "form": "M_ov/1", "config": "c", "geom_sha": "s",
              "key": k0, "results": {"w1": 2.16, "M1": 216.0},
              "formula": {"w1": 2.0, "M1": 200.0}, "C": {"w1": 1.08, "M1": 1.08},
              "status": "accepted"}
        assert any("вне ±" in x for x in check_run(dk))           # K 1.08 — ошибка в коде
        dk["results"], dk["C"] = {"w1": 2.0, "M1": 200.0}, {"w1": 1.0, "M1": 1.0}
        assert check_run(dk) == [] and check_run({**dk, "status": "pending"}) == []
        assert check_registry(tmp) == ["fea/registry.yaml нет — python -m egm.fea --build"]
        write_registry(tmp)
        assert check_registry(tmp) == []
        lim.fea_apply = True
        o, st = ring_status(r, lim, reg)
        assert st["applied"] and o["M_w"] == 811.7 and o["M_s"] == 2437.1 and o["M_ov"] == 811.7
        lim.fea_apply = False
        o, st = ring_status(r, lim, reg)
        assert not st["applied"] and o["M_ov"] == 892.9
    m = marks([(735.1, "сепаратор"), (892.9, "венец (овализация)")], {"M_ov": s0})
    assert list(m) == ["M_sep", "M_ov"] and m["M_sep"]["status"] == ST_NO and m["M_ov"] is s0
    L = ring_load(r, lim)
    assert L["rows"][0]["z_c"] == 13.5 and L["cases"]
    # rev16.6 (Д-162): w1 и s1 считаются из ring_unit по формулам ring_ov, а не берутся из
    # округлённых w_k/s_k записи — сверка с записью, допуск 1e-3.
    assert abs(L["formula"]["w1"] / (ro["w_k"] / 1000) - 1) < 1e-3
    assert abs(L["formula"]["s1"] / (ro["s_k"] / 1000) - 1) < 1e-3
    assert abs(L["formula"]["M1"] - 94.475 * L["formula"]["Mb"]) < 1e-9
    P = ring_load(r, lim, "pack")
    assert P["formula"]["beam_k"] == 4
    assert abs(P["formula"]["M1"] - 4 * P["formula"]["M1_ring"]) < 1e-9   # балка I·rows
    assert P["formula"]["w1"] < L["formula"]["w1"]                        # ряды гасят m = 2
    for c in P["cases"]:                                                  # фазы через 90°: m = 1 = 0
        h = c["harm"]
        assert all(abs(h[k]) < 1e-9 for k in ("A_r1", "B_r1", "A_t1", "B_t1"))
        assert abs(c["F_x"]) < 1e-9 and abs(c["F_y"]) < 1e-9
        assert h["A_t0"] > 0
    assert ring_key(r, lim, "pack")["params"]["mode"] == "pack"   # --mode: свой cat в ключе
    assert ring_key(r, lim, "pack")["hash"] != k0["hash"]
    for c in L["cases"]:
        h = c["harm"]
        assert abs(c["F_x"] - math.pi * (h["A_r1"] - h["B_t1"])) < 1e-4 * max(1.0, abs(c["F_x"]))
        assert abs(c["sum_F_t"] - 2 * math.pi * h["A_t0"]) < 1e-4 * max(1.0, c["sum_F_t"])
        assert 0 < len(c["bodies"]) < 32
    return True


def export(cid, base=None, mode=None):
    """Экспорт нагрузки M_ov/1 по записи ptk_configs.

    Без mode — fea/<ID>/M_ov-1/load.yaml (режим из ring_ov/mode лимитов: постановка C).
    С mode — fea/<ID>/M_ov-1-K-<mode>/load.yaml: отдельная постановка K (свой cat в ключе)."""
    import dataclasses
    from egm import ptk, ptk_doc
    lim_kw = yaml.safe_load((ROOT / "specs/ptk_input.yaml").read_text(encoding="utf-8"))["limits"]
    names = {f.name for f in dataclasses.fields(ptk.PtkLimits)}
    lim = ptk.PtkLimits(**{k: v for k, v in lim_kw.items() if k in names})
    rows = ptk_doc.load_specs()
    row = [x for x in rows if _g(x, "id") == cid]
    if not row:
        raise SystemExit(f"нет исполнения {cid} в specs/ptk_configs.yaml")
    d = ring_load(row[0], lim, mode)
    sub = "M_ov-1" if not mode else f"M_ov-1-K-{mode}"
    p = (Path(base) if base else ROOT / "fea") / cid / sub
    p.mkdir(parents=True, exist_ok=True)
    (p / "load.yaml").write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False),
                                 encoding="utf-8")
    return p / "load.yaml"


if __name__ == "__main__":
    import sys
    if "--export" in sys.argv:
        md = sys.argv[sys.argv.index("--mode") + 1] if "--mode" in sys.argv else None
        print(export(sys.argv[sys.argv.index("--export") + 1], mode=md))
    elif "--build" in sys.argv:
        write_registry()
        print("fea/registry.yaml записан")
    elif "--check" in sys.argv:
        e = check_registry()
        print("\n".join(e) or "fea/registry.yaml совпадает с result.yaml")
        sys.exit(1 if e else 0)
    else:
        print(self_test())
```

### FILE: fea/registry.yaml
<!-- sha256 9ffffa3ee5dfc93c055182324f3a2fb1fcff20d8d806764f3e8c0f097ffd0822 | 206 байт | 5 строк -->
```yaml
# fea/registry.yaml — производный индекс (CP-139, Д-155). НЕ ПРАВИТЬ:
# python -m egm.fea --build; источник — fea/<ID>/<Р>/result.yaml
rev: 1
calib_rev: '0'
runs: []
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1/load.yaml
<!-- sha256 19f5c395320eb5cd76188e5f7b4ca65145338245fc9b53e3f563038bf2e12897 | 2166 байт | 146 строк -->
```yaml
form: M_ov/1
config: PTK-032-R7X20-22M6P2-6E6851
key:
  limiter: M_ov
  form: M_ov/1
  params:
    n: 32
    z: 33
    a_w: 1.4
    R_sum: 81.55
    d_root: 172.9
    t: 15.05
    b: 20.0
    mode: free
    rows: 4
    phases: []
    N: null
  coords:
    t_Rc: 0.16015
    b_Rc: 0.21282
    n: 32
    depth_t: 0.18605
  cat:
    mode: free
    N: null
  hash: 6cf8c9ad79
unit: Н на 1 Н·м; мм; МПа
E: 210000.0
mode: free
ring:
  Rc: 93.975
  t: 15.05
  b: 20.0
  I: 5681.4
rows:
- row: 1
  phase: 0.0
  z_c: 15.0
- row: 2
  phase: 90.0
  z_c: 44.0
- row: 3
  phase: 180.0
  z_c: 73.0
- row: 4
  phase: 270.0
  z_c: 102.0
formula:
  w1: 6.286207179171638e-05
  s1: 0.040536145316021926
  W: 0.09037102981308606
  Mb: 0.2840278431619452
  M1: 26.691516561143796
  M1_ring: 26.691516561143796
  beam_k: 1
cases:
- j: 0
  tags:
  - j_W
  - j_M
  F_x: -2.683844
  F_y: 5.579946
  sum_F_t: 3.161771
  harm:
    A_r0: 1.127195
    A_r1: -0.0
    B_r1: 1.776283
    A_t0: 0.503212
    A_t1: -0.000131
    B_t1: 0.854294
  bodies:
  - row: 1
    z_c: 15.0
    phi: 11.25
    F_r: 0.136098
    F_t: 0.015035
  - row: 1
    z_c: 15.0
    phi: 22.5
    F_r: 0.266963
    F_t: 0.057851
  - row: 1
    z_c: 15.0
    phi: 33.75
    F_r: 0.38756
    F_t: 0.121936
  - row: 1
    z_c: 15.0
    phi: 45.0
    F_r: 0.493257
    F_t: 0.197538
  - row: 1
    z_c: 15.0
    phi: 56.25
    F_r: 0.579992
    F_t: 0.273154
  - row: 1
    z_c: 15.0
    phi: 67.5
    F_r: 0.644437
    F_t: 0.337275
  - row: 1
    z_c: 15.0
    phi: 78.75
    F_r: 0.68412
    F_t: 0.38014
  - row: 1
    z_c: 15.0
    phi: 90.0
    F_r: 0.697519
    F_t: 0.395221
  - row: 1
    z_c: 15.0
    phi: 101.25
    F_r: 0.68412
    F_t: 0.380217
  - row: 1
    z_c: 15.0
    phi: 112.5
    F_r: 0.644437
    F_t: 0.33741
  - row: 1
    z_c: 15.0
    phi: 123.75
    F_r: 0.579992
    F_t: 0.273312
  - row: 1
    z_c: 15.0
    phi: 135.0
    F_r: 0.493257
    F_t: 0.197684
  - row: 1
    z_c: 15.0
    phi: 146.25
    F_r: 0.38756
    F_t: 0.122041
  - row: 1
    z_c: 15.0
    phi: 157.5
    F_r: 0.266963
    F_t: 0.057907
  - row: 1
    z_c: 15.0
    phi: 168.75
    F_r: 0.136098
    F_t: 0.01505
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-pack/load.yaml
<!-- sha256 a6e984ab3708520081e11b6d75fd1d04658c1df089fbeece8dcc6781f5ce4d40 | 5615 байт | 375 строк -->
```yaml
form: M_ov/1
config: PTK-032-R7X20-22M6P2-6E6851
key:
  limiter: M_ov
  form: M_ov/1
  params:
    n: 32
    z: 33
    a_w: 1.4
    R_sum: 81.55
    d_root: 172.9
    t: 15.05
    b: 20.0
    mode: pack
    rows: 4
    phases:
    - 0.0
    - 90.0
    - 180.0
    - 270.0
    N: null
  coords:
    t_Rc: 0.16015
    b_Rc: 0.21282
    n: 32
    depth_t: 0.18605
  cat:
    mode: pack
    N: null
  hash: 663f3b4fef
unit: Н на 1 Н·м; мм; МПа
E: 210000.0
mode: pack
ring:
  Rc: 93.975
  t: 15.05
  b: 20.0
  I: 5681.4
rows:
- row: 1
  phase: 0.0
  z_c: 15.0
- row: 2
  phase: 90.0
  z_c: 44.0
- row: 3
  phase: 180.0
  z_c: 73.0
- row: 4
  phase: 270.0
  z_c: 102.0
formula:
  w1: 4.980880151580952e-07
  s1: 0.006606919869812683
  W: 0.0007160554144084799
  Mb: 0.011435686147490635
  M1: 4.29867442284173
  M1_ring: 1.0746686057104324
  beam_k: 4
cases:
- j: 0
  tags:
  - j_W
  - j_M
  F_x: -0.0
  F_y: -0.0
  sum_F_t: 12.647085
  harm:
    A_r0: 4.50878
    A_r1: -0.0
    B_r1: 0.0
    A_t0: 2.012846
    A_t1: -0.0
    B_t1: 0.0
  bodies:
  - row: 1
    z_c: 15.0
    phi: 11.25
    F_r: 0.136098
    F_t: 0.015035
  - row: 1
    z_c: 15.0
    phi: 22.5
    F_r: 0.266963
    F_t: 0.057851
  - row: 1
    z_c: 15.0
    phi: 33.75
    F_r: 0.38756
    F_t: 0.121936
  - row: 1
    z_c: 15.0
    phi: 45.0
    F_r: 0.493257
    F_t: 0.197538
  - row: 1
    z_c: 15.0
    phi: 56.25
    F_r: 0.579992
    F_t: 0.273154
  - row: 1
    z_c: 15.0
    phi: 67.5
    F_r: 0.644437
    F_t: 0.337275
  - row: 1
    z_c: 15.0
    phi: 78.75
    F_r: 0.68412
    F_t: 0.38014
  - row: 1
    z_c: 15.0
    phi: 90.0
    F_r: 0.697519
    F_t: 0.395221
  - row: 1
    z_c: 15.0
    phi: 101.25
    F_r: 0.68412
    F_t: 0.380217
  - row: 1
    z_c: 15.0
    phi: 112.5
    F_r: 0.644437
    F_t: 0.33741
  - row: 1
    z_c: 15.0
    phi: 123.75
    F_r: 0.579992
    F_t: 0.273312
  - row: 1
    z_c: 15.0
    phi: 135.0
    F_r: 0.493257
    F_t: 0.197684
  - row: 1
    z_c: 15.0
    phi: 146.25
    F_r: 0.38756
    F_t: 0.122041
  - row: 1
    z_c: 15.0
    phi: 157.5
    F_r: 0.266963
    F_t: 0.057907
  - row: 1
    z_c: 15.0
    phi: 168.75
    F_r: 0.136098
    F_t: 0.01505
  - row: 2
    z_c: 44.0
    phi: 101.25
    F_r: 0.136098
    F_t: 0.015035
  - row: 2
    z_c: 44.0
    phi: 112.5
    F_r: 0.266963
    F_t: 0.057851
  - row: 2
    z_c: 44.0
    phi: 123.75
    F_r: 0.38756
    F_t: 0.121936
  - row: 2
    z_c: 44.0
    phi: 135.0
    F_r: 0.493257
    F_t: 0.197538
  - row: 2
    z_c: 44.0
    phi: 146.25
    F_r: 0.579992
    F_t: 0.273154
  - row: 2
    z_c: 44.0
    phi: 157.5
    F_r: 0.644437
    F_t: 0.337275
  - row: 2
    z_c: 44.0
    phi: 168.75
    F_r: 0.68412
    F_t: 0.38014
  - row: 2
    z_c: 44.0
    phi: 180.0
    F_r: 0.697519
    F_t: 0.395221
  - row: 2
    z_c: 44.0
    phi: 191.25
    F_r: 0.68412
    F_t: 0.380217
  - row: 2
    z_c: 44.0
    phi: 202.5
    F_r: 0.644437
    F_t: 0.33741
  - row: 2
    z_c: 44.0
    phi: 213.75
    F_r: 0.579992
    F_t: 0.273312
  - row: 2
    z_c: 44.0
    phi: 225.0
    F_r: 0.493257
    F_t: 0.197684
  - row: 2
    z_c: 44.0
    phi: 236.25
    F_r: 0.38756
    F_t: 0.122041
  - row: 2
    z_c: 44.0
    phi: 247.5
    F_r: 0.266963
    F_t: 0.057907
  - row: 2
    z_c: 44.0
    phi: 258.75
    F_r: 0.136098
    F_t: 0.01505
  - row: 3
    z_c: 73.0
    phi: 191.25
    F_r: 0.136098
    F_t: 0.015035
  - row: 3
    z_c: 73.0
    phi: 202.5
    F_r: 0.266963
    F_t: 0.057851
  - row: 3
    z_c: 73.0
    phi: 213.75
    F_r: 0.38756
    F_t: 0.121936
  - row: 3
    z_c: 73.0
    phi: 225.0
    F_r: 0.493257
    F_t: 0.197538
  - row: 3
    z_c: 73.0
    phi: 236.25
    F_r: 0.579992
    F_t: 0.273154
  - row: 3
    z_c: 73.0
    phi: 247.5
    F_r: 0.644437
    F_t: 0.337275
  - row: 3
    z_c: 73.0
    phi: 258.75
    F_r: 0.68412
    F_t: 0.38014
  - row: 3
    z_c: 73.0
    phi: 270.0
    F_r: 0.697519
    F_t: 0.395221
  - row: 3
    z_c: 73.0
    phi: 281.25
    F_r: 0.68412
    F_t: 0.380217
  - row: 3
    z_c: 73.0
    phi: 292.5
    F_r: 0.644437
    F_t: 0.33741
  - row: 3
    z_c: 73.0
    phi: 303.75
    F_r: 0.579992
    F_t: 0.273312
  - row: 3
    z_c: 73.0
    phi: 315.0
    F_r: 0.493257
    F_t: 0.197684
  - row: 3
    z_c: 73.0
    phi: 326.25
    F_r: 0.38756
    F_t: 0.122041
  - row: 3
    z_c: 73.0
    phi: 337.5
    F_r: 0.266963
    F_t: 0.057907
  - row: 3
    z_c: 73.0
    phi: 348.75
    F_r: 0.136098
    F_t: 0.01505
  - row: 4
    z_c: 102.0
    phi: 281.25
    F_r: 0.136098
    F_t: 0.015035
  - row: 4
    z_c: 102.0
    phi: 292.5
    F_r: 0.266963
    F_t: 0.057851
  - row: 4
    z_c: 102.0
    phi: 303.75
    F_r: 0.38756
    F_t: 0.121936
  - row: 4
    z_c: 102.0
    phi: 315.0
    F_r: 0.493257
    F_t: 0.197538
  - row: 4
    z_c: 102.0
    phi: 326.25
    F_r: 0.579992
    F_t: 0.273154
  - row: 4
    z_c: 102.0
    phi: 337.5
    F_r: 0.644437
    F_t: 0.337275
  - row: 4
    z_c: 102.0
    phi: 348.75
    F_r: 0.68412
    F_t: 0.38014
  - row: 4
    z_c: 102.0
    phi: 0.0
    F_r: 0.697519
    F_t: 0.395221
  - row: 4
    z_c: 102.0
    phi: 11.25
    F_r: 0.68412
    F_t: 0.380217
  - row: 4
    z_c: 102.0
    phi: 22.5
    F_r: 0.644437
    F_t: 0.33741
  - row: 4
    z_c: 102.0
    phi: 33.75
    F_r: 0.579992
    F_t: 0.273312
  - row: 4
    z_c: 102.0
    phi: 45.0
    F_r: 0.493257
    F_t: 0.197684
  - row: 4
    z_c: 102.0
    phi: 56.25
    F_r: 0.38756
    F_t: 0.122041
  - row: 4
    z_c: 102.0
    phi: 67.5
    F_r: 0.266963
    F_t: 0.057907
  - row: 4
    z_c: 102.0
    phi: 78.75
    F_r: 0.136098
    F_t: 0.01505
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/S7/АНАЛИЗ-S7.md
<!-- sha256 52dfbd7db340874aea0da580bf2de993e9926c9acb551713dd07fc2444a5c194 | 6314 байт | 64 строк -->
```markdown
# Прогон S7 — разбор

Прогон 2 (деки rev16.9 с `*NODE FILE` / `U`), ccx 2.22 из FreeCAD 1.1, 4 шага в каждой деке.
Источник: `S7/out/<дека>/{result.yaml, parse.log, .frd}`.

## Итог

**3.3 % были эффектом края, а не ошибкой модели.** `NRING` — это слой на свободном крае (`z = ±37.625`), а не средняя линия. По средней линии радиальные шаги совпадают с теорией в пределах **+0.68 %**, то есть допуск 1 % выполняется; край отклоняется на **+3.26 %** из-за изгиба полосы по ширине. Тангенциальный шаг (4) почти не зависит от ширины (0.25 %), но даёт **+1.45 %** на средней линии — это отдельный, уже не «краевой» остаток.

## 1. Сверка по `NRING` (слой края)

| Шаг | Компонента | измерено | эталон | отн. | знак | вердикт |
|---|---|---|---|---|---|---|
| 2 | `b₂` | +5.08083e-05 | +4.92039e-05 | 1.0326 | + | вне 1 % |
| 3 | `a₂` | +7.98085e-05 | +7.72889e-05 | 1.0326 | + | `warn: print_set` |
| 4 | `a₂` | −3.93027e-05 | −3.86445e-05 | 1.0170 | − | вне 1 % |

`dD_m2 = 2·A₂` = 1.01617e-04 против эталона 1.03491e-04 → 0.9819 (free); 2.54042e-05 против 2.58727e-05 → 0.9819 (pack).
Отношения free и pack совпадают до 5-го знака на всех шагах — эквивалентное сечение масштабирует точно.

## 2. Профиль по ширине (`.frd`, `DISP` по 1536 узлам)

Амплитуда m=2 по слоям `z` (узлов: 640 / 256 / 640):

| Шаг | Случай | z = −37.625 | z = 0 | z = +37.625 | край / середина |
|---|---|---|---|---|---|
| 2 | free | 5.0808e-05 | 4.9536e-05 | 5.0808e-05 | 1.0257 |
| 2 | pack | 1.2702e-05 | 1.2384e-05 | 1.2702e-05 | 1.0257 |
| 3 | free | 7.9807e-05 | 7.7812e-05 | 7.9807e-05 | 1.0256 |
| 3 | pack | 1.9952e-05 | 1.9453e-05 | 1.9952e-05 | 1.0256 |
| 4 | free | 3.9302e-05 | 3.9204e-05 | 3.9302e-05 | 1.0025 |
| 4 | pack | 9.8256e-06 | 9.8010e-06 | 9.8256e-06 | 1.0025 |

Симметрия по `z` точная (слои −37.625 и +37.625 совпадают до последнего знака). Амплитуда m=1 по слоям не меняется вовсе (`A₁` = 5.125e-05 в шаге 2, 1.129e-04 в шаге 3, 5.558e-05 в шаге 4) — она от ширины не зависит и в сверке не участвует.

## 3. Средняя линия против теории

| Шаг | Случай | A₂ (z = 0) | эталон | отн. |
|---|---|---|---|---|
| 2 | free | 4.9536e-05 | 4.92039e-05 | 1.00675 |
| 2 | pack | 1.2384e-05 | 1.23010e-05 | 1.00675 |
| 3 | free | 7.7812e-05 | 7.72889e-05 | 1.00677 |
| 3 | pack | 1.9453e-05 | 1.93222e-05 | 1.00678 |
| 4 | free | 3.9204e-05 | 3.86445e-05 | 1.01448 |
| 4 | pack | 9.8010e-06 | 9.66112e-06 | 1.01448 |

Выводы:
- Радиальные шаги 2 и 3: **+0.68 %** на средней линии, одинаково для free и pack, при `R/t ≈ 31`. Это в пределах допуска 1 % — CP-139 1d-2 по радиальной податливости **выполнен**.
- Край даёт +2.57 % к средней линии — это изгиб полосы по ширине (свободный край прогибается больше), а не ошибка жёсткости. Множитель одинаков для обоих случаев, то есть геометрический.
- Тангенциальный шаг 4: **+1.45 %** на средней линии при почти нулевом градиенте по ширине (0.25 %). Остаток не краевой: скорее всего теория для тангенциальной нагрузки не учитывает сдвиг/податливость по толщине. Допуск 1 % не выполняется на 0.45 п.п.
- Постоянные +0.68 % у шагов 2 и 3 одинаковы до 4-го знака, что указывает на систематику в эталоне (радиус/модуль), а не на дискретизацию.

## 4. `NRING` — край, а не середина

Амплитуда из `.dat` (5.08083e-05) совпала с краевым слоем, а не со средним (4.9536e-05). Значит `NRING` содержит 256 узлов одного краевого слоя из 1536 узлов модели. Отсюда:
- все прежние сверки шли по краю и давали +3.3 %;
- `ΣRF` по `NRING` не равен нулю при точно уравновешенной нагрузке (`Σ*CLOAD` = −6.7e-11 при `Σ|F|` = 19.62) — реакции остальных слоёв и MPC-узлов в сумму не попадают. Это подтверждает `warn: print_set` и закрывает Q16′ как дефект набора печати.

## 5. Что осталось

1. **Набор печати**: печатать среднюю линию (и, при желании, все слои) вместо краевого слоя — тогда сверка пойдёт по «теоретической» линии, а край останется отдельной диагностикой.
2. **Тангенциальный шаг 4**: +1.45 % — решить, это допуск или недостающий член в теории (сдвиг/толщина).
3. **Шаг 1**: у free в нагрузке есть m=2 (`A₂` = 6.24e-05 на средней линии), у pack — нет (1.02e-11). Наборы нагрузок шага 1 в двух деках различаются по составу гармоник, а не только масштабом `k`; нужно решение модели.
4. Постоянные +0.68 % на радиальных шагах — проверить эталон (`Rc` против средней линии, `E`).
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/S7/out/M_ov-1-K-free/result.yaml
<!-- sha256 7fad172397b9651c4cf4796240c4abfd5e2103aaae3835ed4c51c3596b056ad6 | 9081 байт | 443 строк -->
```yaml
case: "K-free"
steps:
  - index: 1
    t: 1
    name: "load"
    w_abs_max: 0.000152228
    w_rad:
      min: -0.000115939
      max: 0.000116177
      dD: 0.000232116
      at_max: 206
      theta_max_deg: -71.719
    harm:
      a0: 3.55477e-06
      1:
        a: 5.73055e-05
        b: -3.66608e-05
        amp: 6.8029e-05
        phase_deg: -32.6088
      2:
        a: -6.07405e-05
        b: -1.97771e-05
        amp: 6.38792e-05
        phase_deg: -161.965
      3:
        a: 6.54887e-07
        b: 1.31409e-09
        amp: 6.54888e-07
        phase_deg: 0.114969
      4:
        a: -6.52852e-07
        b: 2.29724e-12
        amp: 6.52852e-07
        phase_deg: 180
      5:
        a: 8.20312e-09
        b: -3.59139e-12
        amp: 8.20312e-09
        phase_deg: -0.0250846
      6:
        a: -8.2988e-08
        b: 2.05217e-12
        amp: 8.2988e-08
        phase_deg: 179.999
      7:
        a: 7.86346e-10
        b: -3.99047e-13
        amp: 7.86346e-10
        phase_deg: -0.0290759
      8:
        a: -2.32701e-08
        b: 1.79507e-12
        amp: 2.32701e-08
        phase_deg: 179.996
      9:
        a: 1.52491e-10
        b: -2.48466e-12
        amp: 1.52511e-10
        phase_deg: -0.933485
      10:
        a: -9.5461e-09
        b: 1.50549e-12
        amp: 9.5461e-09
        phase_deg: 179.991
      11:
        a: 4.01781e-11
        b: -2.97233e-12
        amp: 4.02879e-11
        phase_deg: -4.23097
      12:
        a: -4.95282e-09
        b: 1.45032e-12
        amp: 4.95282e-09
        phase_deg: 179.983
    applied:
      sum_abs_F: 19.6235
      sum_Mz: 3.40825e-05
      n_loads: 510
    reaction:
      max_abs_RF: 0.747387
      sum_Mz: -2.17921e-06
      leak: 0.0380863
      verdict: "returned"
      n_nodes: 256
      mom_balance: 3.19033e-05
      mom_tol: 1.84412e-05
      mom_ok: false
    total_force:
      - -0.361903
      - 0.641575
      - -6.89848e-15
  - index: 2
    t: 2
    name: "two-point"
    w_abs_max: 0.000111877
    w_rad:
      min: -8.77834e-05
      max: 9.28626e-05
      dD: 0.000180646
      at_max: 165
      theta_max_deg: -129.375
    harm:
      a0: 1.00384e-06
      1:
        a: 1.3694e-06
        b: -5.12271e-05
        amp: 5.12454e-05
        phase_deg: -88.4687
      2:
        a: -3.84133e-13
        b: 5.08083e-05
        amp: 5.08083e-05
        phase_deg: 90
      3:
        a: 3.81194e-13
        b: 6.65737e-14
        amp: 3.86964e-13
        phase_deg: 9.90651
      4:
        a: -2.62511e-06
        b: 7.75961e-13
        amp: 2.62511e-06
        phase_deg: 180
      5:
        a: 1.16457e-12
        b: -8.86114e-13
        amp: 1.46336e-12
        phase_deg: -37.2673
      6:
        a: -2.53146e-13
        b: -7.29345e-07
        amp: 7.29345e-07
        phase_deg: -90
      7:
        a: -3.65592e-13
        b: 3.24003e-13
        amp: 4.88503e-13
        phase_deg: 138.451
      8:
        a: 3.35392e-07
        b: -3.36332e-13
        amp: 3.35392e-07
        phase_deg: -5.74564e-05
      9:
        a: -1.12838e-12
        b: -1.55791e-13
        amp: 1.13908e-12
        phase_deg: -172.139
      10:
        a: 9.61487e-13
        b: 1.91244e-07
        amp: 1.91244e-07
        phase_deg: 89.9997
      11:
        a: 2.44985e-13
        b: -2.309e-13
        amp: 3.36648e-13
        phase_deg: -43.3047
      12:
        a: -1.22823e-07
        b: -4.81014e-13
        amp: 1.22823e-07
        phase_deg: -180
    applied:
      sum_abs_F: 2.82843
      sum_Mz: 0
      n_loads: 4
    reaction:
      max_abs_RF: 1.27428e-11
      sum_Mz: 5.71469e-10
      leak: 4.50525e-12
      verdict: "ok"
      n_nodes: 2
      mom_balance: 5.71469e-10
      mom_tol: 2.65802e-06
      mom_ok: true
    total_force:
      - 7.85122e-14
      - -5.22483e-12
      - 1.09513e-14
  - index: 3
    t: 3
    name: "m2-radial"
    w_abs_max: 0.000234189
    w_rad:
      min: -0.000167581
      max: 0.000167581
      dD: 0.000335161
      at_max: 121
      theta_max_deg: 168.75
    harm:
      a0: 2.36936e-19
      1:
        a: -7.98096e-05
        b: 7.98096e-05
        amp: 0.000112868
        phase_deg: 135
      2:
        a: 7.98085e-05
        b: 2.64069e-20
        amp: 7.98085e-05
        phase_deg: 1.89579e-14
      3:
        a: -1.66883e-12
        b: -1.66883e-12
        amp: 2.36008e-12
        phase_deg: -135
      4:
        a: 4.68345e-19
        b: 1.97768e-12
        amp: 1.97768e-12
        phase_deg: 90
      5:
        a: -6.59183e-13
        b: 6.59183e-13
        amp: 9.32225e-13
        phase_deg: 135
      6:
        a: 6.55339e-12
        b: -8.99606e-21
        amp: 6.55339e-12
        phase_deg: -7.86519e-08
      7:
        a: -4.37127e-12
        b: -4.37127e-12
        amp: 6.1819e-12
        phase_deg: -135
      8:
        a: 4.60181e-19
        b: 3.12977e-12
        amp: 3.12977e-12
        phase_deg: 90
      9:
        a: 3.16771e-13
        b: -3.1677e-13
        amp: 4.47981e-13
        phase_deg: -45
      10:
        a: 1.29487e-12
        b: 2.80835e-21
        amp: 1.29487e-12
        phase_deg: 1.24265e-07
      11:
        a: -4.92154e-13
        b: -4.92154e-13
        amp: 6.96011e-13
        phase_deg: -135
      12:
        a: 4.59512e-19
        b: 1.52105e-12
        amp: 1.52105e-12
        phase_deg: 90
    applied:
      sum_abs_F: 4.87427
      sum_Mz: -4.16334e-17
      n_loads: 500
    reaction:
      max_abs_RF: 0.0245437
      sum_Mz: -1.0951e-10
      leak: 0.00503536
      verdict: "returned"
      n_nodes: 2
      mom_balance: -1.0951e-10
      mom_tol: 4.5806e-06
      mom_ok: true
    total_force:
      - 0.0245437
      - -0.0245437
      - 4.89911e-15
  - index: 4
    t: 4
    name: "m2-tangent"
    w_abs_max: 0.000115814
    w_rad:
      min: -8.25259e-05
      max: 8.25259e-05
      dD: 0.000165052
      at_max: 121
      theta_max_deg: 168.75
    harm:
      a0: -1.23408e-19
      1:
        a: 3.93026e-05
        b: -3.93026e-05
        amp: 5.55823e-05
        phase_deg: -45
      2:
        a: -3.93027e-05
        b: -8.06612e-21
        amp: 3.93027e-05
        phase_deg: -180
      3:
        a: 1.26665e-13
        b: 1.26665e-13
        amp: 1.79131e-13
        phase_deg: 45.0001
      4:
        a: -2.41698e-19
        b: 6.87633e-14
        amp: 6.87633e-14
        phase_deg: 90.0002
      5:
        a: 6.12884e-14
        b: -6.12886e-14
        amp: 8.66751e-14
        phase_deg: -45.0001
      6:
        a: -6.68289e-13
        b: 4.9391e-21
        amp: 6.68289e-13
        phase_deg: 180
      7:
        a: -8.42606e-14
        b: -8.42603e-14
        amp: 1.19162e-13
        phase_deg: -135
      8:
        a: -2.43254e-19
        b: -2.41149e-13
        amp: 2.41149e-13
        phase_deg: -90.0001
      9:
        a: -2.9161e-14
        b: 2.91608e-14
        amp: 4.12397e-14
        phase_deg: 135
      10:
        a: -2.08633e-14
        b: -1.05864e-21
        amp: 2.08633e-14
        phase_deg: -180
      11:
        a: -3.0118e-13
        b: -3.0118e-13
        amp: 4.25933e-13
        phase_deg: -135
      12:
        a: -2.42245e-19
        b: 4.35269e-13
        amp: 4.35269e-13
        phase_deg: 90
    applied:
      sum_abs_F: 5.33253
      sum_Mz: 4.69208e-14
      n_loads: 504
    reaction:
      max_abs_RF: 2.49693e-12
      sum_Mz: 4.52201e-11
      leak: 4.68245e-13
      verdict: "ok"
      n_nodes: 2
      mom_balance: 4.5267e-11
      mom_tol: 5.01125e-06
      mom_ok: true
    total_force:
      - 1.96479e-12
      - 2.47794e-12
      - -3.11784e-15
header:
  E: 210000
  E_sect: 55813.6
  I: 5681.4
  I_sect: 21376.4
  M1: 26.6915
  N: 256
  Rc: 93.975
  b_sect: 75.25
  case: "K-free"
  config: "PTK-032-R7X20-22M6P2-6E6851"
  expect:
    M1:
      kind: "harm"
      value: 26.6915
    m2_radial:
      kind: "harm"
      value: 7.72894e-05
    m2_tangent:
      kind: "harm"
      value: -3.86447e-05
    maxw:
      kind: "point"
      value: 6.28621e-05
    two_point:
      kind: "dD"
      value: 0.000103491
    w1:
      kind: "harm"
      value: 6.28621e-05
  h: 15.05
  j: 0
  k_sect: 0.265779
  m2_radial_expect: 7.72894e-05
  m2_tangent_expect: -3.86447e-05
  n_el: 128
  rows: 4
  tags:
    - "j_W"
    - "j_M"
  two_point_expect: 0.000103491
  w1: 6.28621e-05
  w_ring: 0.090371
  width: 20
compare:
  2:
    comp: "b"
    ref: 4.92039e-05
    got: 5.08083e-05
    ratio: 1.03261
    A2: 5.08083e-05
    a2_comp: -3.84133e-13
    b2_comp: 5.08083e-05
    axis_deg: 45
    dD_m2: 0.000101617
    dD:
      ref: 0.000103491
      got: 0.000101617
      ratio: 0.981893
      note: "m=2 filtered (2*A2)"
    ok: false
  3:
    comp: "a"
    ref: 7.72889e-05
    got: 7.98085e-05
    ratio: 1.0326
    A2: 7.98085e-05
    a2_comp: 7.98085e-05
    b2_comp: 2.64069e-20
    axis_deg: 9.47897e-15
    dD_m2: 0.000159617
    warn: "print_set"
    leak: 0.00503536
    ok: false
  4:
    comp: "a"
    ref: -3.86445e-05
    got: -3.93027e-05
    ratio: 1.01703
    A2: 3.93027e-05
    a2_comp: -3.93027e-05
    b2_comp: -8.06612e-21
    axis_deg: -90
    dD_m2: 7.86054e-05
    ok: false
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/S7/out/M_ov-1-K-pack/result.yaml
<!-- sha256 98515d269fc97df02aa1f7a9442d6421f85da92407a4e001aec8c82d407afdd5 | 9093 байт | 443 строк -->
```yaml
case: "K-pack"
steps:
  - index: 1
    t: 1
    name: "load"
    w_abs_max: 9.02431e-06
    w_rad:
      min: -3.74921e-07
      max: 8.42201e-06
      dD: 8.79693e-06
      at_max: 97
      theta_max_deg: 135
    harm:
      a0: 3.55478e-06
      1:
        a: -2.93173e-06
        b: 2.93172e-06
        amp: 4.14608e-06
        phase_deg: 135
      2:
        a: -9.22264e-12
        b: 4.5298e-12
        amp: 1.0275e-11
        phase_deg: 153.842
      3:
        a: -1.86784e-12
        b: 3.05865e-14
        amp: 1.86809e-12
        phase_deg: 179.062
      4:
        a: -6.52856e-07
        b: 1.02206e-12
        amp: 6.52856e-07
        phase_deg: 180
      5:
        a: -1.87072e-13
        b: -1.67344e-14
        amp: 1.87819e-13
        phase_deg: -174.888
      6:
        a: -1.38258e-13
        b: 3.71265e-14
        amp: 1.43156e-13
        phase_deg: 164.969
      7:
        a: -6.15791e-14
        b: -5.1193e-15
        amp: 6.17915e-14
        phase_deg: -175.248
      8:
        a: -2.32712e-08
        b: 2.80778e-13
        amp: 2.32712e-08
        phase_deg: 179.999
      9:
        a: -2.62859e-14
        b: -2.8243e-14
        amp: 3.85826e-14
        phase_deg: -132.944
      10:
        a: -5.52283e-14
        b: -7.76245e-15
        amp: 5.57712e-14
        phase_deg: -171.999
      11:
        a: -2.27201e-14
        b: -1.29116e-14
        amp: 2.61325e-14
        phase_deg: -150.391
      12:
        a: -4.95062e-09
        b: 1.81008e-13
        amp: 4.95062e-09
        phase_deg: 179.998
    applied:
      sum_abs_F: 53.2614
      sum_Mz: 0.000136292
      n_loads: 512
    reaction:
      max_abs_RF: 1.04537
      sum_Mz: -2.47235e-05
      leak: 0.0196272
      verdict: "returned"
      n_nodes: 256
      mom_balance: 0.000111569
      mom_tol: 5.00524e-05
      mom_ok: false
    total_force:
      - 0.351701
      - 1.04334
      - -3.68867e-14
  - index: 2
    t: 2
    name: "two-point"
    w_abs_max: 2.79694e-05
    w_rad:
      min: -2.19459e-05
      max: 2.32157e-05
      dD: 4.51616e-05
      at_max: 165
      theta_max_deg: -129.375
    harm:
      a0: 2.5096e-07
      1:
        a: 3.42351e-07
        b: -1.28068e-05
        amp: 1.28114e-05
        phase_deg: -88.4687
      2:
        a: 1.7477e-14
        b: 1.27021e-05
        amp: 1.27021e-05
        phase_deg: 90
      3:
        a: -5.42602e-14
        b: -2.98209e-14
        amp: 6.19149e-14
        phase_deg: -151.207
      4:
        a: -6.56278e-07
        b: 2.22801e-13
        amp: 6.56278e-07
        phase_deg: 180
      5:
        a: 4.33098e-14
        b: -2.01468e-13
        amp: 2.06071e-13
        phase_deg: -77.8677
      6:
        a: -3.68121e-14
        b: -1.82337e-07
        amp: 1.82337e-07
        phase_deg: -90
      7:
        a: -8.96613e-14
        b: 1.5316e-13
        amp: 1.77475e-13
        phase_deg: 120.345
      8:
        a: 8.38479e-08
        b: 4.61877e-14
        amp: 8.38479e-08
        phase_deg: 3.15614e-05
      9:
        a: 1.2291e-13
        b: -1.61574e-13
        amp: 2.03009e-13
        phase_deg: -52.7396
      10:
        a: -2.04423e-13
        b: 4.7811e-08
        amp: 4.7811e-08
        phase_deg: 90.0002
      11:
        a: -1.44904e-14
        b: 1.56952e-13
        amp: 1.5762e-13
        phase_deg: 95.2748
      12:
        a: -3.07053e-08
        b: -1.28828e-13
        amp: 3.07053e-08
        phase_deg: -180
    applied:
      sum_abs_F: 2.82843
      sum_Mz: 0
      n_loads: 4
    reaction:
      max_abs_RF: 1.04187e-11
      sum_Mz: -2.98651e-10
      leak: 3.68355e-12
      verdict: "ok"
      n_nodes: 2
      mom_balance: -2.98651e-10
      mom_tol: 2.65802e-06
      mom_ok: true
    total_force:
      - 3.52761e-12
      - -7.29322e-12
      - 9.75972e-15
  - index: 3
    t: 3
    name: "m2-radial"
    w_abs_max: 5.85474e-05
    w_rad:
      min: -4.18952e-05
      max: 4.18952e-05
      dD: 8.37904e-05
      at_max: 121
      theta_max_deg: 168.75
    harm:
      a0: -4.09032e-19
      1:
        a: -1.99524e-05
        b: 1.99524e-05
        amp: 2.8217e-05
        phase_deg: 135
      2:
        a: 1.99522e-05
        b: 5.0557e-21
        amp: 1.99522e-05
        phase_deg: 1.45182e-14
      3:
        a: 7.53414e-14
        b: 7.53422e-14
        amp: 1.06549e-13
        phase_deg: 45.0003
      4:
        a: -8.243e-19
        b: -7.6627e-14
        amp: 7.6627e-14
        phase_deg: -90.0006
      5:
        a: -1.33484e-13
        b: 1.33483e-13
        amp: 1.88774e-13
        phase_deg: 135
      6:
        a: 6.632e-13
        b: -3.55288e-22
        amp: 6.632e-13
        phase_deg: -3.06944e-08
      7:
        a: 2.28495e-14
        b: 2.28503e-14
        amp: 3.23146e-14
        phase_deg: 45.001
      8:
        a: -8.23528e-19
        b: -2.5582e-13
        amp: 2.5582e-13
        phase_deg: -90.0002
      9:
        a: 4.33767e-14
        b: -4.33776e-14
        amp: 6.13446e-14
        phase_deg: -45.0005
      10:
        a: 3.00599e-13
        b: 5.92694e-22
        amp: 3.00599e-13
        phase_deg: 1.12971e-07
      11:
        a: -5.00365e-13
        b: -5.00364e-13
        amp: 7.07622e-13
        phase_deg: -135
      12:
        a: -8.22514e-19
        b: 4.53988e-13
        amp: 4.53988e-13
        phase_deg: 90.0001
    applied:
      sum_abs_F: 4.87427
      sum_Mz: -4.16334e-17
      n_loads: 500
    reaction:
      max_abs_RF: 0.0245437
      sum_Mz: 8.22857e-10
      leak: 0.00503536
      verdict: "returned"
      n_nodes: 2
      mom_balance: 8.22857e-10
      mom_tol: 4.5806e-06
      mom_ok: true
    total_force:
      - 0.0245437
      - -0.0245437
      - -6.07463e-14
  - index: 4
    t: 4
    name: "m2-tangent"
    w_abs_max: 2.89536e-05
    w_rad:
      min: -2.06315e-05
      max: 2.06315e-05
      dD: 4.1263e-05
      at_max: 121
      theta_max_deg: 168.75
    harm:
      a0: 2.03183e-19
      1:
        a: 9.82568e-06
        b: -9.82568e-06
        amp: 1.38956e-05
        phase_deg: -45
      2:
        a: -9.82569e-06
        b: -1.13056e-21
        amp: 9.82569e-06
        phase_deg: -180
      3:
        a: 3.67868e-13
        b: 3.67867e-13
        amp: 5.20243e-13
        phase_deg: 45
      4:
        a: 4.08056e-19
        b: -2.85662e-13
        amp: 2.85662e-13
        phase_deg: -89.9999
      5:
        a: 1.42761e-13
        b: -1.4276e-13
        amp: 2.01894e-13
        phase_deg: -44.9999
      6:
        a: -3.97655e-13
        b: -2.42054e-22
        amp: 3.97655e-13
        phase_deg: -180
      7:
        a: -9.79806e-14
        b: -9.7981e-14
        amp: 1.38566e-13
        phase_deg: -135
      8:
        a: 4.10565e-19
        b: -4.15063e-14
        amp: 4.15063e-14
        phase_deg: -89.9994
      9:
        a: -4.42028e-13
        b: 4.42028e-13
        amp: 6.25122e-13
        phase_deg: 135
      10:
        a: 5.45004e-13
        b: -2.98433e-23
        amp: 5.45004e-13
        phase_deg: -3.1374e-09
      11:
        a: 9.78384e-14
        b: 9.7838e-14
        amp: 1.38364e-13
        phase_deg: 44.9999
      12:
        a: 4.10002e-19
        b: -4.33127e-13
        amp: 4.33127e-13
        phase_deg: -89.9999
    applied:
      sum_abs_F: 5.33253
      sum_Mz: 4.69208e-14
      n_loads: 504
    reaction:
      max_abs_RF: 8.3169e-12
      sum_Mz: -4.0183e-10
      leak: 1.55965e-12
      verdict: "ok"
      n_nodes: 2
      mom_balance: -4.01783e-10
      mom_tol: 5.01125e-06
      mom_ok: true
    total_force:
      - 9.98016e-13
      - -7.28579e-12
      - 3.01632e-14
header:
  E: 210000
  E_sect: 223254
  I: 22725.6
  I_sect: 21376.4
  M1: 4.29867
  N: 256
  Rc: 93.975
  b_sect: 75.25
  case: "K-pack"
  config: "PTK-032-R7X20-22M6P2-6E6851"
  expect:
    M1:
      kind: "harm"
      value: 4.29867
    m2_radial:
      kind: "harm"
      value: 1.93223e-05
    m2_tangent:
      kind: "harm"
      value: -9.66117e-06
    maxw:
      kind: "point"
      value: 4.98088e-07
    two_point:
      kind: "dD"
      value: 2.58727e-05
    w1:
      kind: "harm"
      value: 4.98088e-07
  h: 15.05
  j: 0
  k_sect: 1.06312
  m2_radial_expect: 1.93223e-05
  m2_tangent_expect: -9.66117e-06
  n_el: 128
  rows: 4
  tags:
    - "j_W"
    - "j_M"
  two_point_expect: 2.58727e-05
  w1: 4.98088e-07
  w_ring: 0.000716055
  width: 80
compare:
  2:
    comp: "b"
    ref: 1.2301e-05
    got: 1.27021e-05
    ratio: 1.03261
    A2: 1.27021e-05
    a2_comp: 1.7477e-14
    b2_comp: 1.27021e-05
    axis_deg: 45
    dD_m2: 2.54042e-05
    dD:
      ref: 2.58727e-05
      got: 2.54042e-05
      ratio: 0.981894
      note: "m=2 filtered (2*A2)"
    ok: false
  3:
    comp: "a"
    ref: 1.93222e-05
    got: 1.99522e-05
    ratio: 1.0326
    A2: 1.99522e-05
    a2_comp: 1.99522e-05
    b2_comp: 5.0557e-21
    axis_deg: 7.25912e-15
    dD_m2: 3.99043e-05
    warn: "print_set"
    leak: 0.00503536
    ok: false
  4:
    comp: "a"
    ref: -9.66112e-06
    got: -9.82569e-06
    ratio: 1.01703
    A2: 9.82569e-06
    a2_comp: -9.82569e-06
    b2_comp: -1.13056e-21
    axis_deg: -90
    dD_m2: 1.96514e-05
    ok: false
```

### FILE: specs/ЗАПРОС-rev17.0-итоги-S7.md
<!-- sha256 9ba57fc17f0b19e2b88bad9f6d691379dc708d7ebff874e2bf4497000e11ea54 | 9391 байт | 131 строк -->
```markdown
# ЗАПРОС rev17.0 — итоги S7 и правки плана CP-136…CP-140

Дата: 2026-12-02. Ветка `rev16.9`. План: `specs/CODE_PLAN-CP-136_CP-140.md` §15.6.
Данные: два прогона S7 (первый — до `*NODE FILE`, второй — с ним), разбор `tools/fea_parse.py` (compare v3)
и `tools/s7_extra.py` (баланс нагрузок, профиль из `.frd`).

## 1. Что сделано по §15.6

| Пункт | Статус | Чем подтверждено |
|---|---|---|
| 1. z-профиль `.frd` (Q18), compare() по §15.3, пересчёт S6 | сделано | `compare()` v3: знаковая компонента (шаг 2 — `b₂`, шаги 3/4 — `a₂`), `dD_m2 = 2·A₂` вместо узлового `dD`; профиль по трём слоям получен после `*NODE FILE` |
| 2. Деки rev16.8 + печать `RF` по `NRING` в шаге 1; связи не трогали | сделано | `*NODE PRINT, NSET=NRING, TOTALS=YES` в шаге 1; `NFIX` не изменён |
| 3. Прогон S7 (пользователь) | сделано дважды | `S7/out/*` в репозитории |
| 4. Разбор S7, закрытие K, Q13, Q16′, далее `mono` | разбор сделан; K/Q13/Q16′ — требуют решений ниже | `S7/АНАЛИЗ-S7.md` |

Дополнительно сделано вне §15.6: `*NODE FILE`/`U` в K-деках (без него `.frd` содержал только сетку),
`tools/s7_extra.py` (разложение `Σ*CLOAD` по узлам, профиль `u_r` по слоям `z`).

## 2. Результаты S7

### 2.1. Сверка по `NRING` (как было до сих пор)

| Шаг | Компонента | измерено | эталон | отн. |
|---|---|---|---|---|
| 2 | `b₂` | +5.08083e-05 | +4.92039e-05 | 1.0326 |
| 3 | `a₂` | +7.98085e-05 | +7.72889e-05 | 1.0326 |
| 4 | `a₂` | −3.93027e-05 | −3.86445e-05 | 1.0170 |

Отношения free и pack совпадают до 5-го знака на всех шагах.

### 2.2. Профиль по ширине (`.frd`, три слоя `z`)

| Шаг | z = −37.625 | z = 0 | z = +37.625 | край / середина |
|---|---|---|---|---|
| 2 free | 5.0808e-05 | 4.9536e-05 | 5.0808e-05 | 1.0257 |
| 2 pack | 1.2702e-05 | 1.2384e-05 | 1.2702e-05 | 1.0257 |
| 3 free | 7.9807e-05 | 7.7812e-05 | 7.9807e-05 | 1.0256 |
| 4 free | 3.9302e-05 | 3.9204e-05 | 3.9302e-05 | 1.0025 |

`A₁` по слоям не меняется вовсе (5.125e-05 / 1.129e-04 / 5.558e-05), симметрия по `z` точная.

### 2.3. Средняя линия против теории

| Шаг | free | pack | отн. |
|---|---|---|---|
| 2 | 4.9536e-05 | 1.2384e-05 | **1.00675** |
| 3 | 7.7812e-05 | 1.9453e-05 | **1.00677** |
| 4 | 3.9204e-05 | 9.8010e-06 | **1.01448** |

### 2.4. Баланс нагрузок (`Σ*CLOAD` по узлам)

| Шаг | Σ\|F\| | Σ (x, y) | m₁ нагрузки | m₂ нагрузки |
|---|---|---|---|---|
| 1 | 19.6235 | (−6.7e-11, −1.5e-10) | (+3.0e-08, −8.2e-11) | **−2.3912** |
| 2 | 2.82843 | (0, 0) | ~1e-16 | **+2.0000** |
| 3 | 4.87427 | (0, 0) | ~2e-16 | **+3.1416** |
| 4 | 5.33253 | (0, 0) | ~1e-17 | ~1e-07 |

## 3. Выводы

1. **Множитель 3.3 — краевой эффект, не ошибка жёсткости.** `NRING` — слой на свободном крае (`z = ±37.625`),
   а не средняя линия: амплитуда из `.dat` (5.08083e-05) совпадает с краем, не с серединой (4.9536e-05).
   По средней линии радиальные шаги дают **+0.68 %** при допуске 1 % — CP-139 1d-2 по радиальной
   податливости выполняется. Край +2.57 % — изгиб полосы по ширине, одинаковый для free и pack.
2. **Q16′ закрывается как дефект набора печати.** `Σ*CLOAD` = (−6.7e-11, −1.5e-10) при `Σ|F|` = 19.62,
   то есть нагрузка шага 1 самоуравновешена точно, а `ΣRF` по `NRING` ≠ 0, потому что 256 узлов одного слоя
   из 1536 не собирают реакции остальных слоёв и MPC-узлов. Мой прежний вывод «нагрузка неуравновешена»
   снят.
3. **Шаг 4 (тангенциальная нагрузка) — единственный реальный остаток:** +1.45 % на средней линии при
   градиенте по ширине 0.25 %. Это не край и не ширина.
4. **Постоянные +0.68 % на шагах 2 и 3 одинаковы до 4-го знака** для free и pack — систематика эталона
   (радиус/модуль), а не дискретизация: 3·ΔR/R = 0.0068 даёт ΔR ≈ 0.02 мм.
5. **Шаг 1 у free и pack различается по составу гармоник нагрузки:** отклик на m=2 у free 6.24e-05
   (середина), у pack 1.02e-11. Это не масштаб `k`, это разные наборы `*CLOAD`.

## 4. Вопросы к модели

- **Q19.** Сравнивать по средней линии или по краю? Если по средней — нужно печатать средний слой
  (`NRING` переназначить) и ввести краевой множитель 1.026 как отдельную диагностику (проверка 3D-развёртки).
- **Q20.** Шаг 4: +1.45 % — это допуск (1.5 %) или в теории не хватает сдвига/податливости по толщине?
  Если второе — какое слагаемое и в каком знаке.
- **Q21.** Систематические +0.68 % на m=2: эталон считан по радиусу центра тяжести, а середина оболочки
  на 0.02 мм в стороне? Или это `E`? Что подставить, чтобы убрать систематику, а не подгонять.
- **Q22.** Шаг 1: какая из двух дек правильна по составу гармоник (free с m₂ ≠ 0 или pack с m₂ ≈ 0)?
  Если правильна «чистая m=1», это дефект генератора free-деки.
- **Q23.** Печать: достаточно ли печатать среднюю линию `U` + `RF` по всем 1536 узлам `TOTALS=YES`
  (тогда `print_set` уйдёт), или всё же сверять `ΣRF` с `Σ*CLOAD` и не печатать всё?

## 5. Предлагаемые правки `CODE_PLAN-CP-136_CP-140.md` (rev17.0)

Новый раздел §16 (по образцу §15):

### 16.1. База сверки — средняя линия

`NRING` переопределить на средний слой (256 узлов при `z = 0`); краевой слой — отдельный набор `NEDGE`
и отдельная диагностика. Эталоны §15.5 остаются, но сверяются по средней линии.
Ожидания: шаги 2/3 — 1.0068 (допуск 1 %), шаг 4 — 1.0145.

### 16.2. `check()` — новый пункт

Проверять, что `NRING` лежит на средней линии (все узлы `|z| < z_max/2`), и что `*NODE FILE`/`U` есть
в каждом шаге K-деки. Иначе — предупреждение «сверка пойдёт по краю».

### 16.3. `compare()` v4

- Печатать `A₂` по слоям (`z = 0`, край) и `ok` считать по средней линии.
- Добавить `edge_ratio = A₂(край)/A₂(середина)` как диагностику Q18 (ожидание 1.026).
- `dD_m2` оставить, но как справочную величину.

### 16.4. Шаг 4

До ответа Q20 — допуск 1.5 % только для шага 4, с пометкой «ожидает решения по сдвигу».
Если модель подтвердит недостающий член — патч `ring_unit`, пересчёт эталона.

### 16.5. Шаг 1

Разобраться с составом гармоник: `Σ*CLOAD` по узлам (уже есть в `s7_extra.py`), сравнить free/pack
покомпонентно; после решения Q22 — либо править генератор free-деки, либо признать набор корректным
и сверять шаг 1 по m=1.

### 16.6. Порядок работ до `mono`

1. Модель: ответы Q19–Q23, правки §16.
2. Агент: `NRING` → средняя линия, `NEDGE`, `compare()` v4, `check()` п. 16.2.
3. Пользователь: прогон S7 (третий).
4. Агент: закрытие K (CP-139), затем Q13 и `mono` (CP-136).

## 6. Что нужно от модели

Одним ответом: решения по Q19–Q23 и подтверждение/правка §16.1–16.6. После этого K закрывается
и работа переходит на `mono`.
```

### FILE: tools/s7_extra.py
<!-- sha256 aea67577795dce73ff9a675fde80ef56d206a145afee7e6e2cd74a5070d52eac | 5542 байт | 143 строк -->
```python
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
```

**Файлы к правке (даны целиком, INS-91B §3.4):** `tools/fea_inp.py`, `tools/fea_parse.py`

### FRAGMENT: specs/DECISIONS.md (Д-154, Д-155, Д-160, Д-161, Д-162, Д-163, Д-164, Д-165, Д-166, Д-167, Д-168)

#### Д-154
- Д-154: МКЭ ведётся в **FreeCAD FEM** с решателем CalculiX (`ccx`) и мешером Gmsh (2026-11-27;
  заказчик, CP-138). FreeCAD у заказчика установлен, поэтому отдельный пакет не покупается:
  FreeCAD пишет `job.inp`, `ccx` считает, результат читается обратно. Netgen не требуется.
  Регламент: (1) постановки и критерии приёмки — `docs/МКЭ/ТЗ-МКЭ-ПТК.md` (Р-1 жёсткость венца
  `k_w`/`M_w`; Р-2 стенка Ø203 vs Ø194 при `n_τ = (σ_0,2/√3)/τ_max ≥ 2`; Р-3 пояс сепаратора по
  `hb` с пределом `M_sep` при `n = 1.5`; Р-4 зубья крышки — σ_см ≤ 0.5·σ_0,2, τ ≤ 0.25·σ_0,2,
  проскальзывание ≤ 5 мкм; Р-5 пакет 4 ряда — `ring_twist_k`/`ring_row_eps`); (2) настройка и
  типовые ошибки — `docs/МКЭ/КАК-МКЭ-в-FreeCAD.md`; (3) согласованный набор единиц мм–Н–МПа–т
  (плотность 7.85e-9 т/мм³, момент в Н·мм: `M_req` 1100 Н·м = 1.1e6 Н·мм); (4) `.inp` — главный
  артефакт: текстовый, коммитится, пересчитывается `ccx -i job` без FreeCAD; (5) расчёт хранится
  в `fea/<ID>/<постановка>/` с `report.md`, `job.inp`, `case.FCMacro`, привязкой к ID и sha
  геометрии; (6) правило устаревания: изменилась геометрия или материал — расчёт помечается
  «устарел» и его число не используется в решениях до пересчёта (урок `ptk_designs.yaml`);
  (7) числа из расчёта входят в код только патчем `limits` с последующим прогоном `calc` и
  регенерацией SPEC-10, закрытие OQ — записью Д-### со ссылкой на отчёт. Ориентир для сверки:
  кручение трубы по Бредту даёт τ ≈ 1.4 МПа и φ ≈ 0.07′ при 1100 Н·м (A_m 28 040 мм², t 14.05,
  J 7.49e7 мм⁴) — глобальное кручение не лимитирует, лимитируют локальный изгиб у контакта,
  овализация от 8 зубьев и податливость стыка. ШХ15СГ для МКЭ принимается как ШХ15 до сверки
  σ_в/σ_0,2 (OQ-36), с явной пометкой в отчёте.
  • **Редакция 2026-11-29 (Д-155, по ревью внешней модели).** Изменено четыре пункта регламента:
  (а) Р-1, Р-3, Р-5 считаются **полной моделью 360°**, а не сектором: определяющая мода овализации
  — m = 2, и сектор её гасит симметрией; нагрузка к тому же несимметрична (4 фазы + окружные
  силы), навязанные плоскости симметрии дают решение, которого нет. При 4 элементах C3D10 на
  стенку 14 мм это порядка 10⁵…5·10⁵ элементов — минуты счёта; (б) **нагрузку выдаёт калькулятор**
  (файл `F_r`, `F_t` на 1 Н·м по телу, ряду, фазе + `case.FCMacro` из `ptk_configs`), ручной ввод
  силы — источник расхождений; (в) `k_w` **не является выходом МКЭ**: это критерий заказчика
  (`k_w = 2n·Δθ/π`, OQ-51), МКЭ даёт отклик `w1`, `φ`, `s1`; (г) введены три вида прогонов
  V/K/C (Д-155), в `limits` идут только результаты C.

#### Д-155
| OQ-61 | Реестр МКЭ: предельное отклонение поправки `C` и правило «модель неверна» (Д-155 п. 4: `C` вне 0.7…1.4 не вносится) — подтвердить на первых прогонах V/K/C; нужен ли отдельный статус для случаев, где `C` устойчиво выходит за предел (признак ошибки формулы, а не геометрии) | открыт (CP-139) |
- Д-155: МКЭ встроено в порядок расчётов как **реестр проверок**, а не как замена формул (2026-11-29;
  ревью внешней модели по CP-139). (1) **Ключ** — не ID детали и не полный хэш, а набор параметров,
  от которых зависит конкретный расчёт, **свой у каждого ограничителя**; вычисляет его код
  (`fea_key(ограничитель, r)`) вместе с версией постановки, в записи хранятся и значения, и хэш —
  рукописному набору не доверяем. Для овализации: `n`, профиль (`z`, `D_В`, глубина), `R_c`, `t`,
  `b`, схема опоры (`free`/`pack`/`mono`, число зубьев `N`), для `pack`/`mono` — `rows` и фазы.
  `M_req` из ключа исключён (влияет только через `ring_up` → `D`), `E` выпадает в форме отношения.
  (2) **Хранится поправка** `C = величина_МКЭ / величина_формулы` в **безразмерных координатах**
  (`t/R_c`, `b/R_c`, `n`, `N`, схема, глубина профиля к `t`) плюс отклики на 1 Н·м. Абсолютные
  числа не хранятся: линейная задача масштабируется по нагрузке. (3) **Два уровня статуса**:
  «проверено» — точное совпадение хэша набора; «калибровано» — `C` интерполируется внутри области,
  покрытой прогонами (монотонность по 2–3 точкам меткой не считается); вне области — «экстраполяция»,
  поправка не применяется, выдаётся предупреждение. (4) **Предел доверия `C` — 0.7…1.4**: вне его
  поправка не вносится, это сигнал, что модель неверна (не коэффициент, а другая модель).
  (5) **Схема `mono` обязательна до калибровки** (CP-136): `ring_ov` считает ряд отдельным кольцом
  с опорой на m = 1, монолит — оболочка 105 мм на 8 зубьях с фазами 0/90/180/270; `C`, снятый с
  монолита и применённый к `free`, — подмена модели. (6) **Три вида прогонов**: V — верификация
  решателя (куб 20³; кольцо под двумя противоположными силами против `w ≈ 0.149·PR³/EI`),
  K — паритет кода (МКЭ в идеализациях формулы: плоское кольцо, точечные силы из `ring_unit`;
  расхождение 2…5 %), C — калибровка на реальной 3D-геометрии. В `limits` идут **только** C и
  только после V и K. (7) **Источник истины** — `fea/<ID>/<постановка>/result.yaml` (рядом
  `report.md` для человека); `fea/registry.yaml` — производный индекс, собирается утилитой,
  `self_test` сверяет. Двух редактируемых источников быть не должно. (8) **Устаревание** — по хэшу
  набора + версии постановки + версии решателя/сетки; правило «по sha геометрии» из Д-154 п. 6
  заменяется: сдвиг геометрии на 0.05 мм снимает метку, но калибровка остаётся (точка внутри
  области). (9) `calib_rev` входит в SPEC-10 и `ptk_configs`, **не** в ID детали. (10) Форма записи
  в `ptk_configs`: `fea: {M_ov: {status, run, C, key}}`; в SPEC-10 — значок у числа со сноской.
  (11) **Инвариант**: формула считает всегда, реестр только поправляет коэффициенты и ставит метки;
  `lookup` по конфигурации запрещён. (12) Вне линейного МКЭ остаются: контактная выносливость,
  ресурс фреттинга, износ дорожек, люфт от податливости стыка, момент страгивания, остаточные
  напряжения после ХТО и ЭЭО. (13) Реестр и метки вводятся **до** первого прогона, пустыми: у
  каждого предела сразу видно «не проверено» — это и есть карта дыр. Порядок: венец (V → CP-139
  код → K → `mono` → Р-1 → Р-2), затем сепаратор (CP-137 → CAD пояса → Р-3).
- Д-160: **Постановки V и K для генератора `.inp` (rev16.5; Д-155 п. 5–6)**. Принято ответом модели,
  код пишет агент (R2): физика генератора — спецификация модели, текст `.inp` проверяется на S2.
  1. **V-cube**: 20³, C3D20 на структурной сетке 4×4×4, порядок узлов как в Abaqus (1–4 низ против
     часовой при взгляде с +z, 5–8 верх, 9–12 середины нижних рёбер, 13–16 верхних, 17–20
     вертикальных); давление `*DLOAD, P4, -2.5` (в ccx положительное сжимает); на x = 0 только
     `ux`, плюс три связи: (0,0,0) — `uy`, `uz`; (0,0,20) — `uy`. Ожидание: δ = 2.381e-4 мм,
     ε_y = −7.143e-5 мм, допуск 1 % (patch test, ожидаемая ошибка ~1e-6). C3D10 в ТЗ относится к
     прогонам Р, где сетку строит gmsh; куб на C3D10 — проверка цепочки FreeCAD заказчиком.
  2. **V-ring**: кольцо R 100, B32 (ccx разворачивает в C3D20R), 144 элемента, средний узел строго
     на окружности; сечение `*BEAM SECTION, SECTION=RECT` — строка `10., 2.` (10 по оси z, 2 по
     радиусу), следующая `0., 0., 1.`; **I = 10·2³/12 = 6.667 мм⁴** (не 166.7 — это было бы R/t = 10);
     материал **ν = 0**. Ожидание: ΔD вдоль сил 0.10627 мм, поперёк −0.09759 мм, допуск 2 %
     (толстостенность при R/t = 50 даёт ~3e-5, т.е. 1–2 % — признак ошибки, а не точности).
  3. **K**: N_el = n·K_PHASE/2 — для n = 32 это 128 элементов B32, 256 узлов, шаг 1.40625°
     (при 144 шаг 1.25°, и углы тел при j ≠ 0 не попадают в узлы). Радиус — `ring.Rc`; сечение
     t/5 × b·125 (I совпадает с `ring.I`), для pack ширина b·125·rows; **ν = 0** — иначе развёрнутый
     брусок работает как пластина, изгибная жёсткость E/(1−ν²) и прогиб на 9 % меньше (K провалился
     бы при верном коде). Силы тел — `*CLOAD` в узлы тел (совпадение угла проверять assert'ом):
     F_x = F_r·cos φ − F_t·sin φ, F_y = F_r·sin φ + F_t·cos φ; при pack силы рядов в общем узле
     суммируются. Распределённая реакция — `*CLOAD` во **все** узлы, θ_i = 2πi/N, q_r = −(A_r1·cos θ
     + B_r1·sin θ), q_t = −(A_t0 + A_t1·cos θ + B_t1·sin θ), ΔF = q·2π/N; A_r0 не прикладывать
     (~0.1 % и снимается DFT). Коэффициенты пересчитывать из `bodies` формулами `ring_load`;
     `harm` — только сверка (≤ 1e-5); перед записью проверять ΣF_x, ΣF_y и момент ≤ 1e-9·Σ|F|.
     Связи: всем узлам `uz` = 0, узел 0° — `ux` = `uy` = 0, узел 90° — `ux` = 0.
  4. **Второй шаг K** в том же `job.inp`: `*CLOAD, OP=NEW`, две противоположные силы по 1 Н —
     ожидание 0.148778·Rc³/(E·I) = 1.2925e-4 мм ± 1 %. Отделяет ошибку сечения от ошибки формулы.
  5. **Вывод**: V — `*NODE PRINT` по `NXEND` и `NYEND`; V-ring и K — `U` по **всем** узлам кольца
     (`NSET=NRING`; набор `maxw` не годится — место максимума неизвестно, DFT нужны все узлы);
     реакции — `RF` с `TOTALS=YES`; `*EL PRINT` и `*SECTION PRINT` не нужны, M из напряжений не
     считать (у развёрнутой балки нет именованной поверхности). `fea_parse`: w_i = ux·cos θ + uy·sin θ;
     DFT, отбросить m = 0 и 1 (результат не зависит от места связей); критерий — гармоники m 2…6
     против Rc³·(C_m,S_m)/(π·E·I·(m²−1)²), допуск 2 % (ошибка знака проявится смешением cos и sin);
     max|w| и max|M| по m 2…12 против `w1` и M1 = Rc·Mb (та же проверка с весом на высокие
     гармоники, независимой не считать); max|RF|/Σ|F| ≤ 1e-3. `s1` в K не сравнивать.
  6. **Реестр**: для K поле `C` — отношение, в калибровку не идёт; `check_run` проверяет у K `w1`
     и `M1` и при `status: accepted` — паритет ±5 % (`K_TOL`, иначе «ошибка в коде»); в `load.yaml`
     добавлен `formula.M1`; постановки K лежат отдельно — `fea/<ID>/M_ov-1-K-<mode>/`
     (`python -m egm.fea --export <ID> --mode pack`), у pack свой `cat.mode` и свой ключ.
  7. **Порядок**: V-cube → V-ring → K-free (оба шага) → K-pack; при провале V-ring K не запускать.
  8. **Ре-экспорт**: после CP-137 образец сменил ID — `…-00AD4E` → `PTK-032-R7X20-22M6P2-6E6851`
     (`t_Rc` 0.16015, `b_Rc` 0.21282, hash `6cf8c9ad79`, `Rc` 93.975, `I` 5681.4, `M1` 26.69);
     `load.yaml` под старым ID удалён, ключ «пакет» — `663f3b4fef`.

#### Д-160
- Д-160: **Постановки V и K для генератора `.inp` (rev16.5; Д-155 п. 5–6)**. Принято ответом модели,
  код пишет агент (R2): физика генератора — спецификация модели, текст `.inp` проверяется на S2.
  1. **V-cube**: 20³, C3D20 на структурной сетке 4×4×4, порядок узлов как в Abaqus (1–4 низ против
     часовой при взгляде с +z, 5–8 верх, 9–12 середины нижних рёбер, 13–16 верхних, 17–20
     вертикальных); давление `*DLOAD, P4, -2.5` (в ccx положительное сжимает); на x = 0 только
     `ux`, плюс три связи: (0,0,0) — `uy`, `uz`; (0,0,20) — `uy`. Ожидание: δ = 2.381e-4 мм,
     ε_y = −7.143e-5 мм, допуск 1 % (patch test, ожидаемая ошибка ~1e-6). C3D10 в ТЗ относится к
     прогонам Р, где сетку строит gmsh; куб на C3D10 — проверка цепочки FreeCAD заказчиком.
  2. **V-ring**: кольцо R 100, B32 (ccx разворачивает в C3D20R), 144 элемента, средний узел строго
     на окружности; сечение `*BEAM SECTION, SECTION=RECT` — строка `10., 2.` (10 по оси z, 2 по
     радиусу), следующая `0., 0., 1.`; **I = 10·2³/12 = 6.667 мм⁴** (не 166.7 — это было бы R/t = 10);
     материал **ν = 0**. Ожидание: ΔD вдоль сил 0.10627 мм, поперёк −0.09759 мм, допуск 2 %
     (толстостенность при R/t = 50 даёт ~3e-5, т.е. 1–2 % — признак ошибки, а не точности).
  3. **K**: N_el = n·K_PHASE/2 — для n = 32 это 128 элементов B32, 256 узлов, шаг 1.40625°
     (при 144 шаг 1.25°, и углы тел при j ≠ 0 не попадают в узлы). Радиус — `ring.Rc`; сечение
     t/5 × b·125 (I совпадает с `ring.I`), для pack ширина b·125·rows; **ν = 0** — иначе развёрнутый
     брусок работает как пластина, изгибная жёсткость E/(1−ν²) и прогиб на 9 % меньше (K провалился
     бы при верном коде). Силы тел — `*CLOAD` в узлы тел (совпадение угла проверять assert'ом):
     F_x = F_r·cos φ − F_t·sin φ, F_y = F_r·sin φ + F_t·cos φ; при pack силы рядов в общем узле
     суммируются. Распределённая реакция — `*CLOAD` во **все** узлы, θ_i = 2πi/N, q_r = −(A_r1·cos θ
     + B_r1·sin θ), q_t = −(A_t0 + A_t1·cos θ + B_t1·sin θ), ΔF = q·2π/N; A_r0 не прикладывать
     (~0.1 % и снимается DFT). Коэффициенты пересчитывать из `bodies` формулами `ring_load`;
     `harm` — только сверка (≤ 1e-5); перед записью проверять ΣF_x, ΣF_y и момент ≤ 1e-9·Σ|F|.
     Связи: всем узлам `uz` = 0, узел 0° — `ux` = `uy` = 0, узел 90° — `ux` = 0.
  4. **Второй шаг K** в том же `job.inp`: `*CLOAD, OP=NEW`, две противоположные силы по 1 Н —
     ожидание 0.148778·Rc³/(E·I) = 1.2925e-4 мм ± 1 %. Отделяет ошибку сечения от ошибки формулы.
  5. **Вывод**: V — `*NODE PRINT` по `NXEND` и `NYEND`; V-ring и K — `U` по **всем** узлам кольца
     (`NSET=NRING`; набор `maxw` не годится — место максимума неизвестно, DFT нужны все узлы);
     реакции — `RF` с `TOTALS=YES`; `*EL PRINT` и `*SECTION PRINT` не нужны, M из напряжений не
     считать (у развёрнутой балки нет именованной поверхности). `fea_parse`: w_i = ux·cos θ + uy·sin θ;
     DFT, отбросить m = 0 и 1 (результат не зависит от места связей); критерий — гармоники m 2…6
     против Rc³·(C_m,S_m)/(π·E·I·(m²−1)²), допуск 2 % (ошибка знака проявится смешением cos и sin);
     max|w| и max|M| по m 2…12 против `w1` и M1 = Rc·Mb (та же проверка с весом на высокие
     гармоники, независимой не считать); max|RF|/Σ|F| ≤ 1e-3. `s1` в K не сравнивать.
  6. **Реестр**: для K поле `C` — отношение, в калибровку не идёт; `check_run` проверяет у K `w1`
     и `M1` и при `status: accepted` — паритет ±5 % (`K_TOL`, иначе «ошибка в коде»); в `load.yaml`
     добавлен `formula.M1`; постановки K лежат отдельно — `fea/<ID>/M_ov-1-K-<mode>/`
     (`python -m egm.fea --export <ID> --mode pack`), у pack свой `cat.mode` и свой ключ.
  7. **Порядок**: V-cube → V-ring → K-free (оба шага) → K-pack; при провале V-ring K не запускать.
  8. **Ре-экспорт**: после CP-137 образец сменил ID — `…-00AD4E` → `PTK-032-R7X20-22M6P2-6E6851`
     (`t_Rc` 0.16015, `b_Rc` 0.21282, hash `6cf8c9ad79`, `Rc` 93.975, `I` 5681.4, `M1` 26.69);
     `load.yaml` под старым ID удалён, ключ «пакет» — `663f3b4fef`.
- Д-163: **Критерий `fea_parse` для K (rev16.6, уточнение Д-160 п. 5)**. Сырой узловой максимум FE с
  формулой не сравнивать: точечные силы дают гармоники m = 16…32 (местный изгиб между телами
  F·s/12 ≈ 1.07 Н·мм — того же порядка, что M1_ring), а в pack заметную долю дают m = 8 и 12; при
  прямом сравнении K-pack провалится при верном коде. Поэтому: (1) DFT результата по всем узлам
  кольца, оставить m = 2…`ring_harm`; (2) восстановить w и M на сетке `RING_GRID` = 72 точки (шаг
  5°) — той же, что у формулы; паритет должен сходиться ~0.1 %; (3) основной критерий — отдельные
  гармоники m 2…6 ± 2 %; (4) max|w| и max|M| — вспомогательные, ± 5 %; (5) для pack — проверка
  |a_m|, |b_m| ≈ 0 для m, не кратных 4: ненулевые означают ошибку в повороте рядов или в знаке.
  `fea_parse` — шаг 1d, после закрытия Q13.

#### Д-161
- Д-161: **Высота реза и `hb` в подборе (rev16.5, Q9; ред. rev16.6 — Q10)**. `solve()` ресурсов не
  знает: ID и M от `resources.yaml` не зависят, обрезки `hb` под ресурс в подборе нет. Приоритет:
  (1) `hb` — минимальный, при котором M_sep ≥ следующего ограничителя: лишние миллиметры `hb` дают
  длину пакета без выигрыша (у u = 32 при `hb` 6…8 M_sep 804.5, а ограничивает подшипник 702.4);
  (2) сверка с ресурсом — **после** расчёта: если B больше `part_max_h` маршрута .01 (SE-1 — 120 мм),
  в SPEC-10 ставится код в колонке «Статус» по образцу Т-кодов Д-45 («Р1: B 117 > высота реза SE-1
  …»), в `reports/route_envelope.md` — строка «требование к ресурсу», при запасе меньше `res_margin`
  — предупреждение; исполнение не пересчитывается, `M_req` не понижается; (3) `row_gap` не трогать —
  технологический зазор и место торцевых зубьев (Д-144); (4) категория `M_req` — решение заказчика;
  (5) жёсткий режим — только для внешнего ресурса (флаг `fixed: true`: подрядчик, покупной станок):
  исполнение помечается неисполнимым, но не пересчитывается; обрезка `hb` под ресурс — только
  отдельным решением, если понадобится. Сравнивается высота венца .01 (ширина пакета B), не длина
  .02. Причина редакции: SE-1 — станок, который проект и делает (Д-58), его высота реза — переменная
  проекта, а не внешний факт (CP-140); обрезка в подборе прятала бы требование к ресурсу. В
  огибающую попадает .01: `part_max_h` берётся по ширине пакета B (`tools/route_envelope.py`), у 117
  — исполнение `PTK-032-R7X20-22M6P2-6E6851`, т.е. венец, а не длина сепаратора с чашкой.
  Состояние кода: правило (1) выполняется частично (`solve()` перебирает `hb` по возрастанию), среди
  достигших `M_req` берёт (D, B, −M) — порядок верен, равенство M сравнивать с допуском 0.1 Н·м;
  правило (2) отсутствует. Исполнитель — SA: работа механическая, ID не меняются, CP-141 закрывается
  без патча модели. Строка о недостижении `M_req` показывает не другой вариант, а цепочку
  ограничителей: M и чем ограничен, затем следующий ограничитель и его запас (u = 32: M 702.4
  подшипник, M_sep 804.5, +14.5 %).

#### Д-162
- Д-162: **Эталон K в экспорте нагрузки (rev16.6, Q11)**. `ring_load` брал `w1` и `s1` из записи
  `ptk_configs` (`ro["w_k"]`, `ro["s_k"]`), а запись посчитана в режиме расчёта — free. Для pack это
  ошибка: `w1` стоял 6.286e-5 вместо Rc³·W/(E·I) = 4.98e-7 (в 126 раз), и K-pack провалился бы при
  верном коде. Разница в 25 раз по `M1` складывается из двух причин: ÷π·len(sets) задаёт жёсткость
  rows·E·I (4 раза), а фазы через 90° гасят все гармоники, кроме m = 4, 8, 12 — главная m = 2
  исчезает (~6.2 раза). Введён `_ring_formula(ro, u1, n, mode, lim)` — эталон для mode экспорта по
  формулам `ptk.ring_ov`: w1 = Rc³·W/(E·I) (I одного кольца; W pack уже учитывает гашение рядов),
  s1 = Rc·(Mb + 2π·F/(12n))/Ws + N/A (одно кольцо b × t, нужно для C), M1 = Rc·Mb·beam_k, beam_k =
  `rows` для pack (`ring_unit` делит Mb на rows — умножаем обратно), M1_ring = Rc·Mb. `calc` и
  `ring_ov` не менялись: там Mb на одно кольцо правилен для σ. Числа `6E6851`: free w1 6.286e-5,
  M1 26.69, M1_ring 26.69; pack w1 4.98e-7, M1 4.30, M1_ring 1.075. `self_test`: сверка с записью
  по относительной разнице 1e-3 (w_k округлён до 5 знаков), для pack — M1 = rows·M1_ring,
  w1(pack) < w1(free), F_x = F_y = 0 и A_r1 = B_r1 = A_t1 = B_t1 = 0, A_t0 > 0. Оба `load.yaml`
  переэкспортированы, деки пересобраны (тела и `harm` не изменились — в `.inp` изменилась только
  строка `** fea_inp` с эталоном). **K-pack гонять сейчас, после этой правки (Q12)**: это проверка
  ветки pack в `ring_unit`, которая в `calc` работает при любом `ring_ov_mode: pack`, и одна ошибка
  в ней уже нашлась этим экспортом; постановка дешёвая — тот же генератор, другой `load.yaml`;
  `rows` и `row_phases` достаточно, `z_c` в плоской балке не участвует. K-pack не заменяет проверку
  `mono` (CP-136): там модель A+B с кручением вдоль оси, ей нужна своя K-постановка.

#### Д-163
- Д-163: **Критерий `fea_parse` для K (rev16.6, уточнение Д-160 п. 5)**. Сырой узловой максимум FE с
  формулой не сравнивать: точечные силы дают гармоники m = 16…32 (местный изгиб между телами
  F·s/12 ≈ 1.07 Н·мм — того же порядка, что M1_ring), а в pack заметную долю дают m = 8 и 12; при
  прямом сравнении K-pack провалится при верном коде. Поэтому: (1) DFT результата по всем узлам
  кольца, оставить m = 2…`ring_harm`; (2) восстановить w и M на сетке `RING_GRID` = 72 точки (шаг
  5°) — той же, что у формулы; паритет должен сходиться ~0.1 %; (3) основной критерий — отдельные
  гармоники m 2…6 ± 2 %; (4) max|w| и max|M| — вспомогательные, ± 5 %; (5) для pack — проверка
  |a_m|, |b_m| ≈ 0 для m, не кратных 4: ненулевые означают ошибку в повороте рядов или в знаке.
  `fea_parse` — шаг 1d, после закрытия Q13.

#### Д-164
- Д-164: **Q13 открыт — балочная МКЭ против `formula.w1` на телах K (rev16.6)**. Ответ rev16.6 на Q13
  не отвечает. Расхождение остаётся: на двух силах 1 Н сходимость с 0.148778·Rc³/(E·I) до 5-й
  цифры, на телах K + реакция m = 1 — 1.186e-4 против 6.286e-5 (1.89 раза), по гармоникам m = 2…12
  отношение 1.9…2.7. `predict()` остаётся вне `--check` и вне RUN.md до закрытия. Следующий шаг —
  сверка `predict` с аналитикой по отдельным гармоникам (нагрузка q_m на кольцо, эталон
  R⁴·q_m/(E·I·(m²−1)²)), затем повторный вопрос модели с числами по гармоникам.

#### Д-165
- Д-165: **Первый прогон V и K (rev16.7, S4)**. V-cube — точно: ux = 2.380952e-04 и uy = −7.142857e-05
  при ожиданиях 2.380952e-04 и −7.142857e-05 (отклонение 0, patch test на C3D20 воспроизводит
  линейное поле до машинного нуля), uz на грани 7.1e-5 — свободное сокращение по Пуассону. V-ring —
  ΔD вдоль сил 1.06239e-01 против 0.10627 (−0.03 %), поперёк −9.7515e-02 против −0.09759 (−0.08 %),
  допуск 2 %: постановка сечения и связей верна, K запускать можно. K-pack — качественно верно:
  гармоники, не кратные 4, в FE равны 1e-11…1e-13 (нули), m = 2 — 6.1e-11 при формуле ~1.5e-20:
  поворот рядов на 90° работает, как требует Д-162. **K — провал по величине:** max|w| в K-free
  3.2178e-04 против w1 6.286e-5 (5.12 раза), отношения по гармоникам m = 2…12 — 2.71…3.31 (растут
  с m), в K-pack m = 4, 8, 12 дают 0.79…0.83 формулы. Балочная МКЭ `predict` (точный EI, те же узлы
  и силы) даёт 1.19e-4, то есть FE-балка ccx мягче аналитической балки в ~2.7 раза. **Двухсиловой
  шаг был недействителен:** силы стояли на узлах 0° и 90° (id 1 и 65), узел 1 закреплён по ux и uy,
  сила ушла в реакцию — Σ|RF| = 1.0000, ΣFx = +1.00 при двух силах ±1 Н; кольцо нагружалось одной
  силой, отсюда 2.85× вместо 1.00. Исправлено: силы на 45° и 225° (узлы 33 и 161), ожидание
  0.148778·Rc³/(E·I) прежнее — шаг стал прямым измерением эффективной EI сечения. **Гипотеза
  (проверяется этим шагом):** ccx разворачивает B32 с SECTION=RECT в C3D20R; при сечении
  2500 × 3.01 (830:1) изгибная жёсткость в плоскости выходит заниженной (~2.7), у V-ring 10 × 2 (5:1)
  совпадение 0.03 %. Если шаг 2 подтвердит занижение, сечение заменяется эквивалентным:
  b′ = b/k, E′ = k·E при k = b/(8h) — EI, EA и GA при этом сохраняются тождественно (ν = 0), меняется
  только ширина и модуль, геометрия кольца и радиальная толщина остаются. До подтверждения
  постановка K не меняется.

#### Д-166
- Д-166: **Второй прогон (S5) — двухсиловой шаг снова недействителен, теперь как пара сил.** Силы
  стояли на 45°/225° (узлы 33/161 верно), но обе вдоль глобальной x: на диагонали это не
  диаметральная пара, а чистая пара сил с моментом 1.4142·Rc = 132.9 Н·мм. Признак в `.dat`:
  реакции узла 1 +1.414214 по x и узла 65 −1.414214 — момент реакций +132.9 гасит приложенный,
  Σ|RF| = 2.8284 при ΣF = 0; у самодействующей пары реакции нулевые. `max|w|` 3.2629e-04
  (free) и 8.4085e-05 (pack) относятся к паре, а не к паре диаметральных сил, и с
  0.148778·Rc³/(E·I) не сравнимы. Исправлено: силы направлены по диагонали, компоненты
  ±0.7071 по x и y, ΣF = ΣMz = 0 (проверено по координатам узлов). Ожидания прежние:
  1.0349e-04 (free), 2.587e-05 (pack). **Наблюдение по масштабу:** при паре сил обе модели дают
  одинаковый систематический множитель к эталону — 3.15 (free) и 3.25 (pack), то есть расхождение
  не связано с числом рядов пакета. **Три маршрута для w расходятся:** формула 6.286e-05,
  балочная МКЭ `predict` 1.186e-04 (×1.89), ccx 3.2178e-04 (×2.71 к `predict`). Прежде чем относить
  это к сечению 2500 × 3.01 (830:1), проверяется, не меряют ли маршруты разные величины
  (прогиб точки против изменения диаметра, множитель 2). V-cube и V-ring во втором прогоне
  воспроизведены до последнего знака: 2.380952e-04 / −7.142857e-05 и 1.06239e-01 / −9.7515e-02.

#### Д-167
- Д-167: **Третий прогон (S6) — двухсиловой шаг наконец корректен, и он показал две разные
  ошибки в сверке.** Силы по диагонали (компоненты ±0.7071) дали Σ|RF| = 0.0000 и ΣF ≈ 1e-9 в
  free и pack: нагрузка уравновешена, шаг действителен. max|w| = 2.420110e-04 (free), 6.259199e-05
  (pack). **Ошибка сверки (моя):** 0.148778·Rc³/(E·I) — это изменение диаметра, то есть сумма
  прогибов двух точек, а max|w| — прогиб одной точки. Сравнивать их нельзя: верная величина для
  точки 0.074389·Rc³/(E·I) = 5.1745e-05 (free) и 1.2937e-05 (pack), а ожидания в деках записаны
  как 1.0349e-04 и 2.587e-05, то есть вдвое больше того, что меряет `.dat`. **Расхождение после
  снятия фактора 2:** FE мягче теории в 4.68 раза (free) и 4.84 (pack) — один и тот же систематический
  множитель, значит причина одна и не связана с числом рядов. **Геометрия проверена по `.frd`:** узлы
  1536, r 92.470…95.480 (толщина 3.01, середина 93.975), z ±1250 (ширина 2500) — разворот B32 в
  C3D20R сделан верно, сечение и радиус в деке правильные. **Причина — форма элемента:** развёрнутый
  кирпич выходит 4.61 × 3.01 × 2500 мм (аспект 542:1) при одном элементе по толщине; у V-ring
  элемент 4.36 × 2 × 10 (5:1) и совпадение 0.03 %. Лечение — эквивалентное сечение, сохраняющее
  EI, EA и GA: b′ = b/k, E′ = k·E при k = b/(8h) = 103.82, то есть b′ = 24.08 и E′ = 2.1803e7 МПа;
  элемент становится 24.08 × 4.61 × 3.01, как у прошедшего V-ring, а прогиб модели инвариантен
  (EI, EA, GA сохраняются тождественно при ν = 0). Решение о замене — за моделью, вопрос Q14.

#### Д-168
- Д-168 (проект, внесено из ответа rev16.8): **правила измерения K.** (1) 0.148778·PR³/EI — это
  изменение диаметра ΔD; `w1` и формула `ring_unit` дают прогиб точки (0.074389 для двух сил,
  проверка: (2/π)·Σ по чётным m от 1/(m²−1)² = (2/π)(π²−8)/16), множителя 2 в `W` нет.
  (2) Сырой узловой max|w| сравнивать нельзя: связи («узел 0°: ux=uy=0, узел 90°: ux=0») стоят не на
  осях симметрии нагрузки и дают смещение кольца как целого; для овала по оси 45° добавка к радиальному
  прогибу равна −A·sin θ, поэтому w(θ) = A(sin 2θ − sin θ) и максимум ≈ 1.76·A при θ ≈ 234°.
  Сверка — только по гармоникам m ≥ 2 (DFT по всем узлам) и по полю, восстановленному на `RING_GRID` = 72;
  сырой узловой max не сравнивается никогда. (3) После снятия фактора 2 и поправки 1.76 расхождение S6:
  4.68/1.76 = 2.66 (free), 4.84/1.76 = 2.75 (pack), шаг 1 по m = 2 — 2.71; один множитель в трёх
  независимых измерениях ⇒ причина в элементе (развёрнутый B32, кирпич 4.61 × 3.01 × 2500, аспект 542:1),
  а не в балочной теории (поправка на сдвиг EI/(GA·R²) ≈ 2e-4). Лечение: эквивалентное сечение
  b′ = 5t = 15.05, E′ = k·E, k = b_eff/b′ = 166.1 (pack — 664.5), E′ = 3.488e7 МПа; при ν = 0 EI, EA и GA
  сохраняются тождественно, Rc и t не меняются, `s1` в K не сравнивается, `b′`/`E′` живут только в деке.
  Вариант с явной гекса-сеткой — запасной, если (а) не устранит множитель. (4) Шаги 3 и 4 — радиальная
  q_r = q₀·cos 2θ и касательная q_t = q₀·sin 2θ (q₀ = 1 Н/рад, F_i = q·Δθ): проверяют радиальное и
  касательное слагаемые `ring_unit`, ожидания free +Rc³/(9EI)·cos 2θ = 7.729e-5 и −Rc³/(18EI)·cos 2θ =
  −3.864e-5, для pack — ÷rows. Шаг 4 впервые проверяет знак и множитель 1/m касательного слагаемого.
  (5) `check()` — семь проверок: ΣFx/ΣFy/ΣMz ≤ 1e-8·Σ|F| по координатам узлов; нет силы по закреплённой
  степени; три связи в плоскости, невырожденные (det ≠ 0 по трём движениям как целого) и не в узлах
  нагрузки шага 2; `*CLOAD, OP=NEW` у каждого шага после первого; шаг 2 — сила по радиусу (|F×r| ≤ 1e-8·|F|·|r|);
  шаги 3/4 — в нагрузке только m = 2 нужного типа; у каждого ожидания в шапке метка `point`/`dD`/`harm`.
  `*CLOAD` пишется `.10g` (при `.6g` до 1e-6·Σ|F| на 256 узлах — ложные срабатывания), внутри генератора
  допуск 1e-9. В `fea_parse` жёстко: max|RF|/Σ|F| ≤ 1e-3 для каждого шага, иначе статус `returned` и
  сверка не выполняется (этот критерий поймал бы S4 и S5). Q13 (Д-164) закрывается в песочнице: `predict`
  с DFT на шагах 3 и 4 против аналитики ± 1 %; в `--check` и RUN.md `predict` не входит.

### FRAGMENT: specs/CODE_PLAN.md — пункты задачи
| CP-138 | **МКЭ: ТЗ и регламент.** Постановки Р-1…Р-5 (жёсткость венца `k_w`/`M_w`; стенка Ø203 vs Ø194 по `n_τ ≥ 2`; пояс сепаратора по `hb` с пределом `M_sep`; зубья крышки — смятие/срез/проскальзывание/податливость; пакет 4 ряда — `ring_twist_k`/`ring_row_eps`), критерии приёмки (равновесие ≤ 0.1 %, сходимость σ ≤ 5 %, сверка с аналитикой 10…15 %), комплект сдачи (`report.md`, `job.inp`, `case.FCMacro`, привязка к ID и sha геометрии), регламент `fea/<ID>/<постановка>/` и правило устаревания; решатель — CalculiX через FreeCAD FEM (Д-154) | docs/МКЭ/ТЗ-МКЭ-ПТК.md, docs/МКЭ/КАК-МКЭ-в-FreeCAD.md, specs/DECISIONS.md | Д-154 | CP-134 | **ТЗ выпущено** (rev16.0). Дальше: Р-1 (сектор 90°, две сетки) → Р-2 → Р-3 → Р-4 → Р-5; приёмка по §4 ТЗ, закрытие OQ-46/51 и выбор Ø по Д-151, затем патч `limits` и прогон `calc` |
| CP-139 | **МКЭ в порядке расчётов: реестр проверок.** `fea_key(ограничитель, r)`, экспорт нагрузки, `result.yaml` — источник истины, `fea/registry.yaml` — производный индекс, `C` в безразмерных координатах (0.7…1.4), статусы, `calib_rev`, поле `fea` | `egm/fea.py`, `egm/ptk.py`, `egm/ptk_doc.py`, `tools/fea_inp.py`, `tools/fea_parse.py`, `fea/` | Д-155, Д-160, Д-162, Д-163, Д-168 | CP-138 | 1a/1b — сделаны (rev16.2); 1c — сделан (rev16.5…16.7). **1d-1 разбор (SA):** чтение `.dat` по шагам, w = ux·cos θ + uy·sin θ, DFT по всем узлам, max\|RF\|/Σ\|F\| ≤ 1e-3 — иначе шаг `returned`. **1d-2 сверка (SA по Д-163/Д-168, ред. rev16.8b):** ожидание привязано к своему шагу (`two_point` → шаг 2, `m2_radial` → шаг 3, `m2_tangent` → шаг 4, `w1`/`M1` → шаг 1); эталон гармоники w_m = Rc³·(C_m,S_m)/(π·E·I·(m²−1)²), для m = 2 — **4.920e-05** (free) / 1.230e-05 (pack), а не прогиб точки 5.174e-05; сравнение покомпонентно a_m и b_m; `dD` = u_r(33)+u_r(161), не max−min; DFT по m = 1…12; шаг `returned` не сверять; допуск шагов 2–4 ± 1 %, гармоник шага 1 ± 2 %. **1e деки rev16.8 (SA):** сечение b′ = 5h, E′ = k·E (EI/EA/GA тождественно); шаги 3/4 (m = 2 радиальная и касательная); `*CLOAD` с `.10g`; `check()` по Д-168 п. 5; ожидания с метками point/dD/harm; **шаг 1 — печать `RF` по `NRING` (`*NODE PRINT, TOTALS=YES`), связи не менять (Q15′: меняется только печать).** **Q13 (Д-164)** закрывается в песочнице: `predict` с DFT на шагах 3/4 против аналитики ± 1 %. **1f:** прогон S7 и закрытие K; **Q16′ открыт** до разбора `RF` по узлам (гипотезы «неполный `NFIX`» и «`A_t0`» не подтверждены). Далее K-mono (после CP-136), Р-1, калибровка `C`; шаг 2 — `C` внутри `ring_fit` |
| CP-139 | **МКЭ в порядке расчётов: реестр проверок.** `fea_key(ограничитель, r)`, экспорт нагрузки, `result.yaml` — источник истины, `fea/registry.yaml` — производный индекс, `C` в безразмерных координатах (0.7…1.4), статусы, `calib_rev`, поле `fea` | `egm/fea.py`, `egm/ptk.py`, `egm/ptk_doc.py`, `tools/fea_inp.py`, `tools/fea_parse.py`, `fea/` | Д-155, Д-160, Д-162, Д-163, Д-168 | CP-138 | 1a/1b — сделаны (rev16.2); 1c — сделан (rev16.5…16.7). **1d-1 разбор (SA):** чтение `.dat` по шагам, w = ux·cos θ + uy·sin θ, DFT по всем узлам, max\|RF\|/Σ\|F\| ≤ 1e-3 — иначе шаг `returned`. **1d-2 сверка (SA по Д-163/Д-168, ред. rev16.8b):** ожидание привязано к своему шагу (`two_point` → шаг 2, `m2_radial` → шаг 3, `m2_tangent` → шаг 4, `w1`/`M1` → шаг 1); эталон гармоники w_m = Rc³·(C_m,S_m)/(π·E·I·(m²−1)²), для m = 2 — **4.920e-05** (free) / 1.230e-05 (pack), а не прогиб точки 5.174e-05; сравнение покомпонентно a_m и b_m; `dD` = u_r(33)+u_r(161), не max−min; DFT по m = 1…12; шаг `returned` не сверять; допуск шагов 2–4 ± 1 %, гармоник шага 1 ± 2 %. **1e деки rev16.8 (SA):** сечение b′ = 5h, E′ = k·E (EI/EA/GA тождественно); шаги 3/4 (m = 2 радиальная и касательная); `*CLOAD` с `.10g`; `check()` по Д-168 п. 5; ожидания с метками point/dD/harm; **шаг 1 — печать `RF` по `NRING` (`*NODE PRINT, TOTALS=YES`), связи не менять (Q15′: меняется только печать).** **Q13 (Д-164)** закрывается в песочнице: `predict` с DFT на шагах 3/4 против аналитики ± 1 %. **1f:** прогон S7 и закрытие K; **Q16′ открыт** до разбора `RF` по узлам (гипотезы «неполный `NFIX`» и «`A_t0`» не подтверждены). Далее K-mono (после CP-136), Р-1, калибровка `C`; шаг 2 — `C` внутри `ring_fit` |
| CP-140 | **Маршрут и ресурс как данные (SPEC-04, слои 1↔3).** Операции деталей из TECH-10 — в `products.yaml → parts.NN.route` с параметрами требований (высота реза, конусность, точность шага, минимальный вогнутый радиус, твёрдость в момент реза, габарит/масса заготовки; для ХТО — печь, −70 °C, отпуск 170…180 °C); возможности — в `specs/resources.yaml` (SE-1 в проектной редакции + типовой класс проволочной ЭЭО без названий фирм); калькулятор сводит требования всех 57 исполнений в `reports/route_envelope.md` с указанием, какое исполнение задаёт каждое требование, и статусом «в возможностях ресурса / требует расширения». Закрывает OQ-58 как требование к SE-1, а не запрос поставщику | `specs/products.yaml`, `specs/resources.yaml`, `egm/ptk_doc.py`, `reports/route_envelope.md` | OQ-58, SPEC-04 | CP-139 | **сделан (rev16.3)**: route в `products.yaml` (6 деталей), `specs/resources.yaml`, `reports/route_envelope.md` (`tools/route_envelope.py`) — **принят (Д-159)**, огибающая D 298 / B 117 против 340 / 120 |
| CP-140 | **Маршрут и ресурс как данные (SPEC-04, слои 1↔3).** Операции деталей из TECH-10 — в `products.yaml → parts.NN.route` с параметрами требований (высота реза, конусность, точность шага, минимальный вогнутый радиус, твёрдость в момент реза, габарит/масса заготовки; для ХТО — печь, −70 °C, отпуск 170…180 °C); возможности — в `specs/resources.yaml` (SE-1 в проектной редакции + типовой класс проволочной ЭЭО без названий фирм); калькулятор сводит требования всех 57 исполнений в `reports/route_envelope.md` с указанием, какое исполнение задаёт каждое требование, и статусом «в возможностях ресурса / требует расширения». Закрывает OQ-58 как требование к SE-1, а не запрос поставщику | `specs/products.yaml`, `specs/resources.yaml`, `egm/ptk_doc.py`, `reports/route_envelope.md` | OQ-58, SPEC-04 | CP-139 | **сделан (rev16.3)**: route в `products.yaml` (6 деталей), `specs/resources.yaml`, `reports/route_envelope.md` (`tools/route_envelope.py`) — **принят (Д-159)**, огибающая D 298 / B 117 против 340 / 120 |
| CP-141 | **Правило высоты реза и `hb` (Д-161 ред. rev16.6).** `hb` минимальный до следующего ограничителя; B (.01) ≤ `part_max_h` маршрута — проверка **после** расчёта: код в «Статус» SPEC-10 по образцу Т-кодов Д-45, строка «требование к ресурсу» в `reports/route_envelope.md`, предупреждение при запасе < `res_margin` (поле ресурса в `specs/resources.yaml`, умолчание 5.0 мм, `null` — «требует подтверждения»); жёсткий режим только при `fixed: true`; `solve()` ресурсов не знает, M и ID не меняются; `row_gap` и `M_req` не трогаются; равенство M при выборе «top» — допуск 0.1 Н·м; строка о недостижении — цепочка ограничителей с запасом следующего | `egm/ptk.py`, `egm/ptk_doc.py`, `tools/route_envelope.py`, `specs/resources.yaml`, SPEC-10 | Д-161, Д-156, Д-159 | CP-137 | открыт, исполнитель SA; патч модели не нужен |

### FILE: fea/_V/V-cube/job.inp
<!-- sha256 929b2bd55ae69386341e72647d852281f9dc403308606c53dc98e3db73174450 | 21660 байт | 930 строк -->
```text
** V-cube — tools/fea_inp.py (CP-139 1c, Д-160)
** fea_inp {"E": 210000.0, "L": 20.0, "case": "V-cube", "delta_expect": 0.0002380952380952381, "elements": 64, "eps_y_expect": -7.142857142857143e-05, "n": 4, "nodes": 729, "nu": 0.3, "p": 2.5}
** единицы: мм, Н, МПа
** ожидание: ux(x=20) = 2.3810e-04 мм у всех узлов грани x = 20
**           uy(y=20) = -7.1429e-05 мм
** сетка структурная, C3D20 — patch test: линейное поле воспроизводится точно
*NODE, NSET=NALL
1, 0, 0, 0
2, 2.5, 0, 0
3, 5, 0, 0
4, 7.5, 0, 0
5, 10, 0, 0
6, 12.5, 0, 0
7, 15, 0, 0
8, 17.5, 0, 0
9, 20, 0, 0
10, 0, 2.5, 0
11, 2.5, 2.5, 0
12, 5, 2.5, 0
13, 7.5, 2.5, 0
14, 10, 2.5, 0
15, 12.5, 2.5, 0
16, 15, 2.5, 0
17, 17.5, 2.5, 0
18, 20, 2.5, 0
19, 0, 5, 0
20, 2.5, 5, 0
21, 5, 5, 0
22, 7.5, 5, 0
23, 10, 5, 0
24, 12.5, 5, 0
25, 15, 5, 0
26, 17.5, 5, 0
27, 20, 5, 0
28, 0, 7.5, 0
29, 2.5, 7.5, 0
30, 5, 7.5, 0
31, 7.5, 7.5, 0
32, 10, 7.5, 0
33, 12.5, 7.5, 0
34, 15, 7.5, 0
35, 17.5, 7.5, 0
36, 20, 7.5, 0
37, 0, 10, 0
38, 2.5, 10, 0
39, 5, 10, 0
40, 7.5, 10, 0
41, 10, 10, 0
42, 12.5, 10, 0
43, 15, 10, 0
44, 17.5, 10, 0
45, 20, 10, 0
46, 0, 12.5, 0
47, 2.5, 12.5, 0
48, 5, 12.5, 0
49, 7.5, 12.5, 0
50, 10, 12.5, 0
51, 12.5, 12.5, 0
52, 15, 12.5, 0
53, 17.5, 12.5, 0
54, 20, 12.5, 0
55, 0, 15, 0
56, 2.5, 15, 0
57, 5, 15, 0
58, 7.5, 15, 0
59, 10, 15, 0
60, 12.5, 15, 0
61, 15, 15, 0
62, 17.5, 15, 0
63, 20, 15, 0
64, 0, 17.5, 0
65, 2.5, 17.5, 0
66, 5, 17.5, 0
67, 7.5, 17.5, 0
68, 10, 17.5, 0
69, 12.5, 17.5, 0
70, 15, 17.5, 0
71, 17.5, 17.5, 0
72, 20, 17.5, 0
73, 0, 20, 0
74, 2.5, 20, 0
75, 5, 20, 0
76, 7.5, 20, 0
77, 10, 20, 0
78, 12.5, 20, 0
79, 15, 20, 0
80, 17.5, 20, 0
81, 20, 20, 0
82, 0, 0, 2.5
83, 2.5, 0, 2.5
84, 5, 0, 2.5
85, 7.5, 0, 2.5
86, 10, 0, 2.5
87, 12.5, 0, 2.5
88, 15, 0, 2.5
89, 17.5, 0, 2.5
90, 20, 0, 2.5
91, 0, 2.5, 2.5
92, 2.5, 2.5, 2.5
93, 5, 2.5, 2.5
94, 7.5, 2.5, 2.5
95, 10, 2.5, 2.5
96, 12.5, 2.5, 2.5
97, 15, 2.5, 2.5
98, 17.5, 2.5, 2.5
99, 20, 2.5, 2.5
100, 0, 5, 2.5
101, 2.5, 5, 2.5
102, 5, 5, 2.5
103, 7.5, 5, 2.5
104, 10, 5, 2.5
105, 12.5, 5, 2.5
106, 15, 5, 2.5
107, 17.5, 5, 2.5
108, 20, 5, 2.5
109, 0, 7.5, 2.5
110, 2.5, 7.5, 2.5
111, 5, 7.5, 2.5
112, 7.5, 7.5, 2.5
113, 10, 7.5, 2.5
114, 12.5, 7.5, 2.5
115, 15, 7.5, 2.5
116, 17.5, 7.5, 2.5
117, 20, 7.5, 2.5
118, 0, 10, 2.5
119, 2.5, 10, 2.5
120, 5, 10, 2.5
121, 7.5, 10, 2.5
122, 10, 10, 2.5
123, 12.5, 10, 2.5
124, 15, 10, 2.5
125, 17.5, 10, 2.5
126, 20, 10, 2.5
127, 0, 12.5, 2.5
128, 2.5, 12.5, 2.5
129, 5, 12.5, 2.5
130, 7.5, 12.5, 2.5
131, 10, 12.5, 2.5
132, 12.5, 12.5, 2.5
133, 15, 12.5, 2.5
134, 17.5, 12.5, 2.5
135, 20, 12.5, 2.5
136, 0, 15, 2.5
137, 2.5, 15, 2.5
138, 5, 15, 2.5
139, 7.5, 15, 2.5
140, 10, 15, 2.5
141, 12.5, 15, 2.5
142, 15, 15, 2.5
143, 17.5, 15, 2.5
144, 20, 15, 2.5
145, 0, 17.5, 2.5
146, 2.5, 17.5, 2.5
147, 5, 17.5, 2.5
148, 7.5, 17.5, 2.5
149, 10, 17.5, 2.5
150, 12.5, 17.5, 2.5
151, 15, 17.5, 2.5
152, 17.5, 17.5, 2.5
153, 20, 17.5, 2.5
154, 0, 20, 2.5
155, 2.5, 20, 2.5
156, 5, 20, 2.5
157, 7.5, 20, 2.5
158, 10, 20, 2.5
159, 12.5, 20, 2.5
160, 15, 20, 2.5
161, 17.5, 20, 2.5
162, 20, 20, 2.5
163, 0, 0, 5
164, 2.5, 0, 5
165, 5, 0, 5
166, 7.5, 0, 5
167, 10, 0, 5
168, 12.5, 0, 5
169, 15, 0, 5
170, 17.5, 0, 5
171, 20, 0, 5
172, 0, 2.5, 5
173, 2.5, 2.5, 5
174, 5, 2.5, 5
175, 7.5, 2.5, 5
176, 10, 2.5, 5
177, 12.5, 2.5, 5
178, 15, 2.5, 5
179, 17.5, 2.5, 5
180, 20, 2.5, 5
181, 0, 5, 5
182, 2.5, 5, 5
183, 5, 5, 5
184, 7.5, 5, 5
185, 10, 5, 5
186, 12.5, 5, 5
187, 15, 5, 5
188, 17.5, 5, 5
189, 20, 5, 5
190, 0, 7.5, 5
191, 2.5, 7.5, 5
192, 5, 7.5, 5
193, 7.5, 7.5, 5
194, 10, 7.5, 5
195, 12.5, 7.5, 5
196, 15, 7.5, 5
197, 17.5, 7.5, 5
198, 20, 7.5, 5
199, 0, 10, 5
200, 2.5, 10, 5
201, 5, 10, 5
202, 7.5, 10, 5
203, 10, 10, 5
204, 12.5, 10, 5
205, 15, 10, 5
206, 17.5, 10, 5
207, 20, 10, 5
208, 0, 12.5, 5
209, 2.5, 12.5, 5
210, 5, 12.5, 5
211, 7.5, 12.5, 5
212, 10, 12.5, 5
213, 12.5, 12.5, 5
214, 15, 12.5, 5
215, 17.5, 12.5, 5
216, 20, 12.5, 5
217, 0, 15, 5
218, 2.5, 15, 5
219, 5, 15, 5
220, 7.5, 15, 5
221, 10, 15, 5
222, 12.5, 15, 5
223, 15, 15, 5
224, 17.5, 15, 5
225, 20, 15, 5
226, 0, 17.5, 5
227, 2.5, 17.5, 5
228, 5, 17.5, 5
229, 7.5, 17.5, 5
230, 10, 17.5, 5
231, 12.5, 17.5, 5
232, 15, 17.5, 5
233, 17.5, 17.5, 5
234, 20, 17.5, 5
235, 0, 20, 5
236, 2.5, 20, 5
237, 5, 20, 5
238, 7.5, 20, 5
239, 10, 20, 5
240, 12.5, 20, 5
241, 15, 20, 5
242, 17.5, 20, 5
243, 20, 20, 5
244, 0, 0, 7.5
245, 2.5, 0, 7.5
246, 5, 0, 7.5
247, 7.5, 0, 7.5
248, 10, 0, 7.5
249, 12.5, 0, 7.5
250, 15, 0, 7.5
251, 17.5, 0, 7.5
252, 20, 0, 7.5
253, 0, 2.5, 7.5
254, 2.5, 2.5, 7.5
255, 5, 2.5, 7.5
256, 7.5, 2.5, 7.5
257, 10, 2.5, 7.5
258, 12.5, 2.5, 7.5
259, 15, 2.5, 7.5
260, 17.5, 2.5, 7.5
261, 20, 2.5, 7.5
262, 0, 5, 7.5
263, 2.5, 5, 7.5
264, 5, 5, 7.5
265, 7.5, 5, 7.5
266, 10, 5, 7.5
267, 12.5, 5, 7.5
268, 15, 5, 7.5
269, 17.5, 5, 7.5
270, 20, 5, 7.5
271, 0, 7.5, 7.5
272, 2.5, 7.5, 7.5
273, 5, 7.5, 7.5
274, 7.5, 7.5, 7.5
275, 10, 7.5, 7.5
276, 12.5, 7.5, 7.5
277, 15, 7.5, 7.5
278, 17.5, 7.5, 7.5
279, 20, 7.5, 7.5
280, 0, 10, 7.5
281, 2.5, 10, 7.5
282, 5, 10, 7.5
283, 7.5, 10, 7.5
284, 10, 10, 7.5
285, 12.5, 10, 7.5
286, 15, 10, 7.5
287, 17.5, 10, 7.5
288, 20, 10, 7.5
289, 0, 12.5, 7.5
290, 2.5, 12.5, 7.5
291, 5, 12.5, 7.5
292, 7.5, 12.5, 7.5
293, 10, 12.5, 7.5
294, 12.5, 12.5, 7.5
295, 15, 12.5, 7.5
296, 17.5, 12.5, 7.5
297, 20, 12.5, 7.5
298, 0, 15, 7.5
299, 2.5, 15, 7.5
300, 5, 15, 7.5
301, 7.5, 15, 7.5
302, 10, 15, 7.5
303, 12.5, 15, 7.5
304, 15, 15, 7.5
305, 17.5, 15, 7.5
306, 20, 15, 7.5
307, 0, 17.5, 7.5
308, 2.5, 17.5, 7.5
309, 5, 17.5, 7.5
310, 7.5, 17.5, 7.5
311, 10, 17.5, 7.5
312, 12.5, 17.5, 7.5
313, 15, 17.5, 7.5
314, 17.5, 17.5, 7.5
315, 20, 17.5, 7.5
316, 0, 20, 7.5
317, 2.5, 20, 7.5
318, 5, 20, 7.5
319, 7.5, 20, 7.5
320, 10, 20, 7.5
321, 12.5, 20, 7.5
322, 15, 20, 7.5
323, 17.5, 20, 7.5
324, 20, 20, 7.5
325, 0, 0, 10
326, 2.5, 0, 10
327, 5, 0, 10
328, 7.5, 0, 10
329, 10, 0, 10
330, 12.5, 0, 10
331, 15, 0, 10
332, 17.5, 0, 10
333, 20, 0, 10
334, 0, 2.5, 10
335, 2.5, 2.5, 10
336, 5, 2.5, 10
337, 7.5, 2.5, 10
338, 10, 2.5, 10
339, 12.5, 2.5, 10
340, 15, 2.5, 10
341, 17.5, 2.5, 10
342, 20, 2.5, 10
343, 0, 5, 10
344, 2.5, 5, 10
345, 5, 5, 10
346, 7.5, 5, 10
347, 10, 5, 10
348, 12.5, 5, 10
349, 15, 5, 10
350, 17.5, 5, 10
351, 20, 5, 10
352, 0, 7.5, 10
353, 2.5, 7.5, 10
354, 5, 7.5, 10
355, 7.5, 7.5, 10
356, 10, 7.5, 10
357, 12.5, 7.5, 10
358, 15, 7.5, 10
359, 17.5, 7.5, 10
360, 20, 7.5, 10
361, 0, 10, 10
362, 2.5, 10, 10
363, 5, 10, 10
364, 7.5, 10, 10
365, 10, 10, 10
366, 12.5, 10, 10
367, 15, 10, 10
368, 17.5, 10, 10
369, 20, 10, 10
370, 0, 12.5, 10
371, 2.5, 12.5, 10
372, 5, 12.5, 10
373, 7.5, 12.5, 10
374, 10, 12.5, 10
375, 12.5, 12.5, 10
376, 15, 12.5, 10
377, 17.5, 12.5, 10
378, 20, 12.5, 10
379, 0, 15, 10
380, 2.5, 15, 10
381, 5, 15, 10
382, 7.5, 15, 10
383, 10, 15, 10
384, 12.5, 15, 10
385, 15, 15, 10
386, 17.5, 15, 10
387, 20, 15, 10
388, 0, 17.5, 10
389, 2.5, 17.5, 10
390, 5, 17.5, 10
391, 7.5, 17.5, 10
392, 10, 17.5, 10
393, 12.5, 17.5, 10
394, 15, 17.5, 10
395, 17.5, 17.5, 10
396, 20, 17.5, 10
397, 0, 20, 10
398, 2.5, 20, 10
399, 5, 20, 10
400, 7.5, 20, 10
401, 10, 20, 10
402, 12.5, 20, 10
403, 15, 20, 10
404, 17.5, 20, 10
405, 20, 20, 10
406, 0, 0, 12.5
407, 2.5, 0, 12.5
408, 5, 0, 12.5
409, 7.5, 0, 12.5
410, 10, 0, 12.5
411, 12.5, 0, 12.5
412, 15, 0, 12.5
413, 17.5, 0, 12.5
414, 20, 0, 12.5
415, 0, 2.5, 12.5
416, 2.5, 2.5, 12.5
417, 5, 2.5, 12.5
418, 7.5, 2.5, 12.5
419, 10, 2.5, 12.5
420, 12.5, 2.5, 12.5
421, 15, 2.5, 12.5
422, 17.5, 2.5, 12.5
423, 20, 2.5, 12.5
424, 0, 5, 12.5
425, 2.5, 5, 12.5
426, 5, 5, 12.5
427, 7.5, 5, 12.5
428, 10, 5, 12.5
429, 12.5, 5, 12.5
430, 15, 5, 12.5
431, 17.5, 5, 12.5
432, 20, 5, 12.5
433, 0, 7.5, 12.5
434, 2.5, 7.5, 12.5
435, 5, 7.5, 12.5
436, 7.5, 7.5, 12.5
437, 10, 7.5, 12.5
438, 12.5, 7.5, 12.5
439, 15, 7.5, 12.5
440, 17.5, 7.5, 12.5
441, 20, 7.5, 12.5
442, 0, 10, 12.5
443, 2.5, 10, 12.5
444, 5, 10, 12.5
445, 7.5, 10, 12.5
446, 10, 10, 12.5
447, 12.5, 10, 12.5
448, 15, 10, 12.5
449, 17.5, 10, 12.5
450, 20, 10, 12.5
451, 0, 12.5, 12.5
452, 2.5, 12.5, 12.5
453, 5, 12.5, 12.5
454, 7.5, 12.5, 12.5
455, 10, 12.5, 12.5
456, 12.5, 12.5, 12.5
457, 15, 12.5, 12.5
458, 17.5, 12.5, 12.5
459, 20, 12.5, 12.5
460, 0, 15, 12.5
461, 2.5, 15, 12.5
462, 5, 15, 12.5
463, 7.5, 15, 12.5
464, 10, 15, 12.5
465, 12.5, 15, 12.5
466, 15, 15, 12.5
467, 17.5, 15, 12.5
468, 20, 15, 12.5
469, 0, 17.5, 12.5
470, 2.5, 17.5, 12.5
471, 5, 17.5, 12.5
472, 7.5, 17.5, 12.5
473, 10, 17.5, 12.5
474, 12.5, 17.5, 12.5
475, 15, 17.5, 12.5
476, 17.5, 17.5, 12.5
477, 20, 17.5, 12.5
478, 0, 20, 12.5
479, 2.5, 20, 12.5
480, 5, 20, 12.5
481, 7.5, 20, 12.5
482, 10, 20, 12.5
483, 12.5, 20, 12.5
484, 15, 20, 12.5
485, 17.5, 20, 12.5
486, 20, 20, 12.5
487, 0, 0, 15
488, 2.5, 0, 15
489, 5, 0, 15
490, 7.5, 0, 15
491, 10, 0, 15
492, 12.5, 0, 15
493, 15, 0, 15
494, 17.5, 0, 15
495, 20, 0, 15
496, 0, 2.5, 15
497, 2.5, 2.5, 15
498, 5, 2.5, 15
499, 7.5, 2.5, 15
500, 10, 2.5, 15
501, 12.5, 2.5, 15
502, 15, 2.5, 15
503, 17.5, 2.5, 15
504, 20, 2.5, 15
505, 0, 5, 15
506, 2.5, 5, 15
507, 5, 5, 15
508, 7.5, 5, 15
509, 10, 5, 15
510, 12.5, 5, 15
511, 15, 5, 15
512, 17.5, 5, 15
513, 20, 5, 15
514, 0, 7.5, 15
515, 2.5, 7.5, 15
516, 5, 7.5, 15
517, 7.5, 7.5, 15
518, 10, 7.5, 15
519, 12.5, 7.5, 15
520, 15, 7.5, 15
521, 17.5, 7.5, 15
522, 20, 7.5, 15
523, 0, 10, 15
524, 2.5, 10, 15
525, 5, 10, 15
526, 7.5, 10, 15
527, 10, 10, 15
528, 12.5, 10, 15
529, 15, 10, 15
530, 17.5, 10, 15
531, 20, 10, 15
532, 0, 12.5, 15
533, 2.5, 12.5, 15
534, 5, 12.5, 15
535, 7.5, 12.5, 15
536, 10, 12.5, 15
537, 12.5, 12.5, 15
538, 15, 12.5, 15
539, 17.5, 12.5, 15
540, 20, 12.5, 15
541, 0, 15, 15
542, 2.5, 15, 15
543, 5, 15, 15
544, 7.5, 15, 15
545, 10, 15, 15
546, 12.5, 15, 15
547, 15, 15, 15
548, 17.5, 15, 15
549, 20, 15, 15
550, 0, 17.5, 15
551, 2.5, 17.5, 15
552, 5, 17.5, 15
553, 7.5, 17.5, 15
554, 10, 17.5, 15
555, 12.5, 17.5, 15
556, 15, 17.5, 15
557, 17.5, 17.5, 15
558, 20, 17.5, 15
559, 0, 20, 15
560, 2.5, 20, 15
561, 5, 20, 15
562, 7.5, 20, 15
563, 10, 20, 15
564, 12.5, 20, 15
565, 15, 20, 15
566, 17.5, 20, 15
567, 20, 20, 15
568, 0, 0, 17.5
569, 2.5, 0, 17.5
570, 5, 0, 17.5
571, 7.5, 0, 17.5
572, 10, 0, 17.5
573, 12.5, 0, 17.5
574, 15, 0, 17.5
575, 17.5, 0, 17.5
576, 20, 0, 17.5
577, 0, 2.5, 17.5
578, 2.5, 2.5, 17.5
579, 5, 2.5, 17.5
580, 7.5, 2.5, 17.5
581, 10, 2.5, 17.5
582, 12.5, 2.5, 17.5
583, 15, 2.5, 17.5
584, 17.5, 2.5, 17.5
585, 20, 2.5, 17.5
586, 0, 5, 17.5
587, 2.5, 5, 17.5
588, 5, 5, 17.5
589, 7.5, 5, 17.5
590, 10, 5, 17.5
591, 12.5, 5, 17.5
592, 15, 5, 17.5
593, 17.5, 5, 17.5
594, 20, 5, 17.5
595, 0, 7.5, 17.5
596, 2.5, 7.5, 17.5
597, 5, 7.5, 17.5
598, 7.5, 7.5, 17.5
599, 10, 7.5, 17.5
600, 12.5, 7.5, 17.5
601, 15, 7.5, 17.5
602, 17.5, 7.5, 17.5
603, 20, 7.5, 17.5
604, 0, 10, 17.5
605, 2.5, 10, 17.5
606, 5, 10, 17.5
607, 7.5, 10, 17.5
608, 10, 10, 17.5
609, 12.5, 10, 17.5
610, 15, 10, 17.5
611, 17.5, 10, 17.5
612, 20, 10, 17.5
613, 0, 12.5, 17.5
614, 2.5, 12.5, 17.5
615, 5, 12.5, 17.5
616, 7.5, 12.5, 17.5
617, 10, 12.5, 17.5
618, 12.5, 12.5, 17.5
619, 15, 12.5, 17.5
620, 17.5, 12.5, 17.5
621, 20, 12.5, 17.5
622, 0, 15, 17.5
623, 2.5, 15, 17.5
624, 5, 15, 17.5
625, 7.5, 15, 17.5
626, 10, 15, 17.5
627, 12.5, 15, 17.5
628, 15, 15, 17.5
629, 17.5, 15, 17.5
630, 20, 15, 17.5
631, 0, 17.5, 17.5
632, 2.5, 17.5, 17.5
633, 5, 17.5, 17.5
634, 7.5, 17.5, 17.5
635, 10, 17.5, 17.5
636, 12.5, 17.5, 17.5
637, 15, 17.5, 17.5
638, 17.5, 17.5, 17.5
639, 20, 17.5, 17.5
640, 0, 20, 17.5
641, 2.5, 20, 17.5
642, 5, 20, 17.5
643, 7.5, 20, 17.5
644, 10, 20, 17.5
645, 12.5, 20, 17.5
646, 15, 20, 17.5
647, 17.5, 20, 17.5
648, 20, 20, 17.5
649, 0, 0, 20
650, 2.5, 0, 20
651, 5, 0, 20
652, 7.5, 0, 20
653, 10, 0, 20
654, 12.5, 0, 20
655, 15, 0, 20
656, 17.5, 0, 20
657, 20, 0, 20
658, 0, 2.5, 20
659, 2.5, 2.5, 20
660, 5, 2.5, 20
661, 7.5, 2.5, 20
662, 10, 2.5, 20
663, 12.5, 2.5, 20
664, 15, 2.5, 20
665, 17.5, 2.5, 20
666, 20, 2.5, 20
667, 0, 5, 20
668, 2.5, 5, 20
669, 5, 5, 20
670, 7.5, 5, 20
671, 10, 5, 20
672, 12.5, 5, 20
673, 15, 5, 20
674, 17.5, 5, 20
675, 20, 5, 20
676, 0, 7.5, 20
677, 2.5, 7.5, 20
678, 5, 7.5, 20
679, 7.5, 7.5, 20
680, 10, 7.5, 20
681, 12.5, 7.5, 20
682, 15, 7.5, 20
683, 17.5, 7.5, 20
684, 20, 7.5, 20
685, 0, 10, 20
686, 2.5, 10, 20
687, 5, 10, 20
688, 7.5, 10, 20
689, 10, 10, 20
690, 12.5, 10, 20
691, 15, 10, 20
692, 17.5, 10, 20
693, 20, 10, 20
694, 0, 12.5, 20
695, 2.5, 12.5, 20
696, 5, 12.5, 20
697, 7.5, 12.5, 20
698, 10, 12.5, 20
699, 12.5, 12.5, 20
700, 15, 12.5, 20
701, 17.5, 12.5, 20
702, 20, 12.5, 20
703, 0, 15, 20
704, 2.5, 15, 20
705, 5, 15, 20
706, 7.5, 15, 20
707, 10, 15, 20
708, 12.5, 15, 20
709, 15, 15, 20
710, 17.5, 15, 20
711, 20, 15, 20
712, 0, 17.5, 20
713, 2.5, 17.5, 20
714, 5, 17.5, 20
715, 7.5, 17.5, 20
716, 10, 17.5, 20
717, 12.5, 17.5, 20
718, 15, 17.5, 20
719, 17.5, 17.5, 20
720, 20, 17.5, 20
721, 0, 20, 20
722, 2.5, 20, 20
723, 5, 20, 20
724, 7.5, 20, 20
725, 10, 20, 20
726, 12.5, 20, 20
727, 15, 20, 20
728, 17.5, 20, 20
729, 20, 20, 20
*NSET, NSET=NX0
1, 10, 19, 28, 37, 46, 55, 64, 73, 82, 91, 100, 109, 118, 127, 136
145, 154, 163, 172, 181, 190, 199, 208, 217, 226, 235, 244, 253, 262, 271, 280
289, 298, 307, 316, 325, 334, 343, 352, 361, 370, 379, 388, 397, 406, 415, 424
433, 442, 451, 460, 469, 478, 487, 496, 505, 514, 523, 532, 541, 550, 559, 568
577, 586, 595, 604, 613, 622, 631, 640, 649, 658, 667, 676, 685, 694, 703, 712
721
*NSET, NSET=NXEND
9, 18, 27, 36, 45, 54, 63, 72, 81, 90, 99, 108, 117, 126, 135, 144
153, 162, 171, 180, 189, 198, 207, 216, 225, 234, 243, 252, 261, 270, 279, 288
297, 306, 315, 324, 333, 342, 351, 360, 369, 378, 387, 396, 405, 414, 423, 432
441, 450, 459, 468, 477, 486, 495, 504, 513, 522, 531, 540, 549, 558, 567, 576
585, 594, 603, 612, 621, 630, 639, 648, 657, 666, 675, 684, 693, 702, 711, 720
729
*NSET, NSET=NYEND
73, 74, 75, 76, 77, 78, 79, 80, 81, 154, 155, 156, 157, 158, 159, 160
161, 162, 235, 236, 237, 238, 239, 240, 241, 242, 243, 316, 317, 318, 319, 320
321, 322, 323, 324, 397, 398, 399, 400, 401, 402, 403, 404, 405, 478, 479, 480
481, 482, 483, 484, 485, 486, 559, 560, 561, 562, 563, 564, 565, 566, 567, 640
641, 642, 643, 644, 645, 646, 647, 648, 721, 722, 723, 724, 725, 726, 727, 728
729
*NSET, NSET=NFIX
1, 10, 19, 28, 37, 46, 55, 64, 73, 82, 91, 100, 109, 118, 127, 136
145, 154, 163, 172, 181, 190, 199, 208, 217, 226, 235, 244, 253, 262, 271, 280
289, 298, 307, 316, 325, 334, 343, 352, 361, 370, 379, 388, 397, 406, 415, 424
433, 442, 451, 460, 469, 478, 487, 496, 505, 514, 523, 532, 541, 550, 559, 568
577, 586, 595, 604, 613, 622, 631, 640, 649, 658, 667, 676, 685, 694, 703, 712
721
*ELEMENT, TYPE=C3D20, ELSET=EALL
1, 1, 3, 21, 19, 163, 165, 183, 181, 2, 12, 20, 10, 164, 174, 182
172, 82, 84, 102, 100
2, 3, 5, 23, 21, 165, 167, 185, 183, 4, 14, 22, 12, 166, 176, 184
174, 84, 86, 104, 102
3, 5, 7, 25, 23, 167, 169, 187, 185, 6, 16, 24, 14, 168, 178, 186
176, 86, 88, 106, 104
4, 7, 9, 27, 25, 169, 171, 189, 187, 8, 18, 26, 16, 170, 180, 188
178, 88, 90, 108, 106
5, 19, 21, 39, 37, 181, 183, 201, 199, 20, 30, 38, 28, 182, 192, 200
190, 100, 102, 120, 118
6, 21, 23, 41, 39, 183, 185, 203, 201, 22, 32, 40, 30, 184, 194, 202
192, 102, 104, 122, 120
7, 23, 25, 43, 41, 185, 187, 205, 203, 24, 34, 42, 32, 186, 196, 204
194, 104, 106, 124, 122
8, 25, 27, 45, 43, 187, 189, 207, 205, 26, 36, 44, 34, 188, 198, 206
196, 106, 108, 126, 124
9, 37, 39, 57, 55, 199, 201, 219, 217, 38, 48, 56, 46, 200, 210, 218
208, 118, 120, 138, 136
10, 39, 41, 59, 57, 201, 203, 221, 219, 40, 50, 58, 48, 202, 212, 220
210, 120, 122, 140, 138
11, 41, 43, 61, 59, 203, 205, 223, 221, 42, 52, 60, 50, 204, 214, 222
212, 122, 124, 142, 140
12, 43, 45, 63, 61, 205, 207, 225, 223, 44, 54, 62, 52, 206, 216, 224
214, 124, 126, 144, 142
13, 55, 57, 75, 73, 217, 219, 237, 235, 56, 66, 74, 64, 218, 228, 236
226, 136, 138, 156, 154
14, 57, 59, 77, 75, 219, 221, 239, 237, 58, 68, 76, 66, 220, 230, 238
228, 138, 140, 158, 156
15, 59, 61, 79, 77, 221, 223, 241, 239, 60, 70, 78, 68, 222, 232, 240
230, 140, 142, 160, 158
16, 61, 63, 81, 79, 223, 225, 243, 241, 62, 72, 80, 70, 224, 234, 242
232, 142, 144, 162, 160
17, 163, 165, 183, 181, 325, 327, 345, 343, 164, 174, 182, 172, 326, 336, 344
334, 244, 246, 264, 262
18, 165, 167, 185, 183, 327, 329, 347, 345, 166, 176, 184, 174, 328, 338, 346
336, 246, 248, 266, 264
19, 167, 169, 187, 185, 329, 331, 349, 347, 168, 178, 186, 176, 330, 340, 348
338, 248, 250, 268, 266
20, 169, 171, 189, 187, 331, 333, 351, 349, 170, 180, 188, 178, 332, 342, 350
340, 250, 252, 270, 268
21, 181, 183, 201, 199, 343, 345, 363, 361, 182, 192, 200, 190, 344, 354, 362
352, 262, 264, 282, 280
22, 183, 185, 203, 201, 345, 347, 365, 363, 184, 194, 202, 192, 346, 356, 364
354, 264, 266, 284, 282
23, 185, 187, 205, 203, 347, 349, 367, 365, 186, 196, 204, 194, 348, 358, 366
356, 266, 268, 286, 284
24, 187, 189, 207, 205, 349, 351, 369, 367, 188, 198, 206, 196, 350, 360, 368
358, 268, 270, 288, 286
25, 199, 201, 219, 217, 361, 363, 381, 379, 200, 210, 218, 208, 362, 372, 380
370, 280, 282, 300, 298
26, 201, 203, 221, 219, 363, 365, 383, 381, 202, 212, 220, 210, 364, 374, 382
372, 282, 284, 302, 300
27, 203, 205, 223, 221, 365, 367, 385, 383, 204, 214, 222, 212, 366, 376, 384
374, 284, 286, 304, 302
28, 205, 207, 225, 223, 367, 369, 387, 385, 206, 216, 224, 214, 368, 378, 386
376, 286, 288, 306, 304
29, 217, 219, 237, 235, 379, 381, 399, 397, 218, 228, 236, 226, 380, 390, 398
388, 298, 300, 318, 316
30, 219, 221, 239, 237, 381, 383, 401, 399, 220, 230, 238, 228, 382, 392, 400
390, 300, 302, 320, 318
31, 221, 223, 241, 239, 383, 385, 403, 401, 222, 232, 240, 230, 384, 394, 402
392, 302, 304, 322, 320
32, 223, 225, 243, 241, 385, 387, 405, 403, 224, 234, 242, 232, 386, 396, 404
394, 304, 306, 324, 322
33, 325, 327, 345, 343, 487, 489, 507, 505, 326, 336, 344, 334, 488, 498, 506
496, 406, 408, 426, 424
34, 327, 329, 347, 345, 489, 491, 509, 507, 328, 338, 346, 336, 490, 500, 508
498, 408, 410, 428, 426
35, 329, 331, 349, 347, 491, 493, 511, 509, 330, 340, 348, 338, 492, 502, 510
500, 410, 412, 430, 428
36, 331, 333, 351, 349, 493, 495, 513, 511, 332, 342, 350, 340, 494, 504, 512
502, 412, 414, 432, 430
37, 343, 345, 363, 361, 505, 507, 525, 523, 344, 354, 362, 352, 506, 516, 524
514, 424, 426, 444, 442
38, 345, 347, 365, 363, 507, 509, 527, 525, 346, 356, 364, 354, 508, 518, 526
516, 426, 428, 446, 444
39, 347, 349, 367, 365, 509, 511, 529, 527, 348, 358, 366, 356, 510, 520, 528
518, 428, 430, 448, 446
40, 349, 351, 369, 367, 511, 513, 531, 529, 350, 360, 368, 358, 512, 522, 530
520, 430, 432, 450, 448
41, 361, 363, 381, 379, 523, 525, 543, 541, 362, 372, 380, 370, 524, 534, 542
532, 442, 444, 462, 460
42, 363, 365, 383, 381, 525, 527, 545, 543, 364, 374, 382, 372, 526, 536, 544
534, 444, 446, 464, 462
43, 365, 367, 385, 383, 527, 529, 547, 545, 366, 376, 384, 374, 528, 538, 546
536, 446, 448, 466, 464
44, 367, 369, 387, 385, 529, 531, 549, 547, 368, 378, 386, 376, 530, 540, 548
538, 448, 450, 468, 466
45, 379, 381, 399, 397, 541, 543, 561, 559, 380, 390, 398, 388, 542, 552, 560
550, 460, 462, 480, 478
46, 381, 383, 401, 399, 543, 545, 563, 561, 382, 392, 400, 390, 544, 554, 562
552, 462, 464, 482, 480
47, 383, 385, 403, 401, 545, 547, 565, 563, 384, 394, 402, 392, 546, 556, 564
554, 464, 466, 484, 482
48, 385, 387, 405, 403, 547, 549, 567, 565, 386, 396, 404, 394, 548, 558, 566
556, 466, 468, 486, 484
49, 487, 489, 507, 505, 649, 651, 669, 667, 488, 498, 506, 496, 650, 660, 668
658, 568, 570, 588, 586
50, 489, 491, 509, 507, 651, 653, 671, 669, 490, 500, 508, 498, 652, 662, 670
660, 570, 572, 590, 588
51, 491, 493, 511, 509, 653, 655, 673, 671, 492, 502, 510, 500, 654, 664, 672
662, 572, 574, 592, 590
52, 493, 495, 513, 511, 655, 657, 675, 673, 494, 504, 512, 502, 656, 666, 674
664, 574, 576, 594, 592
53, 505, 507, 525, 523, 667, 669, 687, 685, 506, 516, 524, 514, 668, 678, 686
676, 586, 588, 606, 604
54, 507, 509, 527, 525, 669, 671, 689, 687, 508, 518, 526, 516, 670, 680, 688
678, 588, 590, 608, 606
55, 509, 511, 529, 527, 671, 673, 691, 689, 510, 520, 528, 518, 672, 682, 690
680, 590, 592, 610, 608
56, 511, 513, 531, 529, 673, 675, 693, 691, 512, 522, 530, 520, 674, 684, 692
682, 592, 594, 612, 610
57, 523, 525, 543, 541, 685, 687, 705, 703, 524, 534, 542, 532, 686, 696, 704
694, 604, 606, 624, 622
58, 525, 527, 545, 543, 687, 689, 707, 705, 526, 536, 544, 534, 688, 698, 706
696, 606, 608, 626, 624
59, 527, 529, 547, 545, 689, 691, 709, 707, 528, 538, 546, 536, 690, 700, 708
698, 608, 610, 628, 626
60, 529, 531, 549, 547, 691, 693, 711, 709, 530, 540, 548, 538, 692, 702, 710
700, 610, 612, 630, 628
61, 541, 543, 561, 559, 703, 705, 723, 721, 542, 552, 560, 550, 704, 714, 722
712, 622, 624, 642, 640
62, 543, 545, 563, 561, 705, 707, 725, 723, 544, 554, 562, 552, 706, 716, 724
714, 624, 626, 644, 642
63, 545, 547, 565, 563, 707, 709, 727, 725, 546, 556, 564, 554, 708, 718, 726
716, 626, 628, 646, 644
64, 547, 549, 567, 565, 709, 711, 729, 727, 548, 558, 566, 556, 710, 720, 728
718, 628, 630, 648, 646
*ELSET, ELSET=XE
4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 60, 64
*MATERIAL, NAME=STEEL
*ELASTIC
210000, 0.3
*SOLID SECTION, ELSET=EALL, MATERIAL=STEEL
*STEP
** step: load
*STATIC
*BOUNDARY
NX0, 1, 1, 0
1, 2, 3, 0
649, 2, 2, 0
*DLOAD
4, P4, -2.5
8, P4, -2.5
12, P4, -2.5
16, P4, -2.5
20, P4, -2.5
24, P4, -2.5
28, P4, -2.5
32, P4, -2.5
36, P4, -2.5
40, P4, -2.5
44, P4, -2.5
48, P4, -2.5
52, P4, -2.5
56, P4, -2.5
60, P4, -2.5
64, P4, -2.5
*NODE PRINT, NSET=NXEND
U
*NODE PRINT, NSET=NYEND
U
*NODE PRINT, NSET=NFIX, TOTALS=YES
RF
*END STEP
```

### FILE: fea/_V/V-ring/job.inp
<!-- sha256 6d12784b2f30cbf2e7dfe2ffb125738dc252f85b85a0a53eb424011d086c6845 | 11699 байт | 625 строк -->
```text
** V-ring — tools/fea_inp.py (CP-139 1c, Д-160)
** fea_inp {"E": 210000.0, "I": 6.666666666666667, "P": 1.0, "R": 100.0, "case": "V-ring", "dD_expect": 0.10627, "dD_perp_expect": -0.09758571428571429, "dims": [10.0, 2.0], "nel": 144, "nu": 0.0}
** единицы: мм, Н, МПа
** сечение 10 (ось z) × 2 (радиус), I = 6.6667 мм⁴, ν = 0
** ожидание: ΔD вдоль сил = 0.10627 мм, поперёк = -0.09759 мм
*NODE, NSET=NALL
1, 100, 0, 0
2, 99.9762, 2.18149, 0
3, 99.9048, 4.36194, 0
4, 99.7859, 6.54031, 0
5, 99.6195, 8.71557, 0
6, 99.4056, 10.8867, 0
7, 99.1445, 13.0526, 0
8, 98.8362, 15.2123, 0
9, 98.4808, 17.3648, 0
10, 98.0785, 19.509, 0
11, 97.6296, 21.644, 0
12, 97.1342, 23.7686, 0
13, 96.5926, 25.8819, 0
14, 96.005, 27.9829, 0
15, 95.3717, 30.0706, 0
16, 94.693, 32.1439, 0
17, 93.9693, 34.202, 0
18, 93.2008, 36.2438, 0
19, 92.388, 38.2683, 0
20, 91.5311, 40.2747, 0
21, 90.6308, 42.2618, 0
22, 89.6873, 44.2289, 0
23, 88.7011, 46.1749, 0
24, 87.6727, 48.0989, 0
25, 86.6025, 50, 0
26, 85.4912, 51.8773, 0
27, 84.3391, 53.73, 0
28, 83.147, 55.557, 0
29, 81.9152, 57.3576, 0
30, 80.6445, 59.131, 0
31, 79.3353, 60.8761, 0
32, 77.9884, 62.5923, 0
33, 76.6044, 64.2788, 0
34, 75.184, 65.9346, 0
35, 73.7277, 67.559, 0
36, 72.2364, 69.1513, 0
37, 70.7107, 70.7107, 0
38, 69.1513, 72.2364, 0
39, 67.559, 73.7277, 0
40, 65.9346, 75.184, 0
41, 64.2788, 76.6044, 0
42, 62.5923, 77.9884, 0
43, 60.8761, 79.3353, 0
44, 59.131, 80.6445, 0
45, 57.3576, 81.9152, 0
46, 55.557, 83.147, 0
47, 53.73, 84.3391, 0
48, 51.8773, 85.4912, 0
49, 50, 86.6025, 0
50, 48.0989, 87.6727, 0
51, 46.1749, 88.7011, 0
52, 44.2289, 89.6873, 0
53, 42.2618, 90.6308, 0
54, 40.2747, 91.5311, 0
55, 38.2683, 92.388, 0
56, 36.2438, 93.2008, 0
57, 34.202, 93.9693, 0
58, 32.1439, 94.693, 0
59, 30.0706, 95.3717, 0
60, 27.9829, 96.005, 0
61, 25.8819, 96.5926, 0
62, 23.7686, 97.1342, 0
63, 21.644, 97.6296, 0
64, 19.509, 98.0785, 0
65, 17.3648, 98.4808, 0
66, 15.2123, 98.8362, 0
67, 13.0526, 99.1445, 0
68, 10.8867, 99.4056, 0
69, 8.71557, 99.6195, 0
70, 6.54031, 99.7859, 0
71, 4.36194, 99.9048, 0
72, 2.18149, 99.9762, 0
73, 6.12323e-15, 100, 0
74, -2.18149, 99.9762, 0
75, -4.36194, 99.9048, 0
76, -6.54031, 99.7859, 0
77, -8.71557, 99.6195, 0
78, -10.8867, 99.4056, 0
79, -13.0526, 99.1445, 0
80, -15.2123, 98.8362, 0
81, -17.3648, 98.4808, 0
82, -19.509, 98.0785, 0
83, -21.644, 97.6296, 0
84, -23.7686, 97.1342, 0
85, -25.8819, 96.5926, 0
86, -27.9829, 96.005, 0
87, -30.0706, 95.3717, 0
88, -32.1439, 94.693, 0
89, -34.202, 93.9693, 0
90, -36.2438, 93.2008, 0
91, -38.2683, 92.388, 0
92, -40.2747, 91.5311, 0
93, -42.2618, 90.6308, 0
94, -44.2289, 89.6873, 0
95, -46.1749, 88.7011, 0
96, -48.0989, 87.6727, 0
97, -50, 86.6025, 0
98, -51.8773, 85.4912, 0
99, -53.73, 84.3391, 0
100, -55.557, 83.147, 0
101, -57.3576, 81.9152, 0
102, -59.131, 80.6445, 0
103, -60.8761, 79.3353, 0
104, -62.5923, 77.9884, 0
105, -64.2788, 76.6044, 0
106, -65.9346, 75.184, 0
107, -67.559, 73.7277, 0
108, -69.1513, 72.2364, 0
109, -70.7107, 70.7107, 0
110, -72.2364, 69.1513, 0
111, -73.7277, 67.559, 0
112, -75.184, 65.9346, 0
113, -76.6044, 64.2788, 0
114, -77.9884, 62.5923, 0
115, -79.3353, 60.8761, 0
116, -80.6445, 59.131, 0
117, -81.9152, 57.3576, 0
118, -83.147, 55.557, 0
119, -84.3391, 53.73, 0
120, -85.4912, 51.8773, 0
121, -86.6025, 50, 0
122, -87.6727, 48.0989, 0
123, -88.7011, 46.1749, 0
124, -89.6873, 44.2289, 0
125, -90.6308, 42.2618, 0
126, -91.5311, 40.2747, 0
127, -92.388, 38.2683, 0
128, -93.2008, 36.2438, 0
129, -93.9693, 34.202, 0
130, -94.693, 32.1439, 0
131, -95.3717, 30.0706, 0
132, -96.005, 27.9829, 0
133, -96.5926, 25.8819, 0
134, -97.1342, 23.7686, 0
135, -97.6296, 21.644, 0
136, -98.0785, 19.509, 0
137, -98.4808, 17.3648, 0
138, -98.8362, 15.2123, 0
139, -99.1445, 13.0526, 0
140, -99.4056, 10.8867, 0
141, -99.6195, 8.71557, 0
142, -99.7859, 6.54031, 0
143, -99.9048, 4.36194, 0
144, -99.9762, 2.18149, 0
145, -100, 1.22465e-14, 0
146, -99.9762, -2.18149, 0
147, -99.9048, -4.36194, 0
148, -99.7859, -6.54031, 0
149, -99.6195, -8.71557, 0
150, -99.4056, -10.8867, 0
151, -99.1445, -13.0526, 0
152, -98.8362, -15.2123, 0
153, -98.4808, -17.3648, 0
154, -98.0785, -19.509, 0
155, -97.6296, -21.644, 0
156, -97.1342, -23.7686, 0
157, -96.5926, -25.8819, 0
158, -96.005, -27.9829, 0
159, -95.3717, -30.0706, 0
160, -94.693, -32.1439, 0
161, -93.9693, -34.202, 0
162, -93.2008, -36.2438, 0
163, -92.388, -38.2683, 0
164, -91.5311, -40.2747, 0
165, -90.6308, -42.2618, 0
166, -89.6873, -44.2289, 0
167, -88.7011, -46.1749, 0
168, -87.6727, -48.0989, 0
169, -86.6025, -50, 0
170, -85.4912, -51.8773, 0
171, -84.3391, -53.73, 0
172, -83.147, -55.557, 0
173, -81.9152, -57.3576, 0
174, -80.6445, -59.131, 0
175, -79.3353, -60.8761, 0
176, -77.9884, -62.5923, 0
177, -76.6044, -64.2788, 0
178, -75.184, -65.9346, 0
179, -73.7277, -67.559, 0
180, -72.2364, -69.1513, 0
181, -70.7107, -70.7107, 0
182, -69.1513, -72.2364, 0
183, -67.559, -73.7277, 0
184, -65.9346, -75.184, 0
185, -64.2788, -76.6044, 0
186, -62.5923, -77.9884, 0
187, -60.8761, -79.3353, 0
188, -59.131, -80.6445, 0
189, -57.3576, -81.9152, 0
190, -55.557, -83.147, 0
191, -53.73, -84.3391, 0
192, -51.8773, -85.4912, 0
193, -50, -86.6025, 0
194, -48.0989, -87.6727, 0
195, -46.1749, -88.7011, 0
196, -44.2289, -89.6873, 0
197, -42.2618, -90.6308, 0
198, -40.2747, -91.5311, 0
199, -38.2683, -92.388, 0
200, -36.2438, -93.2008, 0
201, -34.202, -93.9693, 0
202, -32.1439, -94.693, 0
203, -30.0706, -95.3717, 0
204, -27.9829, -96.005, 0
205, -25.8819, -96.5926, 0
206, -23.7686, -97.1342, 0
207, -21.644, -97.6296, 0
208, -19.509, -98.0785, 0
209, -17.3648, -98.4808, 0
210, -15.2123, -98.8362, 0
211, -13.0526, -99.1445, 0
212, -10.8867, -99.4056, 0
213, -8.71557, -99.6195, 0
214, -6.54031, -99.7859, 0
215, -4.36194, -99.9048, 0
216, -2.18149, -99.9762, 0
217, -1.83697e-14, -100, 0
218, 2.18149, -99.9762, 0
219, 4.36194, -99.9048, 0
220, 6.54031, -99.7859, 0
221, 8.71557, -99.6195, 0
222, 10.8867, -99.4056, 0
223, 13.0526, -99.1445, 0
224, 15.2123, -98.8362, 0
225, 17.3648, -98.4808, 0
226, 19.509, -98.0785, 0
227, 21.644, -97.6296, 0
228, 23.7686, -97.1342, 0
229, 25.8819, -96.5926, 0
230, 27.9829, -96.005, 0
231, 30.0706, -95.3717, 0
232, 32.1439, -94.693, 0
233, 34.202, -93.9693, 0
234, 36.2438, -93.2008, 0
235, 38.2683, -92.388, 0
236, 40.2747, -91.5311, 0
237, 42.2618, -90.6308, 0
238, 44.2289, -89.6873, 0
239, 46.1749, -88.7011, 0
240, 48.0989, -87.6727, 0
241, 50, -86.6025, 0
242, 51.8773, -85.4912, 0
243, 53.73, -84.3391, 0
244, 55.557, -83.147, 0
245, 57.3576, -81.9152, 0
246, 59.131, -80.6445, 0
247, 60.8761, -79.3353, 0
248, 62.5923, -77.9884, 0
249, 64.2788, -76.6044, 0
250, 65.9346, -75.184, 0
251, 67.559, -73.7277, 0
252, 69.1513, -72.2364, 0
253, 70.7107, -70.7107, 0
254, 72.2364, -69.1513, 0
255, 73.7277, -67.559, 0
256, 75.184, -65.9346, 0
257, 76.6044, -64.2788, 0
258, 77.9884, -62.5923, 0
259, 79.3353, -60.8761, 0
260, 80.6445, -59.131, 0
261, 81.9152, -57.3576, 0
262, 83.147, -55.557, 0
263, 84.3391, -53.73, 0
264, 85.4912, -51.8773, 0
265, 86.6025, -50, 0
266, 87.6727, -48.0989, 0
267, 88.7011, -46.1749, 0
268, 89.6873, -44.2289, 0
269, 90.6308, -42.2618, 0
270, 91.5311, -40.2747, 0
271, 92.388, -38.2683, 0
272, 93.2008, -36.2438, 0
273, 93.9693, -34.202, 0
274, 94.693, -32.1439, 0
275, 95.3717, -30.0706, 0
276, 96.005, -27.9829, 0
277, 96.5926, -25.8819, 0
278, 97.1342, -23.7686, 0
279, 97.6296, -21.644, 0
280, 98.0785, -19.509, 0
281, 98.4808, -17.3648, 0
282, 98.8362, -15.2123, 0
283, 99.1445, -13.0526, 0
284, 99.4056, -10.8867, 0
285, 99.6195, -8.71557, 0
286, 99.7859, -6.54031, 0
287, 99.9048, -4.36194, 0
288, 99.9762, -2.18149, 0
*NSET, NSET=NRING
1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16
17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32
33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48
49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64
65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80
81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96
97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112
113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 127, 128
129, 130, 131, 132, 133, 134, 135, 136, 137, 138, 139, 140, 141, 142, 143, 144
145, 146, 147, 148, 149, 150, 151, 152, 153, 154, 155, 156, 157, 158, 159, 160
161, 162, 163, 164, 165, 166, 167, 168, 169, 170, 171, 172, 173, 174, 175, 176
177, 178, 179, 180, 181, 182, 183, 184, 185, 186, 187, 188, 189, 190, 191, 192
193, 194, 195, 196, 197, 198, 199, 200, 201, 202, 203, 204, 205, 206, 207, 208
209, 210, 211, 212, 213, 214, 215, 216, 217, 218, 219, 220, 221, 222, 223, 224
225, 226, 227, 228, 229, 230, 231, 232, 233, 234, 235, 236, 237, 238, 239, 240
241, 242, 243, 244, 245, 246, 247, 248, 249, 250, 251, 252, 253, 254, 255, 256
257, 258, 259, 260, 261, 262, 263, 264, 265, 266, 267, 268, 269, 270, 271, 272
273, 274, 275, 276, 277, 278, 279, 280, 281, 282, 283, 284, 285, 286, 287, 288
*NSET, NSET=NFIX
73, 217
*ELEMENT, TYPE=B32, ELSET=EALL
1, 1, 2
3
2, 3, 4
5
3, 5, 6
7
4, 7, 8
9
5, 9, 10
11
6, 11, 12
13
7, 13, 14
15
8, 15, 16
17
9, 17, 18
19
10, 19, 20
21
11, 21, 22
23
12, 23, 24
25
13, 25, 26
27
14, 27, 28
29
15, 29, 30
31
16, 31, 32
33
17, 33, 34
35
18, 35, 36
37
19, 37, 38
39
20, 39, 40
41
21, 41, 42
43
22, 43, 44
45
23, 45, 46
47
24, 47, 48
49
25, 49, 50
51
26, 51, 52
53
27, 53, 54
55
28, 55, 56
57
29, 57, 58
59
30, 59, 60
61
31, 61, 62
63
32, 63, 64
65
33, 65, 66
67
34, 67, 68
69
35, 69, 70
71
36, 71, 72
73
37, 73, 74
75
38, 75, 76
77
39, 77, 78
79
40, 79, 80
81
41, 81, 82
83
42, 83, 84
85
43, 85, 86
87
44, 87, 88
89
45, 89, 90
91
46, 91, 92
93
47, 93, 94
95
48, 95, 96
97
49, 97, 98
99
50, 99, 100
101
51, 101, 102
103
52, 103, 104
105
53, 105, 106
107
54, 107, 108
109
55, 109, 110
111
56, 111, 112
113
57, 113, 114
115
58, 115, 116
117
59, 117, 118
119
60, 119, 120
121
61, 121, 122
123
62, 123, 124
125
63, 125, 126
127
64, 127, 128
129
65, 129, 130
131
66, 131, 132
133
67, 133, 134
135
68, 135, 136
137
69, 137, 138
139
70, 139, 140
141
71, 141, 142
143
72, 143, 144
145
73, 145, 146
147
74, 147, 148
149
75, 149, 150
151
76, 151, 152
153
77, 153, 154
155
78, 155, 156
157
79, 157, 158
159
80, 159, 160
161
81, 161, 162
163
82, 163, 164
165
83, 165, 166
167
84, 167, 168
169
85, 169, 170
171
86, 171, 172
173
87, 173, 174
175
88, 175, 176
177
89, 177, 178
179
90, 179, 180
181
91, 181, 182
183
92, 183, 184
185
93, 185, 186
187
94, 187, 188
189
95, 189, 190
191
96, 191, 192
193
97, 193, 194
195
98, 195, 196
197
99, 197, 198
199
100, 199, 200
201
101, 201, 202
203
102, 203, 204
205
103, 205, 206
207
104, 207, 208
209
105, 209, 210
211
106, 211, 212
213
107, 213, 214
215
108, 215, 216
217
109, 217, 218
219
110, 219, 220
221
111, 221, 222
223
112, 223, 224
225
113, 225, 226
227
114, 227, 228
229
115, 229, 230
231
116, 231, 232
233
117, 233, 234
235
118, 235, 236
237
119, 237, 238
239
120, 239, 240
241
121, 241, 242
243
122, 243, 244
245
123, 245, 246
247
124, 247, 248
249
125, 249, 250
251
126, 251, 252
253
127, 253, 254
255
128, 255, 256
257
129, 257, 258
259
130, 259, 260
261
131, 261, 262
263
132, 263, 264
265
133, 265, 266
267
134, 267, 268
269
135, 269, 270
271
136, 271, 272
273
137, 273, 274
275
138, 275, 276
277
139, 277, 278
279
140, 279, 280
281
141, 281, 282
283
142, 283, 284
285
143, 285, 286
287
144, 287, 288
1
*MATERIAL, NAME=STEEL
*ELASTIC
210000, 0
*BEAM SECTION, ELSET=EALL, MATERIAL=STEEL, SECTION=RECT
10, 2
0, 0, 1
*STEP
** step: two-point
*STATIC
*BOUNDARY
NRING, 3, 3, 0
73, 1, 2, 0
217, 1, 1, 0
*CLOAD
1, 1, 1
145, 1, -1
*NODE PRINT, NSET=NRING
U
*NODE PRINT, NSET=NFIX, TOTALS=YES
RF
*END STEP
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-free/job.inp
<!-- sha256 522e00a1cd1326a4eead59881ac8328bd0a9f9630538aef57466b02a5151945b | 46059 байт | 2115 строк -->
```text
** K-free — tools/fea_inp.py (CP-139 1c, Д-160)
** fea_inp {"E": 210000.0, "E_sect": 55813.583044961306, "I": 5681.4, "I_sect": 21376.40937760417, "M1": 26.691516561143796, "N": 256, "Rc": 93.975, "b_sect": 75.25, "case": "K-free", "config": "PTK-032-R7X20-22M6P2-6E6851", "expect": {"M1": {"kind": "harm", "value": 26.691516561143796}, "m2_radial": {"kind": "harm", "value": 7.728938152348011e-05}, "m2_tangent": {"kind": "harm", "value": -3.8644690761740055e-05}, "maxw": {"kind": "point", "value": 6.286207179171638e-05}, "two_point": {"kind": "dD", "value": 0.00010349063643870291}, "w1": {"kind": "harm", "value": 6.286207179171638e-05}}, "h": 15.05, "j": 0, "k_sect": 0.26577896688076813, "m2_radial_expect": 7.728938152348011e-05, "m2_tangent_expect": -3.8644690761740055e-05, "n_el": 128, "rows": 4, "tags": ["j_W", "j_M"], "two_point_expect": 0.00010349063643870291, "w1": 6.286207179171638e-05, "w_ring": 0.09037102981308606, "width": 20.0}
** единицы: мм, Н, МПа
** кольцо Rc = 93.975, 128 элементов B32 (шаг 2.8125°), ν = 0
** сечение эквивалентное: b' = 75.25 × t = 15.05, E' = 55813.6 МПа (k = 0.2658); эталон ring.I = 5681.4 мм⁴
** случай j = 0, тел: 15
** шаг 2 [dD]: ΔD = 0.00010 мм (узлы 33 + 161)
** шаг 3 [harm]: w(θ) = +7.72894e-05·cos 2θ, шаг 4 [harm]: -3.86447e-05·cos 2θ
*NODE, NSET=NALL
1, 93.975, 0, 0
2, 93.9467, 2.30626, 0
3, 93.8618, 4.61113, 0
4, 93.7204, 6.91323, 0
5, 93.5225, 9.21116, 0
6, 93.2683, 11.5035, 0
7, 92.9579, 13.789, 0
8, 92.5915, 16.0661, 0
9, 92.1693, 18.3336, 0
10, 91.6916, 20.59, 0
11, 91.1587, 22.8341, 0
12, 90.5709, 25.0643, 0
13, 89.9285, 27.2795, 0
14, 89.2319, 29.4782, 0
15, 88.4816, 31.6592, 0
16, 87.678, 33.8211, 0
17, 86.8216, 35.9627, 0
18, 85.9129, 38.0826, 0
19, 84.9524, 40.1795, 0
20, 83.9408, 42.2522, 0
21, 82.8786, 44.2995, 0
22, 81.7664, 46.3201, 0
23, 80.605, 48.3128, 0
24, 79.3951, 50.2764, 0
25, 78.1374, 52.2097, 0
26, 76.8325, 54.1116, 0
27, 75.4814, 55.9808, 0
28, 74.0849, 57.8164, 0
29, 72.6437, 59.6171, 0
30, 71.1587, 61.3819, 0
31, 69.6309, 63.1098, 0
32, 68.0611, 64.7996, 0
33, 66.4504, 66.4504, 0
34, 64.7996, 68.0611, 0
35, 63.1098, 69.6309, 0
36, 61.3819, 71.1587, 0
37, 59.6171, 72.6437, 0
38, 57.8164, 74.0849, 0
39, 55.9808, 75.4814, 0
40, 54.1116, 76.8325, 0
41, 52.2097, 78.1374, 0
42, 50.2764, 79.3951, 0
43, 48.3128, 80.605, 0
44, 46.3201, 81.7664, 0
45, 44.2995, 82.8786, 0
46, 42.2522, 83.9408, 0
47, 40.1795, 84.9524, 0
48, 38.0826, 85.9129, 0
49, 35.9627, 86.8216, 0
50, 33.8211, 87.678, 0
51, 31.6592, 88.4816, 0
52, 29.4782, 89.2319, 0
53, 27.2795, 89.9285, 0
54, 25.0643, 90.5709, 0
55, 22.8341, 91.1587, 0
56, 20.59, 91.6916, 0
57, 18.3336, 92.1693, 0
58, 16.0661, 92.5915, 0
59, 13.789, 92.9579, 0
60, 11.5035, 93.2683, 0
61, 9.21116, 93.5225, 0
62, 6.91323, 93.7204, 0
63, 4.61113, 93.8618, 0
64, 2.30626, 93.9467, 0
65, 5.75431e-15, 93.975, 0
66, -2.30626, 93.9467, 0
67, -4.61113, 93.8618, 0
68, -6.91323, 93.7204, 0
69, -9.21116, 93.5225, 0
70, -11.5035, 93.2683, 0
71, -13.789, 92.9579, 0
72, -16.0661, 92.5915, 0
73, -18.3336, 92.1693, 0
74, -20.59, 91.6916, 0
75, -22.8341, 91.1587, 0
76, -25.0643, 90.5709, 0
77, -27.2795, 89.9285, 0
78, -29.4782, 89.2319, 0
79, -31.6592, 88.4816, 0
80, -33.8211, 87.678, 0
81, -35.9627, 86.8216, 0
82, -38.0826, 85.9129, 0
83, -40.1795, 84.9524, 0
84, -42.2522, 83.9408, 0
85, -44.2995, 82.8786, 0
86, -46.3201, 81.7664, 0
87, -48.3128, 80.605, 0
88, -50.2764, 79.3951, 0
89, -52.2097, 78.1374, 0
90, -54.1116, 76.8325, 0
91, -55.9808, 75.4814, 0
92, -57.8164, 74.0849, 0
93, -59.6171, 72.6437, 0
94, -61.3819, 71.1587, 0
95, -63.1098, 69.6309, 0
96, -64.7996, 68.0611, 0
97, -66.4504, 66.4504, 0
98, -68.0611, 64.7996, 0
99, -69.6309, 63.1098, 0
100, -71.1587, 61.3819, 0
101, -72.6437, 59.6171, 0
102, -74.0849, 57.8164, 0
103, -75.4814, 55.9808, 0
104, -76.8325, 54.1116, 0
105, -78.1374, 52.2097, 0
106, -79.3951, 50.2764, 0
107, -80.605, 48.3128, 0
108, -81.7664, 46.3201, 0
109, -82.8786, 44.2995, 0
110, -83.9408, 42.2522, 0
111, -84.9524, 40.1795, 0
112, -85.9129, 38.0826, 0
113, -86.8216, 35.9627, 0
114, -87.678, 33.8211, 0
115, -88.4816, 31.6592, 0
116, -89.2319, 29.4782, 0
117, -89.9285, 27.2795, 0
118, -90.5709, 25.0643, 0
119, -91.1587, 22.8341, 0
120, -91.6916, 20.59, 0
121, -92.1693, 18.3336, 0
122, -92.5915, 16.0661, 0
123, -92.9579, 13.789, 0
124, -93.2683, 11.5035, 0
125, -93.5225, 9.21116, 0
126, -93.7204, 6.91323, 0
127, -93.8618, 4.61113, 0
128, -93.9467, 2.30626, 0
129, -93.975, 1.15086e-14, 0
130, -93.9467, -2.30626, 0
131, -93.8618, -4.61113, 0
132, -93.7204, -6.91323, 0
133, -93.5225, -9.21116, 0
134, -93.2683, -11.5035, 0
135, -92.9579, -13.789, 0
136, -92.5915, -16.0661, 0
137, -92.1693, -18.3336, 0
138, -91.6916, -20.59, 0
139, -91.1587, -22.8341, 0
140, -90.5709, -25.0643, 0
141, -89.9285, -27.2795, 0
142, -89.2319, -29.4782, 0
143, -88.4816, -31.6592, 0
144, -87.678, -33.8211, 0
145, -86.8216, -35.9627, 0
146, -85.9129, -38.0826, 0
147, -84.9524, -40.1795, 0
148, -83.9408, -42.2522, 0
149, -82.8786, -44.2995, 0
150, -81.7664, -46.3201, 0
151, -80.605, -48.3128, 0
152, -79.3951, -50.2764, 0
153, -78.1374, -52.2097, 0
154, -76.8325, -54.1116, 0
155, -75.4814, -55.9808, 0
156, -74.0849, -57.8164, 0
157, -72.6437, -59.6171, 0
158, -71.1587, -61.3819, 0
159, -69.6309, -63.1098, 0
160, -68.0611, -64.7996, 0
161, -66.4504, -66.4504, 0
162, -64.7996, -68.0611, 0
163, -63.1098, -69.6309, 0
164, -61.3819, -71.1587, 0
165, -59.6171, -72.6437, 0
166, -57.8164, -74.0849, 0
167, -55.9808, -75.4814, 0
168, -54.1116, -76.8325, 0
169, -52.2097, -78.1374, 0
170, -50.2764, -79.3951, 0
171, -48.3128, -80.605, 0
172, -46.3201, -81.7664, 0
173, -44.2995, -82.8786, 0
174, -42.2522, -83.9408, 0
175, -40.1795, -84.9524, 0
176, -38.0826, -85.9129, 0
177, -35.9627, -86.8216, 0
178, -33.8211, -87.678, 0
179, -31.6592, -88.4816, 0
180, -29.4782, -89.2319, 0
181, -27.2795, -89.9285, 0
182, -25.0643, -90.5709, 0
183, -22.8341, -91.1587, 0
184, -20.59, -91.6916, 0
185, -18.3336, -92.1693, 0
186, -16.0661, -92.5915, 0
187, -13.789, -92.9579, 0
188, -11.5035, -93.2683, 0
189, -9.21116, -93.5225, 0
190, -6.91323, -93.7204, 0
191, -4.61113, -93.8618, 0
192, -2.30626, -93.9467, 0
193, -1.72629e-14, -93.975, 0
194, 2.30626, -93.9467, 0
195, 4.61113, -93.8618, 0
196, 6.91323, -93.7204, 0
197, 9.21116, -93.5225, 0
198, 11.5035, -93.2683, 0
199, 13.789, -92.9579, 0
200, 16.0661, -92.5915, 0
201, 18.3336, -92.1693, 0
202, 20.59, -91.6916, 0
203, 22.8341, -91.1587, 0
204, 25.0643, -90.5709, 0
205, 27.2795, -89.9285, 0
206, 29.4782, -89.2319, 0
207, 31.6592, -88.4816, 0
208, 33.8211, -87.678, 0
209, 35.9627, -86.8216, 0
210, 38.0826, -85.9129, 0
211, 40.1795, -84.9524, 0
212, 42.2522, -83.9408, 0
213, 44.2995, -82.8786, 0
214, 46.3201, -81.7664, 0
215, 48.3128, -80.605, 0
216, 50.2764, -79.3951, 0
217, 52.2097, -78.1374, 0
218, 54.1116, -76.8325, 0
219, 55.9808, -75.4814, 0
220, 57.8164, -74.0849, 0
221, 59.6171, -72.6437, 0
222, 61.3819, -71.1587, 0
223, 63.1098, -69.6309, 0
224, 64.7996, -68.0611, 0
225, 66.4504, -66.4504, 0
226, 68.0611, -64.7996, 0
227, 69.6309, -63.1098, 0
228, 71.1587, -61.3819, 0
229, 72.6437, -59.6171, 0
230, 74.0849, -57.8164, 0
231, 75.4814, -55.9808, 0
232, 76.8325, -54.1116, 0
233, 78.1374, -52.2097, 0
234, 79.3951, -50.2764, 0
235, 80.605, -48.3128, 0
236, 81.7664, -46.3201, 0
237, 82.8786, -44.2995, 0
238, 83.9408, -42.2522, 0
239, 84.9524, -40.1795, 0
240, 85.9129, -38.0826, 0
241, 86.8216, -35.9627, 0
242, 87.678, -33.8211, 0
243, 88.4816, -31.6592, 0
244, 89.2319, -29.4782, 0
245, 89.9285, -27.2795, 0
246, 90.5709, -25.0643, 0
247, 91.1587, -22.8341, 0
248, 91.6916, -20.59, 0
249, 92.1693, -18.3336, 0
250, 92.5915, -16.0661, 0
251, 92.9579, -13.789, 0
252, 93.2683, -11.5035, 0
253, 93.5225, -9.21116, 0
254, 93.7204, -6.91323, 0
255, 93.8618, -4.61113, 0
256, 93.9467, -2.30626, 0
*NSET, NSET=NRING
1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16
17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32
33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48
49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64
65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80
81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96
97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112
113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 127, 128
129, 130, 131, 132, 133, 134, 135, 136, 137, 138, 139, 140, 141, 142, 143, 144
145, 146, 147, 148, 149, 150, 151, 152, 153, 154, 155, 156, 157, 158, 159, 160
161, 162, 163, 164, 165, 166, 167, 168, 169, 170, 171, 172, 173, 174, 175, 176
177, 178, 179, 180, 181, 182, 183, 184, 185, 186, 187, 188, 189, 190, 191, 192
193, 194, 195, 196, 197, 198, 199, 200, 201, 202, 203, 204, 205, 206, 207, 208
209, 210, 211, 212, 213, 214, 215, 216, 217, 218, 219, 220, 221, 222, 223, 224
225, 226, 227, 228, 229, 230, 231, 232, 233, 234, 235, 236, 237, 238, 239, 240
241, 242, 243, 244, 245, 246, 247, 248, 249, 250, 251, 252, 253, 254, 255, 256
*NSET, NSET=NFIX
1, 65
*ELEMENT, TYPE=B32, ELSET=EALL
1, 1, 2
3
2, 3, 4
5
3, 5, 6
7
4, 7, 8
9
5, 9, 10
11
6, 11, 12
13
7, 13, 14
15
8, 15, 16
17
9, 17, 18
19
10, 19, 20
21
11, 21, 22
23
12, 23, 24
25
13, 25, 26
27
14, 27, 28
29
15, 29, 30
31
16, 31, 32
33
17, 33, 34
35
18, 35, 36
37
19, 37, 38
39
20, 39, 40
41
21, 41, 42
43
22, 43, 44
45
23, 45, 46
47
24, 47, 48
49
25, 49, 50
51
26, 51, 52
53
27, 53, 54
55
28, 55, 56
57
29, 57, 58
59
30, 59, 60
61
31, 61, 62
63
32, 63, 64
65
33, 65, 66
67
34, 67, 68
69
35, 69, 70
71
36, 71, 72
73
37, 73, 74
75
38, 75, 76
77
39, 77, 78
79
40, 79, 80
81
41, 81, 82
83
42, 83, 84
85
43, 85, 86
87
44, 87, 88
89
45, 89, 90
91
46, 91, 92
93
47, 93, 94
95
48, 95, 96
97
49, 97, 98
99
50, 99, 100
101
51, 101, 102
103
52, 103, 104
105
53, 105, 106
107
54, 107, 108
109
55, 109, 110
111
56, 111, 112
113
57, 113, 114
115
58, 115, 116
117
59, 117, 118
119
60, 119, 120
121
61, 121, 122
123
62, 123, 124
125
63, 125, 126
127
64, 127, 128
129
65, 129, 130
131
66, 131, 132
133
67, 133, 134
135
68, 135, 136
137
69, 137, 138
139
70, 139, 140
141
71, 141, 142
143
72, 143, 144
145
73, 145, 146
147
74, 147, 148
149
75, 149, 150
151
76, 151, 152
153
77, 153, 154
155
78, 155, 156
157
79, 157, 158
159
80, 159, 160
161
81, 161, 162
163
82, 163, 164
165
83, 165, 166
167
84, 167, 168
169
85, 169, 170
171
86, 171, 172
173
87, 173, 174
175
88, 175, 176
177
89, 177, 178
179
90, 179, 180
181
91, 181, 182
183
92, 183, 184
185
93, 185, 186
187
94, 187, 188
189
95, 189, 190
191
96, 191, 192
193
97, 193, 194
195
98, 195, 196
197
99, 197, 198
199
100, 199, 200
201
101, 201, 202
203
102, 203, 204
205
103, 205, 206
207
104, 207, 208
209
105, 209, 210
211
106, 211, 212
213
107, 213, 214
215
108, 215, 216
217
109, 217, 218
219
110, 219, 220
221
111, 221, 222
223
112, 223, 224
225
113, 225, 226
227
114, 227, 228
229
115, 229, 230
231
116, 231, 232
233
117, 233, 234
235
118, 235, 236
237
119, 237, 238
239
120, 239, 240
241
121, 241, 242
243
122, 243, 244
245
123, 245, 246
247
124, 247, 248
249
125, 249, 250
251
126, 251, 252
253
127, 253, 254
255
128, 255, 256
1
*MATERIAL, NAME=STEEL
*ELASTIC
55813.6, 0
*BEAM SECTION, ELSET=EALL, MATERIAL=STEEL, SECTION=RECT
75.25, 15.05
0, 0, 1
*STEP
** step: load
*STATIC
*BOUNDARY
NRING, 3, 3, 0
1, 1, 2, 0
65, 1, 1, 0
*CLOAD
1, 2, -0.01234745347
2, 1, -0.0007539403783
2, 2, -0.01288440658
3, 1, -0.001480260519
3, 2, -0.01346513762
4, 1, -0.002176663365
4, 2, -0.0140882274
5, 1, -0.00284092459
5, 2, -0.01475214128
6, 1, -0.003470898289
6, 2, -0.01545523282
7, 1, -0.004064522478
7, 2, -0.01619574786
8, 1, -0.004619824384
8, 2, -0.01697182873
9, 1, 0.1254148066
9, 2, 0.02351599055
10, 1, -0.005608046588
10, 2, -0.01862276716
11, 1, -0.006037511977
11, 2, -0.01949343379
12, 1, -0.006421754239
12, 2, -0.02039129462
13, 1, -0.006759318126
13, 2, -0.02131404704
14, 1, -0.007048864425
14, 2, -0.02225931554
15, 1, -0.007289173508
15, 2, -0.02322465748
16, 1, -0.007479148576
16, 2, -0.0242075691
17, 1, 0.2168852138
17, 2, 0.1304041803
18, 1, -0.007704341062
18, 2, -0.02621581776
19, 1, -0.007738004104
19, 2, -0.02723589762
20, 1, -0.007718228731
20, 2, -0.02826304573
21, 1, -0.007644570415
21, 2, -0.02929454738
22, 1, -0.007516720481
22, 2, -0.03032766539
23, 1, -0.007334507141
23, 2, -0.03135964681
24, 1, -0.007097896199
24, 2, -0.03238772973
25, 1, 0.2476933596
25, 2, 0.283293728
26, 1, -0.006462034549
26, 2, -0.03442114862
27, 1, -0.006063405031
27, 2, -0.03542097743
28, 1, -0.00561161934
28, 2, -0.03640590704
29, 1, -0.005107330019
29, 2, -0.03737323306
30, 1, -0.004551324367
30, 2, -0.03832028291
31, 1, -0.003944522797
31, 2, -0.03924442245
32, 1, -0.003287976876
32, 2, -0.04014306259
33, 1, 0.2065220432
33, 2, 0.4474521632
34, 1, -0.001830499965
34, 2, -0.04185375185
35, 1, -0.001032305713
35, 2, -0.04266090534
36, 1, -0.0001898344615
36, 2, -0.04343278036
37, 1, 0.0006952469828
37, 2, -0.04416710715
38, 1, 0.001621158982
38, 2, -0.04486169758
39, 1, 0.002586013144
39, 2, -0.04551445076
40, 1, 0.003587816665
40, 2, -0.04612335828
41, 1, 0.09973151704
41, 2, 0.5873154454
42, 1, 0.005693806367
42, 2, -0.04720209581
43, 1, 0.006793527515
43, 2, -0.04766841639
44, 1, 0.00792127835
44, 2, -0.04808388145
45, 1, 0.009074617788
45, 2, -0.04844701696
46, 1, 0.01025103141
46, 2, -0.04875646829
47, 1, 0.01144793734
47, 2, -0.04901100382
48, 1, 0.01266269236
48, 2, -0.04920951818
49, 1, -0.05109350817
49, 2, 0.6751006737
50, 1, 0.01513490727
50, 2, -0.04943471067
51, 1, 0.01638683052
51, 2, -0.04945983441
52, 1, 0.01764554263
52, 2, -0.04942583259
53, 1, 0.01890818941
53, 2, -0.04933226925
54, 1, 0.02017189444
54, 2, -0.0491788477
55, 1, 0.02143376586
55, 2, -0.04896541155
56, 1, 0.02269090329
56, 2, -0.04869194542
57, 1, -0.2154301207
57, 2, 0.6967778858
58, 1, 0.02517937346
58, 2, -0.04796556845
59, 1, 0.02640492492
59, 2, -0.04751333331
60, 1, 0.02761419365
60, 2, -0.04700241863
61, 1, 0.02880434013
61, 2, -0.04643351258
62, 1, 0.02997255755
62, 2, -0.04580744137
63, 1, 0.03111607856
63, 2, -0.04512516761
64, 1, 0.0322321819
64, 2, -0.04438778835
65, 1, -0.3619028011
65, 2, 0.6539224673
66, 1, 0.0343715201
66, 2, -0.04275275924
67, 1, 0.0353896011
67, 2, -0.04185795308
68, 1, 0.03636996914
68, 2, -0.0409137226
69, 1, 0.03731022885
69, 2, -0.0399217959
70, 1, 0.03820806807
70, 2, -0.03888401697
71, 1, 0.03906126346
71, 2, -0.03780234161
72, 1, 0.0398676859
72, 2, -0.03667883296
73, 1, -0.4657511224
73, 2, 0.5612825121
74, 1, 0.04133219728
74, 2, -0.03431507742
75, 1, 0.04198654441
75, 2, -0.03307945082
76, 1, 0.04258664411
76, 2, -0.03181122106
77, 1, 0.04313091112
77, 2, -0.03051291385
78, 1, 0.04361788171
78, 2, -0.02918713092
79, 1, 0.04404621733
79, 2, -0.02783654413
80, 1, 0.04441470793
80, 2, -0.02646388928
81, 1, -0.5136192812
81, 2, 0.4411889775
82, 1, 0.0449679741
82, 2, -0.02366360068
83, 1, 0.04515099769
83, 2, -0.02224170119
84, 1, 0.04527067672
84, 2, -0.02080918899
85, 1, 0.04532648268
85, 2, -0.01936902295
86, 1, 0.0453180289
86, 2, -0.01792418642
87, 1, 0.04524507168
87, 2, -0.01647768037
88, 1, 0.04510751101
88, 2, -0.01503251637
89, 1, -0.5045715223
89, 2, 0.3168100021
90, 1, 0.04463889988
90, 2, -0.01215827236
91, 1, 0.04430836986
91, 2, -0.01073520599
92, 1, 0.04391427639
92, 2, -0.009325495035
93, 1, 0.04345723726
93, 2, -0.007932099772
94, 1, 0.0429380113
94, 2, -0.00655794943
95, 1, 0.04235749678
95, 2, -0.005205935405
96, 1, 0.04171672942
96, 2, -0.003878904546
97, 1, -0.4475521863
97, 2, 0.2064220201
98, 1, 0.04025925251
98, 2, -0.00131091742
99, 1, 0.03944527969
99, 2, -7.537320911e-05
100, 1, 0.03857652139
100, 2, 0.001124376298
101, 1, 0.03765466025
101, 2, 0.002285803579
102, 1, 0.03668149807
102, 2, 0.003406463254
103, 1, 0.03565895168
103, 2, 0.004483997767
104, 1, 0.03458904866
104, 2, 0.005516142859
105, 1, -0.3565727871
105, 2, 0.1203441494
106, 1, 0.03231580844
106, 2, 0.007435705511
107, 1, 0.03111703703
107, 2, 0.008319107159
108, 1, 0.02988003007
108, 2, 0.009149096869
109, 1, 0.02860729448
109, 2, 0.009923950889
110, 1, 0.02730141658
110, 2, 0.0106420666
111, 1, 0.02596505624
111, 2, 0.01130196622
112, 1, 0.02460094068
112, 2, 0.01190230021
113, 1, -0.2455898429
113, 2, 0.06110507543
114, 1, 0.02180065208
114, 2, 0.01291953264
115, 1, 0.0203702133
115, 2, 0.01333439962
116, 1, 0.01892347465
116, 2, 0.01368564265
117, 1, 0.01746340358
117, 2, 0.01397259373
118, 1, 0.01599299544
118, 2, 0.01419472697
119, 1, 0.01451526657
119, 2, 0.01435165975
120, 1, 0.0130332474
120, 2, 0.0144431536
121, 1, -0.1248690491
121, 2, 0.02625969881
122, 1, 0.01006848805
122, 2, 0.01442959374
123, 1, 0.008591816064
123, 2, 0.01432478637
124, 1, 0.007122976127
124, 2, 0.01415503202
125, 1, 0.005664964129
125, 2, 0.01392081335
126, 1, 0.004220748226
126, 2, 0.01362275496
127, 1, 0.002793262019
127, 2, 0.01326162191
128, 1, 0.001385397818
128, 2, 0.01283831776
129, 2, 0.01235388246
130, 1, -0.001360141508
130, 2, 0.01180948978
131, 1, -0.002692297627
131, 2, 0.01120644448
132, 1, -0.003993806364
132, 2, 0.01054617919
133, 1, -0.005262078901
133, 2, 0.009830250977
134, 1, -0.0064946055
134, 2, 0.009060337575
135, 1, -0.007688961219
135, 2, 0.008238233412
136, 1, -0.008842811431
136, 2, 0.007365845304
137, 1, -0.009953917114
137, 2, 0.00644518791
138, 1, -0.01102013993
138, 2, 0.005478378932
139, 1, -0.01203944703
139, 2, 0.004467634069
140, 1, -0.01300991566
140, 2, 0.003415261754
141, 1, -0.01392973746
141, 2, 0.002323657662
142, 1, -0.01479722247
142, 2, 0.001195299031
143, 1, -0.01561080295
143, 2, 3.273877819e-05
144, 1, -0.01636903678
144, 2, -0.001161400547
145, 1, -0.01707061064
145, 2, -0.002384432973
146, 1, -0.0177143429
146, 2, -0.003633615464
147, 1, -0.0182991861
147, 2, -0.004906154403
148, 1, -0.01882422923
148, 2, -0.006199212196
149, 1, -0.01928869957
149, 2, -0.007509913964
150, 1, -0.01969196431
150, 2, -0.008835354332
151, 1, -0.02003353173
151, 2, -0.01017260427
152, 1, -0.02031305213
152, 2, -0.011518718
153, 1, -0.02053031838
153, 2, -0.0128707399
154, 1, -0.02068526612
154, 2, -0.01422571149
155, 1, -0.02077797367
155, 2, -0.01558067837
156, 1, -0.02080866154
156, 2, -0.0169326971
157, 1, -0.02077769165
157, 2, -0.01827884217
158, 1, -0.02068556619
158, 2, -0.01961621282
159, 1, -0.02053292614
159, 2, -0.02094193979
160, 1, -0.02032054951
160, 2, -0.02225319209
161, 1, -0.02004934918
161, 2, -0.02354718352
162, 1, -0.01972037046
162, 2, -0.02482117921
163, 1, -0.01933478837
163, 2, -0.02607250199
164, 1, -0.01889390455
164, 2, -0.02729853854
165, 1, -0.01839914391
165, 2, -0.02849674552
166, 1, -0.01785205096
166, 2, -0.02966465539
167, 1, -0.01725428592
167, 2, -0.03079988212
168, 1, -0.01660762046
168, 2, -0.03190012671
169, 1, -0.01591393328
169, 2, -0.03296318243
170, 1, -0.01517520537
170, 2, -0.03398693988
171, 1, -0.01439351502
171, 2, -0.0349693918
172, 1, -0.01357103271
172, 2, -0.03590863763
173, 1, -0.01271001563
173, 2, -0.0368028878
174, 1, -0.01181280212
174, 2, -0.03765046779
175, 1, -0.01088180587
175, 2, -0.03844982182
176, 1, -0.009919509936
176, 2, -0.03919951635
177, 1, -0.008928460639
177, 2, -0.03989824321
178, 1, -0.007911261278
178, 2, -0.04054482247
179, 1, -0.006870565729
179, 2, -0.04113820497
180, 1, -0.005809071937
180, 2, -0.04167747454
181, 1, -0.004729515291
181, 2, -0.04216184992
182, 1, -0.003634661934
182, 2, -0.04259068627
183, 1, -0.002527302
183, 2, -0.0429634765
184, 1, -0.001410242794
184, 2, -0.04327985209
185, 1, -0.000286301952
185, 2, -0.0435395837
186, 1, 0.0008416994278
186, 2, -0.0437425814
187, 1, 0.001970943647
187, 2, -0.04388889457
188, 1, 0.003098623258
188, 2, -0.04397871142
189, 1, 0.004221947877
189, 2, -0.04401235827
190, 1, 0.005338150952
190, 2, -0.04399029837
191, 1, 0.006444496464
191, 2, -0.04391313051
192, 1, 0.007538285546
192, 2, -0.04378158722
193, 1, 0.008616863009
193, 2, -0.0435965327
194, 1, 0.009677623742
194, 2, -0.04335896037
195, 1, 0.010718019
195, 2, -0.04306999019
196, 1, 0.01173556254
196, 2, -0.0427308656
197, 1, 0.0127278366
197, 2, -0.04234295021
198, 1, 0.01369249767
198, 2, -0.04190772419
199, 1, 0.01462728219
199, 2, -0.04142678035
200, 1, 0.01553001187
200, 2, -0.04090182001
201, 1, 0.01639859895
201, 2, -0.04033464856
202, 1, 0.01723105119
202, 2, -0.03972717076
203, 1, 0.01802547655
203, 2, -0.03908138587
204, 1, 0.01878008774
204, 2, -0.03839938248
205, 1, 0.01949320642
205, 2, -0.03768333318
206, 1, 0.02016326714
206, 2, -0.03693548897
207, 1, 0.02078882108
207, 2, -0.03615817357
208, 1, 0.02136853938
208, 2, -0.03535377748
209, 1, 0.02190121626
209, 2, -0.03452475189
210, 1, 0.02238577181
210, 2, -0.03367360251
211, 1, 0.02282125447
211, 2, -0.03280288319
212, 1, 0.02320684319
212, 2, -0.03191518949
213, 1, 0.02354184926
213, 2, -0.03101315211
214, 1, 0.02382571784
214, 2, -0.03009943025
215, 1, 0.02405802914
215, 2, -0.02917670496
216, 1, 0.02423849928
216, 2, -0.02824767231
217, 1, 0.02436698077
217, 2, -0.02731503668
218, 1, 0.02444346275
218, 2, -0.02638150393
219, 1, 0.0244680708
219, 2, -0.02544977462
220, 1, 0.02444106644
220, 2, -0.02452253723
221, 1, 0.02436284636
221, 2, -0.0236024614
222, 1, 0.02423394121
222, 2, -0.02269219125
223, 1, 0.02405501412
223, 2, -0.02179433875
224, 1, 0.02382685892
224, 2, -0.02091147718
225, 1, 0.02355039801
225, 2, -0.02004613469
226, 1, 0.02322667987
226, 2, -0.01920078792
227, 1, 0.02285687635
227, 2, -0.01837785587
228, 1, 0.02244227958
228, 2, -0.01757969379
229, 1, 0.02198429863
229, 2, -0.01680858731
230, 1, 0.02148445587
230, 2, -0.01606674669
231, 1, 0.02094438305
231, 2, -0.0153563013
232, 1, 0.02036581709
232, 2, -0.01467929427
233, 1, 0.01975059567
233, 2, -0.0140376774
234, 1, 0.01910065251
234, 2, -0.01343330622
235, 1, 0.01841801244
235, 2, -0.01286793538
236, 1, 0.01770478624
236, 2, -0.01234321419
237, 1, 0.01696316532
237, 2, -0.01186068253
238, 1, 0.01619541609
238, 2, -0.01142176693
239, 1, 0.01540387424
239, 2, -0.01102777699
240, 1, 0.01459093885
240, 2, -0.01067990208
241, 1, 0.01375906626
241, 2, -0.01037920833
242, 1, 0.01291076388
242, 2, -0.01012663591
243, 1, 0.01204858386
243, 2, -0.009922996638
244, 1, 0.01117511661
244, 2, -0.009768971919
245, 1, 0.01029298425
245, 2, -0.009665110972
246, 1, 0.009404834016
246, 2, -0.009611829402
247, 1, 0.008513331525
247, 2, -0.009609408104
248, 1, 0.007621154058
248, 2, -0.009657992491
249, 1, 0.006730983791
249, 2, -0.009757592061
250, 1, 0.005845501008
250, 2, -0.009908080295
251, 1, 0.004967377322
251, 2, -0.0101091949
252, 1, 0.004099268916
252, 2, -0.01036053837
253, 1, 0.003243809818
253, 2, -0.01066157891
254, 1, 0.002403605228
254, 2, -0.01101165164
255, 1, 0.001581224912
255, 2, -0.01140996019
256, 1, 0.0007791966876
256, 2, -0.0118555786
*NODE PRINT, NSET=NRING
U
*NODE PRINT, NSET=NRING, TOTALS=YES
RF
*NODE PRINT, NSET=NFIX, TOTALS=YES
RF
*NODE FILE
U
*END STEP
*STEP
** step: two-point
*STATIC
*CLOAD, OP=NEW
33, 1, 0.7071067812
33, 2, 0.7071067812
161, 1, -0.7071067812
161, 2, -0.7071067812
*NODE PRINT, NSET=NRING
U
*NODE PRINT, NSET=NFIX, TOTALS=YES
RF
*NODE FILE
U
*END STEP
*STEP
** step: m2-radial
*STATIC
*CLOAD, OP=NEW
1, 1, 0.02454369261
2, 1, 0.02450674546
2, 2, 0.0006016068333
3, 1, 0.02439608642
3, 2, 0.001198502873
4, 1, 0.02421226178
4, 2, 0.001786003726
5, 1, 0.02395617873
5, 2, 0.002359477662
6, 1, 0.02362910054
6, 2, 0.002914371582
7, 1, 0.02323263976
7, 2, 0.003446236562
8, 1, 0.02276874962
8, 2, 0.003950752836
9, 1, 0.02223971351
9, 2, 0.004423754063
10, 1, 0.02164813277
10, 2, 0.004861250776
11, 1, 0.02099691278
11, 2, 0.005259452855
12, 1, 0.02028924733
12, 2, 0.005614790921
13, 1, 0.0195286016
13, 2, 0.005923936531
14, 1, 0.01871869352
14, 2, 0.00618382106
15, 1, 0.01786347392
15, 2, 0.00639165317
16, 1, 0.01696710536
16, 2, 0.006544934765
17, 1, 0.01603393989
17, 2, 0.006641475361
18, 1, 0.01506849572
18, 2, 0.006679404772
19, 1, 0.01407543309
19, 2, 0.006657184056
20, 1, 0.01305952936
20, 2, 0.00657361466
21, 1, 0.01202565349
21, 2, 0.006427845707
22, 1, 0.01097874001
22, 2, 0.006219379394
23, 1, 0.009923762714
23, 2, 0.005948074466
24, 1, 0.008865708109
24, 2, 0.005614147744
25, 1, 0.007809548841
25, 2, 0.005218173707
26, 1, 0.0067602172
26, 2, 0.004761082125
27, 1, 0.005722578874
27, 2, 0.004244153748
28, 1, 0.004701407072
28, 2, 0.00366901409
29, 1, 0.003701357172
29, 2, 0.003037625329
30, 1, 0.00272694202
30, 2, 0.002352276363
31, 1, 0.001782508021
31, 2, 0.001615571098
32, 1, 0.0008722121494
32, 2, 0.0008304149989
34, 1, -0.0008304149989
34, 2, -0.0008722121494
35, 1, -0.001615571098
35, 2, -0.001782508021
36, 1, -0.002352276363
36, 2, -0.00272694202
37, 1, -0.003037625329
37, 2, -0.003701357172
38, 1, -0.00366901409
38, 2, -0.004701407072
39, 1, -0.004244153748
39, 2, -0.005722578874
40, 1, -0.004761082125
40, 2, -0.0067602172
41, 1, -0.005218173707
41, 2, -0.007809548841
42, 1, -0.005614147744
42, 2, -0.008865708109
43, 1, -0.005948074466
43, 2, -0.009923762714
44, 1, -0.006219379394
44, 2, -0.01097874001
45, 1, -0.006427845707
45, 2, -0.01202565349
46, 1, -0.00657361466
46, 2, -0.01305952936
47, 1, -0.006657184056
47, 2, -0.01407543309
48, 1, -0.006679404772
48, 2, -0.01506849572
49, 1, -0.006641475361
49, 2, -0.01603393989
50, 1, -0.006544934765
50, 2, -0.01696710536
51, 1, -0.00639165317
51, 2, -0.01786347392
52, 1, -0.00618382106
52, 2, -0.01871869352
53, 1, -0.005923936531
53, 2, -0.0195286016
54, 1, -0.005614790921
54, 2, -0.02028924733
55, 1, -0.005259452855
55, 2, -0.02099691278
56, 1, -0.004861250776
56, 2, -0.02164813277
57, 1, -0.004423754063
57, 2, -0.02223971351
58, 1, -0.003950752836
58, 2, -0.02276874962
59, 1, -0.003446236562
59, 2, -0.02323263976
60, 1, -0.002914371582
60, 2, -0.02362910054
61, 1, -0.002359477662
61, 2, -0.02395617873
62, 1, -0.001786003726
62, 2, -0.02421226178
63, 1, -0.001198502873
63, 2, -0.02439608642
64, 1, -0.0006016068333
64, 2, -0.02450674546
65, 2, -0.02454369261
66, 1, 0.0006016068333
66, 2, -0.02450674546
67, 1, 0.001198502873
67, 2, -0.02439608642
68, 1, 0.001786003726
68, 2, -0.02421226178
69, 1, 0.002359477662
69, 2, -0.02395617873
70, 1, 0.002914371582
70, 2, -0.02362910054
71, 1, 0.003446236562
71, 2, -0.02323263976
72, 1, 0.003950752836
72, 2, -0.02276874962
73, 1, 0.004423754063
73, 2, -0.02223971351
74, 1, 0.004861250776
74, 2, -0.02164813277
75, 1, 0.005259452855
75, 2, -0.02099691278
76, 1, 0.005614790921
76, 2, -0.02028924733
77, 1, 0.005923936531
77, 2, -0.0195286016
78, 1, 0.00618382106
78, 2, -0.01871869352
79, 1, 0.00639165317
79, 2, -0.01786347392
80, 1, 0.006544934765
80, 2, -0.01696710536
81, 1, 0.006641475361
81, 2, -0.01603393989
82, 1, 0.006679404772
82, 2, -0.01506849572
83, 1, 0.006657184056
83, 2, -0.01407543309
84, 1, 0.00657361466
84, 2, -0.01305952936
85, 1, 0.006427845707
85, 2, -0.01202565349
86, 1, 0.006219379394
86, 2, -0.01097874001
87, 1, 0.005948074466
87, 2, -0.009923762714
88, 1, 0.005614147744
88, 2, -0.008865708109
89, 1, 0.005218173707
89, 2, -0.007809548841
90, 1, 0.004761082125
90, 2, -0.0067602172
91, 1, 0.004244153748
91, 2, -0.005722578874
92, 1, 0.00366901409
92, 2, -0.004701407072
93, 1, 0.003037625329
93, 2, -0.003701357172
94, 1, 0.002352276363
94, 2, -0.00272694202
95, 1, 0.001615571098
95, 2, -0.001782508021
96, 1, 0.0008304149989
96, 2, -0.0008722121494
98, 1, -0.0008722121494
98, 2, 0.0008304149989
99, 1, -0.001782508021
99, 2, 0.001615571098
100, 1, -0.00272694202
100, 2, 0.002352276363
101, 1, -0.003701357172
101, 2, 0.003037625329
102, 1, -0.004701407072
102, 2, 0.00366901409
103, 1, -0.005722578874
103, 2, 0.004244153748
104, 1, -0.0067602172
104, 2, 0.004761082125
105, 1, -0.007809548841
105, 2, 0.005218173707
106, 1, -0.008865708109
106, 2, 0.005614147744
107, 1, -0.009923762714
107, 2, 0.005948074466
108, 1, -0.01097874001
108, 2, 0.006219379394
109, 1, -0.01202565349
109, 2, 0.006427845707
110, 1, -0.01305952936
110, 2, 0.00657361466
111, 1, -0.01407543309
111, 2, 0.006657184056
112, 1, -0.01506849572
112, 2, 0.006679404772
113, 1, -0.01603393989
113, 2, 0.006641475361
114, 1, -0.01696710536
114, 2, 0.006544934765
115, 1, -0.01786347392
115, 2, 0.00639165317
116, 1, -0.01871869352
116, 2, 0.00618382106
117, 1, -0.0195286016
117, 2, 0.005923936531
118, 1, -0.02028924733
118, 2, 0.005614790921
119, 1, -0.02099691278
119, 2, 0.005259452855
120, 1, -0.02164813277
120, 2, 0.004861250776
121, 1, -0.02223971351
121, 2, 0.004423754063
122, 1, -0.02276874962
122, 2, 0.003950752836
123, 1, -0.02323263976
123, 2, 0.003446236562
124, 1, -0.02362910054
124, 2, 0.002914371582
125, 1, -0.02395617873
125, 2, 0.002359477662
126, 1, -0.02421226178
126, 2, 0.001786003726
127, 1, -0.02439608642
127, 2, 0.001198502873
128, 1, -0.02450674546
128, 2, 0.0006016068333
129, 1, -0.02454369261
130, 1, -0.02450674546
130, 2, -0.0006016068333
131, 1, -0.02439608642
131, 2, -0.001198502873
132, 1, -0.02421226178
132, 2, -0.001786003726
133, 1, -0.02395617873
133, 2, -0.002359477662
134, 1, -0.02362910054
134, 2, -0.002914371582
135, 1, -0.02323263976
135, 2, -0.003446236562
136, 1, -0.02276874962
136, 2, -0.003950752836
137, 1, -0.02223971351
137, 2, -0.004423754063
138, 1, -0.02164813277
138, 2, -0.004861250776
139, 1, -0.02099691278
139, 2, -0.005259452855
140, 1, -0.02028924733
140, 2, -0.005614790921
141, 1, -0.0195286016
141, 2, -0.005923936531
142, 1, -0.01871869352
142, 2, -0.00618382106
143, 1, -0.01786347392
143, 2, -0.00639165317
144, 1, -0.01696710536
144, 2, -0.006544934765
145, 1, -0.01603393989
145, 2, -0.006641475361
146, 1, -0.01506849572
146, 2, -0.006679404772
147, 1, -0.01407543309
147, 2, -0.006657184056
148, 1, -0.01305952936
148, 2, -0.00657361466
149, 1, -0.01202565349
149, 2, -0.006427845707
150, 1, -0.01097874001
150, 2, -0.006219379394
151, 1, -0.009923762714
151, 2, -0.005948074466
152, 1, -0.008865708109
152, 2, -0.005614147744
153, 1, -0.007809548841
153, 2, -0.005218173707
154, 1, -0.0067602172
154, 2, -0.004761082125
155, 1, -0.005722578874
155, 2, -0.004244153748
156, 1, -0.004701407072
156, 2, -0.00366901409
157, 1, -0.003701357172
157, 2, -0.003037625329
158, 1, -0.00272694202
158, 2, -0.002352276363
159, 1, -0.001782508021
159, 2, -0.001615571098
160, 1, -0.0008722121494
160, 2, -0.0008304149989
162, 1, 0.0008304149989
162, 2, 0.0008722121494
163, 1, 0.001615571098
163, 2, 0.001782508021
164, 1, 0.002352276363
164, 2, 0.00272694202
165, 1, 0.003037625329
165, 2, 0.003701357172
166, 1, 0.00366901409
166, 2, 0.004701407072
167, 1, 0.004244153748
167, 2, 0.005722578874
168, 1, 0.004761082125
168, 2, 0.0067602172
169, 1, 0.005218173707
169, 2, 0.007809548841
170, 1, 0.005614147744
170, 2, 0.008865708109
171, 1, 0.005948074466
171, 2, 0.009923762714
172, 1, 0.006219379394
172, 2, 0.01097874001
173, 1, 0.006427845707
173, 2, 0.01202565349
174, 1, 0.00657361466
174, 2, 0.01305952936
175, 1, 0.006657184056
175, 2, 0.01407543309
176, 1, 0.006679404772
176, 2, 0.01506849572
177, 1, 0.006641475361
177, 2, 0.01603393989
178, 1, 0.006544934765
178, 2, 0.01696710536
179, 1, 0.00639165317
179, 2, 0.01786347392
180, 1, 0.00618382106
180, 2, 0.01871869352
181, 1, 0.005923936531
181, 2, 0.0195286016
182, 1, 0.005614790921
182, 2, 0.02028924733
183, 1, 0.005259452855
183, 2, 0.02099691278
184, 1, 0.004861250776
184, 2, 0.02164813277
185, 1, 0.004423754063
185, 2, 0.02223971351
186, 1, 0.003950752836
186, 2, 0.02276874962
187, 1, 0.003446236562
187, 2, 0.02323263976
188, 1, 0.002914371582
188, 2, 0.02362910054
189, 1, 0.002359477662
189, 2, 0.02395617873
190, 1, 0.001786003726
190, 2, 0.02421226178
191, 1, 0.001198502873
191, 2, 0.02439608642
192, 1, 0.0006016068333
192, 2, 0.02450674546
193, 2, 0.02454369261
194, 1, -0.0006016068333
194, 2, 0.02450674546
195, 1, -0.001198502873
195, 2, 0.02439608642
196, 1, -0.001786003726
196, 2, 0.02421226178
197, 1, -0.002359477662
197, 2, 0.02395617873
198, 1, -0.002914371582
198, 2, 0.02362910054
199, 1, -0.003446236562
199, 2, 0.02323263976
200, 1, -0.003950752836
200, 2, 0.02276874962
201, 1, -0.004423754063
201, 2, 0.02223971351
202, 1, -0.004861250776
202, 2, 0.02164813277
203, 1, -0.005259452855
203, 2, 0.02099691278
204, 1, -0.005614790921
204, 2, 0.02028924733
205, 1, -0.005923936531
205, 2, 0.0195286016
206, 1, -0.00618382106
206, 2, 0.01871869352
207, 1, -0.00639165317
207, 2, 0.01786347392
208, 1, -0.006544934765
208, 2, 0.01696710536
209, 1, -0.006641475361
209, 2, 0.01603393989
210, 1, -0.006679404772
210, 2, 0.01506849572
211, 1, -0.006657184056
211, 2, 0.01407543309
212, 1, -0.00657361466
212, 2, 0.01305952936
213, 1, -0.006427845707
213, 2, 0.01202565349
214, 1, -0.006219379394
214, 2, 0.01097874001
215, 1, -0.005948074466
215, 2, 0.009923762714
216, 1, -0.005614147744
216, 2, 0.008865708109
217, 1, -0.005218173707
217, 2, 0.007809548841
218, 1, -0.004761082125
218, 2, 0.0067602172
219, 1, -0.004244153748
219, 2, 0.005722578874
220, 1, -0.00366901409
220, 2, 0.004701407072
221, 1, -0.003037625329
221, 2, 0.003701357172
222, 1, -0.002352276363
222, 2, 0.00272694202
223, 1, -0.001615571098
223, 2, 0.001782508021
224, 1, -0.0008304149989
224, 2, 0.0008722121494
226, 1, 0.0008722121494
226, 2, -0.0008304149989
227, 1, 0.001782508021
227, 2, -0.001615571098
228, 1, 0.00272694202
228, 2, -0.002352276363
229, 1, 0.003701357172
229, 2, -0.003037625329
230, 1, 0.004701407072
230, 2, -0.00366901409
231, 1, 0.005722578874
231, 2, -0.004244153748
232, 1, 0.0067602172
232, 2, -0.004761082125
233, 1, 0.007809548841
233, 2, -0.005218173707
234, 1, 0.008865708109
234, 2, -0.005614147744
235, 1, 0.009923762714
235, 2, -0.005948074466
236, 1, 0.01097874001
236, 2, -0.006219379394
237, 1, 0.01202565349
237, 2, -0.006427845707
238, 1, 0.01305952936
238, 2, -0.00657361466
239, 1, 0.01407543309
239, 2, -0.006657184056
240, 1, 0.01506849572
240, 2, -0.006679404772
241, 1, 0.01603393989
241, 2, -0.006641475361
242, 1, 0.01696710536
242, 2, -0.006544934765
243, 1, 0.01786347392
243, 2, -0.00639165317
244, 1, 0.01871869352
244, 2, -0.00618382106
245, 1, 0.0195286016
245, 2, -0.005923936531
246, 1, 0.02028924733
246, 2, -0.005614790921
247, 1, 0.02099691278
247, 2, -0.005259452855
248, 1, 0.02164813277
248, 2, -0.004861250776
249, 1, 0.02223971351
249, 2, -0.004423754063
250, 1, 0.02276874962
250, 2, -0.003950752836
251, 1, 0.02323263976
251, 2, -0.003446236562
252, 1, 0.02362910054
252, 2, -0.002914371582
253, 1, 0.02395617873
253, 2, -0.002359477662
254, 1, 0.02421226178
254, 2, -0.001786003726
255, 1, 0.02439608642
255, 2, -0.001198502873
256, 1, 0.02450674546
256, 2, -0.0006016068333
*NODE PRINT, NSET=NRING
U
*NODE PRINT, NSET=NFIX, TOTALS=YES
RF
*NODE FILE
U
*END STEP
*STEP
** step: m2-tangent
*STATIC
*CLOAD, OP=NEW
2, 1, -2.955504852e-05
2, 2, 0.001203939202
3, 1, -0.0001180422299
3, 2, 0.002402804788
4, 1, -0.0002649286265
4, 2, 0.003591549762
5, 1, -0.0004693292876
5, 2, 0.004765180225
6, 1, -0.0007300120784
6, 2, 0.005918781566
7, 1, -0.001045404432
7, 2, 0.007047544223
8, 1, -0.001413601968
8, 2, 0.008146788881
9, 1, -0.00183237893
9, 2, 0.009211990957
10, 1, -0.002299200384
10, 2, 0.01023880426
11, 1, -0.00281123612
11, 2, 0.0112230837
12, 1, -0.003365376165
12, 2, 0.01216090685
13, 1, -0.003958247842
13, 2, 0.01304859442
14, 1, -0.004586234268
14, 2, 0.01388272927
15, 1, -0.005245494195
15, 2, 0.01466017417
16, 1, -0.005931983096
16, 2, 0.01537808791
17, 1, -0.006641475361
17, 2, 0.01603393989
18, 1, -0.007369587505
18, 2, 0.01662552301
19, 1, -0.008111802242
19, 2, 0.01715096484
20, 1, -0.008863493316
20, 2, 0.01760873693
21, 1, -0.009619950926
21, 2, 0.01799766231
22, 1, -0.01037640764
22, 2, 0.01831692111
23, 1, -0.01112806463
23, 2, 0.01856605419
24, 1, -0.01187011809
24, 2, 0.01874496487
25, 1, -0.01259778573
25, 2, 0.01885391873
26, 1, -0.01330633313
26, 2, 0.01889354138
27, 1, -0.01399109988
27, 2, 0.01886481436
28, 1, -0.01464752531
28, 2, 0.01876906913
29, 1, -0.01527117378
29, 2, 0.01860797909
30, 1, -0.01585775915
30, 2, 0.01838354984
31, 1, -0.01640316864
31, 2, 0.01809810765
32, 1, -0.01690348563
32, 2, 0.01775428617
33, 1, -0.01735501148
33, 2, 0.01735501148
34, 1, -0.01775428617
34, 2, 0.01690348563
35, 1, -0.01809810765
35, 2, 0.01640316864
36, 1, -0.01838354984
36, 2, 0.01585775915
37, 1, -0.01860797909
37, 2, 0.01527117378
38, 1, -0.01876906913
38, 2, 0.01464752531
39, 1, -0.01886481436
39, 2, 0.01399109988
40, 1, -0.01889354138
40, 2, 0.01330633313
41, 1, -0.01885391873
41, 2, 0.01259778573
42, 1, -0.01874496487
42, 2, 0.01187011809
43, 1, -0.01856605419
43, 2, 0.01112806463
44, 1, -0.01831692111
44, 2, 0.01037640764
45, 1, -0.01799766231
45, 2, 0.009619950926
46, 1, -0.01760873693
46, 2, 0.008863493316
47, 1, -0.01715096484
47, 2, 0.008111802242
48, 1, -0.01662552301
48, 2, 0.007369587505
49, 1, -0.01603393989
49, 2, 0.006641475361
50, 1, -0.01537808791
50, 2, 0.005931983096
51, 1, -0.01466017417
51, 2, 0.005245494195
52, 1, -0.01388272927
52, 2, 0.004586234268
53, 1, -0.01304859442
53, 2, 0.003958247842
54, 1, -0.01216090685
54, 2, 0.003365376165
55, 1, -0.0112230837
55, 2, 0.00281123612
56, 1, -0.01023880426
56, 2, 0.002299200384
57, 1, -0.009211990957
57, 2, 0.00183237893
58, 1, -0.008146788881
58, 2, 0.001413601968
59, 1, -0.007047544223
59, 2, 0.001045404432
60, 1, -0.005918781566
60, 2, 0.0007300120784
61, 1, -0.004765180225
61, 2, 0.0004693292876
62, 1, -0.003591549762
62, 2, 0.0002649286265
63, 1, -0.002402804788
63, 2, 0.0001180422299
64, 1, -0.001203939202
64, 2, 2.955504852e-05
66, 1, 0.001203939202
66, 2, 2.955504852e-05
67, 1, 0.002402804788
67, 2, 0.0001180422299
68, 1, 0.003591549762
68, 2, 0.0002649286265
69, 1, 0.004765180225
69, 2, 0.0004693292876
70, 1, 0.005918781566
70, 2, 0.0007300120784
71, 1, 0.007047544223
71, 2, 0.001045404432
72, 1, 0.008146788881
72, 2, 0.001413601968
73, 1, 0.009211990957
73, 2, 0.00183237893
74, 1, 0.01023880426
74, 2, 0.002299200384
75, 1, 0.0112230837
75, 2, 0.00281123612
76, 1, 0.01216090685
76, 2, 0.003365376165
77, 1, 0.01304859442
77, 2, 0.003958247842
78, 1, 0.01388272927
78, 2, 0.004586234268
79, 1, 0.01466017417
79, 2, 0.005245494195
80, 1, 0.01537808791
80, 2, 0.005931983096
81, 1, 0.01603393989
81, 2, 0.006641475361
82, 1, 0.01662552301
82, 2, 0.007369587505
83, 1, 0.01715096484
83, 2, 0.008111802242
84, 1, 0.01760873693
84, 2, 0.008863493316
85, 1, 0.01799766231
85, 2, 0.009619950926
86, 1, 0.01831692111
86, 2, 0.01037640764
87, 1, 0.01856605419
87, 2, 0.01112806463
88, 1, 0.01874496487
88, 2, 0.01187011809
89, 1, 0.01885391873
89, 2, 0.01259778573
90, 1, 0.01889354138
90, 2, 0.01330633313
91, 1, 0.01886481436
91, 2, 0.01399109988
92, 1, 0.01876906913
92, 2, 0.01464752531
93, 1, 0.01860797909
93, 2, 0.01527117378
94, 1, 0.01838354984
94, 2, 0.01585775915
95, 1, 0.01809810765
95, 2, 0.01640316864
96, 1, 0.01775428617
96, 2, 0.01690348563
97, 1, 0.01735501148
97, 2, 0.01735501148
98, 1, 0.01690348563
98, 2, 0.01775428617
99, 1, 0.01640316864
99, 2, 0.01809810765
100, 1, 0.01585775915
100, 2, 0.01838354984
101, 1, 0.01527117378
101, 2, 0.01860797909
102, 1, 0.01464752531
102, 2, 0.01876906913
103, 1, 0.01399109988
103, 2, 0.01886481436
104, 1, 0.01330633313
104, 2, 0.01889354138
105, 1, 0.01259778573
105, 2, 0.01885391873
106, 1, 0.01187011809
106, 2, 0.01874496487
107, 1, 0.01112806463
107, 2, 0.01856605419
108, 1, 0.01037640764
108, 2, 0.01831692111
109, 1, 0.009619950926
109, 2, 0.01799766231
110, 1, 0.008863493316
110, 2, 0.01760873693
111, 1, 0.008111802242
111, 2, 0.01715096484
112, 1, 0.007369587505
112, 2, 0.01662552301
113, 1, 0.006641475361
113, 2, 0.01603393989
114, 1, 0.005931983096
114, 2, 0.01537808791
115, 1, 0.005245494195
115, 2, 0.01466017417
116, 1, 0.004586234268
116, 2, 0.01388272927
117, 1, 0.003958247842
117, 2, 0.01304859442
118, 1, 0.003365376165
118, 2, 0.01216090685
119, 1, 0.00281123612
119, 2, 0.0112230837
120, 1, 0.002299200384
120, 2, 0.01023880426
121, 1, 0.00183237893
121, 2, 0.009211990957
122, 1, 0.001413601968
122, 2, 0.008146788881
123, 1, 0.001045404432
123, 2, 0.007047544223
124, 1, 0.0007300120784
124, 2, 0.005918781566
125, 1, 0.0004693292876
125, 2, 0.004765180225
126, 1, 0.0002649286265
126, 2, 0.003591549762
127, 1, 0.0001180422299
127, 2, 0.002402804788
128, 1, 2.955504852e-05
128, 2, 0.001203939202
130, 1, 2.955504852e-05
130, 2, -0.001203939202
131, 1, 0.0001180422299
131, 2, -0.002402804788
132, 1, 0.0002649286265
132, 2, -0.003591549762
133, 1, 0.0004693292876
133, 2, -0.004765180225
134, 1, 0.0007300120784
134, 2, -0.005918781566
135, 1, 0.001045404432
135, 2, -0.007047544223
136, 1, 0.001413601968
136, 2, -0.008146788881
137, 1, 0.00183237893
137, 2, -0.009211990957
138, 1, 0.002299200384
138, 2, -0.01023880426
139, 1, 0.00281123612
139, 2, -0.0112230837
140, 1, 0.003365376165
140, 2, -0.01216090685
141, 1, 0.003958247842
141, 2, -0.01304859442
142, 1, 0.004586234268
142, 2, -0.01388272927
143, 1, 0.005245494195
143, 2, -0.01466017417
144, 1, 0.005931983096
144, 2, -0.01537808791
145, 1, 0.006641475361
145, 2, -0.01603393989
146, 1, 0.007369587505
146, 2, -0.01662552301
147, 1, 0.008111802242
147, 2, -0.01715096484
148, 1, 0.008863493316
148, 2, -0.01760873693
149, 1, 0.009619950926
149, 2, -0.01799766231
150, 1, 0.01037640764
150, 2, -0.01831692111
151, 1, 0.01112806463
151, 2, -0.01856605419
152, 1, 0.01187011809
152, 2, -0.01874496487
153, 1, 0.01259778573
153, 2, -0.01885391873
154, 1, 0.01330633313
154, 2, -0.01889354138
155, 1, 0.01399109988
155, 2, -0.01886481436
156, 1, 0.01464752531
156, 2, -0.01876906913
157, 1, 0.01527117378
157, 2, -0.01860797909
158, 1, 0.01585775915
158, 2, -0.01838354984
159, 1, 0.01640316864
159, 2, -0.01809810765
160, 1, 0.01690348563
160, 2, -0.01775428617
161, 1, 0.01735501148
161, 2, -0.01735501148
162, 1, 0.01775428617
162, 2, -0.01690348563
163, 1, 0.01809810765
163, 2, -0.01640316864
164, 1, 0.01838354984
164, 2, -0.01585775915
165, 1, 0.01860797909
165, 2, -0.01527117378
166, 1, 0.01876906913
166, 2, -0.01464752531
167, 1, 0.01886481436
167, 2, -0.01399109988
168, 1, 0.01889354138
168, 2, -0.01330633313
169, 1, 0.01885391873
169, 2, -0.01259778573
170, 1, 0.01874496487
170, 2, -0.01187011809
171, 1, 0.01856605419
171, 2, -0.01112806463
172, 1, 0.01831692111
172, 2, -0.01037640764
173, 1, 0.01799766231
173, 2, -0.009619950926
174, 1, 0.01760873693
174, 2, -0.008863493316
175, 1, 0.01715096484
175, 2, -0.008111802242
176, 1, 0.01662552301
176, 2, -0.007369587505
177, 1, 0.01603393989
177, 2, -0.006641475361
178, 1, 0.01537808791
178, 2, -0.005931983096
179, 1, 0.01466017417
179, 2, -0.005245494195
180, 1, 0.01388272927
180, 2, -0.004586234268
181, 1, 0.01304859442
181, 2, -0.003958247842
182, 1, 0.01216090685
182, 2, -0.003365376165
183, 1, 0.0112230837
183, 2, -0.00281123612
184, 1, 0.01023880426
184, 2, -0.002299200384
185, 1, 0.009211990957
185, 2, -0.00183237893
186, 1, 0.008146788881
186, 2, -0.001413601968
187, 1, 0.007047544223
187, 2, -0.001045404432
188, 1, 0.005918781566
188, 2, -0.0007300120784
189, 1, 0.004765180225
189, 2, -0.0004693292876
190, 1, 0.003591549762
190, 2, -0.0002649286265
191, 1, 0.002402804788
191, 2, -0.0001180422299
192, 1, 0.001203939202
192, 2, -2.955504852e-05
194, 1, -0.001203939202
194, 2, -2.955504852e-05
195, 1, -0.002402804788
195, 2, -0.0001180422299
196, 1, -0.003591549762
196, 2, -0.0002649286265
197, 1, -0.004765180225
197, 2, -0.0004693292876
198, 1, -0.005918781566
198, 2, -0.0007300120784
199, 1, -0.007047544223
199, 2, -0.001045404432
200, 1, -0.008146788881
200, 2, -0.001413601968
201, 1, -0.009211990957
201, 2, -0.00183237893
202, 1, -0.01023880426
202, 2, -0.002299200384
203, 1, -0.0112230837
203, 2, -0.00281123612
204, 1, -0.01216090685
204, 2, -0.003365376165
205, 1, -0.01304859442
205, 2, -0.003958247842
206, 1, -0.01388272927
206, 2, -0.004586234268
207, 1, -0.01466017417
207, 2, -0.005245494195
208, 1, -0.01537808791
208, 2, -0.005931983096
209, 1, -0.01603393989
209, 2, -0.006641475361
210, 1, -0.01662552301
210, 2, -0.007369587505
211, 1, -0.01715096484
211, 2, -0.008111802242
212, 1, -0.01760873693
212, 2, -0.008863493316
213, 1, -0.01799766231
213, 2, -0.009619950926
214, 1, -0.01831692111
214, 2, -0.01037640764
215, 1, -0.01856605419
215, 2, -0.01112806463
216, 1, -0.01874496487
216, 2, -0.01187011809
217, 1, -0.01885391873
217, 2, -0.01259778573
218, 1, -0.01889354138
218, 2, -0.01330633313
219, 1, -0.01886481436
219, 2, -0.01399109988
220, 1, -0.01876906913
220, 2, -0.01464752531
221, 1, -0.01860797909
221, 2, -0.01527117378
222, 1, -0.01838354984
222, 2, -0.01585775915
223, 1, -0.01809810765
223, 2, -0.01640316864
224, 1, -0.01775428617
224, 2, -0.01690348563
225, 1, -0.01735501148
225, 2, -0.01735501148
226, 1, -0.01690348563
226, 2, -0.01775428617
227, 1, -0.01640316864
227, 2, -0.01809810765
228, 1, -0.01585775915
228, 2, -0.01838354984
229, 1, -0.01527117378
229, 2, -0.01860797909
230, 1, -0.01464752531
230, 2, -0.01876906913
231, 1, -0.01399109988
231, 2, -0.01886481436
232, 1, -0.01330633313
232, 2, -0.01889354138
233, 1, -0.01259778573
233, 2, -0.01885391873
234, 1, -0.01187011809
234, 2, -0.01874496487
235, 1, -0.01112806463
235, 2, -0.01856605419
236, 1, -0.01037640764
236, 2, -0.01831692111
237, 1, -0.009619950926
237, 2, -0.01799766231
238, 1, -0.008863493316
238, 2, -0.01760873693
239, 1, -0.008111802242
239, 2, -0.01715096484
240, 1, -0.007369587505
240, 2, -0.01662552301
241, 1, -0.006641475361
241, 2, -0.01603393989
242, 1, -0.005931983096
242, 2, -0.01537808791
243, 1, -0.005245494195
243, 2, -0.01466017417
244, 1, -0.004586234268
244, 2, -0.01388272927
245, 1, -0.003958247842
245, 2, -0.01304859442
246, 1, -0.003365376165
246, 2, -0.01216090685
247, 1, -0.00281123612
247, 2, -0.0112230837
248, 1, -0.002299200384
248, 2, -0.01023880426
249, 1, -0.00183237893
249, 2, -0.009211990957
250, 1, -0.001413601968
250, 2, -0.008146788881
251, 1, -0.001045404432
251, 2, -0.007047544223
252, 1, -0.0007300120784
252, 2, -0.005918781566
253, 1, -0.0004693292876
253, 2, -0.004765180225
254, 1, -0.0002649286265
254, 2, -0.003591549762
255, 1, -0.0001180422299
255, 2, -0.002402804788
256, 1, -2.955504852e-05
256, 2, -0.001203939202
*NODE PRINT, NSET=NRING
U
*NODE PRINT, NSET=NFIX, TOTALS=YES
RF
*NODE FILE
U
*END STEP
```

### FILE: fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-pack/job.inp
<!-- sha256 f9e3be8eedf94481e442a337ec379cdd854920354ba3c83568462cc7c37759ac | 45905 байт | 2117 строк -->
```text
** K-pack — tools/fea_inp.py (CP-139 1c, Д-160)
** fea_inp {"E": 210000.0, "E_sect": 223254.33217984522, "I": 22725.6, "I_sect": 21376.40937760417, "M1": 4.29867442284173, "N": 256, "Rc": 93.975, "b_sect": 75.25, "case": "K-pack", "config": "PTK-032-R7X20-22M6P2-6E6851", "expect": {"M1": {"kind": "harm", "value": 4.29867442284173}, "m2_radial": {"kind": "harm", "value": 1.9322345380870028e-05}, "m2_tangent": {"kind": "harm", "value": -9.661172690435014e-06}, "maxw": {"kind": "point", "value": 4.980880151580952e-07}, "two_point": {"kind": "dD", "value": 2.587265910967573e-05}, "w1": {"kind": "harm", "value": 4.980880151580952e-07}}, "h": 15.05, "j": 0, "k_sect": 1.0631158675230725, "m2_radial_expect": 1.9322345380870028e-05, "m2_tangent_expect": -9.661172690435014e-06, "n_el": 128, "rows": 4, "tags": ["j_W", "j_M"], "two_point_expect": 2.587265910967573e-05, "w1": 4.980880151580952e-07, "w_ring": 0.0007160554144084799, "width": 80.0}
** единицы: мм, Н, МПа
** кольцо Rc = 93.975, 128 элементов B32 (шаг 2.8125°), ν = 0
** сечение эквивалентное: b' = 75.25 × t = 15.05, E' = 223254 МПа (k = 1.063); эталон ring.I = 22725.6 мм⁴
** случай j = 0, тел: 60
** шаг 2 [dD]: ΔD = 0.00003 мм (узлы 33 + 161)
** шаг 3 [harm]: w(θ) = +1.93223e-05·cos 2θ, шаг 4 [harm]: -9.66117e-06·cos 2θ
*NODE, NSET=NALL
1, 93.975, 0, 0
2, 93.9467, 2.30626, 0
3, 93.8618, 4.61113, 0
4, 93.7204, 6.91323, 0
5, 93.5225, 9.21116, 0
6, 93.2683, 11.5035, 0
7, 92.9579, 13.789, 0
8, 92.5915, 16.0661, 0
9, 92.1693, 18.3336, 0
10, 91.6916, 20.59, 0
11, 91.1587, 22.8341, 0
12, 90.5709, 25.0643, 0
13, 89.9285, 27.2795, 0
14, 89.2319, 29.4782, 0
15, 88.4816, 31.6592, 0
16, 87.678, 33.8211, 0
17, 86.8216, 35.9627, 0
18, 85.9129, 38.0826, 0
19, 84.9524, 40.1795, 0
20, 83.9408, 42.2522, 0
21, 82.8786, 44.2995, 0
22, 81.7664, 46.3201, 0
23, 80.605, 48.3128, 0
24, 79.3951, 50.2764, 0
25, 78.1374, 52.2097, 0
26, 76.8325, 54.1116, 0
27, 75.4814, 55.9808, 0
28, 74.0849, 57.8164, 0
29, 72.6437, 59.6171, 0
30, 71.1587, 61.3819, 0
31, 69.6309, 63.1098, 0
32, 68.0611, 64.7996, 0
33, 66.4504, 66.4504, 0
34, 64.7996, 68.0611, 0
35, 63.1098, 69.6309, 0
36, 61.3819, 71.1587, 0
37, 59.6171, 72.6437, 0
38, 57.8164, 74.0849, 0
39, 55.9808, 75.4814, 0
40, 54.1116, 76.8325, 0
41, 52.2097, 78.1374, 0
42, 50.2764, 79.3951, 0
43, 48.3128, 80.605, 0
44, 46.3201, 81.7664, 0
45, 44.2995, 82.8786, 0
46, 42.2522, 83.9408, 0
47, 40.1795, 84.9524, 0
48, 38.0826, 85.9129, 0
49, 35.9627, 86.8216, 0
50, 33.8211, 87.678, 0
51, 31.6592, 88.4816, 0
52, 29.4782, 89.2319, 0
53, 27.2795, 89.9285, 0
54, 25.0643, 90.5709, 0
55, 22.8341, 91.1587, 0
56, 20.59, 91.6916, 0
57, 18.3336, 92.1693, 0
58, 16.0661, 92.5915, 0
59, 13.789, 92.9579, 0
60, 11.5035, 93.2683, 0
61, 9.21116, 93.5225, 0
62, 6.91323, 93.7204, 0
63, 4.61113, 93.8618, 0
64, 2.30626, 93.9467, 0
65, 5.75431e-15, 93.975, 0
66, -2.30626, 93.9467, 0
67, -4.61113, 93.8618, 0
68, -6.91323, 93.7204, 0
69, -9.21116, 93.5225, 0
70, -11.5035, 93.2683, 0
71, -13.789, 92.9579, 0
72, -16.0661, 92.5915, 0
73, -18.3336, 92.1693, 0
74, -20.59, 91.6916, 0
75, -22.8341, 91.1587, 0
76, -25.0643, 90.5709, 0
77, -27.2795, 89.9285, 0
78, -29.4782, 89.2319, 0
79, -31.6592, 88.4816, 0
80, -33.8211, 87.678, 0
81, -35.9627, 86.8216, 0
82, -38.0826, 85.9129, 0
83, -40.1795, 84.9524, 0
84, -42.2522, 83.9408, 0
85, -44.2995, 82.8786, 0
86, -46.3201, 81.7664, 0
87, -48.3128, 80.605, 0
88, -50.2764, 79.3951, 0
89, -52.2097, 78.1374, 0
90, -54.1116, 76.8325, 0
91, -55.9808, 75.4814, 0
92, -57.8164, 74.0849, 0
93, -59.6171, 72.6437, 0
94, -61.3819, 71.1587, 0
95, -63.1098, 69.6309, 0
96, -64.7996, 68.0611, 0
97, -66.4504, 66.4504, 0
98, -68.0611, 64.7996, 0
99, -69.6309, 63.1098, 0
100, -71.1587, 61.3819, 0
101, -72.6437, 59.6171, 0
102, -74.0849, 57.8164, 0
103, -75.4814, 55.9808, 0
104, -76.8325, 54.1116, 0
105, -78.1374, 52.2097, 0
106, -79.3951, 50.2764, 0
107, -80.605, 48.3128, 0
108, -81.7664, 46.3201, 0
109, -82.8786, 44.2995, 0
110, -83.9408, 42.2522, 0
111, -84.9524, 40.1795, 0
112, -85.9129, 38.0826, 0
113, -86.8216, 35.9627, 0
114, -87.678, 33.8211, 0
115, -88.4816, 31.6592, 0
116, -89.2319, 29.4782, 0
117, -89.9285, 27.2795, 0
118, -90.5709, 25.0643, 0
119, -91.1587, 22.8341, 0
120, -91.6916, 20.59, 0
121, -92.1693, 18.3336, 0
122, -92.5915, 16.0661, 0
123, -92.9579, 13.789, 0
124, -93.2683, 11.5035, 0
125, -93.5225, 9.21116, 0
126, -93.7204, 6.91323, 0
127, -93.8618, 4.61113, 0
128, -93.9467, 2.30626, 0
129, -93.975, 1.15086e-14, 0
130, -93.9467, -2.30626, 0
131, -93.8618, -4.61113, 0
132, -93.7204, -6.91323, 0
133, -93.5225, -9.21116, 0
134, -93.2683, -11.5035, 0
135, -92.9579, -13.789, 0
136, -92.5915, -16.0661, 0
137, -92.1693, -18.3336, 0
138, -91.6916, -20.59, 0
139, -91.1587, -22.8341, 0
140, -90.5709, -25.0643, 0
141, -89.9285, -27.2795, 0
142, -89.2319, -29.4782, 0
143, -88.4816, -31.6592, 0
144, -87.678, -33.8211, 0
145, -86.8216, -35.9627, 0
146, -85.9129, -38.0826, 0
147, -84.9524, -40.1795, 0
148, -83.9408, -42.2522, 0
149, -82.8786, -44.2995, 0
150, -81.7664, -46.3201, 0
151, -80.605, -48.3128, 0
152, -79.3951, -50.2764, 0
153, -78.1374, -52.2097, 0
154, -76.8325, -54.1116, 0
155, -75.4814, -55.9808, 0
156, -74.0849, -57.8164, 0
157, -72.6437, -59.6171, 0
158, -71.1587, -61.3819, 0
159, -69.6309, -63.1098, 0
160, -68.0611, -64.7996, 0
161, -66.4504, -66.4504, 0
162, -64.7996, -68.0611, 0
163, -63.1098, -69.6309, 0
164, -61.3819, -71.1587, 0
165, -59.6171, -72.6437, 0
166, -57.8164, -74.0849, 0
167, -55.9808, -75.4814, 0
168, -54.1116, -76.8325, 0
169, -52.2097, -78.1374, 0
170, -50.2764, -79.3951, 0
171, -48.3128, -80.605, 0
172, -46.3201, -81.7664, 0
173, -44.2995, -82.8786, 0
174, -42.2522, -83.9408, 0
175, -40.1795, -84.9524, 0
176, -38.0826, -85.9129, 0
177, -35.9627, -86.8216, 0
178, -33.8211, -87.678, 0
179, -31.6592, -88.4816, 0
180, -29.4782, -89.2319, 0
181, -27.2795, -89.9285, 0
182, -25.0643, -90.5709, 0
183, -22.8341, -91.1587, 0
184, -20.59, -91.6916, 0
185, -18.3336, -92.1693, 0
186, -16.0661, -92.5915, 0
187, -13.789, -92.9579, 0
188, -11.5035, -93.2683, 0
189, -9.21116, -93.5225, 0
190, -6.91323, -93.7204, 0
191, -4.61113, -93.8618, 0
192, -2.30626, -93.9467, 0
193, -1.72629e-14, -93.975, 0
194, 2.30626, -93.9467, 0
195, 4.61113, -93.8618, 0
196, 6.91323, -93.7204, 0
197, 9.21116, -93.5225, 0
198, 11.5035, -93.2683, 0
199, 13.789, -92.9579, 0
200, 16.0661, -92.5915, 0
201, 18.3336, -92.1693, 0
202, 20.59, -91.6916, 0
203, 22.8341, -91.1587, 0
204, 25.0643, -90.5709, 0
205, 27.2795, -89.9285, 0
206, 29.4782, -89.2319, 0
207, 31.6592, -88.4816, 0
208, 33.8211, -87.678, 0
209, 35.9627, -86.8216, 0
210, 38.0826, -85.9129, 0
211, 40.1795, -84.9524, 0
212, 42.2522, -83.9408, 0
213, 44.2995, -82.8786, 0
214, 46.3201, -81.7664, 0
215, 48.3128, -80.605, 0
216, 50.2764, -79.3951, 0
217, 52.2097, -78.1374, 0
218, 54.1116, -76.8325, 0
219, 55.9808, -75.4814, 0
220, 57.8164, -74.0849, 0
221, 59.6171, -72.6437, 0
222, 61.3819, -71.1587, 0
223, 63.1098, -69.6309, 0
224, 64.7996, -68.0611, 0
225, 66.4504, -66.4504, 0
226, 68.0611, -64.7996, 0
227, 69.6309, -63.1098, 0
228, 71.1587, -61.3819, 0
229, 72.6437, -59.6171, 0
230, 74.0849, -57.8164, 0
231, 75.4814, -55.9808, 0
232, 76.8325, -54.1116, 0
233, 78.1374, -52.2097, 0
234, 79.3951, -50.2764, 0
235, 80.605, -48.3128, 0
236, 81.7664, -46.3201, 0
237, 82.8786, -44.2995, 0
238, 83.9408, -42.2522, 0
239, 84.9524, -40.1795, 0
240, 85.9129, -38.0826, 0
241, 86.8216, -35.9627, 0
242, 87.678, -33.8211, 0
243, 88.4816, -31.6592, 0
244, 89.2319, -29.4782, 0
245, 89.9285, -27.2795, 0
246, 90.5709, -25.0643, 0
247, 91.1587, -22.8341, 0
248, 91.6916, -20.59, 0
249, 92.1693, -18.3336, 0
250, 92.5915, -16.0661, 0
251, 92.9579, -13.789, 0
252, 93.2683, -11.5035, 0
253, 93.5225, -9.21116, 0
254, 93.7204, -6.91323, 0
255, 93.8618, -4.61113, 0
256, 93.9467, -2.30626, 0
*NSET, NSET=NRING
1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16
17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32
33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48
49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64
65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80
81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96
97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112
113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 127, 128
129, 130, 131, 132, 133, 134, 135, 136, 137, 138, 139, 140, 141, 142, 143, 144
145, 146, 147, 148, 149, 150, 151, 152, 153, 154, 155, 156, 157, 158, 159, 160
161, 162, 163, 164, 165, 166, 167, 168, 169, 170, 171, 172, 173, 174, 175, 176
177, 178, 179, 180, 181, 182, 183, 184, 185, 186, 187, 188, 189, 190, 191, 192
193, 194, 195, 196, 197, 198, 199, 200, 201, 202, 203, 204, 205, 206, 207, 208
209, 210, 211, 212, 213, 214, 215, 216, 217, 218, 219, 220, 221, 222, 223, 224
225, 226, 227, 228, 229, 230, 231, 232, 233, 234, 235, 236, 237, 238, 239, 240
241, 242, 243, 244, 245, 246, 247, 248, 249, 250, 251, 252, 253, 254, 255, 256
*NSET, NSET=NFIX
1, 65
*ELEMENT, TYPE=B32, ELSET=EALL
1, 1, 2
3
2, 3, 4
5
3, 5, 6
7
4, 7, 8
9
5, 9, 10
11
6, 11, 12
13
7, 13, 14
15
8, 15, 16
17
9, 17, 18
19
10, 19, 20
21
11, 21, 22
23
12, 23, 24
25
13, 25, 26
27
14, 27, 28
29
15, 29, 30
31
16, 31, 32
33
17, 33, 34
35
18, 35, 36
37
19, 37, 38
39
20, 39, 40
41
21, 41, 42
43
22, 43, 44
45
23, 45, 46
47
24, 47, 48
49
25, 49, 50
51
26, 51, 52
53
27, 53, 54
55
28, 55, 56
57
29, 57, 58
59
30, 59, 60
61
31, 61, 62
63
32, 63, 64
65
33, 65, 66
67
34, 67, 68
69
35, 69, 70
71
36, 71, 72
73
37, 73, 74
75
38, 75, 76
77
39, 77, 78
79
40, 79, 80
81
41, 81, 82
83
42, 83, 84
85
43, 85, 86
87
44, 87, 88
89
45, 89, 90
91
46, 91, 92
93
47, 93, 94
95
48, 95, 96
97
49, 97, 98
99
50, 99, 100
101
51, 101, 102
103
52, 103, 104
105
53, 105, 106
107
54, 107, 108
109
55, 109, 110
111
56, 111, 112
113
57, 113, 114
115
58, 115, 116
117
59, 117, 118
119
60, 119, 120
121
61, 121, 122
123
62, 123, 124
125
63, 125, 126
127
64, 127, 128
129
65, 129, 130
131
66, 131, 132
133
67, 133, 134
135
68, 135, 136
137
69, 137, 138
139
70, 139, 140
141
71, 141, 142
143
72, 143, 144
145
73, 145, 146
147
74, 147, 148
149
75, 149, 150
151
76, 151, 152
153
77, 153, 154
155
78, 155, 156
157
79, 157, 158
159
80, 159, 160
161
81, 161, 162
163
82, 163, 164
165
83, 165, 166
167
84, 167, 168
169
85, 169, 170
171
86, 171, 172
173
87, 173, 174
175
88, 175, 176
177
89, 177, 178
179
90, 179, 180
181
91, 181, 182
183
92, 183, 184
185
93, 185, 186
187
94, 187, 188
189
95, 189, 190
191
96, 191, 192
193
97, 193, 194
195
98, 195, 196
197
99, 197, 198
199
100, 199, 200
201
101, 201, 202
203
102, 203, 204
205
103, 205, 206
207
104, 207, 208
209
105, 209, 210
211
106, 211, 212
213
107, 213, 214
215
108, 215, 216
217
109, 217, 218
219
110, 219, 220
221
111, 221, 222
223
112, 223, 224
225
113, 225, 226
227
114, 227, 228
229
115, 229, 230
231
116, 231, 232
233
117, 233, 234
235
118, 235, 236
237
119, 237, 238
239
120, 239, 240
241
121, 241, 242
243
122, 243, 244
245
123, 245, 246
247
124, 247, 248
249
125, 249, 250
251
126, 251, 252
253
127, 253, 254
255
128, 255, 256
1
*MATERIAL, NAME=STEEL
*ELASTIC
223254, 0
*BEAM SECTION, ELSET=EALL, MATERIAL=STEEL, SECTION=RECT
75.25, 15.05
0, 0, 1
*STEP
** step: load
*STATIC
*BOUNDARY
NRING, 3, 3, 0
1, 1, 2, 0
65, 1, 1, 0
*CLOAD
1, 1, 0.697519
1, 2, 0.3458183281
2, 1, 0.00121240226
2, 2, -0.04938779271
3, 1, 0.002424074214
3, 2, -0.04934316419
4, 1, 0.003634285997
4, 2, -0.0492688132
5, 1, 0.004842308622
5, 2, -0.04916478451
6, 1, 0.006047414421
6, 2, -0.04903114079
7, 1, 0.007248877484
7, 2, -0.04886796255
8, 1, 0.008445974094
8, 2, -0.04867534807
9, 1, 0.7369858843
9, 2, 0.499220524
10, 1, 0.01082418667
10, 2, -0.04820229218
11, 1, 0.0120038701
11, 2, -0.04792213571
12, 1, 0.01317632284
12, 2, -0.04761311274
13, 1, 0.01434083866
13, 2, -0.04727540941
14, 1, 0.01549671609
14, 2, -0.04690922914
15, 1, 0.01664325889
15, 2, -0.04651479251
16, 1, 0.0177797764
16, 2, -0.0460923371
17, 1, 0.7096695538
17, 2, 0.6683091108
18, 1, 0.02002000367
18, 2, -0.04516440459
19, 1, 0.02112236399
19, 2, -0.04465948643
20, 1, 0.02221200099
20, 2, -0.04412766706
21, 1, 0.02328825831
21, 2, -0.04356926684
22, 1, 0.02435048766
22, 2, -0.04298462212
23, 1, 0.02539804918
23, 2, -0.04237408508
24, 1, 0.02643031187
24, 2, -0.04173802347
25, 1, 0.6123487168
25, 2, 0.825102971
26, 1, 0.02844646314
26, 2, -0.04039087425
27, 1, 0.02942913728
27, 2, -0.03968059813
28, 1, 0.0303940844
28, 2, -0.03894641989
29, 1, 0.03134072326
29, 2, -0.03818878178
30, 1, 0.03226848364
30, 2, -0.03740814018
31, 1, 0.03317680669
31, 2, -0.03660496532
32, 1, 0.03406514528
32, 2, -0.035779741
33, 1, 0.4530395472
33, 2, 0.9421019311
34, 1, 0.035779741
34, 2, -0.03406514528
35, 1, 0.03660496532
35, 2, -0.03317680669
36, 1, 0.03740814018
36, 2, -0.03226848364
37, 1, 0.03818878178
37, 2, -0.03134072326
38, 1, 0.03894641989
38, 2, -0.0303940844
39, 1, 0.03968059813
39, 2, -0.02942913728
40, 1, 0.04039087425
40, 2, -0.02844646314
41, 1, 0.2500272771
41, 2, 0.9966020106
42, 1, 0.04173802347
42, 2, -0.02643031187
43, 1, 0.04237408508
43, 2, -0.02539804918
44, 1, 0.04298462212
44, 2, -0.02435048766
45, 1, 0.04356926684
45, 2, -0.02328825831
46, 1, 0.04412766706
46, 2, -0.02221200099
47, 1, 0.04465948643
47, 2, -0.02112236399
48, 1, 0.04516440459
48, 2, -0.02002000367
49, 1, 0.02931923624
49, 2, 0.9743478261
50, 1, 0.0460923371
50, 2, -0.0177797764
51, 1, 0.04651479251
51, 2, -0.01664325889
52, 1, 0.04690922914
52, 2, -0.01549671609
53, 1, 0.04727540941
53, 2, -0.01434083866
54, 1, 0.04761311274
54, 2, -0.01317632284
55, 1, 0.04792213571
55, 2, -0.0120038701
56, 1, 0.04820229218
56, 2, -0.01082418667
57, 1, -0.1791265278
57, 2, 0.8719175023
58, 1, 0.04867534807
58, 2, -0.008445974094
59, 1, 0.04886796255
59, 2, -0.007248877484
60, 1, 0.04903114079
60, 2, -0.006047414421
61, 1, 0.04916478451
61, 2, -0.004842308622
62, 1, 0.0492688132
62, 2, -0.003634285997
63, 1, 0.04934316419
63, 2, -0.002424074214
64, 1, 0.04938779271
64, 2, -0.00121240226
65, 1, -0.3458183281
65, 2, 0.697519
66, 1, 0.04938779271
66, 2, 0.00121240226
67, 1, 0.04934316419
67, 2, 0.002424074214
68, 1, 0.0492688132
68, 2, 0.003634285997
69, 1, 0.04916478451
69, 2, 0.004842308622
70, 1, 0.04903114079
70, 2, 0.006047414421
71, 1, 0.04886796255
71, 2, 0.007248877484
72, 1, 0.04867534807
72, 2, 0.008445974094
73, 1, -0.499220524
73, 2, 0.7369858843
74, 1, 0.04820229218
74, 2, 0.01082418667
75, 1, 0.04792213571
75, 2, 0.0120038701
76, 1, 0.04761311274
76, 2, 0.01317632284
77, 1, 0.04727540941
77, 2, 0.01434083866
78, 1, 0.04690922914
78, 2, 0.01549671609
79, 1, 0.04651479251
79, 2, 0.01664325889
80, 1, 0.0460923371
80, 2, 0.0177797764
81, 1, -0.6683091108
81, 2, 0.7096695538
82, 1, 0.04516440459
82, 2, 0.02002000367
83, 1, 0.04465948643
83, 2, 0.02112236399
84, 1, 0.04412766706
84, 2, 0.02221200099
85, 1, 0.04356926684
85, 2, 0.02328825831
86, 1, 0.04298462212
86, 2, 0.02435048766
87, 1, 0.04237408508
87, 2, 0.02539804918
88, 1, 0.04173802347
88, 2, 0.02643031187
89, 1, -0.825102971
89, 2, 0.6123487168
90, 1, 0.04039087425
90, 2, 0.02844646314
91, 1, 0.03968059813
91, 2, 0.02942913728
92, 1, 0.03894641989
92, 2, 0.0303940844
93, 1, 0.03818878178
93, 2, 0.03134072326
94, 1, 0.03740814018
94, 2, 0.03226848364
95, 1, 0.03660496532
95, 2, 0.03317680669
96, 1, 0.035779741
96, 2, 0.03406514528
97, 1, -0.9421019311
97, 2, 0.4530395472
98, 1, 0.03406514528
98, 2, 0.035779741
99, 1, 0.03317680669
99, 2, 0.03660496532
100, 1, 0.03226848364
100, 2, 0.03740814018
101, 1, 0.03134072326
101, 2, 0.03818878178
102, 1, 0.0303940844
102, 2, 0.03894641989
103, 1, 0.02942913728
103, 2, 0.03968059813
104, 1, 0.02844646314
104, 2, 0.04039087425
105, 1, -0.9966020106
105, 2, 0.2500272771
106, 1, 0.02643031187
106, 2, 0.04173802347
107, 1, 0.02539804918
107, 2, 0.04237408508
108, 1, 0.02435048766
108, 2, 0.04298462212
109, 1, 0.02328825831
109, 2, 0.04356926684
110, 1, 0.02221200099
110, 2, 0.04412766706
111, 1, 0.02112236399
111, 2, 0.04465948643
112, 1, 0.02002000367
112, 2, 0.04516440459
113, 1, -0.9743478261
113, 2, 0.02931923624
114, 1, 0.0177797764
114, 2, 0.0460923371
115, 1, 0.01664325889
115, 2, 0.04651479251
116, 1, 0.01549671609
116, 2, 0.04690922914
117, 1, 0.01434083866
117, 2, 0.04727540941
118, 1, 0.01317632284
118, 2, 0.04761311274
119, 1, 0.0120038701
119, 2, 0.04792213571
120, 1, 0.01082418667
120, 2, 0.04820229218
121, 1, -0.8719175023
121, 2, -0.1791265278
122, 1, 0.008445974094
122, 2, 0.04867534807
123, 1, 0.007248877484
123, 2, 0.04886796255
124, 1, 0.006047414421
124, 2, 0.04903114079
125, 1, 0.004842308622
125, 2, 0.04916478451
126, 1, 0.003634285997
126, 2, 0.0492688132
127, 1, 0.002424074214
127, 2, 0.04934316419
128, 1, 0.00121240226
128, 2, 0.04938779271
129, 1, -0.697519
129, 2, -0.3458183281
130, 1, -0.00121240226
130, 2, 0.04938779271
131, 1, -0.002424074214
131, 2, 0.04934316419
132, 1, -0.003634285997
132, 2, 0.0492688132
133, 1, -0.004842308622
133, 2, 0.04916478451
134, 1, -0.006047414421
134, 2, 0.04903114079
135, 1, -0.007248877484
135, 2, 0.04886796255
136, 1, -0.008445974094
136, 2, 0.04867534807
137, 1, -0.7369858843
137, 2, -0.499220524
138, 1, -0.01082418667
138, 2, 0.04820229218
139, 1, -0.0120038701
139, 2, 0.04792213571
140, 1, -0.01317632284
140, 2, 0.04761311274
141, 1, -0.01434083866
141, 2, 0.04727540941
142, 1, -0.01549671609
142, 2, 0.04690922914
143, 1, -0.01664325889
143, 2, 0.04651479251
144, 1, -0.0177797764
144, 2, 0.0460923371
145, 1, -0.7096695538
145, 2, -0.6683091108
146, 1, -0.02002000367
146, 2, 0.04516440459
147, 1, -0.02112236399
147, 2, 0.04465948643
148, 1, -0.02221200099
148, 2, 0.04412766706
149, 1, -0.02328825831
149, 2, 0.04356926684
150, 1, -0.02435048766
150, 2, 0.04298462212
151, 1, -0.02539804918
151, 2, 0.04237408508
152, 1, -0.02643031187
152, 2, 0.04173802347
153, 1, -0.6123487168
153, 2, -0.825102971
154, 1, -0.02844646314
154, 2, 0.04039087425
155, 1, -0.02942913728
155, 2, 0.03968059813
156, 1, -0.0303940844
156, 2, 0.03894641989
157, 1, -0.03134072326
157, 2, 0.03818878178
158, 1, -0.03226848364
158, 2, 0.03740814018
159, 1, -0.03317680669
159, 2, 0.03660496532
160, 1, -0.03406514528
160, 2, 0.035779741
161, 1, -0.4530395472
161, 2, -0.9421019311
162, 1, -0.035779741
162, 2, 0.03406514528
163, 1, -0.03660496532
163, 2, 0.03317680669
164, 1, -0.03740814018
164, 2, 0.03226848364
165, 1, -0.03818878178
165, 2, 0.03134072326
166, 1, -0.03894641989
166, 2, 0.0303940844
167, 1, -0.03968059813
167, 2, 0.02942913728
168, 1, -0.04039087425
168, 2, 0.02844646314
169, 1, -0.2500272771
169, 2, -0.9966020106
170, 1, -0.04173802347
170, 2, 0.02643031187
171, 1, -0.04237408508
171, 2, 0.02539804918
172, 1, -0.04298462212
172, 2, 0.02435048766
173, 1, -0.04356926684
173, 2, 0.02328825831
174, 1, -0.04412766706
174, 2, 0.02221200099
175, 1, -0.04465948643
175, 2, 0.02112236399
176, 1, -0.04516440459
176, 2, 0.02002000367
177, 1, -0.02931923624
177, 2, -0.9743478261
178, 1, -0.0460923371
178, 2, 0.0177797764
179, 1, -0.04651479251
179, 2, 0.01664325889
180, 1, -0.04690922914
180, 2, 0.01549671609
181, 1, -0.04727540941
181, 2, 0.01434083866
182, 1, -0.04761311274
182, 2, 0.01317632284
183, 1, -0.04792213571
183, 2, 0.0120038701
184, 1, -0.04820229218
184, 2, 0.01082418667
185, 1, 0.1791265278
185, 2, -0.8719175023
186, 1, -0.04867534807
186, 2, 0.008445974094
187, 1, -0.04886796255
187, 2, 0.007248877484
188, 1, -0.04903114079
188, 2, 0.006047414421
189, 1, -0.04916478451
189, 2, 0.004842308622
190, 1, -0.0492688132
190, 2, 0.003634285997
191, 1, -0.04934316419
191, 2, 0.002424074214
192, 1, -0.04938779271
192, 2, 0.00121240226
193, 1, 0.3458183281
193, 2, -0.697519
194, 1, -0.04938779271
194, 2, -0.00121240226
195, 1, -0.04934316419
195, 2, -0.002424074214
196, 1, -0.0492688132
196, 2, -0.003634285997
197, 1, -0.04916478451
197, 2, -0.004842308622
198, 1, -0.04903114079
198, 2, -0.006047414421
199, 1, -0.04886796255
199, 2, -0.007248877484
200, 1, -0.04867534807
200, 2, -0.008445974094
201, 1, 0.499220524
201, 2, -0.7369858843
202, 1, -0.04820229218
202, 2, -0.01082418667
203, 1, -0.04792213571
203, 2, -0.0120038701
204, 1, -0.04761311274
204, 2, -0.01317632284
205, 1, -0.04727540941
205, 2, -0.01434083866
206, 1, -0.04690922914
206, 2, -0.01549671609
207, 1, -0.04651479251
207, 2, -0.01664325889
208, 1, -0.0460923371
208, 2, -0.0177797764
209, 1, 0.6683091108
209, 2, -0.7096695538
210, 1, -0.04516440459
210, 2, -0.02002000367
211, 1, -0.04465948643
211, 2, -0.02112236399
212, 1, -0.04412766706
212, 2, -0.02221200099
213, 1, -0.04356926684
213, 2, -0.02328825831
214, 1, -0.04298462212
214, 2, -0.02435048766
215, 1, -0.04237408508
215, 2, -0.02539804918
216, 1, -0.04173802347
216, 2, -0.02643031187
217, 1, 0.825102971
217, 2, -0.6123487168
218, 1, -0.04039087425
218, 2, -0.02844646314
219, 1, -0.03968059813
219, 2, -0.02942913728
220, 1, -0.03894641989
220, 2, -0.0303940844
221, 1, -0.03818878178
221, 2, -0.03134072326
222, 1, -0.03740814018
222, 2, -0.03226848364
223, 1, -0.03660496532
223, 2, -0.03317680669
224, 1, -0.035779741
224, 2, -0.03406514528
225, 1, 0.9421019311
225, 2, -0.4530395472
226, 1, -0.03406514528
226, 2, -0.035779741
227, 1, -0.03317680669
227, 2, -0.03660496532
228, 1, -0.03226848364
228, 2, -0.03740814018
229, 1, -0.03134072326
229, 2, -0.03818878178
230, 1, -0.0303940844
230, 2, -0.03894641989
231, 1, -0.02942913728
231, 2, -0.03968059813
232, 1, -0.02844646314
232, 2, -0.04039087425
233, 1, 0.9966020106
233, 2, -0.2500272771
234, 1, -0.02643031187
234, 2, -0.04173802347
235, 1, -0.02539804918
235, 2, -0.04237408508
236, 1, -0.02435048766
236, 2, -0.04298462212
237, 1, -0.02328825831
237, 2, -0.04356926684
238, 1, -0.02221200099
238, 2, -0.04412766706
239, 1, -0.02112236399
239, 2, -0.04465948643
240, 1, -0.02002000367
240, 2, -0.04516440459
241, 1, 0.9743478261
241, 2, -0.02931923624
242, 1, -0.0177797764
242, 2, -0.0460923371
243, 1, -0.01664325889
243, 2, -0.04651479251
244, 1, -0.01549671609
244, 2, -0.04690922914
245, 1, -0.01434083866
245, 2, -0.04727540941
246, 1, -0.01317632284
246, 2, -0.04761311274
247, 1, -0.0120038701
247, 2, -0.04792213571
248, 1, -0.01082418667
248, 2, -0.04820229218
249, 1, 0.8719175023
249, 2, 0.1791265278
250, 1, -0.008445974094
250, 2, -0.04867534807
251, 1, -0.007248877484
251, 2, -0.04886796255
252, 1, -0.006047414421
252, 2, -0.04903114079
253, 1, -0.004842308622
253, 2, -0.04916478451
254, 1, -0.003634285997
254, 2, -0.0492688132
255, 1, -0.002424074214
255, 2, -0.04934316419
256, 1, -0.00121240226
256, 2, -0.04938779271
*NODE PRINT, NSET=NRING
U
*NODE PRINT, NSET=NRING, TOTALS=YES
RF
*NODE PRINT, NSET=NFIX, TOTALS=YES
RF
*NODE FILE
U
*END STEP
*STEP
** step: two-point
*STATIC
*CLOAD, OP=NEW
33, 1, 0.7071067812
33, 2, 0.7071067812
161, 1, -0.7071067812
161, 2, -0.7071067812
*NODE PRINT, NSET=NRING
U
*NODE PRINT, NSET=NFIX, TOTALS=YES
RF
*NODE FILE
U
*END STEP
*STEP
** step: m2-radial
*STATIC
*CLOAD, OP=NEW
1, 1, 0.02454369261
2, 1, 0.02450674546
2, 2, 0.0006016068333
3, 1, 0.02439608642
3, 2, 0.001198502873
4, 1, 0.02421226178
4, 2, 0.001786003726
5, 1, 0.02395617873
5, 2, 0.002359477662
6, 1, 0.02362910054
6, 2, 0.002914371582
7, 1, 0.02323263976
7, 2, 0.003446236562
8, 1, 0.02276874962
8, 2, 0.003950752836
9, 1, 0.02223971351
9, 2, 0.004423754063
10, 1, 0.02164813277
10, 2, 0.004861250776
11, 1, 0.02099691278
11, 2, 0.005259452855
12, 1, 0.02028924733
12, 2, 0.005614790921
13, 1, 0.0195286016
13, 2, 0.005923936531
14, 1, 0.01871869352
14, 2, 0.00618382106
15, 1, 0.01786347392
15, 2, 0.00639165317
16, 1, 0.01696710536
16, 2, 0.006544934765
17, 1, 0.01603393989
17, 2, 0.006641475361
18, 1, 0.01506849572
18, 2, 0.006679404772
19, 1, 0.01407543309
19, 2, 0.006657184056
20, 1, 0.01305952936
20, 2, 0.00657361466
21, 1, 0.01202565349
21, 2, 0.006427845707
22, 1, 0.01097874001
22, 2, 0.006219379394
23, 1, 0.009923762714
23, 2, 0.005948074466
24, 1, 0.008865708109
24, 2, 0.005614147744
25, 1, 0.007809548841
25, 2, 0.005218173707
26, 1, 0.0067602172
26, 2, 0.004761082125
27, 1, 0.005722578874
27, 2, 0.004244153748
28, 1, 0.004701407072
28, 2, 0.00366901409
29, 1, 0.003701357172
29, 2, 0.003037625329
30, 1, 0.00272694202
30, 2, 0.002352276363
31, 1, 0.001782508021
31, 2, 0.001615571098
32, 1, 0.0008722121494
32, 2, 0.0008304149989
34, 1, -0.0008304149989
34, 2, -0.0008722121494
35, 1, -0.001615571098
35, 2, -0.001782508021
36, 1, -0.002352276363
36, 2, -0.00272694202
37, 1, -0.003037625329
37, 2, -0.003701357172
38, 1, -0.00366901409
38, 2, -0.004701407072
39, 1, -0.004244153748
39, 2, -0.005722578874
40, 1, -0.004761082125
40, 2, -0.0067602172
41, 1, -0.005218173707
41, 2, -0.007809548841
42, 1, -0.005614147744
42, 2, -0.008865708109
43, 1, -0.005948074466
43, 2, -0.009923762714
44, 1, -0.006219379394
44, 2, -0.01097874001
45, 1, -0.006427845707
45, 2, -0.01202565349
46, 1, -0.00657361466
46, 2, -0.01305952936
47, 1, -0.006657184056
47, 2, -0.01407543309
48, 1, -0.006679404772
48, 2, -0.01506849572
49, 1, -0.006641475361
49, 2, -0.01603393989
50, 1, -0.006544934765
50, 2, -0.01696710536
51, 1, -0.00639165317
51, 2, -0.01786347392
52, 1, -0.00618382106
52, 2, -0.01871869352
53, 1, -0.005923936531
53, 2, -0.0195286016
54, 1, -0.005614790921
54, 2, -0.02028924733
55, 1, -0.005259452855
55, 2, -0.02099691278
56, 1, -0.004861250776
56, 2, -0.02164813277
57, 1, -0.004423754063
57, 2, -0.02223971351
58, 1, -0.003950752836
58, 2, -0.02276874962
59, 1, -0.003446236562
59, 2, -0.02323263976
60, 1, -0.002914371582
60, 2, -0.02362910054
61, 1, -0.002359477662
61, 2, -0.02395617873
62, 1, -0.001786003726
62, 2, -0.02421226178
63, 1, -0.001198502873
63, 2, -0.02439608642
64, 1, -0.0006016068333
64, 2, -0.02450674546
65, 2, -0.02454369261
66, 1, 0.0006016068333
66, 2, -0.02450674546
67, 1, 0.001198502873
67, 2, -0.02439608642
68, 1, 0.001786003726
68, 2, -0.02421226178
69, 1, 0.002359477662
69, 2, -0.02395617873
70, 1, 0.002914371582
70, 2, -0.02362910054
71, 1, 0.003446236562
71, 2, -0.02323263976
72, 1, 0.003950752836
72, 2, -0.02276874962
73, 1, 0.004423754063
73, 2, -0.02223971351
74, 1, 0.004861250776
74, 2, -0.02164813277
75, 1, 0.005259452855
75, 2, -0.02099691278
76, 1, 0.005614790921
76, 2, -0.02028924733
77, 1, 0.005923936531
77, 2, -0.0195286016
78, 1, 0.00618382106
78, 2, -0.01871869352
79, 1, 0.00639165317
79, 2, -0.01786347392
80, 1, 0.006544934765
80, 2, -0.01696710536
81, 1, 0.006641475361
81, 2, -0.01603393989
82, 1, 0.006679404772
82, 2, -0.01506849572
83, 1, 0.006657184056
83, 2, -0.01407543309
84, 1, 0.00657361466
84, 2, -0.01305952936
85, 1, 0.006427845707
85, 2, -0.01202565349
86, 1, 0.006219379394
86, 2, -0.01097874001
87, 1, 0.005948074466
87, 2, -0.009923762714
88, 1, 0.005614147744
88, 2, -0.008865708109
89, 1, 0.005218173707
89, 2, -0.007809548841
90, 1, 0.004761082125
90, 2, -0.0067602172
91, 1, 0.004244153748
91, 2, -0.005722578874
92, 1, 0.00366901409
92, 2, -0.004701407072
93, 1, 0.003037625329
93, 2, -0.003701357172
94, 1, 0.002352276363
94, 2, -0.00272694202
95, 1, 0.001615571098
95, 2, -0.001782508021
96, 1, 0.0008304149989
96, 2, -0.0008722121494
98, 1, -0.0008722121494
98, 2, 0.0008304149989
99, 1, -0.001782508021
99, 2, 0.001615571098
100, 1, -0.00272694202
100, 2, 0.002352276363
101, 1, -0.003701357172
101, 2, 0.003037625329
102, 1, -0.004701407072
102, 2, 0.00366901409
103, 1, -0.005722578874
103, 2, 0.004244153748
104, 1, -0.0067602172
104, 2, 0.004761082125
105, 1, -0.007809548841
105, 2, 0.005218173707
106, 1, -0.008865708109
106, 2, 0.005614147744
107, 1, -0.009923762714
107, 2, 0.005948074466
108, 1, -0.01097874001
108, 2, 0.006219379394
109, 1, -0.01202565349
109, 2, 0.006427845707
110, 1, -0.01305952936
110, 2, 0.00657361466
111, 1, -0.01407543309
111, 2, 0.006657184056
112, 1, -0.01506849572
112, 2, 0.006679404772
113, 1, -0.01603393989
113, 2, 0.006641475361
114, 1, -0.01696710536
114, 2, 0.006544934765
115, 1, -0.01786347392
115, 2, 0.00639165317
116, 1, -0.01871869352
116, 2, 0.00618382106
117, 1, -0.0195286016
117, 2, 0.005923936531
118, 1, -0.02028924733
118, 2, 0.005614790921
119, 1, -0.02099691278
119, 2, 0.005259452855
120, 1, -0.02164813277
120, 2, 0.004861250776
121, 1, -0.02223971351
121, 2, 0.004423754063
122, 1, -0.02276874962
122, 2, 0.003950752836
123, 1, -0.02323263976
123, 2, 0.003446236562
124, 1, -0.02362910054
124, 2, 0.002914371582
125, 1, -0.02395617873
125, 2, 0.002359477662
126, 1, -0.02421226178
126, 2, 0.001786003726
127, 1, -0.02439608642
127, 2, 0.001198502873
128, 1, -0.02450674546
128, 2, 0.0006016068333
129, 1, -0.02454369261
130, 1, -0.02450674546
130, 2, -0.0006016068333
131, 1, -0.02439608642
131, 2, -0.001198502873
132, 1, -0.02421226178
132, 2, -0.001786003726
133, 1, -0.02395617873
133, 2, -0.002359477662
134, 1, -0.02362910054
134, 2, -0.002914371582
135, 1, -0.02323263976
135, 2, -0.003446236562
136, 1, -0.02276874962
136, 2, -0.003950752836
137, 1, -0.02223971351
137, 2, -0.004423754063
138, 1, -0.02164813277
138, 2, -0.004861250776
139, 1, -0.02099691278
139, 2, -0.005259452855
140, 1, -0.02028924733
140, 2, -0.005614790921
141, 1, -0.0195286016
141, 2, -0.005923936531
142, 1, -0.01871869352
142, 2, -0.00618382106
143, 1, -0.01786347392
143, 2, -0.00639165317
144, 1, -0.01696710536
144, 2, -0.006544934765
145, 1, -0.01603393989
145, 2, -0.006641475361
146, 1, -0.01506849572
146, 2, -0.006679404772
147, 1, -0.01407543309
147, 2, -0.006657184056
148, 1, -0.01305952936
148, 2, -0.00657361466
149, 1, -0.01202565349
149, 2, -0.006427845707
150, 1, -0.01097874001
150, 2, -0.006219379394
151, 1, -0.009923762714
151, 2, -0.005948074466
152, 1, -0.008865708109
152, 2, -0.005614147744
153, 1, -0.007809548841
153, 2, -0.005218173707
154, 1, -0.0067602172
154, 2, -0.004761082125
155, 1, -0.005722578874
155, 2, -0.004244153748
156, 1, -0.004701407072
156, 2, -0.00366901409
157, 1, -0.003701357172
157, 2, -0.003037625329
158, 1, -0.00272694202
158, 2, -0.002352276363
159, 1, -0.001782508021
159, 2, -0.001615571098
160, 1, -0.0008722121494
160, 2, -0.0008304149989
162, 1, 0.0008304149989
162, 2, 0.0008722121494
163, 1, 0.001615571098
163, 2, 0.001782508021
164, 1, 0.002352276363
164, 2, 0.00272694202
165, 1, 0.003037625329
165, 2, 0.003701357172
166, 1, 0.00366901409
166, 2, 0.004701407072
167, 1, 0.004244153748
167, 2, 0.005722578874
168, 1, 0.004761082125
168, 2, 0.0067602172
169, 1, 0.005218173707
169, 2, 0.007809548841
170, 1, 0.005614147744
170, 2, 0.008865708109
171, 1, 0.005948074466
171, 2, 0.009923762714
172, 1, 0.006219379394
172, 2, 0.01097874001
173, 1, 0.006427845707
173, 2, 0.01202565349
174, 1, 0.00657361466
174, 2, 0.01305952936
175, 1, 0.006657184056
175, 2, 0.01407543309
176, 1, 0.006679404772
176, 2, 0.01506849572
177, 1, 0.006641475361
177, 2, 0.01603393989
178, 1, 0.006544934765
178, 2, 0.01696710536
179, 1, 0.00639165317
179, 2, 0.01786347392
180, 1, 0.00618382106
180, 2, 0.01871869352
181, 1, 0.005923936531
181, 2, 0.0195286016
182, 1, 0.005614790921
182, 2, 0.02028924733
183, 1, 0.005259452855
183, 2, 0.02099691278
184, 1, 0.004861250776
184, 2, 0.02164813277
185, 1, 0.004423754063
185, 2, 0.02223971351
186, 1, 0.003950752836
186, 2, 0.02276874962
187, 1, 0.003446236562
187, 2, 0.02323263976
188, 1, 0.002914371582
188, 2, 0.02362910054
189, 1, 0.002359477662
189, 2, 0.02395617873
190, 1, 0.001786003726
190, 2, 0.02421226178
191, 1, 0.001198502873
191, 2, 0.02439608642
192, 1, 0.0006016068333
192, 2, 0.02450674546
193, 2, 0.02454369261
194, 1, -0.0006016068333
194, 2, 0.02450674546
195, 1, -0.001198502873
195, 2, 0.02439608642
196, 1, -0.001786003726
196, 2, 0.02421226178
197, 1, -0.002359477662
197, 2, 0.02395617873
198, 1, -0.002914371582
198, 2, 0.02362910054
199, 1, -0.003446236562
199, 2, 0.02323263976
200, 1, -0.003950752836
200, 2, 0.02276874962
201, 1, -0.004423754063
201, 2, 0.02223971351
202, 1, -0.004861250776
202, 2, 0.02164813277
203, 1, -0.005259452855
203, 2, 0.02099691278
204, 1, -0.005614790921
204, 2, 0.02028924733
205, 1, -0.005923936531
205, 2, 0.0195286016
206, 1, -0.00618382106
206, 2, 0.01871869352
207, 1, -0.00639165317
207, 2, 0.01786347392
208, 1, -0.006544934765
208, 2, 0.01696710536
209, 1, -0.006641475361
209, 2, 0.01603393989
210, 1, -0.006679404772
210, 2, 0.01506849572
211, 1, -0.006657184056
211, 2, 0.01407543309
212, 1, -0.00657361466
212, 2, 0.01305952936
213, 1, -0.006427845707
213, 2, 0.01202565349
214, 1, -0.006219379394
214, 2, 0.01097874001
215, 1, -0.005948074466
215, 2, 0.009923762714
216, 1, -0.005614147744
216, 2, 0.008865708109
217, 1, -0.005218173707
217, 2, 0.007809548841
218, 1, -0.004761082125
218, 2, 0.0067602172
219, 1, -0.004244153748
219, 2, 0.005722578874
220, 1, -0.00366901409
220, 2, 0.004701407072
221, 1, -0.003037625329
221, 2, 0.003701357172
222, 1, -0.002352276363
222, 2, 0.00272694202
223, 1, -0.001615571098
223, 2, 0.001782508021
224, 1, -0.0008304149989
224, 2, 0.0008722121494
226, 1, 0.0008722121494
226, 2, -0.0008304149989
227, 1, 0.001782508021
227, 2, -0.001615571098
228, 1, 0.00272694202
228, 2, -0.002352276363
229, 1, 0.003701357172
229, 2, -0.003037625329
230, 1, 0.004701407072
230, 2, -0.00366901409
231, 1, 0.005722578874
231, 2, -0.004244153748
232, 1, 0.0067602172
232, 2, -0.004761082125
233, 1, 0.007809548841
233, 2, -0.005218173707
234, 1, 0.008865708109
234, 2, -0.005614147744
235, 1, 0.009923762714
235, 2, -0.005948074466
236, 1, 0.01097874001
236, 2, -0.006219379394
237, 1, 0.01202565349
237, 2, -0.006427845707
238, 1, 0.01305952936
238, 2, -0.00657361466
239, 1, 0.01407543309
239, 2, -0.006657184056
240, 1, 0.01506849572
240, 2, -0.006679404772
241, 1, 0.01603393989
241, 2, -0.006641475361
242, 1, 0.01696710536
242, 2, -0.006544934765
243, 1, 0.01786347392
243, 2, -0.00639165317
244, 1, 0.01871869352
244, 2, -0.00618382106
245, 1, 0.0195286016
245, 2, -0.005923936531
246, 1, 0.02028924733
246, 2, -0.005614790921
247, 1, 0.02099691278
247, 2, -0.005259452855
248, 1, 0.02164813277
248, 2, -0.004861250776
249, 1, 0.02223971351
249, 2, -0.004423754063
250, 1, 0.02276874962
250, 2, -0.003950752836
251, 1, 0.02323263976
251, 2, -0.003446236562
252, 1, 0.02362910054
252, 2, -0.002914371582
253, 1, 0.02395617873
253, 2, -0.002359477662
254, 1, 0.02421226178
254, 2, -0.001786003726
255, 1, 0.02439608642
255, 2, -0.001198502873
256, 1, 0.02450674546
256, 2, -0.0006016068333
*NODE PRINT, NSET=NRING
U
*NODE PRINT, NSET=NFIX, TOTALS=YES
RF
*NODE FILE
U
*END STEP
*STEP
** step: m2-tangent
*STATIC
*CLOAD, OP=NEW
2, 1, -2.955504852e-05
2, 2, 0.001203939202
3, 1, -0.0001180422299
3, 2, 0.002402804788
4, 1, -0.0002649286265
4, 2, 0.003591549762
5, 1, -0.0004693292876
5, 2, 0.004765180225
6, 1, -0.0007300120784
6, 2, 0.005918781566
7, 1, -0.001045404432
7, 2, 0.007047544223
8, 1, -0.001413601968
8, 2, 0.008146788881
9, 1, -0.00183237893
9, 2, 0.009211990957
10, 1, -0.002299200384
10, 2, 0.01023880426
11, 1, -0.00281123612
11, 2, 0.0112230837
12, 1, -0.003365376165
12, 2, 0.01216090685
13, 1, -0.003958247842
13, 2, 0.01304859442
14, 1, -0.004586234268
14, 2, 0.01388272927
15, 1, -0.005245494195
15, 2, 0.01466017417
16, 1, -0.005931983096
16, 2, 0.01537808791
17, 1, -0.006641475361
17, 2, 0.01603393989
18, 1, -0.007369587505
18, 2, 0.01662552301
19, 1, -0.008111802242
19, 2, 0.01715096484
20, 1, -0.008863493316
20, 2, 0.01760873693
21, 1, -0.009619950926
21, 2, 0.01799766231
22, 1, -0.01037640764
22, 2, 0.01831692111
23, 1, -0.01112806463
23, 2, 0.01856605419
24, 1, -0.01187011809
24, 2, 0.01874496487
25, 1, -0.01259778573
25, 2, 0.01885391873
26, 1, -0.01330633313
26, 2, 0.01889354138
27, 1, -0.01399109988
27, 2, 0.01886481436
28, 1, -0.01464752531
28, 2, 0.01876906913
29, 1, -0.01527117378
29, 2, 0.01860797909
30, 1, -0.01585775915
30, 2, 0.01838354984
31, 1, -0.01640316864
31, 2, 0.01809810765
32, 1, -0.01690348563
32, 2, 0.01775428617
33, 1, -0.01735501148
33, 2, 0.01735501148
34, 1, -0.01775428617
34, 2, 0.01690348563
35, 1, -0.01809810765
35, 2, 0.01640316864
36, 1, -0.01838354984
36, 2, 0.01585775915
37, 1, -0.01860797909
37, 2, 0.01527117378
38, 1, -0.01876906913
38, 2, 0.01464752531
39, 1, -0.01886481436
39, 2, 0.01399109988
40, 1, -0.01889354138
40, 2, 0.01330633313
41, 1, -0.01885391873
41, 2, 0.01259778573
42, 1, -0.01874496487
42, 2, 0.01187011809
43, 1, -0.01856605419
43, 2, 0.01112806463
44, 1, -0.01831692111
44, 2, 0.01037640764
45, 1, -0.01799766231
45, 2, 0.009619950926
46, 1, -0.01760873693
46, 2, 0.008863493316
47, 1, -0.01715096484
47, 2, 0.008111802242
48, 1, -0.01662552301
48, 2, 0.007369587505
49, 1, -0.01603393989
49, 2, 0.006641475361
50, 1, -0.01537808791
50, 2, 0.005931983096
51, 1, -0.01466017417
51, 2, 0.005245494195
52, 1, -0.01388272927
52, 2, 0.004586234268
53, 1, -0.01304859442
53, 2, 0.003958247842
54, 1, -0.01216090685
54, 2, 0.003365376165
55, 1, -0.0112230837
55, 2, 0.00281123612
56, 1, -0.01023880426
56, 2, 0.002299200384
57, 1, -0.009211990957
57, 2, 0.00183237893
58, 1, -0.008146788881
58, 2, 0.001413601968
59, 1, -0.007047544223
59, 2, 0.001045404432
60, 1, -0.005918781566
60, 2, 0.0007300120784
61, 1, -0.004765180225
61, 2, 0.0004693292876
62, 1, -0.003591549762
62, 2, 0.0002649286265
63, 1, -0.002402804788
63, 2, 0.0001180422299
64, 1, -0.001203939202
64, 2, 2.955504852e-05
66, 1, 0.001203939202
66, 2, 2.955504852e-05
67, 1, 0.002402804788
67, 2, 0.0001180422299
68, 1, 0.003591549762
68, 2, 0.0002649286265
69, 1, 0.004765180225
69, 2, 0.0004693292876
70, 1, 0.005918781566
70, 2, 0.0007300120784
71, 1, 0.007047544223
71, 2, 0.001045404432
72, 1, 0.008146788881
72, 2, 0.001413601968
73, 1, 0.009211990957
73, 2, 0.00183237893
74, 1, 0.01023880426
74, 2, 0.002299200384
75, 1, 0.0112230837
75, 2, 0.00281123612
76, 1, 0.01216090685
76, 2, 0.003365376165
77, 1, 0.01304859442
77, 2, 0.003958247842
78, 1, 0.01388272927
78, 2, 0.004586234268
79, 1, 0.01466017417
79, 2, 0.005245494195
80, 1, 0.01537808791
80, 2, 0.005931983096
81, 1, 0.01603393989
81, 2, 0.006641475361
82, 1, 0.01662552301
82, 2, 0.007369587505
83, 1, 0.01715096484
83, 2, 0.008111802242
84, 1, 0.01760873693
84, 2, 0.008863493316
85, 1, 0.01799766231
85, 2, 0.009619950926
86, 1, 0.01831692111
86, 2, 0.01037640764
87, 1, 0.01856605419
87, 2, 0.01112806463
88, 1, 0.01874496487
88, 2, 0.01187011809
89, 1, 0.01885391873
89, 2, 0.01259778573
90, 1, 0.01889354138
90, 2, 0.01330633313
91, 1, 0.01886481436
91, 2, 0.01399109988
92, 1, 0.01876906913
92, 2, 0.01464752531
93, 1, 0.01860797909
93, 2, 0.01527117378
94, 1, 0.01838354984
94, 2, 0.01585775915
95, 1, 0.01809810765
95, 2, 0.01640316864
96, 1, 0.01775428617
96, 2, 0.01690348563
97, 1, 0.01735501148
97, 2, 0.01735501148
98, 1, 0.01690348563
98, 2, 0.01775428617
99, 1, 0.01640316864
99, 2, 0.01809810765
100, 1, 0.01585775915
100, 2, 0.01838354984
101, 1, 0.01527117378
101, 2, 0.01860797909
102, 1, 0.01464752531
102, 2, 0.01876906913
103, 1, 0.01399109988
103, 2, 0.01886481436
104, 1, 0.01330633313
104, 2, 0.01889354138
105, 1, 0.01259778573
105, 2, 0.01885391873
106, 1, 0.01187011809
106, 2, 0.01874496487
107, 1, 0.01112806463
107, 2, 0.01856605419
108, 1, 0.01037640764
108, 2, 0.01831692111
109, 1, 0.009619950926
109, 2, 0.01799766231
110, 1, 0.008863493316
110, 2, 0.01760873693
111, 1, 0.008111802242
111, 2, 0.01715096484
112, 1, 0.007369587505
112, 2, 0.01662552301
113, 1, 0.006641475361
113, 2, 0.01603393989
114, 1, 0.005931983096
114, 2, 0.01537808791
115, 1, 0.005245494195
115, 2, 0.01466017417
116, 1, 0.004586234268
116, 2, 0.01388272927
117, 1, 0.003958247842
117, 2, 0.01304859442
118, 1, 0.003365376165
118, 2, 0.01216090685
119, 1, 0.00281123612
119, 2, 0.0112230837
120, 1, 0.002299200384
120, 2, 0.01023880426
121, 1, 0.00183237893
121, 2, 0.009211990957
122, 1, 0.001413601968
122, 2, 0.008146788881
123, 1, 0.001045404432
123, 2, 0.007047544223
124, 1, 0.0007300120784
124, 2, 0.005918781566
125, 1, 0.0004693292876
125, 2, 0.004765180225
126, 1, 0.0002649286265
126, 2, 0.003591549762
127, 1, 0.0001180422299
127, 2, 0.002402804788
128, 1, 2.955504852e-05
128, 2, 0.001203939202
130, 1, 2.955504852e-05
130, 2, -0.001203939202
131, 1, 0.0001180422299
131, 2, -0.002402804788
132, 1, 0.0002649286265
132, 2, -0.003591549762
133, 1, 0.0004693292876
133, 2, -0.004765180225
134, 1, 0.0007300120784
134, 2, -0.005918781566
135, 1, 0.001045404432
135, 2, -0.007047544223
136, 1, 0.001413601968
136, 2, -0.008146788881
137, 1, 0.00183237893
137, 2, -0.009211990957
138, 1, 0.002299200384
138, 2, -0.01023880426
139, 1, 0.00281123612
139, 2, -0.0112230837
140, 1, 0.003365376165
140, 2, -0.01216090685
141, 1, 0.003958247842
141, 2, -0.01304859442
142, 1, 0.004586234268
142, 2, -0.01388272927
143, 1, 0.005245494195
143, 2, -0.01466017417
144, 1, 0.005931983096
144, 2, -0.01537808791
145, 1, 0.006641475361
145, 2, -0.01603393989
146, 1, 0.007369587505
146, 2, -0.01662552301
147, 1, 0.008111802242
147, 2, -0.01715096484
148, 1, 0.008863493316
148, 2, -0.01760873693
149, 1, 0.009619950926
149, 2, -0.01799766231
150, 1, 0.01037640764
150, 2, -0.01831692111
151, 1, 0.01112806463
151, 2, -0.01856605419
152, 1, 0.01187011809
152, 2, -0.01874496487
153, 1, 0.01259778573
153, 2, -0.01885391873
154, 1, 0.01330633313
154, 2, -0.01889354138
155, 1, 0.01399109988
155, 2, -0.01886481436
156, 1, 0.01464752531
156, 2, -0.01876906913
157, 1, 0.01527117378
157, 2, -0.01860797909
158, 1, 0.01585775915
158, 2, -0.01838354984
159, 1, 0.01640316864
159, 2, -0.01809810765
160, 1, 0.01690348563
160, 2, -0.01775428617
161, 1, 0.01735501148
161, 2, -0.01735501148
162, 1, 0.01775428617
162, 2, -0.01690348563
163, 1, 0.01809810765
163, 2, -0.01640316864
164, 1, 0.01838354984
164, 2, -0.01585775915
165, 1, 0.01860797909
165, 2, -0.01527117378
166, 1, 0.01876906913
166, 2, -0.01464752531
167, 1, 0.01886481436
167, 2, -0.01399109988
168, 1, 0.01889354138
168, 2, -0.01330633313
169, 1, 0.01885391873
169, 2, -0.01259778573
170, 1, 0.01874496487
170, 2, -0.01187011809
171, 1, 0.01856605419
171, 2, -0.01112806463
172, 1, 0.01831692111
172, 2, -0.01037640764
173, 1, 0.01799766231
173, 2, -0.009619950926
174, 1, 0.01760873693
174, 2, -0.008863493316
175, 1, 0.01715096484
175, 2, -0.008111802242
176, 1, 0.01662552301
176, 2, -0.007369587505
177, 1, 0.01603393989
177, 2, -0.006641475361
178, 1, 0.01537808791
178, 2, -0.005931983096
179, 1, 0.01466017417
179, 2, -0.005245494195
180, 1, 0.01388272927
180, 2, -0.004586234268
181, 1, 0.01304859442
181, 2, -0.003958247842
182, 1, 0.01216090685
182, 2, -0.003365376165
183, 1, 0.0112230837
183, 2, -0.00281123612
184, 1, 0.01023880426
184, 2, -0.002299200384
185, 1, 0.009211990957
185, 2, -0.00183237893
186, 1, 0.008146788881
186, 2, -0.001413601968
187, 1, 0.007047544223
187, 2, -0.001045404432
188, 1, 0.005918781566
188, 2, -0.0007300120784
189, 1, 0.004765180225
189, 2, -0.0004693292876
190, 1, 0.003591549762
190, 2, -0.0002649286265
191, 1, 0.002402804788
191, 2, -0.0001180422299
192, 1, 0.001203939202
192, 2, -2.955504852e-05
194, 1, -0.001203939202
194, 2, -2.955504852e-05
195, 1, -0.002402804788
195, 2, -0.0001180422299
196, 1, -0.003591549762
196, 2, -0.0002649286265
197, 1, -0.004765180225
197, 2, -0.0004693292876
198, 1, -0.005918781566
198, 2, -0.0007300120784
199, 1, -0.007047544223
199, 2, -0.001045404432
200, 1, -0.008146788881
200, 2, -0.001413601968
201, 1, -0.009211990957
201, 2, -0.00183237893
202, 1, -0.01023880426
202, 2, -0.002299200384
203, 1, -0.0112230837
203, 2, -0.00281123612
204, 1, -0.01216090685
204, 2, -0.003365376165
205, 1, -0.01304859442
205, 2, -0.003958247842
206, 1, -0.01388272927
206, 2, -0.004586234268
207, 1, -0.01466017417
207, 2, -0.005245494195
208, 1, -0.01537808791
208, 2, -0.005931983096
209, 1, -0.01603393989
209, 2, -0.006641475361
210, 1, -0.01662552301
210, 2, -0.007369587505
211, 1, -0.01715096484
211, 2, -0.008111802242
212, 1, -0.01760873693
212, 2, -0.008863493316
213, 1, -0.01799766231
213, 2, -0.009619950926
214, 1, -0.01831692111
214, 2, -0.01037640764
215, 1, -0.01856605419
215, 2, -0.01112806463
216, 1, -0.01874496487
216, 2, -0.01187011809
217, 1, -0.01885391873
217, 2, -0.01259778573
218, 1, -0.01889354138
218, 2, -0.01330633313
219, 1, -0.01886481436
219, 2, -0.01399109988
220, 1, -0.01876906913
220, 2, -0.01464752531
221, 1, -0.01860797909
221, 2, -0.01527117378
222, 1, -0.01838354984
222, 2, -0.01585775915
223, 1, -0.01809810765
223, 2, -0.01640316864
224, 1, -0.01775428617
224, 2, -0.01690348563
225, 1, -0.01735501148
225, 2, -0.01735501148
226, 1, -0.01690348563
226, 2, -0.01775428617
227, 1, -0.01640316864
227, 2, -0.01809810765
228, 1, -0.01585775915
228, 2, -0.01838354984
229, 1, -0.01527117378
229, 2, -0.01860797909
230, 1, -0.01464752531
230, 2, -0.01876906913
231, 1, -0.01399109988
231, 2, -0.01886481436
232, 1, -0.01330633313
232, 2, -0.01889354138
233, 1, -0.01259778573
233, 2, -0.01885391873
234, 1, -0.01187011809
234, 2, -0.01874496487
235, 1, -0.01112806463
235, 2, -0.01856605419
236, 1, -0.01037640764
236, 2, -0.01831692111
237, 1, -0.009619950926
237, 2, -0.01799766231
238, 1, -0.008863493316
238, 2, -0.01760873693
239, 1, -0.008111802242
239, 2, -0.01715096484
240, 1, -0.007369587505
240, 2, -0.01662552301
241, 1, -0.006641475361
241, 2, -0.01603393989
242, 1, -0.005931983096
242, 2, -0.01537808791
243, 1, -0.005245494195
243, 2, -0.01466017417
244, 1, -0.004586234268
244, 2, -0.01388272927
245, 1, -0.003958247842
245, 2, -0.01304859442
246, 1, -0.003365376165
246, 2, -0.01216090685
247, 1, -0.00281123612
247, 2, -0.0112230837
248, 1, -0.002299200384
248, 2, -0.01023880426
249, 1, -0.00183237893
249, 2, -0.009211990957
250, 1, -0.001413601968
250, 2, -0.008146788881
251, 1, -0.001045404432
251, 2, -0.007047544223
252, 1, -0.0007300120784
252, 2, -0.005918781566
253, 1, -0.0004693292876
253, 2, -0.004765180225
254, 1, -0.0002649286265
254, 2, -0.003591549762
255, 1, -0.0001180422299
255, 2, -0.002402804788
256, 1, -2.955504852e-05
256, 2, -0.001203939202
*NODE PRINT, NSET=NRING
U
*NODE PRINT, NSET=NFIX, TOTALS=YES
RF
*NODE FILE
U
*END STEP
```

## Инструкции для модели (INS-91B §6, дословно)

```text
Результат работы — два файла, каждый отдельным код-блоком:
1. p.diff — unified diff; первая строка: `# base: <sha>, CP-##` (sha — из
   строки «base» заголовка этого файла). Правила: пути a/… и b/…; строки
   контекста — полные и точно из этого файла; номера строк — ориентир,
   hunk ищется по содержимому (tools/fix_diff.py поправит синтаксис);
   новые файлы — заголовком diff --git, new file mode 100644,
   --- /dev/null, +++ b/<путь>; не-ASCII имена файлов — сырым UTF-8,
   без экранирования; markdown-обрамление вокруг diff не используется.
2. upd.md — для строк таблиц и новых файлов. Директива Journal: путь в
   одинарных кавычках, после двоеточия — заголовок раздела с таблицей
   (как в файле); ниже — строки таблицы; ключ — значение первой ячейки:
   есть в таблице — строка заменяется целиком, нет — добавляется в
   конец. Директива NewFile: путь в кавычках; ниже — содержимое файла
   до следующей директивы или конца. Строка содержимого, начинающаяся
   с решётки и трёх дефисов, непредставима — такие строки правимого
   файла давайте через diff.
3. Файл, нужный для задачи, но отсутствующий в контексте, называется
   явно: «Отсутствует: <путь>» — его досылают отдельно; по памяти не
   угадывать.
4. Положение относительно исходного файла: CTX-файл несёт заголовки
   `===== FILE: <путь> (строки 1–N) =====` (диапазоны — в заголовках);
   правка Journal привязывается к заголовку раздела, а не к номеру
   строки.
```

## Отсутствует (INS-91B §4 п.6) — по памяти не угадывать
- `fea/.../S6/out/*.frd`, `*.12d`, `*.cvg`, `*.sta`, `*.out` — не включены: `fea_parse` читает только `.dat`; `.inp` прогона S6 совпадает с деками rev16.7 (отличие — шаг 2).
- Прогоны ccx выполняет пользователь (INS-91B §1.1); у агента ccx нет.
- `specs/CODE_PLAN-CP-136_CP-140.md` (распределение ролей, временный) — в профиль не включён: его текст относится к циклу CP-136…CP-140 и дублирует строки CODE_PLAN.
- `specs/SPEC-10_PTK_CALC.md` целиком (106 КБ) — не включён: задача не меняет ни M, ни ID, выборка SPEC-10 не нужна.
