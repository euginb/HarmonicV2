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
OPT = ("series", "design", "suffix", "seal", "clearance", "cl_min", "cl_max", "tol", "n_ref", "n_lim",
       "Cu", "da", "price", "price_date", "supplier", "est", "m_est", "fit_k", "Lwe",
       "alpha", "e", "Y", "Y0", "note")
MASS_K = {"ball": 0.66, "roller": 0.87}      # m / сплошное кольцо D×d×B (оценка OQ-73)
CC0 = {"ball": (0.85, 2.2), "roller": (0.6, 1.4)}
RHO = 7.85e-6                                # кг/мм³
SEL = {"rim_brg_b_k": 0.6, "brg_thin_k": 0.12, "brg_cl_k": 0.5,   # Д-200: в ID не входят
       "lwe_k": 0.65,        # Д-211: Lwe ролика по умолчанию = lwe_k·B (оценка)
       "ball_sup_k": 0.5}    # Д-211: шарик — обод должен перекрывать ≥ ball_sup_k·B кольца
CODES = ("STAT", "LIFE", "SPEED", "WIDTH", "THIN", "FIT")   # Д-209: коды причин отказа
PLACES = ("rim", "gen", "hub", "in")   # Д-273: .18 / gen=bearing / .09 / .10
AXIAL_OK = frozenset()                 # Д-273: где допускаются tapered|angular (только парой, CP-145) — пока нигде
# ISO 5753-1, радиальный зазор шариковых радиальных однорядных, мкм: (d свыше, d до), класс -> (min, max).
# ПО ПАМЯТИ (таблица SKF) — сверить с каталогом поставщика; выведенный зазор всегда с предупреждением.
ISO_CL_BALL = (
    (10, 18, {"C2": (0, 9), "CN": (3, 18), "C3": (11, 25), "C4": (18, 33), "C5": (25, 45)}),
    (18, 24, {"C2": (0, 10), "CN": (5, 20), "C3": (13, 28), "C4": (20, 36), "C5": (28, 48)}),
    (24, 30, {"C2": (1, 11), "CN": (5, 20), "C3": (13, 28), "C4": (23, 41), "C5": (30, 53)}),
    (30, 40, {"C2": (1, 11), "CN": (6, 20), "C3": (15, 33), "C4": (28, 46), "C5": (40, 64)}),
    (40, 50, {"C2": (1, 11), "CN": (6, 23), "C3": (18, 36), "C4": (30, 51), "C5": (45, 73)}),
    (50, 65, {"C2": (1, 15), "CN": (8, 28), "C3": (23, 43), "C4": (38, 61), "C5": (55, 90)}),
    (65, 80, {"C2": (1, 15), "CN": (10, 30), "C3": (25, 51), "C4": (46, 71), "C5": (65, 105)}),
    (80, 100, {"C2": (1, 18), "CN": (12, 36), "C3": (30, 58), "C4": (53, 84), "C5": (75, 120)}),
    (100, 120, {"C2": (2, 20), "CN": (15, 41), "C3": (36, 66), "C4": (61, 97), "C5": (90, 140)}),
    (120, 140, {"C2": (2, 23), "CN": (18, 48), "C3": (41, 81), "C4": (71, 114), "C5": (105, 160)}),
)


def clear_range(b):
    """Д-211 (R-8a): -> (cl_min, cl_max, src). src: rec — из записи; iso — выведен по ISO 5753-1
    (только ball, по d и классу); '' — неизвестен."""
    if b.get("cl_min") is not None:
        return float(b["cl_min"]), b.get("cl_max"), "rec"
    cls = b.get("clearance")
    if not cls or b.get("type") != "ball":
        return None, None, ""
    if str(b.get("series", "")).startswith("46"):     # Д-229: таблица ISO — только радиальные
        return None, None, ""                        # шариковые; 46000 — радиально-упорные
    for lo, hi, t in ISO_CL_BALL:
        if lo < float(b["d"]) <= hi and cls in t:
            return float(t[cls][0]), float(t[cls][1]), "iso"
    return None, None, ""


def _w(code, txt, need=None, have=None, unit=""):
    """Д-209: причина отказа — машинный код + текст для заказчика."""
    r = lambda x: None if x is None else round(float(x), 3)
    return {"code": code, "need": r(need), "have": r(have), "unit": unit, "txt": txt}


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


def axial_induced(b):
    """Д-238/Д-249: осевая сила от радиальной — только по design (tapered | angular).
    Серия неоднозначна (ГОСТ 8328 «32209» — цилиндрический, ISO 32209 — конический; ГОСТ
    «7000113» — радиальный шариковый), поэтому она только подсказка: axial_hint -> валидатор."""
    return str(b.get("design") or "").lower() in ("tapered", "angular")


def axial_hint(b):
    """Д-249: серия похожа на коническую/радиально-упорную, а design не задан — уточнить."""
    if b.get("design"):
        return False
    s = str(b.get("series") or "")
    if b.get("type") == "roller":
        return s[:2] in ("30", "31", "32", "33") or s.startswith("7")
    return s.startswith(("36", "46", "66", "70", "72", "73"))


def allowed(b, place, ok=AXIAL_OK):
    """Д-273: tapered|angular — только в местах ok (парная установка с расчётом X/Y)."""
    assert place in PLACES, place
    return not axial_induced(b) or place in ok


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
        cl, _, src = clear_range(b)
        if src == "iso":
            warn.append(f"{w}: зазор {b['clearance']} выведен по ISO 5753-1 (min {cl:g} мкм) — "
                        f"сверить с каталогом (Д-211)")
        if thin(b) and cl is None:
            warn.append(f"{w}: тонкостенный — нет cl_min/clearance, в rim не пройдёт отбор (OQ-75)")
        if b.get("fit_k") is not None and not 0.0001 <= float(b["fit_k"]) <= 0.0008:
            warn.append(f"{w}.fit_k {b['fit_k']}: вне 0.0001…0.0008 (натяг = fit_k·D) — проверьте")
        if b["type"] == "roller" and b.get("Lwe") is None:
            warn.append(f"{w}: нет Lwe — берётся {SEL['lwe_k']:g}·B (оценка, Д-211)")
        if axial_induced(b):
            warn.append(f"{w}: конический/радиально-упорный — справочно, автоматический выбор "
                        f"запрещён в {list(PLACES)} (Д-238, Д-273; пара — CP-145)")
            no_xy = [f for f in ("e", "Y", "Y0") if b.get(f) is None]
            if no_xy:
                warn.append(f"{w}: нет {no_xy} — нужны для расчёта пары (OQ-78)")
        elif axial_hint(b):
            warn.append(f"{w}: серия {b.get('series')} похожа на коническую/радиально-упорную — "
                        f"задайте design (radial | tapered | angular), Д-249")
        if b["type"] == "roller" and not b.get("design"):
            warn.append(f"{w}: у роликового нет design — тип не подтверждён (Д-249)")
    for k in used:
        if k not in bears:
            err.append(f"используемый подшипник {k} отсутствует в каталоге")
        elif axial_induced(bears[k]):
            err.append(f"bearings.{k}: конический/радиально-упорный в ptk_configs — "
                       f"не допускается без парной установки (Д-273)")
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
    """Д-200, фильтры 2…6 -> список причин [{code, need, have, unit, txt}] (пусто — проходит).
    M_t — целевой момент строки (Д-209), не ёмкость кандидата. fit — натяг, мм."""
    s, out = {**SEL, **(sel or {})}, []
    k_em = prof.get("k_em", 2.0) if prof else 2.0
    need = P1 * M_t * max(lim.s0_peak, lim.s0_em * k_em) / 1000
    if b["C0"] < need - 1e-9:
        out.append(_w("STAT", f"статика: C0 {b['C0']:.1f} < {need:.2f} кН", need, b["C0"], "кН"))
    if prof:
        cr = c_req(b["type"], P1, M_t, prof)
        if b["C"] < cr - 1e-9:
            out.append(_w("LIFE", f"ресурс: C {b['C']:.1f} < {cr:.2f} кН", cr, b["C"], "кН"))
        if b.get("n_lim") is not None and b["n_lim"] < prof["n_in_max"]:
            out.append(_w("SPEED", f"скорость: n_lim {b['n_lim']:g} < {prof['n_in_max']:g}",
                          prof["n_in_max"], b["n_lim"], "об/мин"))
    if l is not None and b["B"] < s["rim_brg_b_k"] * l - 1e-9:
        out.append(_w("WIDTH", f"ширина: B {b['B']:g} < {s['rim_brg_b_k']:g}·l",
                      s["rim_brg_b_k"] * l, b["B"], "мм"))
    if l is not None and b["type"] == "ball" and l < s["ball_sup_k"] * b["B"] - 1e-9:   # Д-211
        out.append(_w("WIDTH", f"шарик: опора обода l {l:g} < {s['ball_sup_k']:g}·B {b['B']:g}",
                      s["ball_sup_k"] * b["B"], l, "мм"))
    if fit is not None and thin(b, s["brg_thin_k"]):
        cl = clear_range(b)[0]
        if cl is None or b.get("clearance") not in ("C3", "C4", "C5"):
            out.append(_w("THIN", "тонкостенный: нет зазора C3+/cl_min (OQ-75)"))
        elif 800 * fit > s["brg_cl_k"] * cl + 1e-9:
            out.append(_w("FIT", f"натяг съедает {800 * fit:.1f} мкм > {s['brg_cl_k']:g}·{cl:g}",
                          s["brg_cl_k"] * cl, 800 * fit, "мкм"))
    return out


def rank_key(k, b, m_ecc_kg, m_rim_kg, l10h=0.0):
    """Д-200: масса ряда -> цена -> больший ресурс -> ключ."""
    return (round(b["m"] + m_ecc_kg + m_rim_kg, 4), b.get("price") or 1e9, -l10h, k)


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
    codes = lambda ws: {w["code"] for w in ws}
    why = check(b619, 5.581, 1100, lim, prof, l=24, fit=0.048)
    assert {"LIFE", "WIDTH", "THIN"} <= codes(why) and thin(b619) and not thin(nu), why
    assert all(set(w) == {"code", "need", "have", "unit", "txt"} for w in why)
    assert "STAT" in codes(check({**nu, "C0": 12.0}, 5.581, 1100, lim, prof))
    assert "SPEED" in codes(check({**nu, "n_lim": 1000}, 5.581, 1100, lim, prof))
    assert "WIDTH" in codes(check(b619, 5.581, 1100, lim, prof, l=6))          # шарик: 6 < 0.5·13
    # Д-211 (R-8a): зазор по ISO 5753-1, натяг против зазора
    assert clear_range({**b619, "clearance": "C3"}) == (30.0, 58.0, "iso")
    assert clear_range({**b619, "clearance": "C4", "cl_min": 60})[0] == 60.0
    c4 = {**b619, "clearance": "C4"}
    assert "FIT" in codes(check(c4, 5.581, 1100, lim, prof, l=24, fit=0.048))  # 38.4 > 0.5·53
    assert not {"FIT", "THIN"} & codes(check(c4, 5.581, 1100, lim, prof, l=24, fit=0.024))
    assert rank_key("B", {"m": 1.0, "price": 10}, 0, 0) < rank_key("A", {"m": 1.0, "price": None}, 0, 0)
    assert abs(m_est(nu) - 1.255) < 0.01
    assert axial_induced({"type": "roller", "series": "302", "design": "tapered"})   # Д-238/Д-249
    assert axial_induced({"type": "ball", "series": "60", "design": "angular"})
    assert not axial_induced({"type": "roller", "series": "32"})                      # ГОСТ 8328
    assert axial_hint({"type": "roller", "series": "32"}) and axial_hint({"type": "ball", "series": "46"})
    assert not axial_hint({"type": "ball", "series": "160"}) and not axial_hint(nu)
    assert not axial_hint({"type": "roller", "series": "32", "design": "radial"})
    tp = {"type": "roller", "design": "tapered"}
    assert not allowed(tp, "hub") and not allowed(tp, "rim") and allowed({"design": "radial"}, "in")
    assert allowed(tp, "hub", ok={"hub"})                                       # Д-273
    tw = {"X": {**nu, "design": "tapered"}}
    assert any("Д-273" in x for x in validate(tw)[1]), validate(tw)[1]
    assert any("Д-273" in x for x in validate(tw, used=("X",))[0]), validate(tw, used=("X",))[0]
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
