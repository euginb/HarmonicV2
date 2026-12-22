"""Силовой расчёт ПТК (CP-30, Д-40, Д-41): нагрузка тел ряда, контакт Герца,
статическая проверка подшипника генератора, допускаемый выходной момент.

Схема (OQ-07): эксцентрик → подшипник .08 (внутреннее кольцо на эксцентрике) →
наружное кольцо, D_г = D подшипника → тела качения → венец; тела ведут сепаратор (выход).
Реакции — (8), (9) Янгулова без трения; трение (11), износ, ресурс подшипника — OQ-08.
"""
import math
from types import SimpleNamespace

from egm import ptk_profile

K_PHASE = 8        # положений генератора внутри шага тел; берётся худшее
RING_GRID = 72     # CP-130: точек по окружности венца при поиске максимума прогиба/момента
_RING = {}         # CP-130: кэш отклика венца и таблиц cos/sin


def e_star(E, nu):
    """Приведённый модуль двух тел из одного материала: 1/E* = 2(1 − ν²)/E, МПа."""
    return E / (2 * (1 - nu * nu))


def _k(*r):
    """Сумма кривизн 1/r, 1/мм; inf — плоскость, r < 0 — вогнутая поверхность."""
    return sum(0.0 if math.isinf(x) else 1.0 / x for x in r)


def f_line(sigma, l, r1, r2, Es):
    """Линейный контакт (ролик): σ_H = √(F·E*·k/(π·l)), k = 1/r1 + 1/r2 -> F при σ_H = sigma, Н."""
    return sigma ** 2 * math.pi * l / (Es * _k(r1, r2))


def sigma_line(F, l, r1, r2, Es):
    return math.sqrt(F * Es * _k(r1, r2) / (math.pi * l))


def f_point(sigma, kx, ky, Es):
    """Точечный контакт (шарик), круговое приближение R_e² = 1/(kx·ky):
    σ_H = (6F·E*²/(π³·R_e²))^(1/3) -> F при σ_H = sigma, Н."""
    return sigma ** 3 * math.pi ** 3 / (6 * Es ** 2 * kx * ky)


def sigma_point(F, kx, ky, Es):
    return (6 * F * Es ** 2 * kx * ky / math.pi ** 3) ** (1 / 3)


def pair_limits(D, l, kind, Dg, B, lim, groove=False):
    """Допускаемые силы на теле, Н: (F_г — тело/наружное кольцо подшипника, F_в — тело/венец).
    Венец — плоскость (запас: во впадине профиль вогнутый); ролик на кольце — длина min(l, B).
    groove — шарик в жёлобе эксцентрика r = groove_f·D (Д-45, Т2)."""
    Es = e_star(lim.E_mod, lim.nu)
    if kind == "ball":
        s = lim.sigma_H_point
        ky = _k(D / 2, -lim.groove_f * D) if groove else _k(D / 2)
        return (f_point(s, _k(D / 2, Dg / 2), ky, Es),
                f_point(s, _k(D / 2), _k(D / 2), Es))
    s = lim.sigma_H_line
    return (f_line(s, min(l, B), D / 2, Dg / 2, Es), f_line(s, l, D / 2, math.inf, Es))


def torque(n, z, a, R, D, l, kind, brg, lim, rows):
    """Допускаемый момент пакета рядов, Н·м (Д-41): M_H — по Герцу, M_B — по C0 подшипника.

    Тело в фазе φ_i от направления эксцентрика нагружено при 0 < φ_i < π: R_i = R_max·sin φ_i.
    Выход: M_р = Σ R_i·(R_о/R)_i·Y_i; подшипник: R_max·|Σ sin φ_i·e_i| ≤ C0/s0_brg.
    Худшее из K_PHASE положений генератора внутри шага тел.
    brg = None — тела на эксцентрике (Д-42): пара тело/эксцентрик на всей длине l, M_B нет."""
    Fg, Fv = pair_limits(D, l, kind, 2 * R - D, brg["B"] if brg else l, lim,
                         kind == "ball" and brg is None)
    MG = MV = MB = math.inf        # CP-98: M_H = min(MG — тело/генератор, MV — тело/венец)
    k_sep = 0.0                    # CP-94: max сила тела на окно / M ряда, 1/мм
    for j in range(K_PHASE):
        s_max = srv = mom = bx = by = so = 0.0
        for i in range(n):
            p = (2 * math.pi * (i + j / K_PHASE) / n) % (2 * math.pi)
            if not 1e-9 < p < math.pi - 1e-9:
                continue
            s = math.sin(p)
            ro, rv = ptk_profile.contact_ratios(p, a, R, z)
            y = ptk_profile.Y(p, a, R)
            s_max, srv = max(s_max, s), max(srv, s * rv)
            so = max(so, s * ro)
            mom += s * ro * y
            bx += s * (y * math.cos(p) - a) / R
            by += s * y * math.sin(p) / R
        if mom <= 0:
            continue
        k_sep = max(k_sep, so / mom)
        MG = min(MG, Fg / s_max * mom / 1000)
        MV = min(MV, Fv / srv * mom / 1000)
        if brg:
            MB = min(MB, brg["C0"] * 1000 / (lim.s0_brg * math.hypot(bx, by)) * mom / 1000)
    MH = min(MG, MV)
    if math.isinf(MH):
        MH = MG = MV = MB = 0.0
    return {"M_H": round(rows * MH, 1), "M_B": round(rows * MB, 1) if brg else None,
            "M_g": round(rows * MG, 1), "M_v": round(rows * MV, 1),
            "F_g": round(Fg, 1), "F_v": round(Fv, 1), "k_sep": k_sep}


def _ring_tab(n_harm):
    """CP-130: (cos mθ, sin mθ) на сетке RING_GRID для m = 0…n_harm (кэш)."""
    key = ("tab", n_harm)
    if key not in _RING:
        th = [2 * math.pi * g / RING_GRID for g in range(RING_GRID)]
        _RING[key] = [[(math.cos(m * t), math.sin(m * t)) for m in range(n_harm + 1)] for t in th]
    return _RING[key]


def k_thick(m, alpha, ks):
    """CP-139 1b (Д-169, Д-171): поправка толстого кольца к податливости гармоники m ≥ 2:
    k_m = 1 − α + ks·m²·α, α = t²/(12·R_c²), ks = κ·E/G = κ·2(1 + ν). Растяжение, связь M·N
    кривого бруса и сдвиг; множитель один для радиальной и касательной нагрузки (прогон 4:
    m = 2, 4, 6 — κ = 1.0 при ν = 0). Меняет прогиб, не момент. α = ks = 0 — тонкая теория."""
    return 1.0 - alpha + ks * m * m * alpha


def ring_thick(t, Rc, lim, nu=None):
    """CP-139 1b (Д-171): (α, ks) для ring_unit. κ — limits.ring_kappa, ν — limits.nu
    (сталь 0.3); nu задаёт ν явно (K-дека — ν = 0). κ = 0 или нет параметра — (0, 0)."""
    kap = float(getattr(lim, "ring_kappa", 0.0) or 0.0)
    if kap <= 0 or t <= 0 or Rc <= 0:
        return 0.0, 0.0
    v = float(getattr(lim, "nu", 0.3) if nu is None else nu)
    return t * t / (12.0 * Rc * Rc), kap * 2.0 * (1.0 + v)


def ring_loads(n, z, a, R, rows, j):
    """CP-139 (Д-155): силы тел ряда на венец в положении генератора j из K_PHASE — общий
    расчёт ring_unit и экспорта нагрузки МКЭ (egm/fea.py), чтобы K-прогон проверял ту же задачу.
    -> (k, [(φ, F_r, F_t)]): на 1 Н·м пакета — k·F; нет нагруженных тел — (0.0, [])."""
    loads, mom = [], 0.0
    for i in range(n):
        p = (2 * math.pi * (i + j / K_PHASE) / n) % (2 * math.pi)
        if not 1e-9 < p < math.pi - 1e-9:
            continue
        s = math.sin(p)
        ro, _ = ptk_profile.contact_ratios(p, a, R, z)
        y = ptk_profile.Y(p, a, R)
        mom += s * ro * y
        loads.append((p, s * math.cos(ptk_profile.psi(p, a, R)), s * (ro + a * s / y)))
    if mom <= 0 or not loads:
        return 0.0, []
    return 1000.0 / (rows * mom), loads


def _band_solve(A, rhs, hb=3):
    """CP-136: симметричная ленточная система (полуширина hb), Гаусс без выбора ведущего —
    матрица положительно определена (основание k_m > 0). A портится; -> решения для rhs."""
    n = len(A)
    X = [list(x) for x in rhs]
    for i in range(n):
        piv = A[i][i]
        for r in range(i + 1, min(n, i + hb + 1)):
            f = A[r][i] / piv
            if f == 0.0:
                continue
            for c in range(i, min(n, i + hb + 1)):
                A[r][c] -= f * A[i][c]
            for x in X:
                x[r] -= f * x[i]
    for x in X:
        for i in range(n - 1, -1, -1):
            s = x[i] - sum(A[i][c] * x[c] for c in range(i + 1, min(n, i + hb + 1)))
            x[i] = s / A[i][i]
    return X


def mono_infl(m, shell, rows, km=1.0, memb=1.0, h_max=2.0, tw=0.0, nu=0.0, te=0.0):
    """CP-136 (Д-176): венец-монолит — оболочка длиной B, гармоника m >= 2 (Власов):
    EI_m*w'''' + k*w = q, EI_m = t*Rc**2/m**4 (мембрана вдоль оси),
    k = t**3*(m**2-1)**2/(12*Rc**4*km); E = 1 — сокращается. shell = (t, Rc, l, шаг ряда,
    зазор, N зубьев). Полоса ряда k — ширина l в центре ряда, суммарная нагрузка 1. Торец
    z = 0 (ряд 1): N зубьев держат m, если N не делит 2m (Д-152) — w = 0 (шарнир); иначе и
    второй торец свободны. -> r[i][k]: средний прогиб полосы i от полосы k относительно
    свободного кольца ширины l (free — единичная матрица). Эрмитовы элементы балки на
    основании, узлы на кромках полос, h <= h_max.
    Д-259: tw = 1 — кручение оболочки (Власов его отбрасывает; при L/Rc ~ 1 и линейном по z
    прогибе m = 2 — главный член): T_m·w'' c T_m = t**3/(6(1+nu))·((m**2-1)/(m·Rc))**2, и
    осевой изгиб D = t**3/12 в EI_m. tw = 0 — прежняя модель (калькулятор до приёмки K-mono)."""
    t, Rc, l, pitch, gap, nt = shell
    key = ("mono", m, tuple(round(float(x), 6) for x in shell), rows, round(km, 8), memb, h_max,
           round(float(tw), 6), round(float(nu), 6), round(float(te), 6))
    if key in _RING:
        return _RING[key]
    L = rows * pitch + (rows + 1) * gap
    zc = [gap + pitch / 2 + k * (pitch + gap) for k in range(rows)]
    bands = [(max(0.0, z - l / 2), min(L, z + l / 2)) for z in zc]
    pts = sorted({0.0, L, *[e for b in bands for e in b]})
    nodes = [0.0]
    for a0, a1 in zip(pts, pts[1:]):
        ne = max(1, math.ceil((a1 - a0) / h_max - 1e-9))
        nodes += [a0 + (a1 - a0) * (q + 1) / ne for q in range(ne)]
    nd = 2 * len(nodes)
    kf = t ** 3 / 12.0 * (m * m - 1) ** 2 / (Rc ** 4 * km)
    EIm = memb * t * Rc ** 2 / m ** 4 + tw * t ** 3 / 12.0                     # Д-259
    # Д-263: полоса длины L со свободными торцами — Сен-Венан (Roark): J = L·t³/3·(1 − 0.63·t/L)
    Tm = (tw * t ** 3 / (6.0 * (1.0 + nu)) * ((m * m - 1) / (m * Rc)) ** 2
          * max(0.0, 1.0 - te * t / L))                                          # Д-259/263
    A = [[0.0] * nd for _ in range(nd)]
    for e in range(len(nodes) - 1):
        h = nodes[e + 1] - nodes[e]
        Ke = ((12, 6 * h, -12, 6 * h), (6 * h, 4 * h * h, -6 * h, 2 * h * h),
              (-12, -6 * h, 12, -6 * h), (6 * h, 2 * h * h, -6 * h, 4 * h * h))
        Me = ((156, 22 * h, 54, -13 * h), (22 * h, 4 * h * h, 13 * h, -3 * h * h),
              (54, 13 * h, 156, -22 * h), (-13 * h, -3 * h * h, -22 * h, 4 * h * h))
        Kg = ((36, 3 * h, -36, 3 * h), (3 * h, 4 * h * h, -3 * h, -h * h),
              (-36, -3 * h, 36, -3 * h), (3 * h, -h * h, -3 * h, 4 * h * h))
        for p_ in range(4):
            for q_ in range(4):
                A[2 * e + p_][2 * e + q_] += (EIm * Ke[p_][q_] / h ** 3 + kf * h * Me[p_][q_] / 420.0
                                              + Tm * Kg[p_][q_] / (30.0 * h))

    def inside(e, b0, b1):
        return nodes[e] >= b0 - 1e-9 and nodes[e + 1] <= b1 + 1e-9

    rhs = []
    for b0, b1 in bands:
        f, q = [0.0] * nd, 1.0 / (b1 - b0)
        for e in range(len(nodes) - 1):
            if inside(e, b0, b1):
                h = nodes[e + 1] - nodes[e]
                for p_, v in enumerate((h / 2, h * h / 12, h / 2, -h * h / 12)):
                    f[2 * e + p_] += q * v
        rhs.append(f)
    if nt > 0 and (2 * m) % int(nt) != 0:              # Д-152: N не делит 2m — зубья держат
        for c in range(nd):
            A[0][c] = A[c][0] = 0.0
        A[0][0] = 1.0
        for f in rhs:
            f[0] = 0.0
    X = _band_solve(A, rhs)

    def avg(x, b0, b1):
        s = 0.0
        for e in range(len(nodes) - 1):
            if inside(e, b0, b1):
                h = nodes[e + 1] - nodes[e]
                s += h * (x[2 * e] + x[2 * e + 2]) / 2 + h * h * (x[2 * e + 1] - x[2 * e + 3]) / 12
        return s / (b1 - b0)

    r = [[avg(X[k], *bands[i]) * kf * (bands[k][1] - bands[k][0]) for k in range(rows)]
         for i in range(rows)]
    _RING[key] = r
    return r


def _mono_ce(loads, k, phr, infl, n_harm):
    """Д-249: гармоники нагрузки по рядам после связи через оболочку -> [(Ce, Se)] на ряд i
    (как в _mono_wm; средний по полосе ряда, нормировка — свободное кольцо ширины l)."""
    nr = len(phr)
    Ck = [[0.0] * (n_harm + 1) for _ in range(nr)]
    Sk = [[0.0] * (n_harm + 1) for _ in range(nr)]
    for ir, ph in enumerate(phr):
        for p_, fr, ft in loads:
            q = p_ + ph
            for m in range(2, n_harm + 1):
                c, si = math.cos(m * q), math.sin(m * q)
                Ck[ir][m] += k * (fr * c - ft * si / m)
                Sk[ir][m] += k * (fr * si + ft * c / m)
    out = []
    for i in range(nr):
        Ce, Se = [0.0] * (n_harm + 1), [0.0] * (n_harm + 1)
        for m in range(2, n_harm + 1):
            Ce[m] = sum(infl[m][i][kk] * Ck[kk][m] for kk in range(nr))
            Se[m] = sum(infl[m][i][kk] * Sk[kk][m] for kk in range(nr))
        out.append((Ce, Se))
    return out


def _mono_wm(loads, k, phr, infl, km, tab, n_harm):
    """CP-136 (Д-176): max|w|, max|M| по рядам и окружности для mono — гармоники ряда kk
    (поворот m*phi_kk) x r_m[i][kk]; нормировка как у свободного кольца ширины l."""
    W = Mb = 0.0
    for Ce, Se in _mono_ce(loads, k, phr, infl, n_harm):
        for row in tab:
            w = mb = 0.0
            for m in range(2, n_harm + 1):
                v = Ce[m] * row[m][0] + Se[m] * row[m][1]
                w += km[m] * v / (m * m - 1) ** 2
                mb += v / (m * m - 1)
            W, Mb = max(W, abs(w)), max(Mb, abs(mb))
    return W, Mb, math.pi


def ring_rows(n, z, a, R, rows, phases, j, n_harm=12, alpha=0.0, ks=0.0, shell=None,
              memb=1.0, m_max=6, tw=0.0, nu=0.0, te=0.0):
    """Д-249 (CP-136c): прогиб ряда i mono в положении генератора j — средний по полосе
    [z_c − l/2, z_c + l/2]: w_i(θ) = Rc³/(E·I)·Σ_m (C_m cos mθ + S_m sin mθ), I = l·t³/12.
    -> [{row, m, C, S}] — C, S безразмерные (k_m и 1/(π(m²−1)²) уже внутри), m = 2…m_max."""
    if not shell:
        raise ValueError("ring_rows: нужен shell (mono)")
    km = [k_thick(m, alpha, ks) for m in range(n_harm + 1)]
    phr = [math.radians(float(p)) for p in phases]
    infl = {m: mono_infl(m, shell, len(phr), km[m], memb, tw=tw, nu=nu, te=te) for m in range(2, n_harm + 1)}
    k, loads = ring_loads(n, z, a, R, rows, j)
    if not loads:
        return []
    ms = list(range(2, min(m_max, n_harm) + 1))
    out = []
    for i, (Ce, Se) in enumerate(_mono_ce(loads, k, phr, infl, n_harm)):
        f = {m: km[m] / (math.pi * (m * m - 1) ** 2) for m in ms}
        out.append({"row": i + 1, "m": ms, "C": [Ce[m] * f[m] for m in ms],
                    "S": [Se[m] * f[m] for m in ms]})
    return out


def ring_rows_check(n, z, a, R, rows, phases, n_harm, alpha, ks, shell, tw=0.0, nu=0.0, te=0.0):
    """Д-249: max по рядам и окружности восстановленного ring_rows (m до n_harm) == ring_unit W
    в положении j_W -> относительное расхождение. Сетка — та же _ring_tab."""
    u = ring_unit(n, z, a, R, rows, phases, "mono", n_harm, alpha, ks, shell, tw=tw, nu=nu, te=te)
    rr = ring_rows(n, z, a, R, rows, phases, u["j_W"], n_harm, alpha, ks, shell, m_max=n_harm,
                   tw=tw, nu=nu, te=te)
    tab, W = _ring_tab(n_harm), 0.0
    for r_ in rr:
        for row in tab:
            W = max(W, abs(sum((c * row[m][0] + s * row[m][1])
                               for m, c, s in zip(r_["m"], r_["C"], r_["S"]))))
    return abs(W - u["W"]) / u["W"] if u["W"] else 0.0


def ring_unit(n, z, a, R, rows, phases=(0.0,), mode="free", n_harm=12, alpha=0.0, ks=0.0,
              shell=None, memb=1.0, tw=0.0, nu=0.0, te=0.0):
    """CP-130 (Д-140): отклик венца .01 на 1 Н·м выходного момента пакета (без сечения).

    Силы тел как в torque(): R_i = R_max·sin φ_i при 0 < φ_i < π, R_max = 1000/(rows·mom),
    mom = Σ sin φ·(R_о/R)·Y. На венец: F_r = R_i·cos ψ_i (окно радиально — радиальную несёт
    генератор), F_t = R_i·((R_о/R) + a_ω·sin φ/Y) — реакция момента венца M·(u+1)/u.
    Нерастяжимое кольцо, точечные силы в угле тела, m = 2…n_harm:
      w = R_c³/(E·I) · Σ(C_m cos mθ + S_m sin mθ)/(π(m²−1)²),
      M = R_c · Σ(C_m cos mθ + S_m sin mθ)/(π(m²−1)),
      C_m = Σ(F_r cos mφ − F_t sin mφ/m), S_m = Σ(F_r sin mφ + F_t cos mφ/m);
    m = 0 — растяжение N = ΣF_r/(2π), m = 1 — сдвиг кольца (несёт опора).
    -> {W, Mb, F, N, P}, Н: max|Σ/(m²−1)²|/π, max|Σ/(m²−1)|/π, наибольшая F_r, N, равнодействующая
    ряда; худшее из K_PHASE положений. mode = pack — силы всех рядов (фазы phases) на кольце
    жёсткостью rows·E·I: гармоники, не кратные числу рядов, гасятся (Д-144, оценка, OQ-51).
    CP-139 1b (Д-171): alpha, ks — толстое кольцо, в W каждая гармоника × k_thick(m, alpha, ks);
    Mb, F, N, P не зависят (статически определимы). alpha = ks = 0 — как до 1b.
    CP-136 (Д-176): mode = mono — монолит-оболочка (mono_infl, shell обязателен); rho[m] —
    податливость гармоники m для фаз рядов относительно free (k_mono/k_ring)."""
    key = (n, z, round(a, 6), round(R, 6), rows, tuple(float(p) for p in phases), mode, n_harm,
           round(alpha, 10), round(ks, 6),
           tuple(round(float(x), 6) for x in shell) if shell else None, memb,
           round(float(tw), 6), round(float(nu), 6), round(float(te), 6))
    if key in _RING:
        return _RING[key]
    tab = _ring_tab(n_harm)
    km = [k_thick(m, alpha, ks) for m in range(n_harm + 1)]
    phr = [math.radians(float(p)) for p in phases]
    mono = mode == "mono"
    if mono:
        if not shell:
            raise ValueError("ring_unit: mode = mono требует shell = (t, Rc, l, шаг, зазор, N) "
                             "(CP-136); экспорт K-mono — CP-136c")
        infl = {m: mono_infl(m, shell, len(phr), km[m], memb, tw=tw, nu=nu, te=te) for m in range(2, n_harm + 1)}
        rho = {m: max(abs(sum(infl[m][i][kk] * complex(math.cos(m * phr[kk]), math.sin(m * phr[kk]))
                              for kk in range(len(phr)))) for i in range(len(phr)))
               for m in range(2, n_harm + 1)}
    elif mode == "pack":
        rho = {m: abs(sum(complex(math.cos(m * f), math.sin(m * f)) for f in phr)) / len(phr)
               for m in range(2, n_harm + 1)}
    else:
        rho = {m: 1.0 for m in range(2, n_harm + 1)}
    sets = [math.radians(float(p)) for p in phases] if mode == "pack" else [0.0]
    out = {"W": 0.0, "Mb": 0.0, "F": 0.0, "N": 0.0, "P": 0.0}
    jw = jm = 0
    for j in range(K_PHASE):
        k, loads = ring_loads(n, z, a, R, rows, j)
        if not loads:
            continue
        C, S = [0.0] * (n_harm + 1), [0.0] * (n_harm + 1)
        for ph in sets:
            for p, fr, ft in loads:
                q = p + ph
                for m in range(2, n_harm + 1):
                    c, si = math.cos(m * q), math.sin(m * q)
                    C[m] += k * (fr * c - ft * si / m)
                    S[m] += k * (fr * si + ft * c / m)
        W = Mb = 0.0
        for row in tab:
            w = mb = 0.0
            for m in range(2, n_harm + 1):
                v = C[m] * row[m][0] + S[m] * row[m][1]
                w += km[m] * v / (m * m - 1) ** 2
                mb += v / (m * m - 1)
            W, Mb = max(W, abs(w)), max(Mb, abs(mb))
        div = math.pi * len(sets)
        if mono:                                       # CP-136: связь рядов через оболочку
            W, Mb, div = _mono_wm(loads, k, phr, infl, km, tab, n_harm)
        px = k * sum(fr * math.cos(p) for p, fr, _ in loads)
        py = k * sum(fr * math.sin(p) for p, fr, _ in loads)
        cur = {"W": W / div, "Mb": Mb / div, "F": k * max(fr for _, fr, _ in loads),
               "N": k * sum(fr for _, fr, _ in loads) / (2 * math.pi), "P": math.hypot(px, py)}
        jw = j if cur["W"] > out["W"] else jw
        jm = j if cur["Mb"] > out["Mb"] else jm
        out = {kk: max(out[kk], cur[kk]) for kk in out}
    out = {**out, "j_W": jw, "j_M": jm, "rho": rho}   # CP-139: положения генератора; CP-136: rho
    _RING[key] = out
    return out


def _strip(sep):
    """CP-95b: ширина сплошной полосы стенки через окна всех рядов, мм. Окна ряда k — угловые
    интервалы [cage_k, cage_k + w/r_in] в шаге 360/n; полоса — наибольший непокрытый промежуток
    на r_in. 0 — окна рядов перекрывают шаг (K20), полосы нет."""
    P = 360.0 / sep["n"]
    w_win = sep.get("w") or 2 * sep["r_in"] * math.sin(math.pi / sep["n"]) - sep["web"]
    ww = math.degrees(w_win / sep["r_in"])
    st = sorted({round(w_["cage"] % P, 6) for w_ in sep.get("rows", [])})
    if ww >= P or not st:
        return 0.0
    gap = max((st[i + 1] if i + 1 < len(st) else st[0] + P) - a0 - ww for i, a0 in enumerate(st))
    return round(max(gap, 0.0) * math.pi / 180 * sep["r_in"], 3)


def _hertz(F, D, l, kind, Es):
    """CP-103: полуширина (ролик) или радиус (шарик) площадки тело/плоскость, мм, и глубина
    наибольшего касательного напряжения: ролик z = 0.786·b, шарик z = 0.48·a."""
    if kind == "ball":
        a = (3 * F * (D / 2) / (4 * Es)) ** (1 / 3) if F > 0 else 0.0
        return a, 0.48 * a
    b = math.sqrt(4 * F * (D / 2) / (math.pi * l * Es)) if F > 0 else 0.0
    return b, 0.786 * b


def _k_depth(lim, d):
    """CP-112 (OQ-44): концентрация на границе слоя K_δ -> (K_δ, откуда).

    Задан числом `sep_K_depth` — он и берётся (консервативный пин до МКЭ). `null` — по затуханию:
    концентрация от скругления углов окон радиусом r затухает на глубине порядка r, поэтому у
    границы слоя δ от неё остаётся доля (r/(r+δ))² (Кирш, масштабированный на K), то есть
    K_δ = 1 + (K − 1)·(r/(r+δ))². При r = 0.3 и δ = 0.4 — 1.18 против 2.0: [σ] ядра растёт на
    треть, и азотирование перестаёт проигрывать улучшенной марке по изгибу. Прежнее обоснование
    «при r ≲ δ концентрация не затухает» неверно (CP-112, ответ модели по валидации rev14.9)."""
    kd = getattr(lim, "sep_K_depth", None)
    if kd:
        return float(kd), "sep_K_depth"
    r = float(getattr(lim, "sep_r_corner", 0.0) or 0.0)
    K = float(lim.sep_K)
    if d <= 0 or r <= 0:
        return K, "sep_K (нет r или δ)"
    return 1.0 + (K - 1.0) * (r / (r + d)) ** 2, "затухание (r/(r+δ))²"


def _allow(mat, lim, b):
    """CP-103 (Д-126): [σ] изгиба в двух точках для сечения глубиной b, мм ->
    (allow, где: слой | ядро, allow_core). Нет слоя или 2δ ≥ b — только ядро."""
    d = mat.get("depth") or 0.0
    core = mat["m1_core"]
    if not mat.get("m1_case") or d <= 0 or 2 * d >= b:
        a = core / (lim.sep_K * lim.sep_S)
        return a, "ядро", a
    a_s = mat["m1_case"] / (lim.sep_K * lim.sep_S)
    a_c = core / (_k_depth(lim, d)[0] * lim.sep_S * (1 - 2 * d / b))       # CP-112
    return (a_s, "слой", a_c) if a_s <= a_c else (a_c, "ядро", a_c)


def _mat_default(lim):
    """CP-103: материал без справочника (вызовы с sep_grade = "") — ядро из limits."""
    return {"ref": "", "m1_case": None, "m1_core": lim.sep_sigma_m1, "Hlim_case": None,
            "Hlim_core": getattr(lim, "sep_sigma_Hlim", 1056.0), "depth": 0.0}


def _sep(M, sep, k_sep, D, l, kind, rows, R, lim, mat=None):
    """Сепаратор при моменте пакета M, Н·м (CP-94, CP-98; Д-116, Д-118) — без округления.

    Ряды j = 1…rows — от выходного торца. Рама Виренделя по окружности периодична: точки
    перегиба — в серединах перемычек и участков поясов. Перемычка ряда j несёт сдвиг
    V_j = q·(rows − j + ½), q = M_ряд/(n·R_Σ) — сила на шаг окон от одного ряда,
    у торца перемычки V_j·L/2; свой ряд — тело давит на сторону окна силой F = k_sep·M_ряд,
    балка с заделкой F·L/12 — у того же торца. Перемычка: σ = (V_1·L/2 + F·L/12)/W, W = t·b²/6.
    Пояс между рядами j, j+1 (CP-98): узел уравновешивает две перемычки, на пояс
    M_п = (V_j + V_j+1)·(L + h)/4 + (F·L/12 + F·h/4)/2 (CP-104, CP-109), W_п = t_п·h_п²/6,
    срез τ = 3·M_п/(s·t_п·h_п), s = 2πR_Σ/n;
    пояс у выходного торца — M_т = (V_1·L/2 + F·L/12)/2, h_т. Нет sep["band"] — пояса не
    проверяются (как CP-94). Контакт — Герц тело/плоскость на min(l, L), × sep_k_edge.
    CP-103 (Д-126): [σ] изгиба — двухточечно по сечению глубиной b (слой и граница слоя), у поясов
    и полосы своя глубина; [σ_H] = σ_Hlim·Z_N/S_H, слой или ядро по z_τ против δ. Напряжения
    поясов и полосы приводятся к [σ] перемычки (× allow/al) для общего max. u_b, u_H — загрузка
    в долях момента: M_sep = M/max(u_b, u_H)."""
    mat = mat or _mat_default(lim)
    n, L, b = sep["n"], sep["h"], sep["web"]
    W = (sep["r_out"] - sep["r_in"]) * b * b / 6
    Mr = M * 1000 / rows                                  # момент ряда, Н·мм
    q = Mr / (n * R)
    V = [q * (rows - j + 0.5) for j in range(1, rows + 1)]
    F = k_sep * Mr
    m_r = F * L / (8 if kind == "ball" else 12)         # CP-104 (C-4): шарик — F·L/8
    Es = e_star(lim.E_mod, lim.nu)
    if kind == "ball":                                    # шарик/плоскость: σ ∝ F^(1/3)
        sH, p = sigma_point(F, _k(D / 2), _k(D / 2), Es), 3
    else:                                                 # ролик/плоскость: σ ∝ F^(1/2)
        sH, p = sigma_line(F, min(l, L), D / 2, math.inf, Es), 2
    sH *= lim.sep_k_edge
    bH, z_tau = _hertz(F, D, min(l, L), kind, Es)         # CP-103: площадка и глубина max τ
    d_c = mat.get("depth") or 0.0
    layer = bool(mat.get("Hlim_case")) and d_c >= lim.sep_case_k * z_tau
    sH_allow = (mat["Hlim_case"] if layer else mat["Hlim_core"]) * lim.sep_Z_N / lim.sep_S_H
    allow, a_where, a_core = _allow(mat, lim, b)
    s_fr, s_row = V[0] * L / 2 / W, m_r / W
    el = [(s_fr + s_row, "перемычка", 1)]
    s_bd = s_end = tau = 0.0
    bd = sep.get("band")
    # CP-95b: узлы рамы — жёсткие зоны шириной перемычки; пояс гнётся на пролёте окна w из шага 2πR/n
    w_win = sep.get("w") or 2 * sep["r_in"] * math.sin(math.pi / n) - sep["web"]
    k_off = min(1.0, w_win * n / (2 * math.pi * R))
    a_bd = a_end = None                                   # CP-111: [σ] пояса — для среза и sig_core
    if bd:                                                # CP-98: пояса
        tb = bd["t"]
        if rows > 1 and bd.get("h_mid"):
            h = bd["h_mid"]      # CP-104 (C-1): момент в центре узла, плечо (L + h)/2;
            #   поперечная сила тела F/2 переносится на h/2 -> F·h/4. CP-109 (C-1 по ответу
            #   модели): собственный (симметричный) член ряда на промежуточную опору не
            #   передаётся — моменты F·L/12 и пары F/2 с плечами ±h/2 взаимно уничтожаются,
            #   неуравновешенный момент есть только от одной нагруженной перемычки -> /2
            mb = [(V[j] + V[j + 1]) * (L + h) / 4 + (m_r + F * h / 4) / 2
                  for j in range(rows - 1)]
            j = max(range(rows - 1), key=mb.__getitem__)
            s_bd = 6 * k_off * mb[j] / (tb * bd["h_mid"] ** 2)
            tau = 3 * mb[j] / (2 * math.pi * R / n) / (tb * bd["h_mid"])
            a_bd = _allow(mat, lim, bd["h_mid"])[0]
            el.append((s_bd * allow / a_bd, "пояс", j + 1))
        he = bd["h_end"]     # CP-104 (C-1): то же плечо у торцевого пояса
        s_end = 6 * k_off * (V[0] * (L + he) / 2 + m_r + F * he / 4) / 2 / (tb * he ** 2)
        a_end = _allow(mat, lim, bd["h_end"])[0]
        el.append((s_end * allow / a_end, "торец", 0))
    s_max, elem, j_lim = max(el)
    # CP-111: срез пояса — к [σ] пояса (было к [σ] перемычки; у 40Х совпадает, у nitr нет)
    u_fr = max(s_max / allow, tau / (0.58 * a_bd) if a_bd else 0.0)
    b_lim = {"перемычка": b, "пояс": (bd or {}).get("h_mid") or b,
             "торец": (bd or {}).get("h_end") or b}[elem]
    # CP-95b: вторая схема — сплошная полоса b_c через окна всех рядов, консоль от выходного торца,
    # пояса не нагружены; рама и полоса — два статически допустимых поля, берётся меньшая загрузка
    b_raw, s_st = _strip(sep), 0.0
    b_c = b_raw if b_raw >= lim.sep_web_min else 0.0     # CP-104 (C-2): уже перемычки — не полоса
    if b_c > 0:
        arm = [w_["z0"] + L / 2 - sep["rows"][0]["z0"] for w_ in sep["rows"]]
        m_st = q * sum(arm) + max(F - q, 0.0) * max(arm)
        s_st = 6 * m_st / ((sep["r_out"] - sep["r_in"]) * b_c ** 2)
        s_st *= allow / _allow(mat, lim, b_c)[0]          # CP-103: своя глубина сечения
    u_st = s_st / allow if b_c > 0 else math.inf         # CP-104 (A-2): только справка
    return {"V": V[0], "F": F, "sig_frame": s_fr, "sig_row": s_row, "sig_b": s_fr + s_row,
            "sig_band": s_bd, "sig_end": s_end, "tau_band": tau, "sig_strip": s_st,
            "b_strip": b_c, "sig_allow": allow, "allow_where": a_where, "allow_core": a_core,
            "sig_core": (s_max * (1 - 2 * d_c / b_lim) if 0 < 2 * d_c < b_lim else s_max),
            "sig_H": sH, "sigH_allow": sH_allow, "z_tau": z_tau, "b_H": bH, "depth": d_c,
            "k_depth": _k_depth(lim, d_c)[0],                    # CP-112: K_δ, которым считан
            "k_depth_src": _k_depth(lim, d_c)[1],
            "H_layer": "слой" if layer else "ядро",
            "u_b": u_fr, "u_fr": u_fr, "u_st": u_st if b_c > 0 else 0.0, "b_strip_raw": b_raw,
            "u_H": (sH / sH_allow) ** p,
            "lim_elem": elem, "n_row_lim": j_lim}


def sep_check(M, sep, k_sep, D, l, kind, rows, R, a, lim, mat=None):
    """Проверка сепаратора при принятом M, Н·м -> ptk_configs.yaml → sep_chk (CP-94).
    edge — запас от линии контакта до кромки стенки при крайнем ходе тела (SEP_K − 1)·a_ω;
    b_H (полуширина площадки Герца) и z_tau даёт _sep (CP-103); H_layer — слой | ядро."""
    c = _sep(M, sep, k_sep, D, l, kind, rows, R, lim, mat)
    c["by"] = "изгиб" if c["u_b"] >= c["u_H"] else "контакт"
    c["edge"] = (sep["r_out"] - sep["r_in"]) / 2 - a
    return {k: round(v, 4) if isinstance(v, float) else v for k, v in c.items()}


def sep_limit(sep, k_sep, D, l, kind, rows, R, a, lim, mat=None):
    """M_sep, Н·м (вниз до 0.1), и причина: наименьший M, при котором σ перемычки = [σ]
    или k_edge·σ_H = [σ_H] (CP-94, Д-116; CP-103: предел — слой или ядро). a — для единой
    сигнатуры с sep_check."""
    c = _sep(1.0, sep, k_sep, D, l, kind, rows, R, lim, mat)
    u = max(c["u_b"], c["u_H"])
    if u <= 0:
        return 0.0, "сепаратор не нагружен (k_sep = 0) — проверка не выполнена"
    M = math.floor(10 / u) / 10
    s = _sep(M, sep, k_sep, D, l, kind, rows, R, lim, mat)
    if c["u_b"] >= c["u_H"] and c["lim_elem"] == "перемычка":
        why = (f"изгиб перемычки ряда у выходного торца: σ рамы {s['sig_frame']:.0f} + σ ряда "
               f"{s['sig_row']:.0f} МПа = [σ] {s['sig_allow']:.1f} МПа, предел — "
               f"{s['allow_where']} (CP-103)")
    elif c["u_b"] >= c["u_H"]:                            # CP-98: лимитирует пояс
        bd, mid = sep["band"], c["lim_elem"] == "пояс"
        where = (f"пояс между рядами {c['n_row_lim']}–{c['n_row_lim'] + 1} от выходного торца"
                 if mid else "пояс у выходного торца")
        why = (f"изгиб: {where}, {bd['h_mid'] if mid else bd['h_end']:g} × {bd['t']:g} мм: "
               f"σ {s['sig_band'] if mid else s['sig_end']:.0f} МПа = [σ] {s['sig_allow']:.1f} МПа "
               f"({s['allow_where']}); "
               f"усилить пояс (sep_band_t) или поднять row_gap — по раме, полоса справка, "
               f"МКЭ (OQ-46)")
    else:
        why = (f"контакт тело/окно: k_edge·σ_H = {s['sig_H']:.0f} МПа = [σ_H] "
               f"{s['sigH_allow']:.0f} МПа ({s['H_layer']}, z_t {s['z_tau']:.3f} мм) при F {s['F']:.0f} Н (CP-94)")
    return M, why


def sep_refs(sep, k_sep, D, l, kind, rows, R, a, lim, mat=None):
    """Референсы сепаратора, Н·м (CP-98, Д-118), вниз до 0.1:
    M_row_b — один ряд, только изгиб перемычки своим рядом (без переноса через дальние ряды);
    M_row_H — один ряд по контакту тело/окно; M_row = min(M_row_b, M_row_H);
    M_win — пакет по контакту тело/окно (= rows·M_row_H) — предел тела в окне, M_body_win."""
    c = _sep(1.0, sep, k_sep, D, l, kind, rows, R, lim, mat)
    Mb = c["sig_allow"] / (rows * c["sig_row"]) if c["sig_row"] > 0 else 0.0
    Mw = 1 / c["u_H"] if c["u_H"] > 0 else 0.0
    f = lambda x: math.floor(10 * x) / 10
    return {"M_row": f(min(Mb, Mw / rows)), "M_row_b": f(Mb), "M_row_H": f(Mw / rows),
            "M_win": f(Mw)}


def theory_md():
    return r"""### Силовой расчёт (Д-40, Д-41)

Схема: эксцентрик → подшипник генератора (внутреннее кольцо на эксцентрике) → наружное
кольцо, $D_\text{г}$ = D подшипника → тела → венец; тела ведут сепаратор (выход).

Тело ряда в фазе $\varphi_i$ от направления эксцентрика нагружено при $0 < \varphi_i < \pi$:
$R_i = R_\text{max} \sin\varphi_i$. Реакции по (8), (9) без трения:
$R_\text{о} / R = \sin(\alpha - \psi) / \cos\alpha = u\, a_\omega \sin\varphi / R_\Sigma$,
$R_\text{в} / R = \cos\psi / \cos\alpha$.
Момент ряда $M_\text{р} = R_\text{max} \sum \sin\varphi_i (R_\text{о}/R)_i Y_i$, пакета —
rows · $M_\text{р}$; берётся худшее из 8 положений генератора внутри шага тел.

Контакт Герца, $1/E^* = 2(1 - \nu^2)/E$:
ролик — $\sigma_H = \sqrt{F E^* k / (\pi l)}$; шарик — $\sigma_H = (6 F E^{*2} k_x k_y / \pi^3)^{1/3}$.
Кривизны: тело/наружное кольцо $k = 2/D_\text{ш} + 2/D_\text{г}$ (ролик — на длине
min(l, B подш.)), тело/венец $k = 2/D_\text{ш}$ (венец как плоскость — запас).
Шарик на эксцентрике (Д-45, Т2): жёлоб $r = f D_\text{ш}$, $f$ = `groove_f`,
$k_y = 2/D_\text{ш} - 1/(f D_\text{ш})$; шарик на подшипнике исключён (Т1), венец без жёлоба (Т3).

$R_\text{max}$ = min($F_\text{г}$ / max sin φ, $F_\text{в}$ / max(sin φ · $R_\text{в}/R$)) → $M_H$;
подшипник $R_\text{max} \lvert \sum \sin\varphi_i \vec e_i \rvert \le C_0 / s_0$ → $M_B$.
M = min($M_H$, $M_B$, M крепл. / safety, $M_\text{sep}$), в скобках — что ограничивает.
Генератор `eccentric` (Д-42): тела катятся прямо по эксцентрику, $D_\text{г}$ — его наружный
диаметр (вверх до `dgen_step`, не меньше `shaft_d_min` + 2($a_\omega$ + `ecc_wall_min`)); пара
тело/эксцентрик на всей длине тела, $M_B$ нет. В (12) $\omega_\text{к} = -\omega$ задана
кинематически (кольцо — сам эксцентрик), а не из равновесия кольца: скольжение в $K_\text{г}$
порядка $\omega D_\text{г}/2$, потери и износ выше, чем с подшипником (OQ-10).
Сепаратор (CP-94, Д-116): $M_\text{sep}$ — наименьший M, при котором перемычка ряда у выходного
торца достигает $[\sigma] = \sigma_{-1}/(K S)$ (`sep_sigma_m1`, `sep_K`, `sep_S`; многоцикловая
усталость — нагружение на каждый оборот входа) или контакт тело/сторона окна — `sep_sigma_H`.
Перемычка b × t ($t = 2.2 a_\omega$), высота окна L. Рама Виренделя:
$V = M (rows - 1/2)/(rows\, n R_\Sigma)$, $M_\text{изг} = V L/2$; свой ряд — $F = k_\text{sep} M/rows$,
$k_\text{sep}$ = max(sin φ · $R_\text{о}/R$) / Σ sin φ ($R_\text{о}/R$) Y, балка с заделкой $F L/12$;
$\sigma = (V L/2 + F L/12)/W$, $W = t b^2/6$. Контакт — Герц тело/плоскость на длине min(l, L),
× `sep_k_edge`: тело доходит до кромки стенки (запас $(1.1 - 1) a_\omega$). K, S, k_edge, [σ_H] — OQ-44.

Пояса сепаратора (CP-98, Д-118): кольца между окнами соседних рядов (высота $h_п$) и у торцов
($h_т$), радиальная толщина $t_п$ = `sep_band_t` (0 — стенка t; утолщение наружу в зоне шайб .05
до $d_\text{вн}/2$ − `sep_band_gap`). Рама периодична по окружности, перегибы в серединах
элементов: $M_п = (V_j + V_{j+1}) L/4 + F L/12$, $\sigma_п = 6 M_п/(t_п h_п^2)$,
$\tau_п = 3 M_п/(s\, t_п h_п)$, $s = 2\pi R_\Sigma/n$; у выходного торца $M_т = (V_1 L/2 + F L/12)/2$.
Жёсткость пояса на σ перемычки не влияет; потолок рамы $M \approx 2 n R_\Sigma W [\sigma]/L$ не
зависит от числа рядов. Референс $M_\text{row}$ — один ряд по изгибу своим рядом и контакту в окне;
$M_\text{pack}$ = $M_\text{sep}$; η = $M_\text{pack}/(rows\, M_\text{row})$ — доля, оставшаяся после переноса.
Пределы тела (CP-98): $M_\text{body,gen}$, $M_\text{body,ring}$ — по $F_\text{г}$, $F_\text{в}$
($M_H$ = min из них), $M_\text{body,win}$ — по контакту в окне; `M_by_body` — первый.
Не учтены: трение (11), (12), ресурс подшипника, сдвиг окон соседних рядов по углу (перемычки
рядов не соосны — пояс между ними работает и на сдвиг; OQ-08, OQ-44, OQ-46)."""


def self_test():
    Es = e_star(210000.0, 0.3)
    assert abs(Es - 115384.6) < 0.1, Es
    s = sigma_line(1000.0, 10.0, 5.0, math.inf, Es)           # ролик R5 × 10 мм на плоскости
    assert 850.0 < s < 865.0, s
    assert abs(f_line(s, 10.0, 5.0, math.inf, Es) - 1000.0) < 1e-6
    s = sigma_point(1000.0, 0.1, 0.1, Es)                     # шар R10 на плоскости
    assert 2900.0 < s < 3000.0, s
    assert abs(f_point(s, 0.1, 0.1, Es) - 1000.0) < 1e-6
    a, D, z = 1.0, 5.0, 20
    R = (58.0 + D) / 2
    for p in (0.3, 1.0, 2.0):                                 # без трения: M вых = u·M вх
        ro, _ = ptk_profile.contact_ratios(p, a, R, z)
        assert abs(ro - (z - 1) * a * math.sin(p) / R) < 1e-9, (p, ro)
    lim = SimpleNamespace(E_mod=210000.0, nu=0.3, sigma_H_line=2500.0,
                          sigma_H_point=3000.0, s0_brg=1.0, groove_f=0.52)
    g0 = pair_limits(2.0, 2.0, "ball", 60.0, 2.0, lim)                    # Д-45: жёлоб
    g1 = pair_limits(2.0, 2.0, "ball", 60.0, 2.0, lim, True)
    assert g1[0] > 10 * g0[0] and g1[1] == g0[1], (g0, g1)
    brg = {"d": 45.0, "D": 58.0, "B": 7.0, "C": 6.63, "C0": 6.1}
    t1 = torque(19, z, a, R, D, 8.0, "roller", brg, lim, 4)
    assert t1["M_H"] > 0 and t1["M_B"] > 0, t1
    assert t1["M_H"] == min(t1["M_g"], t1["M_v"]) and t1["M_g"] > 0 and t1["M_v"] > 0, t1  # CP-98
    t2 = torque(19, z, a, R, D, 8.0, "roller", brg,
                SimpleNamespace(**{**vars(lim), "sigma_H_line": 5000.0}), 4)
    assert abs(t2["M_H"] - 4 * t1["M_H"]) < 0.01 * t2["M_H"] and t2["M_B"] == t1["M_B"]
    t4 = torque(19, z, a, R, D, 8.0, "roller", brg, lim, 1)
    assert abs(4 * t4["M_H"] - t1["M_H"]) < 0.5
    assert torque(19, z, a, R, D, 5.0, "ball", brg, lim, 4)["M_H"] < t1["M_H"]
    t5 = torque(19, z, a, R, D, 8.0, "roller", None, lim, 4)         # Д-42: эксцентрик
    assert t5["M_B"] is None and t5["M_H"] >= t1["M_H"], (t5, t1)
    lim2 = SimpleNamespace(**vars(lim), sep_sigma_m1=509.0, sep_K=2.0, sep_S=2.5,  # CP-94
                           sep_sigma_Hlim=1056.0, sep_S_H=1.2, sep_Z_N=1.0,  # CP-103
                           sep_K_depth=2.0, sep_case_k=3.0, sep_k_edge=1.2,
                           sep_web_min=1.0, publish_dim=0.0, depth_dim=0.0)
    sep = {"n": 19, "r_in": R - 1.1 * a, "r_out": R + 1.1 * a, "h": 8.05,
           "web": 2 * (R - 1.1 * a) * math.sin(math.pi / 19) - 5.05}
    k = t1["k_sep"]
    assert 0 < k < 5.5 / (19 * R), k                      # ≈ 4/(n·R_Σ): Σ sin²φ ≈ n/4
    Ms, why = sep_limit(sep, k, D, 8.0, "roller", 4, R, a, lim2)
    c1 = sep_check(Ms, sep, k, D, 8.0, "roller", 4, R, a, lim2)
    assert Ms > 0 and 0.98 < max(c1["u_b"], c1["u_H"]) <= 1.0 + 1e-3, (Ms, c1)
    c2 = sep_check(2 * Ms, sep, k, D, 8.0, "roller", 4, R, a, lim2)
    assert abs(c2["sig_b"] - 2 * c1["sig_b"]) < 0.01, (c1, c2)               # изгиб ∝ M
    assert abs(c2["sig_H"] - 2 ** 0.5 * c1["sig_H"]) < 0.1, (c1, c2)        # Герц ∝ √M
    assert sep_limit({**sep, "web": 1.5 * sep["web"]}, k, D, 8.0, "roller", 4, R, a, lim2)[0] > Ms
    assert sep_limit(sep, k, D, 8.0, "roller", 4, R, a,
                     SimpleNamespace(**{**vars(lim2), "sep_K": 4.0}))[0] < Ms
    # CP-98: пояс 0.95 мм (шаг ряда = l) лимитирует, усиление пояса поднимает M_sep;
    # широкий пояс не лимитирует — M_sep как в CP-94
    wide = {**sep, "band": {"t": 2.2 * a, "h_mid": 6.0, "h_end": 4.0}}
    assert abs(sep_limit(wide, k, D, 8.0, "roller", 4, R, a, lim2)[0] - Ms) < 0.05
    bn = {**sep, "band": {"t": 2.2 * a, "h_mid": 0.95, "h_end": 0.975}}
    Mn = sep_limit(bn, k, D, 8.0, "roller", 4, R, a, lim2)[0]
    Mt = sep_limit({**bn, "band": {**bn["band"], "t": 4.4 * a}}, k, D, 8.0, "roller", 4, R, a,
                   lim2)[0]
    assert 0 < Mn < Ms and 1.5 * Mn < Mt <= Ms + 0.1, (Mn, Mt, Ms)
    cn = sep_check(Mn, bn, k, D, 8.0, "roller", 4, R, a, lim2)
    assert cn["lim_elem"] == "пояс" and cn["n_row_lim"] == 1, cn
    rf = sep_refs(sep, k, D, 8.0, "roller", 4, R, a, lim2)
    assert rf["M_row"] == min(rf["M_row_b"], rf["M_row_H"]) > 0, rf
    assert abs(rf["M_win"] - 4 * rf["M_row_H"]) < 0.5 and rf["M_win"] >= Ms - 0.1, (rf, Ms)
    st = {"n": 10, "w": 8.05, "r_in": 64.09, "rows": [{"cage": c} for c in (0.0, 18.0, 18.0, 0.0)]}
    assert 11.9 < _strip(st) < 12.3, _strip(st)                  # CP-95b: u = 10, окна 0/18°
    assert _strip({"n": 63, "w": 3.05, "r_in": 60.84,
                   "rows": [{"cage": c} for c in (0.0, 4.2857, 2.8571, 1.4286)]}) == 0.0
    # CP-103: двухточечный [σ]; δ = 0 — ядро, δ ≥ b/2 — ядро, тонкий слой с прочным ядром — слой
    L3 = SimpleNamespace(sep_K=2.0, sep_S=2.5, sep_K_depth=2.0)
    m = {"m1_case": 608.0, "m1_core": 392.0, "depth": 0.0}
    assert _allow(m, L3, 5.894)[1] == "ядро"                      # нет слоя
    a, w_, _ = _allow({**m, "depth": 0.4}, L3, 5.894)
    assert w_ == "ядро" and abs(a - 90.7) < 0.1, a                # R6X6
    assert _allow({**m, "depth": 3.0}, L3, 5.894)[1] == "ядро"
    assert _allow({**m, "m1_core": 2000.0, "depth": 0.4}, L3, 5.894)[1] == "слой"
    # CP-112: K_δ из sep_r_corner — при r = 0.3, δ = 0.4 даёт 1.184, и предел R6X6 задаёт слой
    L4 = SimpleNamespace(sep_K=2.0, sep_S=2.5, sep_K_depth=None, sep_r_corner=0.3)
    kd, src = _k_depth(L4, 0.4)
    assert abs(kd - 1.1837) < 1e-3 and "затухан" in src, (kd, src)
    a4, w4, _ = _allow({"m1_case": 608.0, "m1_core": 392.0, "depth": 0.4}, L4, 5.894)
    assert w4 == "слой" and abs(a4 - 121.6) < 0.1, (a4, w4)
    assert _k_depth(SimpleNamespace(sep_K=2.0, sep_K_depth=2.0, sep_r_corner=0.3), 0.4)[0] == 2.0
    bh, zt = _hertz(263.5, 6.0, 6.0, "roller", Es)
    assert abs(bh - 0.0381) < 5e-4 and abs(zt - 0.030) < 1e-3, (bh, zt)
    # CP-104: C-1 — R6X6 s_bd ~ 71.0 МПа (было 33.55), tau ~ 29.0;
    # CP-109: собственный член ряда делится пополам -> 60.44 / 24.73
    sp = {"n": 32, "r_in": 60.93, "r_out": 63.57, "h": 6.05, "web": 5.894, "w": 6.05,
          "band": {"t": 2.64, "h_mid": 4.95, "h_end": 4.95}, "rows": []}
    kk = 263.54 / 131225.0
    c4 = sep_check(524.9, sp, kk, 6.0, 6.0, "roller", 4, 62.25, 1.2, lim2)
    assert abs(c4["sig_band"] - 60.44) < 0.3 and abs(c4["tau_band"] - 24.73) < 0.2, c4
    # C-2: полоса уже перемычки — не полоса, предел по раме
    s2 = {**sp, "rows": [{"cage": 0.0, "z0": 0.0}, {"cage": 5.609, "z0": 7.0}]}
    c5 = sep_check(100.0, s2, kk, 6.0, 6.0, "roller", 4, 62.25, 1.2, lim2)
    assert c5["b_strip"] == 0.0 and c5["u_b"] == c5["u_fr"], c5
    # C-4: шарик — b_H > 0 (радиус площадки), контакт по ядру/слою считается
    c6 = sep_check(100.0, sp, kk, 3.0, 3.0, "ball", 4, 62.25, 1.2, lim2)
    assert c6["b_H"] > 0 and c6["z_tau"] > 0, c6
    # CP-139 1b (Д-171): k_m — прогон 4: k4 = 1.0665 при ν = 0, κ = 1.0 (α = 2.1373e-3)
    assert abs(k_thick(4, 2.1373e-3, 2.0) - 1.0663) < 1e-4
    assert k_thick(6, 0.0, 0.0) == 1.0
    u0 = ring_unit(32, 33, 1.4, 82.55, 4)
    u1 = ring_unit(32, 33, 1.4, 82.55, 4, alpha=2.1373e-3, ks=2.6)
    assert u1["Mb"] == u0["Mb"] and u1["F"] == u0["F"] and u1["N"] == u0["N"], (u0, u1)
    assert 1.015 < u1["W"] / u0["W"] < 1.03, (u0["W"], u1["W"])
    assert ring_thick(15.05, 93.975, SimpleNamespace(ring_kappa=0.0, nu=0.3)) == (0.0, 0.0)
    al, ks = ring_thick(15.05, 93.975, SimpleNamespace(ring_kappa=1.0, nu=0.3))
    assert abs(al - 2.1373e-3) < 1e-7 and abs(ks - 2.6) < 1e-12, (al, ks)
    assert ring_thick(15.05, 93.975, SimpleNamespace(ring_kappa=1.0, nu=0.3), nu=0.0)[1] == 2.0
    # Д-263: поправка Сен-Венана te к T_m: te = 0 — бит в бит; m = 2 податливее, m = 4 — ≤ 0.5 %
    sh3 = (10.0, 90.0, 60.0, 20.0, 1.0, 8)
    w2a = mono_infl(2, sh3, 4, 1.0, 1.0, 2.0, 1.0, 0.0)
    w2b = mono_infl(2, sh3, 4, 1.0, 1.0, 2.0, 1.0, 0.0, 0.63)
    w4a = mono_infl(4, sh3, 4, 1.0, 1.0, 2.0, 1.0, 0.0)
    w4b = mono_infl(4, sh3, 4, 1.0, 1.0, 2.0, 1.0, 0.0, 0.63)
    r2 = max(abs(x - y) for r0, r1 in zip(w2a, w2b) for x, y in zip(r0, r1))
    r2r = max(abs(y - x) / max(abs(x), 1e-12) for r0, r1 in zip(w2a, w2b) for x, y in zip(r0, r1))
    r4 = max(abs(y - x) / max(abs(x), 1e-12) for r0, r1 in zip(w4a, w4b) for x, y in zip(r0, r1))
    assert r2 > 1e-6 and r2r > 0.005, (r2, r2r)
    assert r4 <= 0.05, (r2r, r4)      # на реальных деках m = 4 меняется ≤ 0.5 % (Д-263)
    rc0 = ring_rows_check(32, 33, 1.4, 82.55, 4, (0.0, 90.0, 180.0, 270.0), 12, 0.0, 0.0, sh3,
                          tw=1.0, nu=0.0)
    rc1 = ring_rows_check(32, 33, 1.4, 82.55, 4, (0.0, 90.0, 180.0, 270.0), 12, 0.0, 0.0, sh3,
                          tw=1.0, nu=0.0, te=0.63)
    assert rc0 < 1e-9 and rc1 < 1e-9, (rc0, rc1)
    return True
