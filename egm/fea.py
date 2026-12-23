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
ST_PART = "проверено частично"   # Д-254/255: старая mono-дека B32 — паритет кольца, mono не проверен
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
    GLOSS[f"fea.{_code}.status"] = ("проверено | проверено частично (старая дека B32: паритет кольца, "
                                    "mono не проверен) | калибровано | экстраполяция | не проверено "
                                    "(Д-155, Д-254, Д-255)")
    GLOSS[f"fea.{_code}.run"] = "прогоны fea/<ID>/<Р>, давшие метку; null — нет"
    GLOSS[f"fea.{_code}.C"] = "поправка C = МКЭ/формула по величинам постановки; null — нет"
    GLOSS[f"fea.{_code}.key"] = "hash ключа (ограничитель, постановка); null — постановки нет"
    GLOSS[f"fea.{_code}.applied"] = "C применена (limits.fea_apply и статус проверено|калибровано)"
GLOSS["fea.M_ov.C.w1"] = "C прогиба венца на 1 Н·м"
GLOSS["fea.M_ov.C.s1"] = "C напряжения венца на 1 Н·м"
GLOSS["fea_c_dead"] = "CP-139 (Д-254), Д-266: мёртвая зона C > 1 (МКЭ податливее формулы) — поправка при C − 1 > fea_c_dead"
GLOSS["fea_c_dead_lo"] = "Д-266: мёртвая зона C < 1 (поправка поднимает M) — применять только при 1 − C > fea_c_dead_lo"


def _g(r, k):
    return r[k] if isinstance(r, dict) else getattr(r, k)


def _hash(form, params):
    raw = json.dumps({"form": form, "rev": FEA_REV, "p": params}, sort_keys=True,
                     ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha1(raw.encode("ascii")).hexdigest()[:10]


def ring_key(r, lim, mode=None, tw=None, te=None):
    """M_ov/1: ключ овализации венца .01 по записи (PtkResult или строка ptk_configs).

    Д-261: у mono в cat входит tw — кручение оболочки эталона (1 — rows_w с T_m, Д-259; 0 — калькулятор
    до решения З). Хэш (params) от tw не зависит."""
    ro = _g(r, "ring_ov")
    t, b, Rc = float(ro["t"]), float(ro["b"]), float(ro["Rc"])
    mode = str(mode or ro.get("mode") or lim.ring_ov_mode)
    depth = (float(_g(r, "d_root")) - float(_g(r, "d_tip"))) / 2
    params = {"n": int(_g(r, "n")), "z": int(_g(r, "z")), "a_w": round(float(_g(r, "a_w")), 3),
              "R_sum": round(float(_g(r, "R_sum")), 3), "d_root": round(float(_g(r, "d_root")), 2),
              "t": round(t, 3), "b": round(b, 3), "mode": mode, "rows": int(lim.rows),
              "phases": [round(float(p), 3) for p in lim.row_phases]
              if mode in ("pack", "mono") else [],     # Д-240: mono зависит от фаз рядов
              "N": int(ro.get("teeth") or 0) if mode == "mono" else None}   # зубья — CP-136
    if mode == "mono":            # Д-244: длина оболочки (pitch от hb) и зуб — в ключ; free/pack не трогаем
        pz = (float(_g(r, "width")) - (lim.rows + 1) * lim.row_gap) / lim.rows
        params.update(pitch=round(pz, 3), row_gap=round(float(lim.row_gap), 3),
                      z_h=round(float(getattr(lim, "ring_z_h", 0.0) or 0.0), 3))
    coords = {"t_Rc": round(t / Rc, 5), "b_Rc": round(b / Rc, 5), "n": int(_g(r, "n")),
              "depth_t": round(depth / t, 5) if t else 0.0}
    if mode == "mono":
        coords["L_Rc"] = round((lim.rows * params["pitch"] + (lim.rows + 1) * lim.row_gap) / Rc, 4)
    cat = {"mode": mode, "N": params["N"]}
    if mode == "mono":            # Д-261: C mono — относительно эталона с кручением tw; калькулятор — lim.ring_twist
        cat["tw"] = float(getattr(lim, "ring_twist", 0.0) if tw is None else tw)
        cat["te"] = float(getattr(lim, "ring_tw_edge", 0.0) if te is None else te)   # Д-263: Сен-Венан в T_m
    return {"limiter": "M_ov", "form": "M_ov/1", "params": params, "coords": coords,
            "cat": cat, "hash": _hash("M_ov/1", params)}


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
    # Д-185: C собирается по тем величинам, что есть в постановке (дека без *EL FILE S даёт
    # только w1); s1 тогда не входит ни в formula, ни в results, apply_ring берёт 1.0.
    if d["kind"] in ("K", "C") and not (d["formula"] or {}):
        err.append("formula пуста — нечего сверять")
    for q in qty:
        f = (d["formula"] or {}).get(q)
        if f is None:
            continue
        m = (d["results"] or {}).get(q)
        if m is None:
            err.append(f"нет {q} в results (в formula есть)")
            continue
        c = (d.get("C") or {}).get(q)
        if c is None or abs(c - m / f) > 1e-3 * max(1.0, abs(m / f)):
            err.append(f"C.{q} = {c} не равно results/formula = {m / f:.4f}")
        if d["kind"] == "K" and d["status"] == "accepted" and abs(m / f - 1) > K_TOL:
            err.append(f"K: {q} МКЭ/формула = {m / f:.4f} вне ±{K_TOL:.0%} — ошибка в коде (Д-155)")
    return err


def _uniq_key(x):
    return (x["form"], x["hash"], json.dumps(x.get("cat") or {}, sort_keys=True))


def _uniq(use):
    """Д-266: один прогон на (форма, hash, категория) — дубль геометрии у двух ID не удваивает вклад."""
    d = {}
    for x in sorted(use, key=lambda z: z["run"]):
        d.setdefault(_uniq_key(x), x)
    return list(d.values())


def calib_rev(runs):
    use = sorted([x["form"], x["hash"], json.dumps(x["C"], sort_keys=True)]
                 for x in _uniq([x for x in runs if x["usable"]]))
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
        cat = d["key"].get("cat") or {}
        mode = cat.get("mode") or (d["key"].get("params") or {}).get("mode") or "free"
        if mode == "mono" and "tw" not in cat:      # Д-261: прогоны до Д-261 — tw эталона по bc
            cat = {**cat, "tw": float(d.get("rows_w_twist",
                                             1.0 if d.get("bc") == "harm" else 0.0))}
        if mode == "mono" and "te" not in cat:   # Д-263: прогоны до Д-263 — эталон без поправки Сен-Венана
            cat = {**cat, "te": float(d.get("te", d.get("rows_w_edge", 0.0)))}
        part = (d["kind"] == "C" and d["status"] == "accepted" and in_c and mode == "mono"
                and bool(d.get("partial", False)))    # Д-255: без поля — полная сверка rows (не partial)
        why = ("" if in_c or d["kind"] != "C"
               else f"C вне [{C_MIN}, {C_MAX}] — модель неверна, не калибровать")
        if part:
            why = ("mono: старая дека B32 — паритет кольца (частичная проверка, Д-254/255), mono "
                   "не проверен; калибровка после rows_w (Д-249, модуль tools/fea_rows.py)")
        if mode == "mono" and d.get("bc") == "clamp":                      # Д-257
            why = "mono: ГУ зубьев clamp (u_z = 0) ≠ эталон pin — справочно (Д-257, OQ-79)"
        elif mode == "mono" and d.get("bc") == "pin":                      # Д-259
            why = "mono: pin точечный (податливость узловых связей зубьев) — справочно (Д-259)"
        elif mode == "mono" and d["kind"] == "C" and not in_c:             # Д-258
            why = (f"mono: ГУ pin (Д-257), паритет не пройден: C вне [{C_MIN}, {C_MAX}]"
                   " — не калибровать (Д-258)")
        runs.append({"run": d["run"], "path": p.parent.relative_to(base).as_posix(),
                     "kind": d["kind"], "form": d["form"], "config": d["config"], "mode": mode,
                     "hash": d["key"]["hash"], "coords": d["key"].get("coords") or {},
                     "cat": cat, "C": c, "status": d["status"], "bc": d.get("bc"),
                     "usable": (d["kind"] == "C" and d["status"] == "accepted" and in_c and not part
                                and not (mode == "mono" and d.get("bc") in ("pin", "clamp"))),
                     "partial": part, "why": why})
    canon = {}
    for x in runs:                       # Д-266: дубль геометрии (один hash у двух ID) — same_as
        if x["usable"]:
            k = _uniq_key(x)
            if k in canon:
                x["same_as"] = canon[k]
            else:
                canon[k] = x["run"]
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
    use = _uniq(use)                     # Д-266: дубль геометрии — одна точка на hash (IDW)
    hit = [x for x in use if x["hash"] == key["hash"]]
    if hit:
        return {**out, "status": ST_OK, "run": hit[-1]["run"], "C": dict(hit[-1]["C"])}
    part = [x for x in reg["runs"] if x.get("partial") and x["form"] == key["form"]
            and x["cat"] == key["cat"] and x["hash"] == key["hash"]]
    if part:      # Д-254/255: старая mono-дека B32 — паритет кольца пройден, C не калибрует
        return {**out, "status": ST_PART, "run": part[-1]["run"]}
    alt = [x for x in reg["runs"] if x["usable"] and x["form"] == key["form"]
           and x["hash"] == key["hash"]]
    if alt:       # Д-261: та же геометрия, другая категория (mono: tw эталона ≠ ring_twist) — C не переносится
        return {**out, "status": ST_EXT, "run": alt[-1]["run"]}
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
    dead = float(getattr(lim, "fea_c_dead", 0.005) or 0.0)        # Д-266: C > 1 — поправка снижает M
    dead_lo = float(getattr(lim, "fea_c_dead_lo", 0.02) or 0.0)   # Д-266: C < 1 — поправка поднимает M
    C = {q: v for q, v in (st["C"] or {}).items()
         if v - 1.0 > dead or 1.0 - v > dead_lo}
    if getattr(lim, "fea_apply", False) and st["status"] in (ST_OK, ST_CAL) and C:
        ro, st["applied"] = apply_ring(ro, C), True
    return ro, st


MARK = {ST_OK: "[✓w]", ST_PART: "[✓m4]", ST_CAL: "[≈]", ST_EXT: "[⚠]", ST_NO: "[н/п]"}   # Д-254
# Д-255: [✓m4] — только для старых mono-дек B32 (паритет кольца; mono не проверен); новая объёмная
# дека K-mono даёт basis rows и после приёмки — ST_OK [✓w] (полная сверка, partial не ставится)


def mark(r):
    """Суффикс метки у M в SPEC-10 по fea[код M_by]; без постановки — «не проверено»."""
    code = LIMITERS.get(str(_g(r, "M_by")), (None, None))[0]
    if not code:
        return ""
    d = (_g(r, "fea") or {}).get(code) or {}
    return " " + MARK.get(d.get("status"), MARK[ST_NO])


def mark_code(r, code):
    """Метка предела по коду (M_sep, M_ov, …) независимо от M_by строки."""
    d = (_g(r, "fea") or {}).get(code) or {}
    return " " + MARK.get(d.get("status"), MARK[ST_NO])


def ring_pos(r):
    """Пометка позиции о проверке по венцу (Д-265, Д-266): метка постановки M_ov у каждой позиции
    (проверено [✓w], калибровано [≈], экстраполяция [⚠], не проверено [н/п]); «◄ ограничивает» —
    если венец задаёт M (M_by = «венец (овализация)»), независимо от статуса (Д-266: «[н/п] ◄» —
    сигнал З); у M_s-строк (ring_ov.by = прочность, проверено) — «(s1 консерв.)»: МКЭ проверил w,
    M_ov задан M_s (Д-263)."""
    d = (_g(r, "fea") or {}).get("M_ov") or {}
    st = d.get("status")
    m = MARK.get(st, MARK[ST_NO]).strip()
    if st == ST_OK and str((_g(r, "ring_ov") or {}).get("by")) == "прочность":
        m += " (s1 консерв.)"
    if str(_g(r, "M_by") or "") == "венец (овализация)":
        m += " ◄ ограничивает"
    return m


def ov_cell(r):
    """Ячейка «ограничение M по венцу»: M_ov, Н·м + метка МКЭ; у M_s-строк (ring_ov.by —
    прочность) пометка Д-263: C.s1 не вводили, s1_h_tw консервативен (МКЭ ≤ эталон, 30/30)."""
    ro = _g(r, "ring_ov") or {}
    v = ro.get("M_ov")
    s = (f"{float(v):g}" if v else "—") + mark_code(r, "M_ov")
    return s + (" (s1 консервативно)" if str(ro.get("by")) == "прочность" else "")


def cells(r):
    """Пара ячеек для SPEC-10: (M_sep — огр. сепаратора, M_ov — огр. венца)."""
    return (mark_code(r, "M_sep").strip() or "—", ov_cell(r))


def marks(cand, have=None):
    """Метка у каждого предела из cand [(M, метка M_by)]; без постановки — «не проверено»."""
    out = {}
    for _, lbl in cand:
        code = LIMITERS.get(lbl, (lbl, None))[0]
        out[code] = (have or {}).get(code) or status(None, None)
    return out


def _mono_block(r):
    """Д-250: ошибки строки, блокирующие деку K-mono (только нереализуемые).

    «M_req … не достигнут» не блокирует: верхний предел M_req завышен намеренно —
    по нему виден конструкционный предел (потолки M_win, M_ov, M_зуб и т. д.)."""
    err = r.get("errors") if isinstance(r, dict) else getattr(r, "errors", None)
    return [e for e in (err or []) if not str(e).startswith("M_req")]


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
    # CP-139 1b (Д-171): u1 — как в калькуляторе (k_m, ν = limits.nu); uk — ν = 0, как K-дека;
    # u0 — тонкая теория (паритет нагрузки в fea_inp.check)
    t_, Rc_ = float(ro["t"]), float(ro["Rc"])
    al, ks = ptk_force.ring_thick(t_, Rc_, lim)
    _, ks0 = ptk_force.ring_thick(t_, Rc_, lim, nu=0.0)
    pitch = (float(_g(r, "width")) - (lim.rows + 1) * lim.row_gap) / lim.rows
    shell = None                                       # CP-136c (Д-240): K-mono — оболочка как ring_ov
    if mode == "mono":
        shell = (round(t_, 6), round(Rc_, 6), float(ro["b"]), round(pitch, 6), lim.row_gap,
                 int(ro.get("teeth") or lim.ring_teeth))
    u1 = ptk_force.ring_unit(n, z, a, R, lim.rows, lim.row_phases, mode, lim.ring_harm, al, ks,
                             shell)
    uk = ptk_force.ring_unit(n, z, a, R, lim.rows, lim.row_phases, mode, lim.ring_harm, al, ks0,
                             shell)
    u0 = ptk_force.ring_unit(n, z, a, R, lim.rows, lim.row_phases, mode, lim.ring_harm,
                             shell=shell)
    tw_f = float(getattr(lim, "ring_twist_fea", 1.0))                      # Д-261
    te_f = float(getattr(lim, "ring_tw_edge_fea", 0.63))                     # Д-263
    ut = (ptk_force.ring_unit(n, z, a, R, lim.rows, lim.row_phases, mode, lim.ring_harm, al, ks0,
                              shell, tw=tw_f, nu=0.0, te=te_f) if mode == "mono" else None)
    rows = [{"row": i + 1, "phase": float(p),
             "z_c": round(lim.row_gap * (i + 1) + pitch * (i + 0.5), 3)}
            for i, p in enumerate(lim.row_phases)]
    act = rows if mode in ("pack", "mono") else rows[:1]   # Д-240: K-mono — силы всех рядов
    if mode == "mono" and _mono_block(r):        # Д-250: «M_req не достигнут» деку не блокирует
        raise ValueError(f"{_g(r, 'id')}: строка с нереализуемыми ошибками — дека K-mono "
                         f"не выгружается (Д-250): {_mono_block(r)[0]}")
    wk = Rc_ ** 3 / (lim.E_mod * float(ro["b"]) * t_ ** 3 / 12)      # мм на 1 Н·м / безразм.
    cases = []
    for j in sorted({u1["j_W"], u1["j_M"]}):
        k, loads = ptk_force.ring_loads(n, z, a, R, lim.rows, j)
        bodies, fx, fy, tq = [], 0.0, 0.0, 0.0
        h = dict.fromkeys(("A_r0", "A_r1", "B_r1", "A_t0", "A_t1", "B_t1"), 0.0)
        for rw in act:
            for p, fr, ft in loads:
                q = (p + math.radians(rw["phase"])) % (2 * math.pi)
                Fr, Ft, c, s = k * fr, k * ft, math.cos(q), math.sin(q)
                bodies.append({"row": rw["row"], "z_c": rw["z_c"], "phi": round(math.degrees(q), 9),   # Д-254: 4 знаков мало для u = 63 (180/63 = 2.857142857…°)
                               "F_r": round(Fr, 6), "F_t": round(Ft, 6)})
                fx, fy, tq = fx + Fr * c - Ft * s, fy + Fr * s + Ft * c, tq + Ft
                h["A_r0"] += Fr / (2 * math.pi)
                h["A_r1"] += Fr * c / math.pi
                h["B_r1"] += Fr * s / math.pi
                h["A_t0"] += Ft / (2 * math.pi)
                h["A_t1"] += Ft * c / math.pi
                h["B_t1"] += Ft * s / math.pi
        case = {"j": j, "tags": [t for t in ("j_W", "j_M") if u1[t] == j],
                "F_x": round(fx, 6), "F_y": round(fy, 6), "sum_F_t": round(tq, 6),
                "harm": {kk: round(v, 6) for kk, v in h.items()}, "bodies": bodies}
        if mode == "mono":            # Д-249: эталон по рядам, ν = 0 (как дека), средний по полосе
            bw = float(ro["b"])
            tw = tw_f                                                          # Д-259/261
            case["rows_w"] = [
                {"row": q["row"], "z0": round(rows[q["row"] - 1]["z_c"] - bw / 2, 3),
                 "z1": round(rows[q["row"] - 1]["z_c"] + bw / 2, 3), "m": q["m"],
                 "a": [float(f"{wk * c:.6e}") for c in q["C"]],
                 "b": [float(f"{wk * s:.6e}") for s in q["S"]]}
                for q in ptk_force.ring_rows(n, z, a, R, lim.rows, lim.row_phases, j,
                                             lim.ring_harm, al, ks0, shell, tw=tw, nu=0.0, te=te_f)]
            case["rows_w_twist"] = tw                                          # Д-259
            case["rows_w_edge"] = te_f                                         # Д-263
            case["rows_w_note"] = ("u_r МКЭ усреднять по z в [z0, z1] каждого ряда; "
                                   "w = Σ a cos mθ + b sin mθ, мм на 1 Н·м; приёмка C по Д-185; "
                                   "Д-259: эталон с кручением оболочки (T_m)")
        cases.append(case)
    return {"form": "M_ov/1", "config": _g(r, "id"),
            "key": ring_key(r, lim, mode, tw=tw_f if mode == "mono" else None,
                            te=te_f if mode == "mono" else None),
            "unit": "Н на 1 Н·м; мм; МПа", "E": lim.E_mod, "mode": mode,
            "ring": {k: ro[k] for k in ("Rc", "t", "b", "I")}, "rows": rows,
            "formula": _ring_formula(ro, u1, n, mode, lim, uk, u0, ut),
            "cases": cases}


def _ring_formula(ro, u1, n, mode, lim, uk=None, u0=None, ut=None):
    """Эталон K для mode экспорта (Д-160 ред. rev16.6), а не для mode записи ptk_configs.

    Формулы — `ptk.ring_ov`: w1 — прогиб (общий для рядов пакета), s1 — одно кольцо b × t
    (нужно только для C). M1 — момент в сечении балки K-модели: free — одно кольцо,
    pack — балка I·rows (`ring_unit` делит Mb на rows — умножаем обратно).
    CP-139 1b (Д-171): w1 — как калькулятор (k_m, ν = limits.nu); w1_k — ν = 0 (K-дека: в
    result.yaml K formula.w1 := w1_k); w1_thin — без k_m (паритет нагрузки fea_inp.check).
    M1, s1 от k_m не зависят."""
    t, b, Rc = float(ro["t"]), float(ro["b"]), float(ro["Rc"])
    I, A, Ws = b * t ** 3 / 12, b * t, b * t ** 2 / 6
    k = int(lim.rows) if mode == "pack" else 1
    wf = lambda u: Rc ** 3 * u["W"] / (lim.E_mod * I)
    w1 = wf(u1)
    s1 = Rc * (u1["Mb"] + 2 * math.pi * u1["F"] / (12 * n)) / Ws + u1["N"] / A
    s1_h = Rc * u1["Mb"] / Ws + u1["N"] / A            # Д-257: гармоническая часть s1 (для МКЭ)
    res = {"w1": w1, "s1": s1, "s1_h": s1_h, "W": u1["W"], "Mb": u1["Mb"],
           "M1": Rc * u1["Mb"] * k, "M1_ring": Rc * u1["Mb"], "beam_k": k,
           "w1_k": wf(uk or u1), "w1_thin": wf(u0 or u1),
           "kappa": float(getattr(lim, "ring_kappa", 0.0) or 0.0)}
    if ut is not None:     # Д-261: эталон с кручением (как rows_w, ν = 0) — для s1_info K-mono
        res["s1_h_tw"] = Rc * ut["Mb"] / Ws + ut["N"] / A
        res["w1_tw"] = wf(ut)
    return res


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
    # Д-249: ring_rows_check — восстановление прогиба по рядам == ring_unit W (A631DB)
    _e = ptk_force.ring_rows_check(32, 33, 1.4, 83.55, 4, (0.0, 90.0, 180.0, 270.0), 12, 0.0, 0.0,
                                  (9.55, 93.225, 20.0, 28.0, 1.0, 8))
    assert _e <= 1e-9, _e
    # Д-250: «M_req не достигнут» деку K-mono не блокирует, нереализуемые ошибки — блокируют
    assert _mono_block({**r, "errors": ["M_req 1000 Н·м не достигнут: наибольший M 890.5 (сепаратор)"]}) == []
    assert len(_mono_block({**r, "errors": ["D 221 > 203: тела Dш 6 не вмещаются", "M_req 400 Н·м не достигнут"]})) == 1
    assert _mono_block(r) == []
    with tempfile.TemporaryDirectory() as tmp:
        def put(name, key, C, kind="C", st="accepted", partial=False):
            d = {"run": name, "kind": kind, "form": "M_ov/1", "config": r["id"],
                 "geom_sha": "f8de311", "key": key, "results": {q: 2.0 * v for q, v in C.items()},
                 "formula": {q: 2.0 for q in C}, "C": C, "status": st}
            if partial:                                # Д-254: старая дека B32 — partial в result.yaml
                d["partial"] = True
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
        # Д-254: mono — частичная проверка (ST_PART), в калибровку не входит
        kmn = ring_key(r, lim, "mono")
        assert kmn["cat"]["mode"] == "mono"
        assert kmn["cat"]["tw"] == 0.0 and "tw" not in k0["cat"]   # Д-261: tw только у mono
        kmn1 = ring_key(r, lim, "mono", tw=1.0)
        assert kmn1["hash"] == kmn["hash"] and kmn1["cat"]["tw"] == 1.0   # хэш от tw не зависит
        put("M1-a", kmn, {"w1": 0.99}, partial=True)      # Д-254: старая дека B32 — частичная проверка
        reg2 = build_registry(tmp)
        sp = status(kmn, reg2)
        assert sp["status"] == ST_PART and sp["run"].endswith("M1-a") and sp["C"] is None, sp
        m1 = [x for x in reg2["runs"] if x["run"].endswith("M1-a")][0]
        assert m1["partial"] and not m1["usable"] and "частичная" in m1["why"], m1
        # Д-255: mono без partial (basis rows, объёмная дека fea_rows) — полная сверка, usable
        put("M2-a", kmn, {"w1": 0.97})
        reg3 = build_registry(tmp)
        s3 = status(kmn, reg3)
        assert s3["status"] == ST_OK and s3["C"]["w1"] == 0.97, s3
        assert status(kmn1, reg3)["status"] == ST_EXT          # Д-261: tw эталона ≠ tw ключа — C не переносится
        put("M4-harm", {**kmn, "cat": {"mode": "mono", "N": kmn["cat"]["N"]}}, {"w1": 0.99})  # до Д-261, без tw
        p4 = Path(tmp) / r["id"] / "M4-harm" / "result.yaml"
        d4 = yaml.safe_load(p4.read_text(encoding="utf-8")); d4["bc"] = "harm"
        p4.write_text(yaml.safe_dump(d4, allow_unicode=True), encoding="utf-8")
        reg4 = build_registry(tmp)
        x4 = [x for x in reg4["runs"] if x["run"].endswith("M4-harm")][0]
        assert x4["cat"]["tw"] == 1.0 and x4["usable"], x4     # Д-261: tw унаследован по bc = harm
        assert status(kmn1, reg4)["status"] == ST_OK
        m2 = [x for x in reg3["runs"] if x["run"].endswith("M2-a")][0]
        assert m2["usable"] and not m2["partial"], m2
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
    # Д-266: несимметричная мёртвая зона C: C > 1 — при C − 1 > 0.005, C < 1 — только при 1 − C > 0.02
    _ks = ring_key(r, lim)
    _mk = lambda c: {"runs": [{"run": "T-d", "form": _ks["form"], "cat": _ks["cat"],
                               "hash": _ks["hash"], "C": {"w1": c}, "usable": True,
                               "status": "accepted"}]}
    lim.fea_apply = True
    for _c, _exp in ((1.01, True), (0.99, False), (0.97, True)):
        _o2, _st2 = ring_status(r, lim, _mk(_c))
        assert _st2["applied"] is _exp and (_o2["M_w"] != ro["M_w"]) is _exp, (_c, _st2)
    lim.fea_apply = False
    # Д-266: ring_pos — метка у всех, «◄ ограничивает» независимо от статуса, «(s1 консерв.)» у M_s
    _rp = lambda stt, by, mb="сепаратор": {"fea": {"M_ov": {"status": stt}},
                                           "ring_ov": {"by": by}, "M_by": mb}
    assert ring_pos(_rp(ST_OK, "жёсткость")) == "[✓w]"
    assert ring_pos(_rp(ST_OK, "прочность")) == "[✓w] (s1 консерв.)"
    assert ring_pos(_rp(ST_NO, "жёсткость", "венец (овализация)")) == "[н/п] ◄ ограничивает"
    assert ring_pos(_rp(ST_OK, "жёсткость", "венец (овализация)")) == "[✓w] ◄ ограничивает"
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
    # CP-139 1b (Д-171): без ring_kappa — тонкая теория (фикстура записи выше — до 1b)
    assert L["formula"]["w1_thin"] == L["formula"]["w1"] == L["formula"]["w1_k"]
    lk = NS(**{**vars(lim), "ring_kappa": 1.0, "nu": 0.3})
    Lk, Pk = ring_load(r, lk), ring_load(r, lk, "pack")
    f, fp = Lk["formula"], Pk["formula"]
    assert abs(f["w1_thin"] / L["formula"]["w1"] - 1) < 1e-12
    assert f["w1_thin"] < f["w1_k"] < f["w1"] and 1.012 < f["w1"] / f["w1_thin"] < 1.03, f
    assert 1.04 < fp["w1"] / fp["w1_thin"] < 1.13, fp                      # pack: m = 4
    assert f["M1"] == L["formula"]["M1"] and f["s1"] == L["formula"]["s1"]  # момент — без k_m
    assert ring_key(r, lk) == k0                                           # ключ МКЭ не меняется
    for c in L["cases"]:
        h = c["harm"]
        assert abs(c["F_x"] - math.pi * (h["A_r1"] - h["B_t1"])) < 1e-4 * max(1.0, abs(c["F_x"]))
        assert abs(c["sum_F_t"] - 2 * math.pi * h["A_t0"]) < 1e-4 * max(1.0, c["sum_F_t"])
        assert 0 < len(c["bodies"]) < 32
    lkt = NS(**{**vars(lk), "ring_teeth": 8})
    # Д-263: Сен-Венан в T_m эталона: te_f = 0.63 — m = 2 податливее; te = 0 — как до Д-263; хэш не зависит
    Lm0 = ring_load(r, NS(**{**vars(lkt), "ring_tw_edge_fea": 0.0}), "mono")
    Lm1 = ring_load(r, lkt, "mono")
    assert Lm1["cases"][0]["rows_w_edge"] == 0.63 and Lm0["cases"][0]["rows_w_edge"] == 0.0
    assert Lm1["key"]["cat"]["te"] == 0.63 and Lm0["key"]["cat"]["te"] == 0.0
    assert Lm1["key"]["hash"] == Lm0["key"]["hash"] == ring_key(r, lkt, "mono")["hash"]
    assert ring_key(r, lkt, "mono")["cat"]["te"] == 0.0          # дефолт PtkLimits: ring_tw_edge = 0 (Д-266)
    assert Lm1["formula"]["w1_tw"] > Lm0["formula"]["w1_tw"] * 1.005, (Lm0["formula"]["w1_tw"], Lm1["formula"]["w1_tw"])
    assert Lm1["formula"]["s1_h_tw"] > Lm0["formula"]["s1_h_tw"]
    Lm0t = ring_load(r, NS(**{**vars(lkt), "ring_twist_fea": 1.0, "ring_tw_edge_fea": 0.0}), "mono")
    assert "s1_h_tw" in Lm0t["formula"] and "w1_tw" in Lm0t["formula"]
    # Д-266: калькулятор с limits из specs/ptk_input.yaml — та же категория, что у прогонов mono
    # (tw = 1.0, te = 0.63), и hash калькулятора равен hash прогона (приёмка М, rev22.4)
    import dataclasses as _dc
    from egm import ptk as _ptk, ptk_doc as _pdoc
    _kw = yaml.safe_load((ROOT / "specs/ptk_input.yaml").read_text(encoding="utf-8"))["limits"]
    _nm = {f.name for f in _dc.fields(_ptk.PtkLimits)}
    _ly = _ptk.PtkLimits(**{k: v for k, v in _kw.items() if k in _nm})
    assert (_ly.ring_twist, _ly.ring_tw_edge_fea) == (1.0, 0.63)
    _ky = ring_key(r, _ly, "mono")
    assert _ky["cat"]["tw"] == 1.0 and _ky["cat"]["te"] == 0.63, _ky["cat"]
    _byh = {}
    for _x in build_registry()["runs"]:
        if _x["usable"] and _x["mode"] == "mono":
            _byh.setdefault(_x["hash"], _x)
    _n = 0
    for _row in _pdoc.load_specs():
        if _row.get("excluded"):
            continue
        try:
            _k = ring_key(_row, _ly)
        except (KeyError, TypeError, ValueError):
            continue
        if _k["hash"] in _byh:
            assert _k["cat"] == _byh[_k["hash"]]["cat"], _row.get("id")
            _n += 1
    assert _n >= 30, _n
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
