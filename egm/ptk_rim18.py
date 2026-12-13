"""Обод генератора .18 — исполнения (CP-144 работа 4, Д-193, Д-198): геометрия, масса,
жёсткость, проверки. Чистая математика без CAD; CAD — egm/cad/ptk_rim.py.

Вход — запись r.rim шага 1 (ptk.rim_pick, CP-96): D (= D_г, дорожка тел), d (= D наружного
кольца подшипника, посадка с натягом fit), b (= l тела), t, s_fit, dfl_allow, M_ov, m_g.
Исполнение выбирается в проработке (parts: {"18": solid | web}); в ID не входит.

A (solid) — сплошное кольцо D×d×b, как rim_pick: числа шага 1 без пересчёта.
B (web)   — двутавр одной деталью: дорожка t_track, ступица t_hub, стенка w по середине
            ширины, две кольцевые проточки с торцов r_ch…r_ct глубиной g = (b − w)/2.
  Овал — формула rim_pick (δ ∝ P·r³/(E·I)) с I, r_c двутавра и сдвигом стенки
  k₂ = 1 + 4·2(1+ν)·I/(A_ст·r_c²) (Тимошенко, m = 2, κ = 1 — как Д-171):
  M_ov,B = M_ov,A·(I_B/I_A)·(r_m/r_c)³/k₂.
  Натяг — Ламе по ступице (D_н = d + 2·t_hub); p = σθ/k.
  Изгиб дорожки вдоль тела (консоль g от стенки) под F = 4P/n, полоса D_ш:
  f = (F/b)·g⁴/(8·E·D_ш·t_track³/12) — оценка неравномерности контакта (OQ-70).
"""
import math
from pathlib import Path

KEYS = ("solid", "web")
_SPEC_LIM = None
RIM18 = {"t_track": 4.0,      # дорожка после шлифовки, мм
         "t_hub": 3.0,        # ступица под натяг, мм
         "web_k": 0.2,        # стенка w = max(web_min, web_k·b) вверх по web_step, мм
         "web_min": 2.0, "web_step": 0.1,
         "web_h_min": 2.0,    # наименьшая радиальная высота стенки, мм
         "groove_min": 1.0,   # наименьшая глубина проточки, мм
         "ov_S": 2.0,         # запас M_ov,B / M: стык и коробление ХТО не моделируются
         "bow_max": 0.005,    # прогиб дорожки вдоль тела, мм (OQ-70: сверить с бомбиной)
         "s_hard_max": 14.0,  # стенка ШХ15 под сквозную закалку, мм (materials.yaml)
         "mass_k": 0.60}      # цель массы от сплошного (заказчик, CP-144 работа 4)


def _spec_limits():
    """PtkLimits из specs/ptk_input.yaml — значения по умолчанию для lim (Д-205):
    один источник с calc, а не литералы по месту. Кэш на процесс."""
    global _SPEC_LIM
    if _SPEC_LIM is None:
        import yaml
        from dataclasses import fields
        from egm.ptk import PtkLimits
        path = Path(__file__).resolve().parents[1] / "specs" / "ptk_input.yaml"
        d = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        names = {f.name for f in fields(PtkLimits)}
        _SPEC_LIM = PtkLimits(**{k: v for k, v in d.items() if k in names})
    return _SPEC_LIM


def _lim(lim):
    lim = lim if lim is not None else _spec_limits()
    g = lambda k, d: float(getattr(lim, k, d)) if getattr(lim, k, d) is not None else d
    return {"E": g("E_mod", 210000.0), "nu": g("nu", 0.3), "rho": g("rho", 7850.0),
            "k_ov": g("rim_k_ov", 0.0068), "s_fit": g("rim_sigma_fit", 300.0),
            "t_min": g("rim_t_min", 2.0), "bow_max": g("rim_bow_max", RIM18["bow_max"])}


def variant(cfg, key="solid", o=None, lim=None):
    """Запись ptk_configs -> исполнение .18: геометрия, m_g, M_ov, dfl, s_fit, errors, warnings."""
    if key not in KEYS:
        raise ValueError(f"исполнение .18 {key!r} — допустимы {KEYS} (Д-198)")
    rim = cfg.get("rim") or {}
    if cfg.get("gen") != "rim" or not rim:
        raise ValueError(f"{cfg.get('id', '?')}: обод .18 только при gen: rim (Д-193)")
    bad = sorted(set(o or {}) - set(RIM18))
    if bad:
        raise ValueError(f"rim18: неизвестные параметры {bad}; допустимы {sorted(RIM18)}")
    p, L = {**RIM18, **(o or {})}, _lim(lim)
    if "bow_max" not in (o or {}):                    # OQ-72: limits.rim_bow_max, если не переопределён
        p["bow_max"] = L["bow_max"]
    E, nu = L["E"], L["nu"]
    D, d, b, t = (float(rim[k]) for k in ("D", "d", "b", "t"))
    M, Mov_A = float(cfg.get("M") or 0.0), float(rim.get("M_ov") or 0.0)
    allow = float(rim["dfl_allow"])
    r_o, r_i, rm = D / 2, d / 2, (D + d) / 4
    I_A, V_A = b * t ** 3 / 12, math.pi / 4 * (D * D - d * d) * b
    fit_k = float(rim.get("fit") or 0.0) / d
    P1 = allow * E * I_A / (L["k_ov"] * rm ** 3 * Mov_A) if Mov_A else 0.0   # Н на 1 Н·м (rim_pick)
    P = M * P1
    F = 4 * P / max(int(cfg.get("n") or 1), 1)
    kk_A = (D * D + d * d) / (D * D - d * d)
    m_A = L["rho"] * 1e-6 * V_A
    out = {"key": key, "D": D, "d": d, "b": b, "t": t, "P": round(P, 1), "F": round(F, 1),
           "m_solid": round(m_A, 1), "errors": [], "warnings": []}
    err, warn = out["errors"], out["warnings"]
    if key == "solid":
        s_fit = float(rim.get("s_fit") or 0.0)
        out.update(V=round(V_A, 1), m_g=round(m_A, 1), I=round(I_A, 1), rc=round(rm, 3), k2=1.0,
                   M_ov=Mov_A, s_fit=s_fit, p_fit=round(s_fit / kk_A, 2), bow=0.0, w=b, g=0.0)
        if t > p["s_hard_max"] + 1e-9:
            warn.append(f"сплошной обод t {t:g} > {p['s_hard_max']:g} мм — ШХ15 насквозь не "
                        f"прокаливается (materials.yaml); ШХ15СГ или исполнение B")
    else:
        tt, th = float(p["t_track"]), float(p["t_hub"])
        r_ct, r_ch = r_o - tt, r_i + th
        hw = r_ct - r_ch
        w = round(max(p["web_min"], math.ceil(p["web_k"] * b / p["web_step"] - 1e-9) * p["web_step"]), 6)
        g = (b - w) / 2
        if hw < p["web_h_min"] - 1e-9:
            err.append(f"B: t {t:g} < t_track + t_hub + web_h_min = {tt + th + p['web_h_min']:g} мм "
                       f"— проточка не помещается")
        if g < p["groove_min"] - 1e-9:
            err.append(f"B: глубина проточки {g:g} < {p['groove_min']:g} мм (b {b:g}, стенка {w:g})")
        if min(tt, th) < L["t_min"] - 1e-9:
            err.append(f"B: дорожка/ступица {min(tt, th):g} < rim_t_min {L['t_min']:g} мм")
        if err:
            return out
        V = V_A - 2 * math.pi * (r_ct ** 2 - r_ch ** 2) * g
        sec = ((tt * b, r_o - tt / 2, b * tt ** 3 / 12), (th * b, r_i + th / 2, b * th ** 3 / 12),
               (w * hw, (r_ct + r_ch) / 2, w * hw ** 3 / 12))
        A = sum(s[0] for s in sec)
        rc = sum(s[0] * s[1] for s in sec) / A
        I = sum(a * (r - rc) ** 2 + i0 for a, r, i0 in sec)
        k2 = 1 + 4 * 2 * (1 + nu) * I / (w * hw * rc ** 2)
        Mov = Mov_A * (I / I_A) * (rm / rc) ** 3 / k2
        Dn = d + 2 * th
        kk = (Dn * Dn + d * d) / (Dn * Dn - d * d)
        s_fit = E * fit_k * kk / (kk + nu)
        bow = (F / b) * g ** 4 / (8 * E * float(cfg["Drol"]) * tt ** 3 / 12)
        out.update(V=round(V, 1), m_g=round(L["rho"] * 1e-6 * V, 1), I=round(I, 1), rc=round(rc, 3),
                   k2=round(k2, 4), M_ov=math.floor(10 * Mov) / 10, s_fit=round(s_fit, 1),
                   p_fit=round(s_fit / kk, 2), bow=round(bow, 5), w=w, g=round(g, 3),
                   t_track=tt, t_hub=th, r_ct=round(r_ct, 3), r_ch=round(r_ch, 3), hw=round(hw, 3))
        if out["M_ov"] < p["ov_S"] * M - 1e-9:
            err.append(f"B: M_ov {out['M_ov']:g} < {p['ov_S']:g}·M = {p['ov_S'] * M:.1f} Н·м")
        if bow > p["bow_max"] + 1e-12:
            err.append(f"B: изгиб дорожки {bow:.4f} > {p['bow_max']:g} мм — толще t_track или шире стенка")
        if max(tt, th, w) > p["s_hard_max"] + 1e-9:
            warn.append(f"B: стенка {max(tt, th, w):g} > {p['s_hard_max']:g} мм — сквозная закалка ШХ15")
    out["dfl_allow"] = allow
    out["dfl"] = round(allow * M / out["M_ov"], 4) if out["M_ov"] else 0.0
    out["mass_k"] = round(out["m_g"] / m_A, 3) if m_A else 0.0
    if out["dfl"] > allow + 1e-9:
        err.append(f"dfl {out['dfl']:g} > dfl_allow {allow:g} мм")
    if out["s_fit"] > L["s_fit"] + 1e-9:
        err.append(f"s_fit {out['s_fit']:g} > rim_sigma_fit {L['s_fit']:g} МПа")
    if key == "web" and out["mass_k"] > p["mass_k"] + 1e-9:
        warn.append(f"масса B {out['m_g']:g} г = {out['mass_k']:.0%} сплошного > цели {p['mass_k']:.0%}")
    return out


# rim_ref-cp144.yaml + ожидания B (ручной счёт, Д-198): id, M, D_ш, D, d, b, t, fit, s_fit,
# dfl_allow, M_ov A, m A, m B, M_ov B
REF = (("PTK-032-R7X20-MT8-63279C", 718.3, 7.0, 146.1, 115.0, 20.0, 15.55, 0.046, 78.5, 0.07,
        8727.5, 1001.3, 564.2, 5329.4),
       ("PTK-032-R7X20-MT8-EAE98E", 1102.9, 7.0, 160.1, 120.0, 20.0, 20.05, 0.048, 77.5, 0.07,
        15154.2, 1385.0, 669.0, 8073.8),
       ("PTK-032-R8X8-MT8-9641D0", 1222.6, 8.0, 157.6, 115.0, 8.0, 21.3, 0.046, 77.0, 0.08,
        10297.2, 572.8, 286.5, 5588.9))


def ref_cfg(i):
    cid, M, Dr, D, d, b, t, fit, sf, al, mov, mg = REF[i][:12]
    return {"id": cid, "gen": "rim", "M": M, "Drol": Dr, "n": 32,
            "rim": {"D": D, "d": d, "b": b, "t": t, "fit": fit, "s_fit": sf, "dfl_allow": al,
                    "M_ov": mov, "m_g": mg}}


def self_test():
    dfl_A = (0.0058, 0.0051, 0.0095)                       # rim_ref-cp144.yaml
    for i, row in enumerate(REF):
        c = ref_cfg(i)
        a = variant(c, "solid")
        assert not a["errors"] and abs(a["m_g"] - row[11]) <= 0.15, (row[0], a)
        assert a["M_ov"] == row[10] and a["dfl"] == dfl_A[i], (row[0], a["dfl"])
        assert any("прокаливается" in w for w in a["warnings"]), a["warnings"]   # t > 14 у всех трёх
        b = variant(c, "web")
        assert not b["errors"], (row[0], b["errors"])
        assert abs(b["m_g"] - row[12]) <= 0.2, (row[0], b["m_g"], row[12])
        assert abs(b["M_ov"] / row[13] - 1) <= 0.005, (row[0], b["M_ov"], row[13])
        assert b["mass_k"] <= 0.60 and b["s_fit"] <= 300 and b["bow"] <= 0.005 and b["dfl"] <= b["dfl_allow"]
        assert b["r_ch"] >= c["rim"]["d"] / 2 + 2.0 - 1e-9 and b["r_ct"] <= c["rim"]["D"] / 2 - 2.0 + 1e-9
    e = variant(ref_cfg(1), "web")
    assert e["w"] == 4.0 and e["g"] == 8.0 and abs(e["dfl"] - 0.0096) <= 1e-4 and abs(e["s_fit"] - 82.8) <= 0.1, e
    assert abs(e["bow"] - 0.00251) <= 5e-5 and abs(e["p_fit"] - 4.04) <= 0.02, e
    f = variant(ref_cfg(2), "web")
    assert f["w"] == 2.0 and f["g"] == 3.0, f
    thin = ref_cfg(1)
    thin["rim"].update(D=132.0, t=6.0)
    assert any("проточка" in x for x in variant(thin, "web")["errors"])
    assert any("M_ov" in x for x in variant(ref_cfg(1), "web", {"ov_S": 10.0})["errors"])
    for bad in (({**ref_cfg(0), "gen": "bearing"}, "solid", None), (ref_cfg(0), "cf", None),
                (ref_cfg(0), "web", {"t_trak": 4.0})):
        try:
            variant(*bad)
            raise AssertionError(f"нет ValueError: {bad[1]}")
        except ValueError:
            pass
    return True


def m_web(D, d, b, t, lim=None, o=None):
    """R-1/Д-214: масса .18B (двутавр) по геометрии обода — для ранжирования в rim_pick.
    T	то же, что variant(key="web"), но без cfg/M: массе не нужны. Возвращает (m_г, mass_k)
    или (None, None), если проточка/стенка не помещаются (тогда в отборе остаётся сплошной)."""
    p, L = {**RIM18, **(o or {})}, _lim(lim)
    tt, th = float(p["t_track"]), float(p["t_hub"])
    r_ct, r_ch = D / 2.0 - tt, d / 2.0 + th
    hw = r_ct - r_ch
    if hw >= p["web_h_min"] - 1e-9 and min(tt, th) >= L["t_min"] - 1e-9:
        w = max(p["web_min"], math.ceil(p["web_k"] * b / p["web_step"] - 1e-9) * p["web_step"])
        g = (b - w) / 2.0
        if g >= p["groove_min"] - 1e-9:
            V_A = math.pi / 4 * (D * D - d * d) * b
            V = V_A - 2 * math.pi * (r_ct ** 2 - r_ch ** 2) * g
            m = L["rho"] * 1e-6 * V
            return round(m, 1), (round(m / (L["rho"] * 1e-6 * V_A), 3) if V_A else 0.0)
    return None, None


def write_report(rows, path=None):
    """reports/cad_report.md: обод .18A/.18B по конфигам (m_g, mass_k, M_ov, dfl,
    bow/bow_max). Файл дополняется блоком за прогон (Д-79, Д-83)."""
    from pathlib import Path as _P
    out = []
    for r in rows or []:
        if r.get("gen") != "rim" or not r.get("rim"):
            continue
        for key, letter in (("solid", "A"), ("web", "B")):
            try:
                o = variant(r, key)
            except Exception:
                continue
            if o.get("errors"):
                continue
            out.append(f"| {r['id']} | .18{letter} | {float(o.get('m_g') or 0):g} | "
                       f"{float(o.get('mass_k') or 0):g} | {float(o.get('M_ov') or 0):g} | "
                       f"{float(o.get('dfl') or 0):g} | {float(o.get('bow') or 0):g} / "
                       f"{float(o.get('bow_max') or RIM18.get('bow_max') or 0.005):g} |")
    if not out:
        return 0
    path = _P(path) if path else _P(__file__).resolve().parents[1] / "reports" / "cad_report.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    import re                                   # R-3: блок между маркерами, без дозаписи
    block = ("<!-- rim18 -->\n## Обод .18 — варианты A/B (CP-144 работа 4)\n\n"
             "| ID | Деталь | m, г | mass_k | M_ov, Н·м | dfl | bow / bow_max, мм |\n"
             "|---|---|---|---|---|---|---|\n" + "\n".join(out) + "\n<!-- /rim18 -->\n")
    txt = (path.read_text(encoding="utf-8") if path.exists() and path.stat().st_size
           else "# Отчёт построения чертежей (code-first, НЕ ПРАВИТЬ РУКАМИ)\n\n")
    if "<!-- rim18 -->" in txt:
        txt = re.sub(r"<!-- rim18 -->.*?<!-- /rim18 -->\n?", lambda _: block, txt, flags=re.S)
    else:
        txt = txt.rstrip("\n") + "\n\n" + block
    path.write_text(txt, encoding="utf-8", newline="\n")
    return len(out)
