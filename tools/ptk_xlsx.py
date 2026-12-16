"""SPEC-10 в Excel: лист «Ключевые» (узкий, закреплён) + лист «Всё» (все поля).
Читает опубликованный specs/ptk_configs.yaml — источник тот же, что у markdown-таблицы.
Закрепление: строка заголовка + ID и u; автофильтр по всей таблице.

python3 tools/ptk_xlsx.py [--yaml specs/ptk_configs.yaml] [--out specs/SPEC-10_PTK_CALC.xlsx]
"""
import argparse, pathlib, sys
import yaml
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

KEY = ["id", "u", "roller", "bearing", "D", "d_out", "width", "M", "M_req", "ok"]
LAB = {"id": "ID", "u": "u", "roller": "Тело", "bearing": "Подшипник", "D": "D обода, мм",
       "d_out": "D, мм", "width": "B пакета, мм", "M": "M, Н·м", "M_req": "M_req, Н·м",
       "ok": "ok", "mount": "Крепление", "gen": "Генератор", "hb": "hb, мм",
       "M_sep": "M_sep, Н·м", "M_ov": "M_ov, Н·м", "L10h": "L10h, ч", "m": "масса, кг",
       "sep_l_req": "l при M_req, мм", "M_win": "M_win, Н·м", "M_H": "M_H, Н·м",
       "dR": "dR, мм", "band_fill": "пояс до t_max", "mat": "материал .02"}

def lab(k):
    return LAB.get(k, k)

def sheet(wb, title, rows, cols, freeze="C2"):
    ws = wb.create_sheet(title)
    ws.append([lab(c) for c in cols])
    for r in rows:
        ws.append([r.get(c) for c in cols])
    for j, c in enumerate(cols, 1):
        w = 22 if c in ("id",) else max(10, min(16, len(lab(c)) + 2))
        ws.column_dimensions[get_column_letter(j)].width = w
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="1F4E78")
    for cell in ws[1]:
        cell.font, cell.fill = head, fill
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.freeze_panes = freeze
    ws.auto_filter.ref = ws.dimensions
    ws.row_dimensions[1].height = 30
    return ws

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yaml", default="specs/ptk_configs.yaml")
    ap.add_argument("--out", default="specs/SPEC-10_PTK_CALC.xlsx")
    a = ap.parse_args()
    rows = yaml.safe_load(open(a.yaml, encoding="utf-8"))
    if not rows:
        sys.exit("нет строк в " + a.yaml)
    cols = [k for k in rows[0] if not isinstance(rows[0][k], (list, dict))]
    key = [k for k in KEY if k in cols] + [k for k in ("mount", "gen", "hb") if k in cols and k not in KEY]
    wb = Workbook(); wb.remove(wb.active)
    sheet(wb, "Ключевые", rows, key)
    sheet(wb, "Всё", rows, cols)
    out = pathlib.Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"{out}: строк {len(rows)}, колонок ключевых {len(key)}, всего {len(cols)}")

if __name__ == "__main__":
    main()
