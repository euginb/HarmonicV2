"""Обод генератора .18<A|B> (CP-144 работа 4, Д-193, Д-198): PartModel по записи rim.

Ось — ось подшипника генератора (0, 0); торец z = 0 — как у .08 ряда. A — кольцо D × d × b;
B — двутавр одной деталью: две кольцевые проточки с торцов r_ch…r_ct глубиной g (Band cut,
egm/cad/step.py). Отверстий нет: обод вращается вокруг своей оси, его дисбаланс m·a_ω
снимает эксцентрик .03 (Д-36)."""
import math

from egm import ptk_rim18
from egm.cad.model import Band, Contour, Dim, Mark, PartModel

N_BORE = 360          # посадочный Ø: хорда при --step poly r·(1 − cos(π/N)) ≈ 2 мкм


def geom(cfg, part, lim=None):
    return part.get("rim18") or ptk_rim18.variant(cfg, part.get("key") or "solid", None, lim)


def build(cfg, part, row=None, lim=None):
    g = geom(cfg, part, lim)
    if g.get("errors"):
        raise ValueError(f"{part['id']}: {'; '.join(g['errors'])}")
    r = g["d"] / 2
    pts = [(r * math.cos(2 * math.pi * i / N_BORE), r * math.sin(2 * math.pi * i / N_BORE))
           for i in range(N_BORE)]
    m = PartModel(part["id"], g["b"], g["D"], Contour(pts))
    m.dims = [Dim(g["D"], "Dг"), Dim(g["d"], "dподш")]
    m.notes = [f"обод генератора .18 ({g['key']}): дорожка Ø{g['D']:g} — ШХ15 60…64 HRC, Ra 0,32; "
               f"круглость после напрессовки ≤ {min(0.005, 0.1 * g['dfl_allow']):.4f}",
               f"посадка Ø{g['d']:g} на наружное кольцо .08 с натягом; σθ {g['s_fit']:g} МПа, "
               f"p {g['p_fit']:g} МПа", "дисбаланс обода — G2.5 (OQ-70); отверстий нет (Д-36)",
               f"масса {g['m_g']:g} г ({g['mass_k']:.0%} сплошного)"]
    m.legend = [("Dг", g["D"], "дорожка тел, мм"), ("dподш", g["d"], "посадка на .08, мм"),
                ("b", g["b"], "ширина = l тела, мм"), ("M_ov", g["M_ov"], "предел по овалу, Н·м"),
                ("dfl", g["dfl"], f"овал при M, мм (≤ {g['dfl_allow']:g})")]
    if g["key"] == "web":
        m.bands = [Band(g["r_ch"], g["r_ct"], 0.0, g["g"], "cut"),
                   Band(g["r_ch"], g["r_ct"], g["b"] - g["g"], g["g"], "cut")]
        m.marks = [Mark(90.0, g["r_ch"], g["r_ct"], f"проточка {g['g']:g} с торцов, стенка {g['w']:g}")]
        m.legend += [("t_дор", g["t_track"], "дорожка, мм"), ("t_ст", g["t_hub"], "ступица, мм"),
                     ("w", g["w"], "стенка, мм"), ("g", g["g"], "глубина проточки, мм")]
        m.notes.append("проточки не шлифуются; дорожку и посадку шлифовать после ХТО (припуск 0,2…0,3)")
    return m


def volume(m):
    """Объём по модели без cadquery: круг D − многоугольник отверстия − вырезы Band."""
    pts = m.cut.pts
    a_in = abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))) / 2
    v = (math.pi * (m.d_out / 2) ** 2 - a_in) * m.thick
    return v - sum(math.pi * (b.r_out ** 2 - b.r_in ** 2) * b.h for b in m.bands if b.op == "cut")


def self_test():
    """Объём модели = g["V"] ± 0.1 % (работа 4: A — π/4·(D_г² − D²)·l); вырезы в теле, не на
    дорожке и не на посадке; с cadquery — объём STEP ± 0.1 %."""
    for i in range(len(ptk_rim18.REF)):
        cfg = ptk_rim18.ref_cfg(i)
        for key in ptk_rim18.KEYS:
            g = ptk_rim18.variant(cfg, key)
            m = build(cfg, {"id": f"T.18{'AB'[ptk_rim18.KEYS.index(key)]}", "key": key, "rim18": g})
            v = volume(m)
            assert abs(v / g["V"] - 1) < 1e-3, (cfg["id"], key, v, g["V"])
            if key == "solid":
                ref = math.pi / 4 * (g["D"] ** 2 - g["d"] ** 2) * g["b"]
                assert abs(v / ref - 1) < 1e-3 and not m.bands
            for b in m.bands:
                assert b.r_in >= g["d"] / 2 + 2.0 - 1e-9 and b.r_out <= g["D"] / 2 - 2.0 + 1e-9, b
                assert b.z0 >= -1e-9 and b.z0 + b.h <= m.thick + 1e-9, b
            assert sum(b.h for b in m.bands) < m.thick
            try:
                import cadquery  # noqa: F401
                from egm.cad import step
                vs = step.solid(m, "spline").Volume()
                assert abs(vs / g["V"] - 1) < 1e-3, ("STEP", cfg["id"], key, vs, g["V"])
            except ImportError:
                pass
    return True
