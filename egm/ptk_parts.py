"""Детали ПТК: .02 сепаратор, .03 эксцентрик — геометрия и балансировка (CP-35, Д-46).

Числа считаются здесь (слой расчёта, Д-39) и попадают в ptk_configs.yaml → sep, ecc;
egm/cad/ptk_sep.py и ptk_ecc.py только строят PartModel.

Сепаратор .02 — одна деталь на пакет: втулка R_Σ ± SEP_K·a_ω длиной B пакета с прямыми
радиальными окнами (тела движутся строго радиально); окна ряда k повёрнуты на
(−s_k·z − φk)/n mod (360/n) — ptk.phasing → cage (Д-46, Д-53).
Шайбы .05 — кольца пакета венцов по торцам и между рядами (Д-53).
Эксцентрик .03 — диск толщиной t: наружный Ø D_э со смещением a_ω (посадка подшипника d
или поверхность качения D_г), отверстие под вал shaft_d_min с пазом шпонки; паз ряда k —
на угле key_angle − φk от эксцентриситета, отсюда варианты .03A… по рядам.
Балансировка ряда (Д-36): U = U_диска + m_подш·a_ω + (n/2)·m_тела·a_ω, г·мм; снимается
N сквозными отверстиями Ø d на радиусе r_h со стороны эксцентриситета:
U_отв = ρ·t·π·d²/4·r_h·Σcos β_j. Паз шпонки (~1 % U) не учитывается.
"""
import math

from egm.ptk_profile import Y


def separator(n, R, a, D, l, pitch, rows, lim, sep_k):
    """Сепаратор: радиусы, окна w × h, положение окон рядов по оси и углу."""
    r_in, r_out = R - sep_k * a, R + sep_k * a
    w, h = D + lim.sep_gap, l + lim.sep_gap
    win = [{"row": row["row"],
            "cage": round(((-row["s"] * (n + 1) - row["phi"]) / n) % (360 / n), 4),
            "z0": round(lim.row_gap + k * (pitch + lim.row_gap) + (pitch - h) / 2, 3)}
           for k, row in enumerate(rows)]
    return {"n": n, "r_in": round(r_in, 3), "r_out": round(r_out, 3), "w": round(w, 3),
            "h": round(h, 3), "length": round(len(rows) * pitch + (len(rows) + 1) * lim.row_gap, 3),
            "web": round(2 * r_in * math.sin(math.pi / n) - w, 3), "rows": win}


def sep_band(sep, d_root, lim, fill=False, r_asm=None, z_out=None):
    """Пояса сепаратора — кольца между окнами соседних рядов и у торцов (CP-98, Д-118, OQ-46).

    h_mid — от окна ряда до окна следующего, h_end — от торца до окна; t — радиальная толщина.
    Пояса в кинематике не участвуют: стенку ряда 2·SEP_K·a_ω не трогаем, пояс утолщается наружу
    в осевой зоне шайб .05 (h_mid = h шайбы − sep_gap) до t_max = dвн шайбы/2 − sep_band_gap − r_in,
    dвн = DВ + 2·spacer_gap. Пояс осесимметричен — балансировку не меняет; dm — добавка массы, г.
    CAD пояса нет (ptk_sep) — до него sep_band_t не входит в хэш ID (OQ-46).
    CP-95b: fill — пояс до t_max под M_req (D и B не растут, растёт масса dm).
    CP-134 (Д-150): r_asm = (r_lo, r_hi) — коридор ввода цельного сепаратора в расточку венца
    (r_hi = D_верш/2 − c) и узла генератора сквозь пояса (r_lo = D_г/2 + a_ω + c). Пояс лежит
    в коридоре: t ≤ r_hi − r_lo, сначала наружу до r_hi, остаток внутрь. Сечение, не влезшее
    по радиусу, добирается по оси (hb, Д-150) — не радиальным утолщением.
    CP-151 (Д-294 п. 4): z_out — зона зубьев `.02D` у торца (удлинение утолщено внутрь: r_zi…r_out,
    длина L_z = z_h + h_web, N впадин-призм) — словарь tooth_wall_min/teeth_join; в ID не входит."""
    t = sep["r_out"] - sep["r_in"]
    rw = sep["rows"]
    h_end = round(rw[0]["z0"], 3) if rw else 0.0
    h_mid = round(rw[1]["z0"] - rw[0]["z0"] - sep["h"], 3) if len(rw) > 1 else 0.0
    t_max = d_root / 2 + lim.spacer_gap - lim.sep_band_gap - sep["r_in"]
    t_asm = None
    if r_asm is not None:                         # CP-134 (Д-150): коридор сборки
        t_asm = r_asm[1] - r_asm[0]
        t_max = min(t_max, t_asm)
    # CP-95b: fill — пояс до t_max под M_req; D и B не растут, растёт масса dm (осесимметрично)
    tb = max(t, t_max) if fill else max(t, min(lim.sep_band_t or t, t_max))
    warns = []
    if lim.sep_band_t and lim.sep_band_t > t_max + 1e-9:
        warns.append(f"сепаратор: пояс sep_band_t {lim.sep_band_t:g} > {t_max:.2f} мм до шайбы .05 "
                     f"— принят {tb:.2f} мм (CP-98)")
    if r_asm is not None and (sep["r_in"] < r_asm[0] - 1e-9 or sep["r_out"] > r_asm[1] + 1e-9):
        warns.append(f"сепаратор: стенка {sep['r_in']:.2f}…{sep['r_out']:.2f} вне коридора ввода "
                     f"{r_asm[0]:.2f}…{r_asm[1]:.2f} мм — сборка невозможна (CP-134, Д-150)")
    H = h_mid * max(len(rw) - 1, 0) + 2 * h_end
    r_hi = sep["r_in"] + tb if r_asm is None else min(sep["r_in"] + tb, r_asm[1])
    r_lo = r_hi - tb                              # Д-150: остаток толщины — внутрь
    dm = lim.rho * 1e-6 * math.pi * (r_hi ** 2 - r_lo ** 2 - sep["r_out"] ** 2
                                     + sep["r_in"] ** 2) * H
    return {"t": round(tb, 3), "t_max": round(t_max, 3), "h_mid": h_mid, "h_end": h_end,
            "dm": round(dm, 1), "r_band": [round(r_lo, 3), round(r_hi, 3)],
            "t_asm": None if t_asm is None else round(t_asm, 3), "z_out": z_out, "warnings": warns}


def _fit(N, d, a, Re, r_lo, w):
    """N отверстий Ø d у наружной кромки, перемычки w -> (r_h, [β, рад]) | None."""
    r = Re + a - w - d / 2
    for _ in range(500):
        r = math.floor(r * 100 + 1e-9) / 100
        if r - d / 2 < r_lo - 1e-9 or (N > 1 and d + w > 2 * r):
            return None
        db = 2 * math.asin((d + w) / (2 * r)) if N > 1 else 0.0
        bs = [(j - (N - 1) / 2) * db for j in range(N)]
        if abs(bs[0]) > math.pi / 2:
            return None
        r_max = min(Y(b, a, Re) for b in bs) - w - d / 2
        if r <= r_max + 1e-9:
            return r, bs
        r = min(r - 0.01, r_max)
    return None


def balance(U, a, Re, t, rho, r_lo, lim):
    """Подбор N × Ø d с наименьшим |U − U_отв|; N = 0 — без отверстий."""
    k = rho * t * math.pi / 4
    best = (abs(U), 0, 0.0, 0.0, [], 0.0)
    ds = getattr(lim, "bal_drills", None)       # Д-48: только свёрла из списка
    for N in range(1, int(lim.bal_n_max) + 1):
        i = 0
        while True:
            if ds is not None and i >= len(ds):
                break
            d = ds[i] if ds is not None else round(lim.bal_d_min + i * lim.bal_d_step, 4)
            g = _fit(N, d, a, Re, r_lo, lim.bal_wall)
            if g is None:
                break
            r, bs = g
            Ur = k * d * d * r * sum(math.cos(b) for b in bs)
            if abs(U - Ur) < best[0] - 1e-9:
                best = (abs(U - Ur), N, d, r, bs, Ur)
            if Ur >= U:
                break
            i += 1
    _, N, d, r, bs, Ur = best
    return {"n": N, "d": d, "r": r, "U_rem": round(Ur, 2), "res": round(U - Ur, 2),
            "holes": [(round(r * math.cos(b), 3), round(r * math.sin(b), 3)) for b in bs]}


def eccentric(n, a, D, rol, brg, rows, lim, gen, R):
    """Эксцентрик ряда: размеры, дисбаланс, отверстия балансировки, пазы шпонки рядов."""
    rho = lim.rho * 1e-6                                  # г/мм³
    if gen in ("bearing", "rim"):                         # CP-96: rim — подшипник + обод
        De, t = brg["d"], brg["B"]
        est = bool(brg.get("m_est")) if brg.get("m") else True   # OQ-73: m — оценка
        m_b = (rho * lim.brg_mass_k * math.pi / 4 * (brg["D"] ** 2 - brg["d"] ** 2) * brg["B"]
               if est else brg["m"] * 1e3)
        m_b += brg.get("m_rim", 0.0)                      # обод .18 на наружном кольце
    else:
        De, t, m_b, est = 2 * R - D, rol["l"], 0.0, False
    ball = rol.get("type", "roller") == "ball"
    vol = math.pi * D ** 3 / 6 if ball else math.pi * D * D * rol["l"] / 4
    U = {"disk": rho * t * math.pi * De * De / 4 * a, "brg": m_b * a,
         "bodies": n / 2 * rho * vol * a}
    U["sum"] = sum(U.values())
    rs, t2 = lim.shaft_d_min / 2, lim.shaft_key_t2
    bal = balance(U["sum"], a, De / 2, t, rho, rs + t2 + lim.bal_wall, lim)
    warns = []
    if abs(bal["res"]) > 0.05 * U["sum"]:
        warns.append(f"эксцентрик: остаток дисбаланса {bal['res']:g} из {U['sum']:.1f} г·мм — "
                     f"отверстия балансировки не помещаются (Д-46)")
    out = []
    for row in rows:
        ka = round((lim.key_angle - row["phi"]) % 360, 3)
        wall = Y(math.radians(ka), a, De / 2) - rs - t2
        if wall < lim.ecc_wall_min - 1e-9:
            warns.append(f"ряд {row['row']}: стенка эксцентрика у паза шпонки {wall:.2f} < "
                         f"ecc_wall_min {lim.ecc_wall_min:g} мм — изменить key_angle (Д-46)")
        out.append({"row": row["row"], "phi": row["phi"], "key_angle": ka,
                    "key_wall": round(wall, 2)})
    return {"De": round(De, 3), "t": t, "a": a, "d_shaft": lim.shaft_d_min,
            "key_b": lim.shaft_key_b, "key_t2": t2, "m_brg_g": round(m_b, 1), "m_brg_est": est,
            "groove_r": round(lim.groove_f * D, 3) if ball and gen == "eccentric" else None,
            "U": {k: round(v, 2) for k, v in U.items()}, "bal": bal, "rows": out,
            "warnings": warns}


def parts(cid, ecc):
    """Детали .02 (одна на пакет) и .03<вариант> (по пазу шпонки ряда)."""
    out = [{"id": f"{cid}.02", "name": "сепаратор", "variant": "",
            "rows": [x["row"] for x in ecc["rows"]]}]
    var = {}
    for x in ecc["rows"]:
        v = var.setdefault(x["key_angle"], chr(ord("A") + len(var)))
        p = next((q for q in out if q["id"] == f"{cid}.03{v}"), None)
        if p is None:
            p = {"id": f"{cid}.03{v}", "name": "эксцентрик", "variant": v,
                 "key_angle": x["key_angle"], "rows": []}
            out.append(p)
        p["rows"].append(x["row"])
    return out


def spacers(d_root, d_out, d_bc, d_clear, l, pitch, rows, lim):
    """Шайбы .05 (Д-53): места — точно по кромкам окон сепаратора (Д-223).

    Окно шире тела на sep_gap (h = l + g), поэтому шайба занимает ровно промежуток между окнами:
    торец h = row_gap + (pitch − l − g)/2, между рядами h = row_gap + pitch − l − g.
    dвн = DВ + 2·spacer_gap — тела и сепаратор шайб не касаются; осевую фиксацию тел даёт окно."""
    r_in = d_root / 2 + lim.spacer_gap
    g = float(getattr(lim, "sep_gap", 0.0) or 0.0)
    hw = l + g
    starts = [lim.row_gap + k * (pitch + lim.row_gap) + (pitch - hw) / 2 for k in range(rows)]
    length = rows * pitch + (rows + 1) * lim.row_gap
    edges = [0.0] + [x for s0 in starts for x in (s0, s0 + hw)] + [length]
    h_end = round(lim.row_gap + (pitch - l - g) / 2, 3)
    h_mid = round(lim.row_gap + pitch - l - g, 3)
    pos, var = [], {}
    for k in range(rows + 1):
        z0, z1 = edges[2 * k], edges[2 * k + 1]
        h = round(z1 - z0, 3)
        if h <= 1e-9:
            continue
        v = var.setdefault(h, chr(ord("A") + len(var)))
        pos.append({"pos": k, "z": round(z0, 3), "h": h, "variant": v})
    web = round(d_bc / 2 - d_clear / 2 - r_in, 2)
    warns = [] if web > 0 else [f"шайба .05: dвн {2 * r_in:.2f} заходит на отверстия Dотв "
                                f"{d_bc:g} — уменьшить spacer_gap (Д-53)"]
    return {"r_in": round(r_in, 3), "d_out": d_out, "h_end": h_end, "h_mid": h_mid,
            "web": web, "pos": pos, "warnings": warns}


def sep_gap_check(sep, spacer, lim, l, hb, B):
    """Д-240: пояс hb — добавка к шагу ряда (Д-226), а не толщина пояса.

    Шаг ряда pitch = max(l + hb, B); окно h = l + sep_gap; z0_k от торца. Расстояние между
    окнами соседних рядов h_mid = pitch + row_gap − h = hb + row_gap − sep_gap при шаге по
    поясу (l + hb >= B), иначе row_gap + B − l − sep_gap. Это же — толщина межрядной шайбы
    .05 (h шайбы = h_mid) и высота пояса сепаратора в CAD между окнами. h_end = row_gap +
    (pitch − h)/2. -> список расхождений; пусто — сходится."""
    g = float(getattr(lim, "sep_gap", 0.0) or 0.0)
    pitch = max(float(l) + float(hb), float(B or 0.0))
    h = round(float(l) + g, 3)
    zh = round(pitch + lim.row_gap - h, 3)
    ze = round(lim.row_gap + (pitch - h) / 2, 3)
    w, rw = [], sep.get("rows") or []
    if abs(sep["h"] - h) > 1e-6:
        w.append(f"сепаратор: окно h {sep['h']:g} ≠ l + sep_gap {h:g}")
    if rw and abs(round(rw[0]["z0"], 3) - ze) > 1e-6:
        w.append(f"сепаратор: z0 ряда 1 {rw[0]['z0']:g} ≠ h_end {ze:g} (hb {hb:g})")
    for k in range(len(rw) - 1):
        dz = round(rw[k + 1]["z0"] - rw[k]["z0"] - sep["h"], 3)
        if abs(dz - zh) > 1e-6:
            w.append(f"сепаратор: зазор между окнами рядов {k + 1}/{k + 2} = {dz:g} ≠ {zh:g} "
                     f"(hb {hb:g} + row_gap {lim.row_gap:g} − sep_gap {g:g})")
    L = round(len(rw) * pitch + (len(rw) + 1) * lim.row_gap, 3)
    if abs(sep["length"] - L) > 1e-6:
        w.append(f"сепаратор: длина {sep['length']:g} ≠ {L:g} (ряды {len(rw)}, шаг {pitch:g})")
    b = sep.get("band") or {}
    if b and abs(b.get("h_mid", 0.0) - zh) > 1e-6:
        w.append(f"сепаратор: пояс h_mid {b['h_mid']:g} ≠ {zh:g}")
    sp = spacer or {}
    if sp.get("h_mid") is not None and abs(sp["h_mid"] - zh) > 1e-6:
        w.append(f"шайба .05: h_mid {sp['h_mid']:g} ≠ {zh:g}")
    if sp.get("h_end") is not None and abs(sp["h_end"] - ze) > 1e-6:
        w.append(f"шайба .05: h_end {sp['h_end']:g} ≠ {ze:g}")
    return w



def spacer_parts(cid, sp, rows):
    """Детали .05<вариант>: вариант — по толщине; pos — места в пакете (0 — торец входа)."""
    out = {}
    for x in sp["pos"]:
        v = x["variant"]
        p = out.setdefault(v, {"id": f"{cid}.05{v}", "name": "межрядная шайба", "variant": v,
                               "h": x["h"], "pos": [], "rows": []})
        p["pos"].append(x["pos"])
        near = {x["pos"], x["pos"] + 1} & set(range(1, rows + 1))
        p["rows"] = sorted(set(p["rows"]) | near)
    return list(out.values())


def _sp(s):
    return (f"{2 * s['r_in']:g} / {s['d_out']:g}, {s['h_end']:g} / {s['h_mid']:g}"
            if s else "—")


def _msep(r):
    """M_sep пакета / M_row одного ряда, Н·м; в скобках — механизм и элемент (CP-94, CP-98)."""
    c = r.get("sep_chk") or {}
    if not r.get("M_sep"):
        return "—"
    return (f"{r['M_sep']:g} / {r.get('M_row') or 0:g} "
            f"({c.get('by', '—')}, {c.get('lim_elem', '—')})")


def _ring(r):
    """CP-130: венец .01 — t × b (+подъём D), прогиб и люфт при M, M_ov (механизм)."""
    o = r.get("ring_ov") or {}
    if not o:
        return "—"
    up = f", D +{o['ring_up']:g}" if o.get("ring_up") else ""
    return (f"{o['t']:g} × {o['b']:g}{up}; w {o.get('w', 0):g} мм ({o.get('lost', 0):g}′); "
            f"{o['M_ov']:g} ({o['by']})")


def table(rows):
    """SPEC-10: детали .02, .03 реализуемых исполнений."""
    L = ["| ID | Генератор | Dэ × t, мм | Пазы шпонки, ° | U, г·мм | Отв. балансировки | "
         "Остаток, г·мм | Сепаратор dс / Dс × B | Окна w × h | Перемычка | "
         "M_sep пакет / ряд, Н·м | "
         "Шайбы .05 dвн / D, h торец / между | Венец .01 t × b; w (люфт); M_ov, Н·м |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        e, s = r.get("ecc"), r.get("sep")
        if not e or not s:
            continue
        b = e["bal"]
        holes = f"{b['n']}×Ø{b['d']:g}, r {b['r']:g}" if b["n"] else "нет"
        keys = ", ".join(f"{x['key_angle']:g}" for x in e["rows"])
        gname = (r["bearing"] + (" + обод" if r.get("rim") else "")) if r["bearing"] else "эксцентрик"
        L.append(f"| {r['id']} | {gname} | {e['De']:g} × {e['t']:g} | {keys} | "
                 f"{e['U']['sum']:g} | {holes} | {b['res']:g} | "
                 f"{2 * s['r_in']:g} / {2 * s['r_out']:g} × {s['length']:g} | "
                 f"{s['w']:g} × {s['h']:g} | {s['web']:g} | {_msep(r)} | {_sp(r.get('spacer'))} | "
                 f"{_ring(r)} |")
    return "\n".join(L) if len(L) > 2 else "нет реализуемых исполнений"


RHO_STEEL = 7.85e-6                                  # кг/мм³ — масса венца .01 (оценка)


def row_mass(r, rho=RHO_STEEL):
    """Д-239: масса строки, кг = m01 + ряды·(m18 + m_brg) — один расчёт для критерия l
    (ptk._l_crit) и Excel (tools/ptk_xlsx.view). r — словарь конфига (ptk_configs.yaml) или
    объект PtkResult. m01 — венец .01 (joint.m, иначе кольцо D_В…D без зубьев — оценка);
    m18 — обод .18B (rim.m_web_g, иначе сплошной rim.m_g) × ряды; m_brg — подшипник генератора
    (geom.bearing.m, иначе ecc.m_brg_g − rim.m_g: в ecc.m_brg_g обод уже входит) × ряды.
    -> (m_total, m01, m18, m_brg), кг; m18 и m_brg уже умножены на число рядов."""
    get = r.get if isinstance(r, dict) else (lambda k, d=None: getattr(r, k, d))
    rim, ecc, joint, geom = get("rim") or {}, get("ecc") or {}, get("joint") or {}, get("geom") or {}
    nr = len(get("phasing") or []) or int((geom.get("limits") or {}).get("rows") or 1)
    m01 = joint.get("m")
    if not m01 and get("d_out") and get("d_root") and get("width"):
        m01 = rho * math.pi / 4 * (get("d_out") ** 2 - get("d_root") ** 2) * get("width")
    m18 = float(rim.get("m_web_g") or rim.get("m_g") or 0.0) / 1000.0
    mb = (geom.get("bearing") or {}).get("m")
    if not mb and ecc.get("m_brg_g") is not None:
        mb = max(0.0, float(ecc.get("m_brg_g") or 0.0) - float(rim.get("m_g") or 0.0)) / 1000.0
    tot = float(m01 or 0.0) + nr * (m18 + float(mb or 0.0))
    return (round(tot, 2) if tot else None, round(float(m01), 2) if m01 else None,
            round(nr * m18, 2) if m18 else None, round(nr * float(mb or 0.0), 2) if mb else None)


def self_test():
    from types import SimpleNamespace
    lim = SimpleNamespace(sep_gap=0.05, row_gap=1.0, rho=7850.0, brg_mass_k=0.35,
                          shaft_d_min=6.0, shaft_key_b=2.0, shaft_key_t2=1.0, bal_wall=1.0,
                          bal_n_max=3, bal_d_min=1.0, bal_d_step=0.1, ecc_wall_min=1.0,
                          key_angle=45.0, groove_f=0.52, spacer_gap=0.5)
    rows = [{"row": k + 1, "phi": p, "s": -p} for k, p in enumerate((0, 90, 180, 270))]
    s = separator(50, 33.5, 0.4, 2.0, 4.2, 7.0, rows, lim, 1.1)
    assert s["web"] > 0 and len(s["rows"]) == 4, s
    c = s["rows"][1]["cage"]
    assert abs(c - 90 % 7.2) < 1e-6, ("s = −φ: cage = φ mod 360/n (Д-46)", c)
    s0 = separator(50, 33.5, 0.4, 2.0, 4.2, 7.0, [{**x, "s": 0.0} for x in rows], lim, 1.1)
    c0 = s0["rows"][1]["cage"]
    assert abs(c0 - (-90 / 50) % 7.2) < 1e-6, ("s = 0: cage = −φ/n mod 360/n (Д-46)", c0)
    e = eccentric(50, 0.4, 2.0, {"type": "roller", "d": 2.0, "l": 4.2},
                  {"d": 50.0, "D": 65.0, "B": 7.0}, rows, lim, "bearing", 33.5)
    assert e["bal"]["n"] >= 1 and abs(e["bal"]["res"]) <= 0.05 * e["U"]["sum"], e["bal"]
    assert not e["warnings"], e["warnings"]
    p = parts("PTK-T", e)
    assert [q["id"] for q in p] == ["PTK-T.02", "PTK-T.03A", "PTK-T.03B", "PTK-T.03C",
                                    "PTK-T.03D"], p
    sp = spacers(69.8, 88.0, 80.0, 4.5, 4.2, 7.0, 4, lim)           # Д-53
    assert (sp["h_end"], sp["h_mid"]) == (2.375, 3.75) and not sp["warnings"], sp   # Д-223: минус sep_gap
    Ls = SimpleNamespace(row_gap=1.0, sep_gap=0.05, spacer_gap=0.0)     # Д-240: A631DB, hb 8
    sx = {"h": 20.05, "length": 117.0, "rows": [{"row": k + 1, "z0": round(4.975 + 29 * k, 3)}
                                                for k in range(4)], "band": {"h_mid": 8.95}}
    spx = spacers(174.9, 175.9, 180.0, 0.0, 20.0, 28.0, 4, Ls)
    assert not sep_gap_check(sx, spx, Ls, 20.0, 8.0, 16.0), sep_gap_check(sx, spx, Ls, 20.0, 8.0, 16.0)
    assert (spx["h_mid"], spx["h_end"]) == (8.95, 4.975), spx
    assert sep_gap_check({**sx, "rows": [{"row": 1, "z0": 4.975}, {"row": 2, "z0": 32.0}]},
                         spx, Ls, 20.0, 8.0, 16.0), "зазор 6.975 != 8.95"
    assert abs(sum(x["h"] for x in sp["pos"]) + 4 * 4.25 - 33.0) < 1e-6, ("шайбы + окна = B", sp)   # Д-223: окно l+sep_gap
    q = spacer_parts("PTK-T", sp, 4)
    assert [(x["id"], x["pos"]) for x in q] == [("PTK-T.05A", [0, 4]), ("PTK-T.05B", [1, 2, 3])], q
    assert q[0]["rows"] == [1, 4] and q[1]["rows"] == [1, 2, 3, 4], q
    # CP-134 (Д-150): коридор ввода — пояс не выходит за D_верш/2 − c
    Lb = type("L", (), {"spacer_gap": 0.5, "sep_band_gap": 0.2, "sep_band_t": 0.0, "rho": 7850.0})()
    spb = {"r_in": 81.01, "r_out": 84.09, "h": 20.05,
           "rows": [{"z0": 3.475}, {"z0": 29.475}]}
    bf = sep_band(spb, 174.9, Lb, True)
    assert abs(bf["t"] - 6.74) < 1e-6, ("без коридора — t_max", bf)
    bc = sep_band(spb, 174.9, Lb, True, (80.75, 84.35))
    assert abs(bc["t"] - 3.6) < 1e-6 and bc["r_band"] == [80.75, 84.35], ("коридор", bc)
    rr = {"joint": {"m": 4.15}, "rim": {"m_g": 1211.9, "m_web_g": 1070.0}, "ecc": {"m_brg_g": 1410.9},
          "geom": {"bearing": {"m": None}, "limits": {"rows": 4}}, "phasing": [{}, {}, {}, {}]}   # Д-239
    assert row_mass(rr) == (9.23, 4.15, 4.28, 0.8), row_mass(rr)
    assert row_mass({"joint": {"m": 2.0}, "geom": {"bearing": {"m": 0.5}}, "phasing": [{}, {}]}) == (3.0, 2.0, None, 1.0)
    return True
