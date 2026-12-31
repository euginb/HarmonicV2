# -*- coding: utf-8 -*-
"""CTX-профиль «cp147»: CP-147 — номенклатура и CAD после CP-146 (вал с фланцем ISO 9409-1, гайка-опция,
`.07B` зеркально) + базис CP-146/CP-151 (`teeth_join`, `z_out`).

    python3 tools/mkctx_cp147.py [--out <path>] [--manifest <path>]

Собран по списку М (ответ на rev23.0, §5 и конец §4; Д-290 п. 3): полный текст Д-281…Д-290; `ptk_layout`
(`axial`, `_one`, `out_flange`, `hub_l`); `limits` из `geom`; `.10` и гайка пакета; `D_г`; порядок
сборки (Д-150, Д-288); `route_envelope`; номенклатура `products.yaml`/`stock.yaml`. Библиотека — `ctxlib`.
"""
import argparse
import json
import pathlib
import re

import ctxlib as C

DATE = "2026-12-31"
PROFILE = "cp147"


def build():
    s = []
    A = s.append
    rows = C.yml("specs/ptk_configs.yaml")
    head = C.sh("git", "rev-parse", "--short", "HEAD")
    base = C.sh("git", "merge-base", "main", "HEAD") or "3319350"

    A("# CTX-cp147-rev23.1-output-flange — профиль «cp147»: CP-147 (номенклатура и CAD L5: вал с фланцем "
      "ISO 9409-1, гайка-опция, `.07B` зеркально)\n")
    A(f"Дата: {DATE}. Ветка: rev23.1. Дифф: {base}..{head}.\n")
    A("Запрос к модели: `request_cp147_rev23.1_M.md` (вместе с этим файлом).\n")
    A("Внутри: план CP-146…CP-151 и выжимка Д-274…Д-290 целиком; `egm/ptk_layout.py`, `egm/ptk_join.py`, "
      "`egm/ptk_parts.py` целиком; CAD `ptk_sep.py`, `ptk_hub.py`, `ptk_cover.py`, `model.py`, `svg.py`; "
      "`step.py` (имена), `assy.py` (`sep_check`, `radial_check`, `_shape`, `export`); таблица 32 строк "
      "конфигов (`sep`, `route`, `D_г`), `geom.limits`, 6 записей `ptk_designs.yaml` (`output`, `.09`, "
      "`.10`, крышки, заготовка), `products.yaml` PTK.parts, `stock.yaml`/`materials.yaml` (40Х, 38Х2МЮА), "
      "`route_envelope`, сводка `ptk_input.yaml`; Д-102 п. 1, Д-150.\n")
    A("Собрано по списку М (ответ на rev23.0 §5, конец §4; Д-290 п. 3): полный текст Д-281…Д-290, "
      "`ptk_layout` (`hub_l`, `.09`), `limits` из `geom`, радиусы `.10` и гайка пакета, `D_г`, порядок "
      "сборки, `route_envelope`.\n")
    A("Не вошло: `egm/ptk_design.py` целиком (места `output` — в `ptk_layout`), `egm/ptk_force.py`, "
      "`specs/SPEC-11_PTK_DESIGN.md` целиком, история git, 32 строки json конфигов (только таблица).\n")

    A("\n## 1. Состояние git\n```\n" + C.sh("git", "log", "--oneline", "-10") + "\n```\n")

    plan = C.rd("specs/CODE_PLAN-CP-146_CP-150.md")
    A("\n## 2. План пакета и решения\n### 2.1 Шапка и §1 плана (таблица пунктов)\n```\n"
      + plan.split("\n## 2. ")[0].strip() + "\n```\n")
    for num, title in ((2, "CP-146"), (3, "CP-151"), (4, "CP-147"), (6, "CP-149")):
        m = re.search(r"(?ms)^## %d\. .*?(?=^## )" % num, plan)
        A(f"\n### 2.{num} §{num} плана — {title}\n```\n" + (m.group(0).strip() if m else "(нет)") + "\n```\n")
    m = re.search(r"(?ms)^## 8\..*", plan)
    A("\n### 2.7 §8…§10 плана (риски, открытые вопросы, вне пакета)\n```\n"
      + (m.group(0).strip() if m else "(нет)") + "\n```\n")
    A("\n### 2.8 Решения пакета `specs/DECISIONS-CP-146_CP-150.md` целиком (Д-274…Д-290)\n```\n"
      + C.rd("specs/DECISIONS-CP-146_CP-150.md") + "\n```\n")

    A("\n## 3. egm/ptk_layout.py (конструктивы, `axial`, `out_flange`, `_one`, `hub_l`, заготовки; без `md_*` и\nself_test — отчётные таблицы)\n")
    A("```python\n" + C.fn_filter("egm/ptk_layout.py", ("md_",), ("self_test",)) + "\n```\n")

    A("\n## 4. egm/ptk_join.py (соединение `.02`–`.12`: `choose`, `check`, `geometry`, `_ring`, …; без текстовых\nи отчётных помощников `why`/`short`/`_vtext`/`_sch*`/`join_row` и `self_test`)\n")
    A("```python\n" + C.fn_filter("egm/ptk_join.py", (), ("self_test", "join_row", "_vtext", "_sch", "_sch_ring", "_sch_seat", "_hub_txt", "short", "why", "_vname")) + "\n```\n")

    A("\n## 5. egm/ptk_parts.py целиком (сепаратор, `sep_band`, `sep_gap_check`, шайбы)\n")
    A("```python\n" + C.rd("egm/ptk_parts.py") + "\n```\n")

    A("\n## 6. CAD\n")
    for i, p in enumerate(("egm/cad/ptk_sep.py", "egm/cad/ptk_hub.py", "egm/cad/ptk_cover.py",
                           "egm/cad/model.py", "egm/cad/svg.py"), 1):
        A(f"\n### 6.{i} {p} целиком\n```python\n" + C.rd(p) + "\n```\n")
    A("\n### 6.6 egm/cad/step.py: имена\n```\n" + C.defs("egm/cad/step.py") + "\n```\n")
    A("\n### 6.7 egm/cad/assy.py: проверки и экспорт\n```python\n"
      + C.fn("egm/cad/assy.py", "sep_check") + "\n\n" + C.fn("egm/cad/assy.py", "radial_check") + "\n\n"
      + C.fn("egm/cad/assy.py", "_shape") + "\n\n" + C.fn("egm/cad/assy.py", "export") + "\n```\n")

    A("\n## 7. Данные\n### 7.1 ptk_configs.yaml: 32 строки — сепаратор, маршрут, `D_г`\n")
    A(C.cfg_table(rows, [("ID", "id"), ("u", "u"), ("sep_t", "sep_t"), ("r_in", "sep.r_in"),
                         ("r_out", "sep.r_out"), ("пояс t", "sep.band.t"), ("r_band", "sep.band.r_band"),
                         ("dm", "sep.band.dm"), ("маршрут", "route.op"), ("h", "route.h"), ("cap", "route.cap"),
                         ("margin", "route.margin"), ("статус", "route.status"), ("D_г", "Dgen"),
                         ("d_out", "d_out"), ("B", "width")]) + "\n")
    lim = C.dig(rows[0], "geom.limits")
    n_sbt = sum(1 for r in rows if "sep_band_t" in (C.dig(r, "geom.limits") or {}))
    A("\n### 7.2 `geom.limits` (одинаков у всех 32 строк) и `sep_band_t`\n```json\n"
      + json.dumps(lim, ensure_ascii=False, indent=1) + "\n```\n")
    A(f"\n`sep_band_t` в `geom.limits`: {n_sbt} из {len(rows)} строк — ключа нет; в `specs/ptk_input.yaml` "
      "`sep_band_t: 0.0` → хэш ID не меняется (Д-285 п. 5). `.10` — подшипник `b10` (`d`, `D`, `B`, `da`), "
      "`r_.10 = D/2`. Гайка пакета: в расчёте только `nut_h` 4.0 (высота, `ptk_layout.SUP`), радиуса нет.\n")

    ds = C.yml("specs/ptk_designs.yaml")
    A("\n### 7.3 ptk_designs.yaml: 6 записей — выход, `.09`/`.10`, крышки, заготовка\n")
    for rec in ds:
        lay = rec.get("layout") or {}
        out = lay.get("output") or {}
        fl = out.get("flange") if isinstance(out.get("flange"), dict) else None
        sub = {"name": rec.get("name"), "id": rec.get("id"), "code": lay.get("code"),
               "layout": lay.get("name"), "length": lay.get("length"), "parts": lay.get("parts"),
               "b09": {k: (lay.get("b09") or {}).get(k) for k in ("id", "d", "D", "B", "da", "n_lim")},
               "b10": {k: (lay.get("b10") or {}).get(k) for k in ("id", "d", "D", "B", "da", "n_lim")},
               "output": {k: out.get(k) for k in ("link", "hub_l", "hub_by", "flush", "lip_B", "tau",
                                                   "tau_allow", "r_h", "da_est", "s_ob", "s_ob_need")},
               "flange": ({k: fl.get(k) for k in ("screw", "n", "r", "d_tap", "depth", "T_fric", "n_p",
                                                    "pin_d", "pin_depth")} if fl else None),
               "grooves": out.get("grooves"), "covers": lay.get("covers"), "cup": lay.get("cup"),
               "blank": {k: (lay.get("blank") or {}).get(k) for k in ("material", "tube", "bar", "sheet")}}
        A(f"\n#### {rec.get('id')} · {rec.get('name')}\n```json\n"
          + json.dumps(sub, ensure_ascii=False, indent=1) + "\n```\n")

    pr = C.yml("specs/products.yaml")["PTK"]["parts"]
    A("\n### 7.4 products.yaml → PTK.parts (01, 02, 07, 09, 10, 11, 12, 13, 14, 15, 16, 17, 18)\n```json\n"
      + json.dumps({k: pr[k] for k in ("01", "02", "07", "09", "10", "11", "12", "13", "14", "15", "16", "17", "18")
                    if k in pr}, ensure_ascii=False, indent=1) + "\n```\n")

    A("\n### 7.5 stock.yaml: 40Х (пруток/лист/поковка) и строки с «труб»\n```yaml\n"
      + C.block_yaml("specs/stock.yaml", "40Х") + "\n```\n```\n"
      + "\n".join(ln for ln in C.rd("specs/stock.yaml").split("\n") if "труб" in ln)[:6000] + "\n```\n")

    A("\n### 7.6 materials.yaml: 38Х2МЮА, 40Х\n```yaml\n"
      + C.block_yaml("specs/materials.yaml", "38Х2МЮА") + "\n" + C.block_yaml("specs/materials.yaml", "40Х")
      + "\n```\n")

    A("\n### 7.7 reports/route_envelope.md (начало: огибающая и маршруты)\n```\n"
      + "\n".join(C.rd("reports/route_envelope.md").split("\n")[:30]) + "\n```\n")
    A("\n`tools/route_envelope.py` — модуль огибающей; поле `route` каждой строки — в таблице 7.1 "
      "(`op`, `h`, `cap`, `margin`, `status`).\n")

    inp = C.yml("specs/ptk_input.yaml")
    wantk = {"sep_band_t", "sep_asm_gap", "sep_gap", "row_gap", "sep_web", "sep_web_min", "sep_k", "sep_z_n",
             "sep_z_h", "sep_z_dr_min", "sep_ax_max", "rows", "row_phases", "ring_z_ch", "ring_z_gap", "ring_z_n",
             "ring_z_h", "ring_z_K", "ring_z_sig", "ring_z_tau", "ring_z_use_fea", "ring_z_dr_min", "hub_wall",
             "nut_h", "ax_gap", "out_ext", "snap_h", "snap_web", "lip", "hub_web", "cup_t", "seat_wall", "ring_w",
             "fl_mu", "fl_safety", "fl_web", "fl_n_min", "fl_tau_pin", "seat_fit", "tau_pin", "sig_wall", "ob_min",
             "band_h_list", "edge_k", "hole12", "pin_wall", "pin_d", "pin_l", "pin_n"}
    res = {}

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in wantk and not isinstance(v, (dict, list)):
                    res.setdefault(k, set()).add(str(v))
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(inp)
    A("\n### 7.8 ptk_input.yaml: ключи пояса, зубьев, посадок и фланца (сводка значений)\n```\n"
      + "\n".join(f"{k}: {sorted(v, key=lambda z: (len(z), z))}" for k, v in sorted(res.items())) + "\n```\n")

    A("\n## 8. Порядок сборки и посадочные цепи\n")
    dec = C.rd("specs/DECISIONS.md")

    def frag(key, n=2600):
        j = dec.find(key)
        return dec[j:j + n] if j >= 0 else f"(нет {key})"

    A("### 8.1 Д-150 (DECISIONS.md)\n```\n" + frag("### Д-150") + "\n```\n")
    A("\n### 8.2 Д-102 (DECISIONS.md)\n```\n" + frag("### Д-102") + "\n```\n")
    A("\n### 8.3 `r_asm` в egm/ptk.py (коридор ввода генератора)\n```python\n"
      + C.around("egm/ptk.py", "r_asm =", 4, 14, 3) + "\n```\n")

    A("\n## 9. Что просим\n1. CP-147: постановка по `request_cp147_rev23.1_M.md` — вал с фланцем ISO 9409-1 "
      "(`flange_check`, ряд стандарта), шлицы `.12D`/вал и гайка-опция (Д-287), `.07B` зеркально (Д-102 п. 1), "
      "`hub_l`, `spline_check`.\n"
      "2. CP-146/CP-151: уточнения по `tooth_wall_min` и `z_out`, `ToothSlot` (вопросы §5 запроса).\n"
      "3. Чего не хватает в контексте (вопрос §6 запроса).\n")
    return "\n".join(s) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/home/user/workspace/rev23.1/CTX-cp147-rev23.1-output-flange.md")
    ap.add_argument("--manifest", default=None)
    a = ap.parse_args()
    txt = build()
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(txt, encoding="utf-8")
    man = C.manifest(out, PROFILE, C.sh("git", "rev-parse", "--short", "HEAD"), DATE)
    if a.manifest:
        pathlib.Path(a.manifest).write_text(man.read_text(encoding="utf-8"), encoding="utf-8")
    print("bytes", len(txt.encode()), "lines", txt.count("\n"))
