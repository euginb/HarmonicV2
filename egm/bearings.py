"""Каталог подшипников генератора (Д-202): схема записи, проверка, ресурс, отбор (Д-200).

Единицы: d, D, B — мм; C, C0, Cu — кН; m — кг; n_ref, n_lim — об/мин; cl_min/cl_max — мкм.
Ресурс (Д-201) считается в egm/duty.py — здесь только обёртка для записи каталога:
    n_ср = n_in_max·Σnt/Σt; T_eq = (Σ n·t·T^p / Σ n·t)^(1/p); P_eq = f_d·P1·T_eq·M;
    L10 = (1000·C/P_eq)^p, млн об; L10h = L10·10⁶/(60·n_ср).
P1 — радиальная сила на подшипник ряда на 1 Н·м (rim: обратная формула rim_pick;
bearing: 1000·C0/M_B при s0_brg = 1 — сверить с ptk_force.torque).

Отбор (Д-200) — фильтры 2…6 из ответа модели rev19.2; ранжирование — m_ряда, цена, −L10h, ключ.
Параметры SEL в ID не входят.
"""
import math

from egm import duty

TYPES = {"ball": 3.0, "roller": 10.0 / 3.0}
CLEAR = ("CN", "C2", "C3", "C4", "C5")
TOL = ("P0", "P6", "P5", "P4")
SRC = ("cat", "gost", "eq", "est", "mem")
REQ = ("type", "d", "D", "B", "C", "C0", "m", "src")
OPT = ("series", "design", "seal", "clearance", "cl_min", "cl_max", "tol", "n_ref", "n_lim",
       "Cu", "da", "price", "price_date", "supplier", "est", "m_est", "fit_k", "note")
MASS_K = {"ball": 0.66, "roller": 0.87}      # m / сплошное кольцо D×d×B (оценка OQ-73)
CC0 = {"ball": (0.85, 2.2), "roller": (0.6, 1.4)}
RHO = 7.85e-6                                # кг/мм³
SEL = {"rim_brg_b_k": 0.6, "brg_thin_k": 0.12, "brg_cl_k": 0.5}   # Д-200: в ID не входят


def est_fields(b):
    """Поля, значения которых — оценка/по памяти: новое `est: [m]` + старое `m_est: true`."""
    e = set(b.get("est") or ())
    if b.get("m_est"):
        e.add("m")
    return e


def m_est(b):
    """Оценка массы по геометрии (OQ-73): m = k·ρ·π/4·(D² − d²)·B, кг."""
    return MASS_K.get(b.get("type"), 0.7) * RHO * math.pi / 4 * (b["D"] ** 2 - b["d"] ** 2) * b["B"]


def thin(b, k=SEL["brg_thin_k"]):
    """Тонкостенный: (D − d)/(2D) < brg_thin_k (OQ-75)."""
    return (b["D"] - b["d"]) / (2 * b["D"]) < k


def validate(bears, used=()):
    """-> (errors, warnings). Ошибки валят прогон; предупреждения идут в отчёт."""
    err, warn = [], []
    for k, b in bears.items():
        if k.startswith("_"):
            continue
        w = f"bearings.{k}"
        miss = [f for f in REQ if b.get(f) in (None, "")]
        bad = sorted(set(b) - set(REQ) - set(OPT))
        if miss:
            err.append(f"{w}: нет {miss}")
        if bad:
            err.append(f"{w}: неизвестные поля {bad}")
        if miss:
            continue
        if b["type"] not in TYPES:
            err.append(f"{w}.type {b['type']!r}: допустимы {list(TYPES)}")
        if not (0 < b["d"] < b["D"]) or b["B"] <= 0:
            err.append(f"{w}: нужно 0 < d < D и B > 0")
        if min(b["C"], b["C0"]) <= 0:
            err.append(f"{w}: C, C0 > 0, кН")
        if not 0.001 <= b["m"] <= 50:
            err.append(f"{w}.m {b['m']}: вне 0.001…50 кг — проверьте единицы (кг)")
        if b["src"] not in SRC:
            err.append(f"{w}.src {b['src']!r}: допустимы {SRC}")
        if b.get("clearance") not in (None, *CLEAR):
            err.append(f"{w}.clearance {b['clearance']!r}: допустимы {CLEAR}")
        if b.get("tol") not in (None, *TOL):
            err.append(f"{w}.tol {b['tol']!r}: допустимы {TOL}")
        badE = sorted(set(b.get("est") or ()) - set(REQ) - set(OPT))
        if badE:
            err.append(f"{w}.est: {badE} — не поля записи")
        if any(x.startswith(w) for x in err):        # запись уже отвергнута — диапазоны не считаем
            continue
        lo, hi = CC0[b["type"]]
        if not lo <= b["C"] / b["C0"] <= hi:
            warn.append(f"{w}: C/C0 = {b['C'] / b['C0']:.2f} вне {lo}…{hi} для {b['type']} — сверить")
        h = (b["D"] - b["d"]) / 2
        if not 0.3 <= b["B"] / h <= 2.0:
            warn.append(f"{w}: B/((D−d)/2) = {b['B'] / h:.2f} вне 0.3…2.0 — сверить")
        e = est_fields(b)
        if "m" not in e and abs(b["m"] / m_est(b) - 1) > 0.30:
            warn.append(f"{w}: m {b['m']} кг против оценки {m_est(b):.3f} (±30 %) — сверить")
        if e & {"C", "C0"} or b["src"] in ("mem", "est"):
            warn.append(f"{w}: C/C0 не проверены (src {b['src']}, est {sorted(e)})")
        if b.get("n_lim") is None:
            warn.append(f"{w}: нет n_lim — скорость не проверяется")
        if thin(b) and b.get("cl_min") is None:
            warn.append(f"{w}: тонкостенный — нет cl_min, в rim не пройдёт отбор (OQ-75)")
    for k in used:
        if k not in bears:
            err.append(f"используемый подшипник {k} отсутствует в каталоге")
        elif bears[k].get("price") in (None, ""):
            warn.append(f"bearings.{k}: используется в ptk_configs, нет price — tie-break по цене "
                        f"не работает (Д-202; OQ-76)")
    return err, warn


def duty_profile(name):
    """limits.duty -> (профиль, duty_rev). Загрузчик и хэш — в egm/duty.py (Д-201)."""
    if not name:
        return None, ""
    prof = duty.load(name)
    return prof, duty.rev(prof)


def c_req(kind, P1, M_t, prof):
    """Требуемая C из условия L10h ≥ L_req_h, кН (фильтр 3 Д-200)."""
    p = TYPES[kind]
    n_avg, t_eq = duty.equiv(prof, kind)
    P_eq = prof["f_d"] * P1 * t_eq * M_t
    return P_eq * (60 * n_avg * prof["L_req_h"] / 1e6) ** (1 / p) / 1000


def life(b, P1, M_ref, prof, rev=""):
    """Ресурс записи каталога — справочно в calc (rev19.3); фильтр отбора — rev20.0."""
    if b.get("type") not in TYPES:
        return {"ok": None, "why": "нет type — ресурс не считается (Д-202)", "duty_rev": rev}
    d = duty.life(prof, b["type"], b["C"], P1, M_ref, M_ref)
    if not math.isfinite(d["L10h"]) or d["P_eq"] <= 0:
        return {"ok": None, "why": "M_ref = 0 — ресурс не считается (Д-202)", "duty_rev": rev,
                "T_eq": round(d["T_eq"], 4), "M_ref": M_ref}
    return {"p": round(TYPES[b["type"]], 4), "T_eq": round(d["T_eq"], 4), "n_avg": round(d["n_cp"], 1),
            "P_eq": round(d["P_eq"], 1), "M_ref": M_ref, "L10h": round(d["L10h"]),
            "L_req_h": d["L_req_h"], "ok": d["ok"], "est": bool(est_fields(b) & {"C", "C0"}),
            "duty_rev": rev or d["duty_rev"]}


def check(b, P1, M_t, lim, prof, l=None, fit=None, sel=None):
    """Д-200, фильтры 2…6 -> список причин отказа (пусто — проходит)."""
    s, out = {**SEL, **(sel or {})}, []
    k_em = prof.get("k_em", 2.0) if prof else 2.0
    need = P1 * M_t * max(lim.s0_peak, lim.s0_em * k_em) / 1000
    if b["C0"] < need - 1e-9:
        out.append(f"статика: C0 {b['C0']:g} < {need:.2f} кН")
    if prof:
        cr = c_req(b["type"], P1, M_t, prof)
        if b["C"] < cr - 1e-9:
            out.append(f"ресурс: C {b['C']:g} < {cr:.2f} кН")
        if b.get("n_lim") is not None and b["n_lim"] < prof["n_in_max"]:
            out.append(f"скорость: n_lim {b['n_lim']:g} < {prof['n_in_max']:g}")
    if l is not None and b["B"] < s["rim_brg_b_k"] * l - 1e-9:
        out.append(f"ширина: B {b['B']:g} < {s['rim_brg_b_k']:g}·l")
    if fit is not None and thin(b, s["brg_thin_k"]):
        cl = b.get("cl_min")
        if cl is None or b.get("clearance") not in ("C3", "C4", "C5"):
            out.append("тонкостенный: нет зазора C3+/cl_min (OQ-75)")
        elif 800 * fit > s["brg_cl_k"] * cl + 1e-9:
            out.append(f"тонкостенный: натяг съедает {800 * fit:.0f} мкм > {s['brg_cl_k']:g}·{cl:g}")
    return out


def rank_key(k, b, m_ecc_kg, m_rim_kg, l10h=0.0):
    """Д-200: масса ряда -> цена -> больший ресурс -> ключ."""
    return (round(b["m"] + m_ecc_kg + m_rim_kg, 4), b.get("price", 1e9), -l10h, k)


def self_test():
    """Схема, валидатор, ресурс и фильтры на записях из ответа модели rev19.2."""
    prof, rev = duty_profile("robot_std")
    assert rev.startswith("robot_std:")
    assert abs(c_req("roller", 5.581, 1100, prof) - 41.99) < 0.05, c_req("roller", 5.581, 1100, prof)
    assert abs(c_req("ball", 5.581, 1100, prof) - 51.43) < 0.05, c_req("ball", 5.581, 1100, prof)
    nu = {"type": "roller", "d": 65, "D": 120, "B": 23, "C": 122, "C0": 118, "m": 1.255,
          "src": "mem", "est": ["C", "C0", "m"], "n_lim": 6700, "price": 6600}
    L = life(nu, 5.581, 1100, prof, rev)
    assert abs(L["L10h"] / 7.0e5 - 1) < 0.01 and L["ok"] and L["est"], L
    from types import SimpleNamespace
    lim = SimpleNamespace(s0_peak=1.5, s0_em=1.0)
    assert check(nu, 5.581, 1100, lim, prof, l=20, fit=0.048) == [], check(nu, 5.581, 1100, lim, prof)
    b619 = {"type": "ball", "d": 95, "D": 120, "B": 13, "C": 19.5, "C0": 20.8, "m": 0.271,
            "src": "mem", "est": ["C", "C0"]}
    why = check(b619, 5.581, 1100, lim, prof, l=24, fit=0.048)
    assert any(w.startswith("ресурс") for w in why), why
    assert any(w.startswith("ширина") for w in why), why
    assert any(w.startswith("тонкостенный") for w in why) and thin(b619) and not thin(nu)
    assert any(w.startswith("статика") for w in check({**nu, "C0": 12.0}, 5.581, 1100, lim, prof))
    assert check({**nu, "n_lim": 1000}, 5.581, 1100, lim, prof)[-1].startswith("скорость")
    assert abs(m_est(nu) - 1.255) < 0.01
    e, w = validate({"NU": nu, "B619": b619, "_x": {}}, used=("NU",))
    assert not e and any("C/C0 не проверены" in x for x in w), (e, w)
    for bad, txt in (({**nu, "m": 1255}, "единицы"), ({**nu, "d": 130}, "d < D"),
                     ({**nu, "type": None}, "нет"), ({**nu, "foo": 1}, "неизвестные"),
                     ({**nu, "clearance": "C9"}, "clearance"), ({**nu, "src": "web"}, "src")):
        assert any(txt in x for x in validate({"X": bad})[0]), txt
    assert any("нет price" in x for x in validate({"NU": {**nu, "price": None}}, used=("NU",))[1])
    assert any("отсутствует" in x for x in validate({}, used=("ZZ",))[0])
    assert not validate({"X": {**nu, "B": 18.025}})[0]        # B > (D−d)/2 — не ошибка
    assert not validate({"X": b619})[0]                        # C0 > C — не ошибка
    a, b = rank_key("A", {**nu, "m": 1.0, "price": 100}, 0.5, 0.6, 1000), rank_key("B", {**nu, "m": 1.2, "price": 100}, 0.5, 0.6, 1000)
    assert a < b
    return True


def check_repo():
    """Валидатор каталога на данных репозитория (п. 4.5): ошибки -> AssertionError."""
    from pathlib import Path as _P
    import yaml
    root = _P(__file__).resolve().parents[1]
    vp = yaml.safe_load((root / "specs" / "vendor_prices.yaml").read_text(encoding="utf-8"))
    rows = yaml.safe_load((root / "specs" / "ptk_configs.yaml").read_text(encoding="utf-8"))
    err, warn = validate(vp.get("bearings") or {},
                         used={r["bearing"] for r in rows if r.get("bearing")})
    print(f"каталог подшипников: ошибок {len(err)}, предупреждений {len(warn)}")
    if err:
        raise AssertionError("; ".join(err[:5]))
    return True
