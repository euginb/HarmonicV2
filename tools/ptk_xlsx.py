"""SPEC-10 в Excel: «Ключевые», «Сепаратор», «Всё» — анализ с закреплением областей.

Источник — опубликованный specs/ptk_configs.yaml (тот же, что у SPEC-10.md).
Булевы поля — ✓/✗; вложенные блоки (life, sep, rim, ecc, joint) разворачиваются в колонки.
hb выгружается только на лист «Сепаратор» (Д-231: служебное поле для анализа в моменте).
Пояса сепаратора — только на «Сепараторе» (Д-289, OQ-46): толщина пояса t, t_max, r_lo…r_hi,
h_end/h_mid, dm, t_asm — CAD пояса нет, в STEP/чертеже они не видны.
Масса — Д-237: венец .01 (joint.m) + ряды × (обод .18B + подшипник генератора);
колонки m01, m18, m_brg — слагаемые итога m_total (m18 и m_brg уже умножены на число рядов).

python3 tools/ptk_xlsx.py [--yaml specs/ptk_configs.yaml] [--out specs/SPEC-10_PTK_CALC.xlsx]
"""
import argparse
import pathlib
import sys

import yaml

_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from egm import ptk_parts as _parts               # Д-239: масса строки — общая с ptk._l_crit
from egm import fea as _fea                        # Д-254: метки МКЭ в Excel

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
except ModuleNotFoundError as e:                       # Д-232: без openpyxl расчёт не падает
    if (e.name or "").split(".")[0] != "openpyxl":
        raise
    sys.stderr.write(
        "SPEC-10 xlsx: не установлен openpyxl — выгрузка в Excel пропущена, расчёт и markdown не затронуты.\n"
        "  Установить:  python -m pip install openpyxl\n"
        "  PyCharm:     Settings → Project: … → Python Interpreter → «+» → openpyxl → Install\n"
        "  Проверить:   python -c \"import openpyxl; print(openpyxl.__version__)\"\n")
    raise SystemExit(2)

KEY = ["id", "u", "roller", "bearing", "d_out", "width", "M", "M_req", "L10h_k", "L_ratio", "m_total",
       "m01", "m18", "m_brg", "ok", "fea_M", "fea_M_ov", "fea_ring", "tooth", "calib_rev", "mount", "gen"]
SEP = ["id", "u", "sep_t", "sep_web", "M_sep", "sep_M_cap", "sep_l_req", "hb", "M_body_win",
       "sep_w", "sep_h", "sep_length", "sep_band_t", "sep_band_tmax", "sep_band_r", "sep_band_h",
       "sep_band_dm", "sep_band_tasm", "sep_band_zout_tzmin", "sep_band_zout_rzi", "sep_band_zout_n",
       "sep_band_zout_hweb", "sep_band_zout_lz", "sep_band_zout_uset", "sep_band_zout_useweb",
       "sep_band_zout_use", "sep_mat_ref", "sep_why"]
SKIP = {"hb", "sep_mat"}                               # «Всё» — без служебных; hb — на «Сепараторе»
LAB = {"id": "ID", "u": "u", "roller": "Тело", "bearing": "Подшипник", "d_out": "D, мм",
       "width": "B пакета, мм", "M": "M, Н·м", "M_req": "M_req, Н·м", "ok": "ok",
       "mount": "Крепление", "gen": "Генератор",
       "L10h_k": "L10h, тыс. ч", "L_ratio": "L/L_req", "m_total": "Масса, кг (расч.)",
       "m01": "m .01, кг", "m18": "m .18B ×ряды, кг", "m_brg": "m подш. ×ряды, кг",
       "sep_t": "Стенка .02, мм", "sep_web": "Перемычка, мм", "M_sep": "M_sep, Н·м",
       "sep_M_cap": "M_sep при l скан., Н·м", "sep_l_req": "l при M_req, мм", "hb": "Высота пояса hb, мм",
       "M_body_win": "Потолок окна, Н·м", "sep_w": "Ширина, мм", "sep_h": "Высота, мм",
       "sep_length": "Длина, мм", "sep_band_t": "Толщина пояса t, мм", "sep_band_tmax": "Пояс t_max, мм",
       "sep_band_r": "Пояс по радиусу r_lo…r_hi, мм", "sep_band_h": "Пояса h_end / h_mid, мм",
       "sep_band_dm": "Масса поясов dm, г", "sep_band_tasm": "Коридор ввода t_asm, мм",
       "sep_band_zout_tzmin": "Зубья .02D: стенка t_z_min, мм",
       "sep_band_zout_rzi": "Зубья .02D: расточка r_zi, мм", "sep_band_zout_n": "Зубья .02D: N, шт",
       "sep_band_zout_hweb": "Зубья .02D: перемычка h_web, мм", "sep_band_zout_lz": "Зубья .02D: L_z, мм",
       "sep_band_zout_uset": "Зубья .02D: use_t (зуб), —", "sep_band_zout_useweb": "Зубья .02D: use_web, —",
       "sep_band_zout_use": "Зубья .02D: use (итог), —",
       "sep_mat_ref": "Материал .02",
       "sep_why": "Чем ограничен", "M_ov": "M_ov, Н·м", "M_B": "M_B, Н·м", "M_H": "M_H, Н·м",
       "L10h": "L10h, ч", "dR": "dR, мм", "band_fill": "пояс до t_max", "brg_pass": "подшипник прошёл",
       "fea_M": "МКЭ M", "fea_M_ov": "МКЭ M_ov", "fea_ring": "Проверка по венцу", "tooth": "Зуб: запас (предел)",
       "calib_rev": "calib_rev"}
WIDTH = {"id": 34, "roller": 12, "bearing": 13, "mount": 11, "gen": 10, "ok": 6, "u": 6,
         "sep_why": 46, "sep_mat_ref": 12, "fea_M": 10, "fea_M_ov": 34, "fea_ring": 18, "tooth": 22, "calib_rev": 12}
FMT = {"m_total": "0.00", "m01": "0.00", "m18": "0.00", "m_brg": "0.00", "L_ratio": "0.00",
       "L10h_k": "#,##0", "sep_l_req": "0.0", "hb": "0.0", "sep_t": "0.000", "sep_band_t": "0.000",
       "sep_band_tmax": "0.000", "sep_band_dm": "0.0", "sep_band_tasm": "0.00",
       "sep_band_zout_tzmin": "0.000", "sep_band_zout_rzi": "0.000", "sep_band_zout_use": "0.000",
       "sep_band_zout_hweb": "0.0", "sep_band_zout_lz": "0.0", "sep_band_zout_uset": "0.000",
       "sep_band_zout_useweb": "0.000"}
HEAD_FILL, HEAD_FONT = PatternFill("solid", fgColor="1F4E78"), Font(bold=True, color="FFFFFF", size=10)
ZEBRA = PatternFill("solid", fgColor="F2F6FA")
OK_FONT, BAD_FONT = Font(bold=True, color="1E7B34"), Font(bold=True, color="B00020")
THIN = Border(bottom=Side(style="thin", color="D9D9D9"))
LEGEND = {
    "Ключевые": [
        "L10h — из life.L10h, ч / 1000.",
        "L/L_req — запас по ресурсу: L10h / L_req_h (REQ — из режима эксплуатации).",
        "L/L_req ≥ 1 — проходит; < 1 — выделено красным.",
        "L_req = L_req_base · life_k (Д-246): у вариантов с life_k > 1 запас к базе = L/L_req · life_k.",
        "Масса — расчётная: венец .01 + ряды × (обод .18B + подшипник генератора).",
        "m01 = joint.m (болтовые — кольцо D_В…D × B, оценка); m18 = ряды × m_web_g (.18B);",
        "m_brg = ряды × geom.bearing.m (каталог), без него — ряды × (ecc.m_brg_g − rim.m_g).",
        "Не входят: сепаратор .02, эксцентрики .03, тела .04, шайбы .05, вал, крышки.",
        "МКЭ M — метка позиции у M по ограничивающему пределу (M_by), Д-254.",
        "МКЭ M_ov — метка и статус предела M_ov: [✓w] жёсткость (сверка m = 2), [✓m4] mono —",
        "частичная проверка m = 4 (в калибровку не входит), [≈] калибровка, [⚠] экстраполяция, [н/п] нет.",
        "calib_rev — ревизия калибровки: хэш принятых прогонов C, входящих в калибровку (free).",
        "Зуб: запас (предел) — use + tooth_by: наибольшее из σ/[σ] (смятие, h_c = z_h − ch), τ/[τ] (срез зуба),",
        "τ_so/[τ] (срез перемычки .07A по дну кармана L_so), σ_eq/[σ] венца (основание зуба, изгиб+срез).",
        "≤ 1 — проходит; 0.77 = 77 % предела; > 0.8 (ring_z_use_fea) — нужен МКЭ сектора 45°; «(пик)» — статика k_em·M_b (400/220/400 МПа).",
        "Что двигает: h_c (фаска ring_z_ch) и b — смятие/перемычка; b — срез; b² — изгиб σ_b и σ_eq; K = ring_z_K = 2 — общий множитель.",
        "Разбор — поля joint в ptk_configs/Q: sig, tau, tau_so, sig_b, sig_eq, sigA, sig_th, M_c, M_t, M_so, M_z, M_z_st, M_pk, M_f, hc, lso (Д-267, Д-268).",
    ],
    "Сепаратор": [
        "hb — осевая высота пояса (сечение пояса добирается по оси, Д-150/CP-137); служебное поле, только на этом листе.",
        "Стенка .02 (t) — толщина стенки обечайки между окнами (sep.r_out − sep.r_in), базовая; пояс — утолщение.",
        "Толщина пояса t — радиальная толщина кольца пояса жёсткости (sep.band.t), мм; полная толщина, не добавка.",
        "Пояса в CAD/STEP не строятся (OQ-46, CP-149) — в геометрии их не видно, только этот лист и sep.band.",
        "Пояс t_max — предел толщины пояса (мин. из dвн шайбы .05 и коридора ввода t_asm), мм.",
        "Пояс по радиусу r_lo…r_hi — где пояс стоит по радиусу (sep.band.r_band), мм: сначала наружу до r_hi, остаток внутрь.",
        "Пояса h_end / h_mid — осевая высота концевых поясов (у торцов) и межрядных поясов, мм.",
        "Масса поясов dm — добавка массы от всех поясов, г.",
        "Коридор ввода t_asm — радиальный коридор сборки r_hi − r_lo (Д-150), мм.",
        "M_sep — предел по сепаратору; M_sep при l скан. — при длине тела, найденной сканированием.",
    ],
}


def lab(k):
    return LAB.get(k, k)


def view(r):
    """Строка конфига -> плоский вид для таблиц."""
    v = dict(r)
    life, rim, ecc, j = r.get("life") or {}, r.get("rim") or {}, r.get("ecc") or {}, r.get("joint") or {}
    g = r.get("geom") or {}
    v["L10h_k"] = round(float(life.get("L10h") or 0) / 1000.0, 1) if life.get("L10h") else None
    v["m_total"], v["m01"], v["m18"], v["m_brg"] = _parts.row_mass(r)   # Д-237/Д-239: одна формула
    lh, lr = float(life.get("L10h") or 0), float(life.get("L_req_h") or 0)
    v["L_ratio"] = round(lh / lr, 2) if lh and lr else None      # запас по ресурсу
    v["hb"] = r.get("hb", g.get("hb"))
    sep = r.get("sep") or {}
    v["sep_w"], v["sep_h"], v["sep_length"] = sep.get("w"), sep.get("h"), sep.get("length")
    b = sep.get("band") or {}                                  # Д-289: поля пояса на «Сепараторе»
    v["sep_band_t"] = b.get("t")
    v["sep_band_tmax"] = b.get("t_max")
    v["sep_band_r"] = (f"{b['r_band'][0]:.2f}…{b['r_band'][1]:.2f}" if b.get("r_band") else None)
    v["sep_band_h"] = (f"{b['h_end']:.3f} / {b['h_mid']:.3f}"
                       if b.get("h_end") is not None and b.get("h_mid") is not None else None)
    v["sep_band_dm"] = b.get("dm")
    v["sep_band_tasm"] = b.get("t_asm")
    zo = b.get("z_out") or {}                                  # CP-151 (Д-294): зона зубьев .02D
    zk = ("tzmin", "t_z_min"), ("rzi", "r_zi"), ("n", "N"), ("hweb", "h_web"), ("lz", "L_z"), \
         ("uset", "use_t"), ("useweb", "use_web"), ("use", "use")
    if zo:
        for c, f in zk:
            v["sep_band_zout_" + c] = zo.get(f)
    else:                                                      # Д-297, ответ М §2 п. 6: «—» с причиной
        why = "нет сепаратора" if not sep else (b.get("z_out_why") or next(
            (w.split("зубья .02D — ", 1)[1].split(" (CP-151")[0] for w in (r.get("warnings") or [])
             if "зубья .02D — " in w and "(CP-151" in w), "нет z_out"))
        for c, _ in zk:
            v["sep_band_zout_" + c] = "—"
        v["sep_band_zout_tzmin"] = f"— ({why})"
    v["sep_mat_ref"] = (r.get("sep_mat") or {}).get("ref")
    v["L10h"], v["M_body_win"] = life.get("L10h"), r.get("M_body_win")
    fm = (r.get("fea") or {}).get("M_ov") or {}                    # Д-254: метки МКЭ
    v["fea_M"] = _fea.mark(r).strip()
    v["fea_ring"] = _fea.ring_pos(r)
    jt = r.get("joint") or {}                                      # Д-267: запас зуба венца
    v["tooth"] = (f"{jt['tooth_use']:.2f} {jt['tooth_by']}"
                  if jt.get("tooth_use") is not None and jt.get("tooth_ok") is not None else None)
    v["fea_M_ov"] = " ".join(x for x in (_fea.mark_code(r, "M_ov").strip(), str(fm.get("status") or ""),
                                         str(fm.get("run") or "")) if x)
    return v


def _val(v):
    return ("✓" if v else "✗") if isinstance(v, bool) else v


def sheet(wb, title, rows, cols, tab):
    ws = wb.create_sheet(title)
    ws.append([lab(c) for c in cols])
    for r in rows:
        ws.append([_val(r.get(c)) for c in cols])
    for j, c in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(j)].width = WIDTH.get(c, max(10, min(18, len(lab(c)) + 3)))
    for cell in ws[1]:
        cell.font, cell.fill = HEAD_FONT, HEAD_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[1].height = 32
    for i in range(2, ws.max_row + 1):
        z = ZEBRA if i % 2 == 0 else None
        for j, c in enumerate(cols, 1):
            cell, v = ws.cell(row=i, column=j), rows[i - 2].get(c)
            cell.border = THIN
            if z:
                cell.fill = z
            f = FMT.get(c) or ("#,##0.0" if isinstance(v, float) else None)
            if f and not isinstance(v, bool):
                cell.number_format = f
            if c == "L_ratio" and isinstance(v, (int, float)):
                cell.alignment = Alignment(horizontal="center")
                cell.font = OK_FONT if v >= 1 else BAD_FONT
            elif isinstance(v, bool):
                cell.alignment = Alignment(horizontal="center")
                cell.font = OK_FONT if v else BAD_FONT
            elif c in ("u", "ok"):
                cell.alignment = Alignment(horizontal="center")
            elif isinstance(v, str) and len(v) > 40:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{ws.max_row}"
    if title in LEGEND:                                  # допущения — там, где их читают, по строке
        row = ws.max_row + 2
        for line in LEGEND[title]:
            ws.cell(row=row, column=1, value=line).font = Font(italic=True, size=9, color="666666")
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=len(cols))
            row += 1
    ws.sheet_properties.tabColor = tab
    ws.print_title_rows = "1:1"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.sheet_view.zoomScale = 90
    return ws


def build(yaml_path, out_path):
    raw = yaml.safe_load(open(yaml_path, encoding="utf-8"))
    rows = [view(r) for r in raw]
    if not rows:
        sys.exit("нет строк в " + str(yaml_path))
    allk = []                                            # Д-237: объединение полей по всем строкам
    for r in rows:
        for k, v in r.items():
            if k not in allk and not isinstance(v, (list, dict)):
                allk.append(k)
    cols = [k for k in allk if k not in SKIP]
    wb = Workbook()
    wb.remove(wb.active)
    sheet(wb, "Ключевые", rows, [k for k in KEY if k in cols], "1F4E78")
    sheet(wb, "Сепаратор", rows, [k for k in SEP if k in allk], "C55A11")   # Д-231: hb здесь
    sheet(wb, "Всё", rows, cols, "7F7F7F")
    unreal = []                                          # Д-245: нереализуемые по габариту D > d_out_max
    for r0 in raw:
        err = [e for e in (r0.get("errors") or []) if e.startswith("D ") and ">" in e]
        if err:
            unreal.append({"id": r0.get("id"), "u": r0.get("u"), "roller": r0.get("roller"),
                           "M_req": r0.get("M_req"), "причина": err[0]})
    if unreal:
        sheet(wb, "Нереализуемые", unreal, list(unreal[0].keys()), "C00000")
    wb.active = 0
    out = pathlib.Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"{out}: строк {len(rows)}, листов {len(wb.worksheets)}, ключевых колонок {len([k for k in KEY if k in cols])}, "
          f"сепаратор {len([k for k in SEP if k in allk])}, всего {len(cols)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yaml", default="specs/ptk_configs.yaml")
    ap.add_argument("--out", default="specs/SPEC-10_PTK_CALC.xlsx")
    a = ap.parse_args()
    build(a.yaml, a.out)


if __name__ == "__main__":
    main()
