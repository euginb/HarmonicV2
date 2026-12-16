"""SPEC-10 в Excel: лист «Ключевые» (узкий) + лист «Всё» (все поля).

Читает опубликованный specs/ptk_configs.yaml — тот же источник, что у markdown-таблицы.
Закрепление строки заголовка и колонок ID/u, автофильтр, булевы поля — ✓/✗.
Служебные поля (hb) в выгрузку не идут — они для анализа в моменте, не для таблицы (Д-231).

python3 tools/ptk_xlsx.py [--yaml specs/ptk_configs.yaml] [--out specs/SPEC-10_PTK_CALC.xlsx]
"""
import argparse
import pathlib
import sys

import yaml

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

KEY = ["id", "u", "roller", "bearing", "d_out", "width", "M", "M_req", "ok", "mount", "gen"]
SKIP = {"hb"}                                  # Д-231: служебное, в таблицу не выгружаем
LAB = {"id": "ID", "u": "u", "roller": "Тело", "bearing": "Подшипник", "d_out": "D, мм",
       "width": "B пакета, мм", "M": "M, Н·м", "M_req": "M_req, Н·м", "ok": "ok",
       "mount": "Крепление", "gen": "Генератор", "M_sep": "M_sep, Н·м", "M_ov": "M_ov, Н·м",
       "M_B": "M_B, Н·м", "M_H": "M_H, Н·м", "M_win": "M_win, Н·м", "L10h": "L10h, ч",
       "sep_l_req": "l при M_req, мм", "M_sep_max": "M_sep max, Н·м", "dR": "dR, мм",
       "band_fill": "пояс до t_max", "brg_pass": "подшипник прошёл", "mat": "материал .02"}
WIDTH = {"id": 34, "roller": 12, "bearing": 13, "mount": 12, "gen": 11, "ok": 6, "u": 7}
HEAD_FILL, HEAD_FONT = PatternFill("solid", fgColor="1F4E78"), Font(bold=True, color="FFFFFF", size=10)
ZEBRA = PatternFill("solid", fgColor="F2F6FA")
OK_FONT, BAD_FONT = Font(bold=True, color="1E7B34"), Font(bold=True, color="B00020")
THIN = Border(bottom=Side(style="thin", color="D9D9D9"))


def lab(k):
    return LAB.get(k, k)


def _val(v):
    if isinstance(v, bool):
        return "✓" if v else "✗"
    return v


def _num(v):
    if isinstance(v, float):
        return "#,##0.0"
    return None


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
            cell = ws.cell(row=i, column=j)
            cell.border = THIN
            if z:
                cell.fill = z
            f = _num(rows[i - 2].get(c))
            if f and not isinstance(rows[i - 2].get(c), bool):
                cell.number_format = f
            if c == "ok" or isinstance(rows[i - 2].get(c), bool):
                cell.alignment = Alignment(horizontal="center")
                cell.font = OK_FONT if rows[i - 2].get(c) in (True, "✓") else BAD_FONT
            elif c == "u":
                cell.alignment = Alignment(horizontal="center")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{ws.max_row}"
    ws.sheet_properties.tabColor = tab
    ws.print_title_rows = "1:1"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.sheet_view.zoomScale = 90
    return ws


def build(yaml_path, out_path):
    rows = yaml.safe_load(open(yaml_path, encoding="utf-8"))
    if not rows:
        sys.exit("нет строк в " + str(yaml_path))
    cols = [k for k in rows[0] if not isinstance(rows[0][k], (list, dict)) and k not in SKIP]
    key = [k for k in KEY if k in cols]
    wb = Workbook()
    wb.remove(wb.active)
    sheet(wb, "Ключевые", rows, key, "1F4E78")
    sheet(wb, "Всё", rows, cols, "7F7F7F")
    wb.active = 0
    out = pathlib.Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"{out}: строк {len(rows)}, ключевых колонок {len(key)}, всего {len(cols)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yaml", default="specs/ptk_configs.yaml")
    ap.add_argument("--out", default="specs/SPEC-10_PTK_CALC.xlsx")
    a = ap.parse_args()
    build(a.yaml, a.out)


if __name__ == "__main__":
    main()
