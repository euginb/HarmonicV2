"""Венец ПТК (.01): построение PartModel (Д-80, Д-32, Д-37, Д-38).

Профиль — эквидистанта траектории центра тела (6) Янгулова (egm/ptk_profile.py).
Система координат профиля: впадина 0 на 0°; сверловка повёрнута на s (Д-19).
CP-136d: монолит .01A на торцевых зубьях (Д-151, Д-152, Д-178) — build_mono.
"""
import math

from egm import ptk_profile
from egm.cad import svg
from egm.cad.model import Circle, Contour, Dim, Disk, Hole, Mark, PartModel
from egm.ptk import SEP_K


def _pol(r, a):
    a = math.radians(a)
    return r * math.cos(a), r * math.sin(a)


def _prims(m, cfg, k, rw, s):
    """Тонкие линии ряда k (Д-44): тела, генератор, вал, сепаратор -> текст генератора."""
    g, D = cfg["geom"], cfg["Drol"]
    R, a = cfg["R_sum"], cfg["a_w"]
    gen, brg = g.get("gen", "bearing"), g.get("bearing")
    th = rw["phi"] + s                       # направление эксцентрика ряда k (как метка aω)
    ex, ey = _pol(a, th)
    m.prims = [Disk(x, y, D, "roller") for x, y in ptk_profile.bodies(a, R, int(cfg["n"]), th)]
    m.prims.append(Disk(ex, ey, cfg["Dgen"], "bearing" if gen == "bearing" else "ecc"))
    if gen == "bearing" and brg:
        m.prims.append(Disk(ex, ey, brg["d"], "bore"))   # отверстие подшипника = Ø эксцентрика
    shaft = g.get("limits", {}).get("shaft_d_min")
    if shaft:
        m.prims.append(Disk(0.0, 0.0, shaft, "shaft"))
    m.prims += [Disk(0.0, 0.0, 2 * (R + sg * SEP_K * a), "sep") for sg in (-1, 1)]
    return (f"подшипник {cfg.get('bearing')} {brg['d']:g}×{brg['D']:g}×{brg['B']:g}"
            if gen == "bearing" and brg else "эксцентрик, тела без подшипника")


def _legend(cfg, z, D, R, a, gen_txt):
    return [("u", cfg["u"], "передаточное число, u = n = z − 1"),
            ("z", z, "число впадин венца"),
            ("n", cfg["n"], "тел в ряду"),
            ("Dш", D, "диаметр тела качения, мм"),
            ("aω", a, "эксцентриситет генератора, мм"),
            ("RΣ", R, f"0.5(Dг + Dш), задан: {cfg.get('R_by', '—')}"),
            ("Генератор", gen_txt, "Д-40 подшипник | Д-42 эксцентрик"),
            ("Dг", cfg["Dgen"], "поверхность качения тел: D подшипника или Ø эксцентрика, мм"),
            ("α max", cfg["alpha_max"], "угол передачи движения, °"),
            ("DВ", cfg["d_root"], "диаметр впадин: 2(RΣ + aω) + Dш"),
            ("Dверш", cfg["d_tip"], "диаметр вершин: 2(RΣ − aω) + Dш")]


def build_mono(cfg, part, row=None):
    """CP-136d (Д-151, Д-152, Д-178): монолит .01A — профиль насквозь на длину пакета B,
    крепёжных отверстий нет; N торцевых пазов на торце A (ряд 1) — данные m.slots
    {a, da, r_in, r_out, h, face}: a — ось паза от впадины 0, da — угловая ширина (грани через
    ось, ширина z_b на r_m). Радиальные границы паза — решение Д-181 (до CP-136d-2); в STEP — сектор
    r_in…r_out, ±da/2, глубина h от торца A (step.slot_tools, Д-188)."""
    g, j = cfg["geom"], cfg.get("joint") or {}
    jt = g["ring_joint"]
    D, z, N = cfg["Drol"], int(cfg["z"]), int(jt["teeth"])
    R, a = cfg["R_sum"], cfg["a_w"]
    rows = {r["row"]: r for r in cfg["phasing"]}
    k = part["rows"][0] if row is None else row
    rw = rows[k]
    B, h = cfg.get("width") or cfg["sep"]["length"], float(jt["z_h"])
    # Д-189: деталь B + h; зубья — локальная z 0…h (торец A), пакет — z h…B + h
    m = PartModel(part["id"], B + h, cfg["d_out"], Contour(ptk_profile.profile_points(a, R, D, z)))
    m.cut_mode = "poly"      # Д-188: сплайн через 792 точки с зубьями переусердствует на углах —
                             # тело «spline» даёт V 843 773 вместо 952 554 и ломает булевы (пазы)
    m.holes = []
    da = math.degrees(jt["z_b"] / j["rm"])
    gap = 360 / N - da                     # Д-189: впадины между зубьями — на всю стенку
    m.slots = [{"a": (i + 0.5) * 360 / N, "da": round(gap, 4),
                "r_in": round(cfg["d_tip"] / 2 - 1.0, 3), "r_out": round(cfg["d_out"] / 2 + 1.0, 3),
                "h": h, "face": "A"} for i in range(N)]
    m.axes = [Circle(R), Circle(j["r_in"]), Circle(j["r_out"])]
    m.dims = [Dim(cfg["d_out"], "D"), Dim(cfg["d_root"], "DВ"), Dim(cfg["d_tip"], "Dверш")]
    m.marks = [Mark(0, cfg["d_tip"] / 2, cfg["d_root"] / 2 + 2, "впадина 0"),
               Mark(0, j["r_in"], j["r_out"], f"зуб 1 из {N}: {da:.2f}° × {h:g} за торец A"),
               Mark(rw["phi"], 0, R - D / 2, f"aω ряда {k}, φ = {rw['phi']:g}°")]
    gen_txt = _prims(m, cfg, k, rw, 0.0)
    turned = j.get("turned")
    m.notes = [f"монолит, ряды {part['rows']}; тонкие линии — ряд {k} (φ = {rw['phi']:g}°)",
               f"профиль: эквидистанта траектории (6) на Dш/2 = {D / 2:g} (Д-38), насквозь {B + h:g}",
               f"наружный Ø: {'точить из трубы' if turned else 'чёрный, труба'} (Д-180)",
               f"{N} зубьев h {h:g} за торец A в карманы .07A; впадины на всю стенку — проволока "
               f"по диаметру после ХТО (Д-189, OQ-65); контур — ломаная (Д-188)",
               f"тела — синие, генератор ({gen_txt}) — зелёные, вал и сепаратор — серые (Д-44)"]
    m.legend = _legend(cfg, z, D, R, a, gen_txt) + [
        ("D", cfg["d_out"], "наружный диаметр"),
        ("L", B + h, "длина монолита: пакет B + зуб h, мм"),
        ("Соединение", cfg.get("mount", "—"), f"{N} зубьев венца в карманах .07A (Д-189)"),
        ("Зуб", f"{da:.2f}° × {h:g}", f"контакт граней r {j['r_in']:g}…{j['r_out']:g}, мм")]
    return m


def build(cfg, part, row=None):
    g = cfg["geom"]
    if g.get("ring_joint"):                  # CP-136d: монолит на торцевых зубьях
        return build_mono(cfg, part, row)
    D, z = cfg["Drol"], int(cfg["z"])
    h = g["ring_holes"]
    n, pins = int(h["n"]), int(h["pins"])
    s = part["s"]
    rows = {r["row"]: r for r in cfg["phasing"]}
    k = part["rows"][0] if row is None else row
    if k not in part["rows"]:
        raise ValueError(f"{part['id']}: ряд {k} собирается из варианта другого венца")
    rw = rows[k]
    R, a = cfg["R_sum"], cfg["a_w"]
    r_bc = cfg["d_bc"] / 2
    gaps = sorted({round(i * n / pins) % n for i in range(pins)}) if pins else []
    m = PartModel(part["id"], g["roller"]["l"], cfg["d_out"],
                  Contour(ptk_profile.profile_points(a, R, D, z)))
    m.holes = [Hole(*_pol(r_bc, s + j * 360 / n), g["fastener"]["d_clear"]) for j in range(n)]
    m.holes += [Hole(*_pol(r_bc, s + (j + 0.5) * 360 / n), h["pin_d"], "pin") for j in gaps]
    m.axes = [Circle(R), Circle(r_bc)]
    m.dims = [Dim(cfg["d_out"], "D"), Dim(cfg["d_bc"], "Dотв"),
              Dim(cfg["d_root"], "DВ"), Dim(cfg["d_tip"], "Dверш")]
    m.marks = [Mark(0, cfg["d_tip"] / 2, cfg["d_root"] / 2 + 2, "впадина 0"),
               Mark(s, r_bc + 3, r_bc + 6, f"отв. 1, s = {s:g}°"),
               Mark(rw["phi"] + s, 0, R - D / 2, f"aω ряда {k}, φ = {rw['phi']:g}°")]
    gen_txt = _prims(m, cfg, k, rw, s)
    m.notes = [f"ряды {part['rows']}; чертёж для ряда {k} (φ = {rw['phi']:g}°, вход 0°)",
               f"профиль: эквидистанта траектории (6) на Dш/2 = {D / 2:g} (Д-38)",
               f"толщина B венца = {g['roller']['l']:g} мм; штифты H7",
               f"тонкие линии — ряд {k}, в деталь и STEP не входят (Д-44): тела — синие,",
               f"генератор ({gen_txt}) — зелёные, вал и сепаратор — серые"]
    m.legend = _legend(cfg, z, D, R, a, gen_txt) + [
                ("Dотв", cfg["d_bc"], "окружность центров отверстий"),
                ("D", cfg["d_out"], "наружный диаметр"),
                ("Отверстия", cfg["holes"], "болты и штифты"),
                ("Крепление", cfg.get("mount", "—"), "ключ ring_mounts (Д-33)"),
                ("s", s, "сдвиг сверловки от впадины 0, ° (Д-19)"),
                ("φ", rw["phi"], f"фаза эксцентрика ряда {k}, ° (Д-08)")]
    return m


def self_test():
    """Модель строится, контур в пределах Dверш…DВ, легенда в SVG; монолит — без отверстий."""
    a, R, D = 1.0, 31.3, 5.0
    cfg = {"u": 19, "z": 20, "n": 19, "a_w": a, "R_sum": R, "R_by": "подрез",
           "Drol": D, "Dgen": 2 * R - D, "alpha_max": 32.0,
           "d_root": 2 * (R + a) + D, "d_tip": 2 * (R - a) + D, "d_bc": 82.0,
           "d_out": 95.0, "holes": "8×M4+2шт Ø4", "mount": "M4x8P2", "bearing": "61809",
           "geom": {"roller": {"d": D, "l": 8.0},
                    "ring_holes": {"n": 8, "pins": 2, "pin_d": 4.0},
                    "fastener": {"d_clear": 4.5}, "gen": "bearing",
                    "bearing": {"d": 45.0, "D": 58.0, "B": 7.0}, "limits": {"shaft_d_min": 6.0}},
           "phasing": [{"row": 1, "phi": 0, "s": 0}, {"row": 2, "phi": 90, "s": 0}]}
    part = {"id": "PTK-019-T.01A", "s": 0.0, "rows": [1, 2]}
    m = build(cfg, part, row=2)
    rs = [math.hypot(*p) for p in m.cut.pts]
    assert len(rs) == 20 * 24 and len(m.holes) == 10
    assert cfg["d_root"] / 2 + 1e-6 >= max(rs) and min(rs) >= cfg["d_tip"] / 2 - 1e-3
    out = svg.render(m)
    assert "DВ" in out and "Легенда" in out and "φ = 90°" in out
    rol = [p for p in m.prims if p.role == "roller"]
    ex, ey = _pol(a, 90.0)
    assert len(rol) == 19 and len(m.prims) == 24, len(m.prims)
    assert all(abs(math.hypot(p.x - ex, p.y - ey) - R) < 1e-6 for p in rol)
    assert 'stroke="blue"' in out
    assert 'fill="white"' in out                       # фон: прозрачное ≠ чёрное (CP-32)
    try:
        build(cfg, part, row=3)
        raise AssertionError("ряд чужого варианта принят")
    except (ValueError, KeyError):
        pass
    gm = {k: v for k, v in cfg["geom"].items() if k not in ("ring_holes", "fastener")}
    cm = {**cfg, "width": 37.0, "holes": "8 торц. зубьев", "mount": "MT8",
          "joint": {"r_in": 36.8, "r_out": 43.0, "rm": 39.9, "turned": False},
          "geom": {**gm, "ring_joint": {"type": "mono", "teeth": 8, "z_h": 6.0, "z_b": 20.0}}}
    mm = build(cm, {"id": "PTK-019-T.01A", "s": 0.0, "rows": [1, 2]}, row=2)
    assert not mm.holes and len(mm.slots) == 8, mm.slots
    assert abs(mm.slots[0]["a"] - 22.5) < 1e-9 and abs(mm.slots[0]["da"] - 16.2797) < 1e-3
    assert abs(mm.thick - 43.0) < 1e-9                       # Д-189: B 37 + z_h 6
    assert "Dотв" not in svg.render(mm) and len(mm.prims) == 24
    return True
