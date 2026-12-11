#!/usr/bin/env python3
"""ctx_local — «пол» контекста для внешней модели (INS-91B §10, Д-146).

Профиль задаёт обязательный состав контекста. Скрипт:
  1) проверяет, что каждый обязательный файл существует и читается целиком;
  2) вставляет файлы ДОСЛОВНО, с путём, sha256, числом строк и байт;
  3) фрагменты (реестры, сортамент, products) режет по ключам, а не пересказом;
  4) перечитывает собранный документ и сверяет sha256 каждого блока с файлом —
     расхождение означает обрезку или подмену и валит сборку;
  5) пишет манифест .manifest.json и чек-лист; без --allow-missing отсутствие
     обязательного файла — ошибка (контекст не выпускается).

Использование:
    python3 tools/ctx_local.py --profile ring --check
    python3 tools/ctx_local.py --profile ring --base <sha> --cp CP-130 --out /tmp/ctx.md
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# профиль ring — серия «Венец .01» (CP-128…CP-135), требования модели 2026-11-26
PROFILES = {
    "ring": {
        "title": "Серия «Венец .01» — снижение массы",
        "whole": [
            "egm/ptk.py",
            "egm/ptk_force.py",
            "egm/ptk_profile.py",
            "egm/ptk_parts.py",
            "egm/ptk_doc.py",
            "egm/materials.py",
            "egm/cad/ptk_ring.py",
            "egm/cad/model.py",
            "specs/ptk_input.yaml",
            "specs/materials.yaml",
            "templates/SPEC-10_PTK_CALC.md.tmpl",
        ],
        "optional": [
            "egm/cad/step.py",
            "egm/cad/svg.py",
            "specs/ptk_design_input.yaml",
            "configs/application.yaml",
        ],
        "decisions": ["Д-08", "Д-19", "Д-126", "Д-140", "Д-141", "Д-142",
                      "Д-143", "Д-144", "Д-145", "Д-146"],
        "oq": ["OQ-48", "OQ-51", "OQ-52", "OQ-53"],
        "cp_prefix": ["CP-128", "CP-129", "CP-130", "CP-131", "CP-132",
                      "CP-133", "CP-134", "CP-135"],
        "stock_keys": ["ШХ15"],
        "product_parts": ["01", "05", "07", "18"],
        # Д-147: основной образец серии; его запись обязательна в контексте
        "config_ids": ["PTK-032-R7X20-22M5P2-00AD4E"],
        "main_id": "PTK-032-R7X20-22M5P2-00AD4E",
        "spec10_neighbours": 2,
    },
}
PROFILES["ring"]["stock_keys"] += []      # новые марки добавляет CP-129

# профиль tech07 — review TECH-07 (сборка ПТК) и старт CP-134 (межвенцовое зацепление), rev16.0
PROFILES["tech07"] = {
    "title": "TECH-07 «Сборка ПТК» + CP-134 «Прямой зуб внатяг / монолит»",
    "whole": [
        "docs/Технология изготовления/TECH-07-Сборка ПТК (пакет венцов и генератор).md",
        "egm/ptk.py",
        "egm/ptk_force.py",
        "egm/ptk_profile.py",
        "egm/ptk_parts.py",
        "egm/ptk_layout.py",
        "egm/materials.py",
        "egm/cad/ptk_ring.py",
        "egm/cad/assy.py",
        "egm/cad/model.py",
        "specs/ptk_input.yaml",
        "specs/materials.yaml",
        "templates/SPEC-10_PTK_CALC.md.tmpl",
    ],
    "optional": [
        "egm/cad/step.py",
        "egm/cad/svg.py",
        "configs/application.yaml",
    ],
    "decisions": ["Д-08", "Д-19", "Д-46", "Д-49", "Д-52", "Д-61",
                  "Д-140", "Д-141", "Д-142", "Д-143", "Д-144", "Д-145",
                  "Д-146", "Д-147", "Д-148", "Д-149"],
    "oq": ["OQ-48", "OQ-51", "OQ-52", "OQ-54", "OQ-55", "OQ-56"],
    "cp_prefix": ["CP-130", "CP-131", "CP-134", "CP-132", "CP-133", "CP-135"],
    "stock_keys": ["ШХ15", "ШХ15СГ"],
    "product_parts": ["01", "02", "03", "04", "05", "07", "11", "18"],
    "config_ids": ["PTK-032-R7X20-22M5P2-00AD4E"],
    "main_id": "PTK-032-R7X20-22M5P2-00AD4E",
    "spec10_neighbours": 2,
}

# ВРЕМЕННО (rev16.2, до закрытия цикла CP-139/CP-137/CP-140):
#   профиль "fea" — «пол контекста» по запросу модели (R10 ответа rev16.2) и распределение
#   ролей модели/агента/заказчика (specs/CODE_PLAN-CP-136_CP-144.md). Требования модели:
#   тексты Д-140…Д-155 и OQ-46/51/58 ЦЕЛИКОМ (не фрагментами), egm/fea.py, main.py целиком,
#   ptk_doc.py без обрезки GLOSSARY/dump, шаблон SPEC-10 целиком, генераторы и разбор .inp.
#   После цикла работ и «пол контекста», и файл распределения ролей УДАЛЯЮТСЯ — тогда этот
#   профиль снять, а в spec10/decisions вернуться к фрагментам. Не считать постоянным.
PROFILES["fea"] = {
    "title": "CP-139 шаг 1 — реестр МКЭ-проверок (временный «пол контекста», rev16.2)",
    "whole": [
        "specs/DECISIONS.md",            # целиком: тексты Д-140…Д-155 нужны дословно
        "specs/CODE_PLAN.md",            # целиком: CP-136…CP-140 без обрезки
        "specs/SPEC-10_PTK_CALC.md",
        "main.py",
        "egm/fea.py",
        "tools/fea_inp.py",                  # проблемный файл: генератор дек и check() — целиком
        "egm/ptk.py",
        "egm/ptk_force.py",
        "egm/ptk_doc.py",
        "egm/ptk_profile.py",
        "egm/ptk_parts.py",
        "egm/materials.py",
        "egm/cad/ptk_ring.py",
        "egm/cad/ptk_sep.py",
        "egm/cad/model.py",
        "specs/ptk_input.yaml",
        "specs/materials.yaml",
        "specs/stock.yaml",
        "specs/products.yaml",
        "templates/SPEC-10_PTK_CALC.md.tmpl",
        "docs/МКЭ/ТЗ-МКЭ-ПТК.md",
        "docs/МКЭ/КАК-МКЭ-в-FreeCAD.md",
        "docs/Технология изготовления/TECH-07-Сборка ПТК (пакет венцов и генератор).md",
        "docs/Технология изготовления/TECH-09-Расчёт венца (что считаем и как).md",
        "docs/Технология изготовления/TECH-10-Изготовление венца (материал, маршруты, фазировка).md",
        "specs/SPEC-04_ARCHITECTURE.md",
        "specs/CODE_PLAN-CP-136_CP-144.md",   # ВРЕМЕННО: распределение ролей, удалить по циклу
    ],
    "edit": ["tools/fea_inp.py", "tools/fea_parse.py", "tools/s7_extra.py"],          # файл к правке — всегда целиком (INS-91B §3.4)
    "optional": [
        "tools/fea_parse.py",
        "fea/registry.yaml",
    ],
    "decisions": [],                 # полные тексты уже в whole — фрагменты не нужны
    "oq": [],
    "cp_prefix": [],
    "stock_keys": [],
    "product_parts": [],
    "config_ids": ["PTK-032-R7X20-22M5P2-00AD4E"],
    "main_id": "PTK-032-R7X20-22M5P2-00AD4E",
    "spec10_neighbours": 3,
}

PROFILES["cp136"] = {
    "title": "CP-136 mono: ring_unit(mode=\"mono\"), торцевые зубья, k_mono/k_ring",
    "whole": [
        "egm/ptk.py",
        "egm/ptk_force.py",
        "egm/fea.py",
        "egm/ptk_doc.py",
        "egm/ptk_parts.py",
        "egm/cad/ptk_ring.py",
        "egm/cad/model.py",
        "egm/cad/assy.py",
        "egm/cad/ptk_sep.py",
        "egm/cad/ptk_spacer.py",
        "specs/ptk_input.yaml",
        "specs/CODE_PLAN-CP-136_CP-144.md",
        "specs/CODE_PLAN.md",
        "specs/products.yaml",
        "tools/fea_inp.py",
        "tools/fea_parse.py",
        "docs/МКЭ/МКЭ-в-ПТК-порядок-работы.md",
        "docs/МКЭ/Сверка-МКЭ-с-балочной-теорией.md",
        "fea/PTK-032-R7X20-22M6P2-6E6851/run_ccx.sh",
        "fea/PTK-032-R7X20-22M6P2-6E6851/RUNS.md",
        "fea/PTK-032-R7X20-22M6P2-6E6851/АНАЛИЗ-прогон4.md",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-free/check.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-pack/check.yaml",
    ],
    "extra": [],
    "edit": ["egm/ptk_force.py", "egm/ptk.py", "egm/fea.py"],
    "new": [], "runs": [], "decks": [], "optional": [],
    "decisions": ["Д-127","Д-140","Д-141","Д-142","Д-143","Д-144","Д-145","Д-146","Д-147","Д-148",
                  "Д-149","Д-150","Д-151","Д-152","Д-153","Д-154","Д-155","Д-169","Д-170","Д-171",
                  "Д-172","Д-173","Д-174","Д-175"],
    "oq": ["OQ-51","OQ-58","OQ-63"],
    "cp_prefix": ["CP-136","CP-139","CP-142"],
    "stock_keys": [], "product_parts": [], "config_ids": [],
    "main_id": "PTK-032-R7X20-22M6P2-6E6851", "spec10_neighbours": 0,
    "slices": [["specs/CODE_PLAN-CP-136_CP-144.md","## 7. R6"],
               ["egm/cad/assy.py","spacers"],
               ["egm/cad/ptk_ring.py","def "]],
    "absent": [
        "`job.dat`/`job.frd` — не в git (Д-170); числа в `check.yaml` и `АНАЛИЗ-прогон4.md`.",
        "`specs/ptk_configs.yaml` (2 МБ) не подаётся целиком — выборка строк в `docs/Приёмка-ID-rev17.1.md`.",
        "`egm/cad/ptk_ring.py` ВКЛЮЧЁН (6.8 КБ) — прежнее сообщение об отсутствии было ошибкой.",
    ],
}

PROFILES["cp136b_slim"] = {
    "title": "CP-136b slim: только код соединения и зубьев (по замечанию модели)",
    "whole": ["egm/ptk.py","egm/ptk_force.py","egm/ptk_parts.py","egm/ptk_doc.py","egm/products.py",
              "egm/cad/ptk_ring.py","egm/cad/assy.py","specs/ptk_input.yaml","specs/DECISIONS.md"],
    "extra": [], "edit": ["egm/ptk.py","egm/ptk_parts.py"], "new": [], "runs": [], "decks": [],
    "optional": [],
    "decisions": [],
    "oq": [],
    "cp_prefix": ["CP-136"],
    "stock_keys": [], "product_parts": [], "config_ids": [],
    "main_id": "PTK-032-R7X20-22M5P2-507B63", "spec10_neighbours": 0,
    "slices": [["specs/CODE_PLAN-CP-136_CP-144.md","## Статус CP-136 (rev17.5)"]],
    "absent": ["`job.dat`/`job.frd` — не в git (Д-170).",
               "`specs/ptk_configs.yaml` (2 МБ) — только выписка при необходимости.",
               "`egm/cad/*`, `fea_*`, деки, статьи МКЭ — нужны в CP-136c/d, не здесь."],
}

PROFILES["cp136d"] = {**PROFILES["cp136b_slim"],
    "title": "CP-136d-1: монолит в CAD, запас на трубу",
    "whole": ['egm/ptk.py', 'egm/ptk_force.py', 'egm/ptk_parts.py', 'egm/ptk_doc.py', 'egm/cad/ptk_ring.py', 'egm/cad/assy.py', 'egm/cad/model.py', 'egm/cad/step.py', 'egm/cad/ptk_cover.py', 'tools/freecad_techdraw.py', 'specs/ptk_input.yaml', 'specs/DECISIONS.md'],
    "slices": [], "decisions": [], "oq": []}


PROFILES["cp144"] = {
    "title": "CP-144 rev18.6: CAD-недоработки, рядность, выжимка решений (без локальных реестров)",
    "whole": ["egm/ptk.py", "egm/ptk_force.py", "egm/ptk_parts.py", "egm/ptk_profile.py",
              "egm/ptk_layout.py", "egm/fea.py",
              "egm/cad/ptk_ring.py", "egm/cad/ptk_cover.py", "egm/cad/ptk_sep.py",
              "egm/cad/ptk_ecc.py", "egm/cad/model.py", "egm/cad/step.py", "egm/cad/assy.py",
              "specs/ptk_input.yaml", "specs/products.yaml",
              "specs/duty.yaml", "egm/duty.py",
              "specs/CODE_PLAN-CP-136_CP-144.md", "specs/DECISIONS-CP-136_CP-144.md"],
    "extra": [], "edit": [], "new": [], "runs": [], "decks": [], "optional": [],
    "decisions": [], "oq": [], "cp_prefix": [], "stock_keys": [], "product_parts": [],
    "config_ids": [], "main_id": "PTK-032-R7X20-22M5P2-507B63", "spec10_neighbours": 0,
    "slices": [],
    "absent": ["`specs/CODE_PLAN.md` и полный `specs/DECISIONS.md` — локальные, модели не отправляются.",
               "`specs/ptk_configs.yaml` (2 МБ) — только выписка по ID при необходимости.",
               "`tools/freecad_techdraw.py` — Д-190 закрыто; `egm/ptk_doc.py` — глоссарий.",
               "`tools/route_envelope.py`, `specs/resources.yaml` — CP-141 закрыт."]}

PROFILES["cp144_fea"] = {
    "title": "CP-144 работа 8: постановка Р-3 (сепаратор) без CAD",
    "whole": ["egm/ptk_force.py", "egm/ptk_parts.py", "egm/fea.py", "tools/fea_inp.py",
              "egm/cad/ptk_sep.py", "docs/МКЭ/ТЗ-МКЭ-ПТК.md",
              "specs/DECISIONS-CP-136_CP-144.md"],
    "extra": [], "edit": [], "new": [], "runs": [], "decks": [], "optional": [],
    "decisions": [], "oq": [], "cp_prefix": [], "stock_keys": [], "product_parts": [],
    "config_ids": [], "main_id": "", "spec10_neighbours": 0, "slices": [],
    "absent": ["CAD-файлы в этот профиль не включаются."]}

PROFILES["cp144m"] = {
    "title": "CP-144 rev19.2: обод .18 A/B, выбор подшипника (Д-200), режим эксплуатации (Д-201)",
    "whole": ["egm/ptk.py", "egm/ptk_parts.py", "egm/ptk_profile.py", "egm/ptk_layout.py",
              "egm/ptk_design.py", "egm/cad/ptk_ring.py", "egm/cad/ptk_cover.py",
              "egm/cad/ptk_sep.py", "egm/cad/ptk_ecc.py", "egm/cad/model.py",
              "egm/cad/step.py", "egm/cad/assy.py",
              "specs/ptk_input-cp144.yaml", "specs/rim_ref-cp144.yaml",
              "specs/products.yaml", "specs/materials.yaml",
              "specs/CODE_PLAN-CP-136_CP-144.md", "specs/DECISIONS-CP-136_CP-144.md"],
    "extra": [], "edit": [], "new": [], "runs": [], "decks": [], "optional": [],
    "decisions": [], "oq": [], "cp_prefix": [], "stock_keys": [], "product_parts": [],
    "config_ids": [], "main_id": "", "spec10_neighbours": 0, "slices": [],
    "absent": [
        "`specs/ptk_input.yaml` целиком не подаётся: вместо него выписка `specs/ptk_input-cp144.yaml` (limits + u_calc[32]).",
        "`specs/ptk_configs.yaml` (2 МБ) не подаётся: значения rim по трём опорным ID — `specs/rim_ref-cp144.yaml`.",
        "`egm/fea.py`, `tools/fea_inp.py` — работа 8 (Р-3), не работа 4.",
        "`specs/CODE_PLAN.md` и полный `specs/DECISIONS.md` — локальные, модели не отправляются.",
        "`tools/freecad_techdraw.py`, `docs/МКЭ/*` — Д-190 закрыто, к ободу не относятся."],
}

PROFILES["cp136b"] = {
    "title": "CP-136b: ring_joint bolts|mono, код ID MONO/T8, t_hold по Д-152, ring_fit до Ø194",
    "whole": PROFILES["cp136"]["whole"] + [
        "egm/cad/ptk_hub.py",
        "egm/cad/techdraw.py",
        "egm/cad/techdraw_sheet.py",
        "egm/cad/step.py",
        "egm/cad/svg.py",
    ],
    "extra": [],
    "edit": ["egm/ptk.py", "egm/ptk_force.py", "egm/ptk_parts.py"],
    "new": [], "runs": [], "decks": [], "optional": [],
    "decisions": ["Д-127","Д-140","Д-141","Д-142","Д-143","Д-144","Д-145","Д-146","Д-147","Д-148",
                  "Д-149","Д-150","Д-151","Д-152","Д-153","Д-154","Д-155","Д-169","Д-170","Д-171",
                  "Д-172","Д-173","Д-174","Д-175","Д-176","Д-177"],
    "oq": ["OQ-51","OQ-58","OQ-63"],
    "cp_prefix": ["CP-134","CP-136","CP-139","CP-142"],
    "stock_keys": [], "product_parts": [], "config_ids": [],
    "main_id": "PTK-032-R7X20-22M6P2-6E6851", "spec10_neighbours": 0,
    "slices": [["specs/CODE_PLAN-CP-136_CP-144.md","## 7. R6"],
               ["specs/CODE_PLAN-CP-136_CP-144.md","## Статус CP-136 (rev17.5)"],
               ["egm/ptk.py","def ring("],
               ["egm/cad/ptk_hub.py","def "]],
    "absent": [
        "`job.dat`/`job.frd` — не в git (Д-170); числа в `check.yaml` и `АНАЛИЗ-прогон4.md`.",
        "`specs/ptk_configs.yaml` (2 МБ) не подаётся целиком — таблица в `docs/Приёмка-ID-rev17.1.md`.",
        "`docs/Приёмка-ID-rev17.1.md` — справочный: приёмка ID не ведётся (Д-177).",
    ],
}

PROFILES["cp142"] = {
    "title": "rev17.2 + CP-142: цель подбора D венца, приёмка сети, таблица 57 записей",
    "whole": [
        "egm/ptk.py",
        "egm/ptk_force.py",
        "egm/fea.py",
        "egm/ptk_doc.py",
        "egm/ptk_parts.py",
        "specs/ptk_input.yaml",
        "specs/CODE_PLAN-CP-136_CP-144.md",
        "specs/CODE_PLAN.md",
        "tools/fea_inp.py",
        "tools/fea_parse.py",
        "docs/Приёмка-ID-rev17.1.md",
        "docs/МКЭ/МКЭ-в-ПТК-порядок-работы.md",
        "docs/МКЭ/Сверка-МКЭ-с-балочной-теорией.md",
        "fea/PTK-032-R7X20-22M6P2-6E6851/run_ccx.sh",
        "fea/PTK-032-R7X20-22M6P2-6E6851/RUNS.md",
        "fea/PTK-032-R7X20-22M6P2-6E6851/АНАЛИЗ-прогон4.md",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-free/check.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-pack/check.yaml",
    ],
    "edit": ["egm/ptk.py", "egm/ptk_force.py", "egm/fea.py"],
    "new": [],
    "runs": [],
    "decks": [],
    "optional": [],
    "decisions": ["Д-127", "Д-140", "Д-141", "Д-142", "Д-143", "Д-144", "Д-145", "Д-146", "Д-147",
                  "Д-148", "Д-149", "Д-150", "Д-151", "Д-152", "Д-153", "Д-154", "Д-155",
                  "Д-169", "Д-170", "Д-171", "Д-172", "Д-173"],
    "oq": ["OQ-51", "OQ-58", "OQ-63"],
    "cp_prefix": ["CP-136", "CP-139", "CP-142"],
    "stock_keys": [],
    "product_parts": [],
    "config_ids": [],
    "main_id": "PTK-032-R7X20-22M6P2-6E6851",
    "spec10_neighbours": 0,
    "slices": [["specs/CODE_PLAN-CP-136_CP-144.md", "## 13. Правки rev16.6"]],
    "absent": [
        "`egm/cad/ptk_ring.py` в репозитории НЕТ (в `egm/cad/` — ptk_collar, ptk_cover, ptk_ecc, ptk_hub, "
        "model, assy). Геометрия венца — в `egm/cad/model.py`; если нужна отдельно, скажите.",
        "`specs/ptk_configs.yaml` (2 МБ) не подаётся целиком: полная таблица 57 записей — "
        "`docs/Приёмка-ID-rev17.1.md`, там же M_w, M_s, ring_up, target.",
        "`job.dat`/`job.frd` — не в git (Д-170), числа — в `check.yaml` и `АНАЛИЗ-прогон4.md`.",
    ],
}

PROFILES["cp139b"] = {
    "title": "CP-139 rev17.2: k_m внесён (κ = 1.0), приёмка 8 ID, следующий шаг — Q13/mono",
    "whole": [
        "egm/ptk_doc.py",
        "specs/CODE_PLAN-CP-136_CP-144.md",
        "specs/CODE_PLAN.md",
        "docs/МКЭ/МКЭ-в-ПТК-порядок-работы.md",
        "docs/МКЭ/Сверка-МКЭ-с-балочной-теорией.md",
        "fea/PTK-032-R7X20-22M6P2-6E6851/run_ccx.sh",
        "fea/PTK-032-R7X20-22M6P2-6E6851/RUNS.md",
        "egm/ptk_force.py",
        "egm/ptk.py",
        "egm/fea.py",
        "specs/ptk_input.yaml",
        "tools/fea_inp.py",
        "tools/fea_parse.py",
        "fea/PTK-032-R7X20-22M6P2-6E6851/АНАЛИЗ-прогон4.md",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-free/job.inp",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-pack/job.inp",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1/load.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-pack/load.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-free/check.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-pack/check.yaml",
    ],
    "edit": ["egm/ptk_force.py", "egm/ptk.py", "egm/fea.py"],
    "new": [],
    "runs": [],
    "decks": [],
    "optional": [],
    "decisions": ["Д-155", "Д-162", "Д-168", "Д-169", "Д-170", "Д-171"],
    "oq": ["OQ-63"],
    "oq": [],
    "cp_prefix": ["CP-136", "CP-138", "CP-139", "CP-140"],
    "stock_keys": [],
    "product_parts": [],
    "config_ids": [],
    "main_id": "PTK-032-R7X20-22M6P2-6E6851",
    "spec10_neighbours": 0,
    "absent": [
        "`fea/.../job.dat`, `job.frd` — не в git (воспроизводимы, sha256 в `RUNS.md`); "
        "числа разбора — в `check.yaml` и `АНАЛИЗ-прогон4.md`.",
    ],
}

PROFILES["cp139"] = {
    "title": "CP-139: патч 1a (k_m, сверка по сечению), повторный разбор S7, прогон S8",
    "whole": [
        "tools/fea_inp.py",      # файл к правке
        "tools/fea_parse.py",    # файл к правке (1d-1/1d-2)
        "fea/PTK-032-R7X20-22M6P2-6E6851/S6/result-K-free.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/S6/result-K-pack.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/S6/out/K-free-job.dat",
        "fea/PTK-032-R7X20-22M6P2-6E6851/S6/out/K-pack-job.dat",
        "egm/fea.py",
        "fea/registry.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1/load.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-pack/load.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/S7/АНАЛИЗ-S7.md",
        "fea/PTK-032-R7X20-22M6P2-6E6851/S7/out/M_ov-1-K-free/check.yaml",
        "fea/PTK-032-R7X20-22M6P2-6E6851/S7/out/M_ov-1-K-pack/check.yaml",
        "tools/s7_extra.py",
    ],
    "edit": ["tools/fea_inp.py", "tools/fea_parse.py"],
    "new": [],
    "runs": [],                  # реальный прогон S6 — см. whole (dat + result-*.yaml)
    "decks": [                   # деки обеих серий: check() проверяется на всех четырёх
        "fea/_V/V-cube/job.inp",
        "fea/_V/V-ring/job.inp",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-free/job.inp",
        "fea/PTK-032-R7X20-22M6P2-6E6851/M_ov-1-K-pack/job.inp",
    ],
    "optional": [],
    "decisions": ["Д-154", "Д-155", "Д-160", "Д-161", "Д-162", "Д-163",
                  "Д-164", "Д-165", "Д-166", "Д-167", "Д-168"],
    "oq": [],
    # следующий контекст (rev17.0 → шаг 1b): нужны целиком — ответ модели, «Что дальше» п. 3
    "next_context": [
        "egm/ptk_force.py", "egm/ptk.py", "egm/fea.py", "specs/ptk_input.yaml",
    ],
    # что приложить к следующему разбору после прогона: .dat + .frd + .inp + run.yaml
    "post_run": ["job.dat", "job.frd", "job.inp", "run.yaml"],
    "cp_prefix": ["CP-138", "CP-139", "CP-140", "CP-141"],
    "stock_keys": [],
    "product_parts": [],
    "config_ids": [],
    "main_id": "",
    "spec10_neighbours": 0,
    "absent": [
        "`fea/.../S6/out/*.frd`, `*.12d`, `*.cvg`, `*.sta`, `*.out` — не включены: `fea_parse` "
        "читает только `.dat`; `.inp` прогона S6 совпадает с деками rev16.7 (отличие — шаг 2).",
        "Прогоны ccx выполняет пользователь (INS-91B §1.1); у агента ccx нет.",
        "`specs/CODE_PLAN-CP-136_CP-144.md` (распределение ролей, временный) — в профиль не включён: "
        "его текст относится к циклу CP-136…CP-140 и дублирует строки CODE_PLAN.",
        "`specs/SPEC-10_PTK_CALC.md` целиком (106 КБ) — не включён: задача не меняет ни M, ни ID, "
        "выборка SPEC-10 не нужна.",
    ],
}

sha = lambda b: hashlib.sha256(b).hexdigest()
def read(rel):
    with open(os.path.join(ROOT, rel), "rb") as f:
        return f.read()


for _p in PROFILES.values():                # дедуп целых файлов во всех профилях
    _p["whole"] = list(dict.fromkeys(_p.get("whole") or []))


def block(rel, data=None):
    data = read(rel) if data is None else data
    text = data.decode("utf-8")
    h = sha(data.rstrip(b"\n"))
    return (f"### FILE: {rel}\n"
            f"<!-- sha256 {h} | {len(data)} байт | {text.count(chr(10))} строк -->\n"
            f"~~~~{_lang(rel)}\n{text.rstrip(chr(10))}\n~~~~\n"), h


def _lang(rel):
    return {".py": "python", ".yaml": "yaml", ".md": "markdown", ".tmpl": "markdown"}.get(
        os.path.splitext(rel)[1], "text")


def _section(text, key):
    """Блок YAML по ключу верхнего уровня второго уровня вложенности (stock/products)."""
    lines = text.split("\n")
    out, depth = [], None
    for i, ln in enumerate(lines):
        if depth is None and re.match(rf"^\s*{re.escape(key)}\s*:", ln):
            depth = len(ln) - len(ln.lstrip())
            out = [ln]
            continue
        if depth is not None:
            ind = len(ln) - len(ln.lstrip())
            if ln.strip() and ind <= depth and not ln.lstrip().startswith("#"):
                break
            out.append(ln)
    return "\n".join(out).rstrip()


def _registry(text, key, cont=re.compile(r"^\s{2,}\S")):
    """Пункт реестра: строка с ключом + продолжения (отступ ≥ 2)."""
    lines = text.split("\n")
    res = []
    for i, ln in enumerate(lines):
        if key in ln and (ln.startswith("- ") or ln.startswith("|")):
            res.append(ln)
            j = i + 1
            while j < len(lines) and cont.match(lines[j]) and not lines[j].startswith("|"):
                res.append(lines[j])
                j += 1
    return "\n".join(res)


def _records(text, prefix):
    """Записи list-YAML по префиксу id, дословно, без вложенного parts:."""
    lines = text.split("\n")
    out, i = [], 0
    while i < len(lines):
        if re.match(r"^\s*-\s+u:", lines[i]):
            j = i
            cur = []
            while j < len(lines):
                ln = lines[j]
                if j > i and re.match(r"^\s*-\s+u:", ln):
                    break
                cur.append(ln)
                j += 1
            if any(re.search(rf"^\s*id:\s*{re.escape(prefix)}", x) for x in cur):
                keep, skip = [], False
                for x in cur:
                    if re.match(r"^\s+parts:\s*$", x):
                        skip = True
                        keep.append(x)
                        continue
                    if skip:
                        if re.match(r"^\s{2}\S", x) and not re.match(r"^\s{4,}", x):
                            skip = False
                        else:
                            continue
                    keep.append(x)
                out.extend(keep + [""])
            i = j
        else:
            i += 1
    return "\n".join(out).rstrip()


def _spec10(prof_main, neighbours):
    """SPEC-10 — выборкой (Д-147): строки design_input + образец + соседи по u/телу."""
    text = open(os.path.join(ROOT, "specs/SPEC-10_PTK_CALC.md"), encoding="utf-8").read()
    rows, head, seen = [], [], set()
    for ln in text.split("\n"):
        if ln.startswith("| ID |"):
            head = [ln]
        elif ln.startswith("|---") and head and len(head) == 1:
            head.append(ln)
        elif ln.startswith("| PTK-"):
            c = [x.strip() for x in ln.strip().strip("|").split("|")]
            if c[0] in seen:
                continue
            seen.add(c[0])
            rows.append((c, ln))
    prefixes = [d["id"] for d in yaml_ids()]
    chosen, why = [], {}
    for c, ln in rows:
        for pr in prefixes:
            if c[0].startswith(pr):
                chosen.append(c[0]); why[c[0]] = "designs[] (ptk_design_input)"
    main = next(((c, ln) for c, ln in rows if c[0] == prof_main), None)
    if main:
        if main[0][0] not in why:
            chosen.append(main[0][0])
        why[main[0][0]] = "ОБЯЗАТЕЛЬНО: основной образец (Д-147)"
        u, rol, d_out = main[0][1], main[0][2], float(main[0][15])
        near = sorted(((c, ln) for c, ln in rows
                       if c[1] == u and c[2] == rol and c[0] != prof_main),
                      key=lambda t: abs(float(t[0][15]) - d_out))[:neighbours]
        for c, ln in near:
            if c[0] not in why:
                chosen.append(c[0])
                why[c[0]] = f"соседняя позиция: u {u}, то же тело, |D − D_обр| = {abs(float(c[15]) - d_out):g} мм"
    out = ["### FRAGMENT: specs/SPEC-10_PTK_CALC.md — «Результаты» выборкой (Д-147, не целиком)\n",
           "Отбор: " + "; ".join(f"`{k}` — {v}" for k, v in why.items()) + ".\n"]
    out += head + [ln for c, ln in rows if c[0] in chosen]
    return "\n".join(out) + "\n", chosen


def yaml_ids():
    import yaml
    return yaml.safe_load(open(os.path.join(ROOT, "specs/ptk_design_input.yaml"), encoding="utf-8"))["designs"]


def _model_rules():
    """Дословный блок инструкций для модели (INS-91B §6) — в каждый CTX."""
    p = os.path.join(ROOT, "instructions/INS-91B_LOCAL.md")
    try:
        t = open(p, encoding="utf-8").read()
    except FileNotFoundError:
        return "## Инструкции для модели\n(instructions/INS-91B_LOCAL.md не найден)\n"
    m = re.search(r"Ниже — точный блок.*?\n(.*?)\n## 7\.", t, re.S)
    body = m.group(1) if m else ""
    body = "\n".join(ln[4:] if ln.startswith("    ") else ln for ln in body.split("\n"))
    return ("## Инструкции для модели (INS-91B §6, дословно)\n\n"
            "```text\n" + body.strip() + "\n```\n")


def build(prof, base, cp, out, allow_missing=False, opt=False):
    P = PROFILES[prof]
    doc, manifest, problems = [], {"profile": prof, "base": base, "cp": cp, "files": []}, []
    doc.append(f"# КОНТЕКСТ — {P['title']}\n\n"
               f"- Профиль: `{prof}` (пол по INS-91B §10, Д-146)\n"
               f"- База: `{base}`\n- Задача: `{cp}`\n"
               f"- Собрано: `python3 tools/ctx_local.py --profile {prof}`\n"
               "- Правило: файлы ниже — дословные, с sha256; при расхождении хэша "
               "контекст недействителен.\n")
    for rel in P["whole"]:
        try:
            b, h = block(rel)
        except FileNotFoundError:
            problems.append(f"нет обязательного файла: {rel}")
            continue
        doc.append(b)
        manifest["files"].append({"path": rel, "sha256": h, "mode": "whole",
                                  "bytes": len(read(rel))})
    for rel in (P["optional"] if opt else []):
        try:
            b, h = block(rel)
        except FileNotFoundError:
            manifest["files"].append({"path": rel, "mode": "absent"})
            continue
        doc.append(b)
        manifest["files"].append({"path": rel, "sha256": h, "mode": "whole"})

    if P.get("edit") or P.get("new"):
        hdr = []
        if P.get("edit"):
            hdr.append("**Файлы к правке (даны целиком, INS-91B §3.4):** "
                       + ", ".join(f"`{r}`" for r in P["edit"]))
        if P.get("new"):
            hdr.append("**Новые файлы:** " + ", ".join(f"`{r}`" for r in P["new"]))
        doc.append("\n".join(hdr) + "\n")

    if P["decisions"] or P["oq"]:
        dec = read("specs/DECISIONS.md").decode()
        frag = [f"### FRAGMENT: specs/DECISIONS.md ({', '.join(P['decisions'] + P['oq'])})\n"]
        for k in P["decisions"] + P["oq"]:
            s = _registry(dec, k)
            frag.append(f"#### {k}\n{s if s else '— не найдено —'}\n")
        doc.append("\n".join(frag))

    if P["cp_prefix"]:
        plan = read("specs/CODE_PLAN.md").decode()
        doc.append("### FRAGMENT: specs/CODE_PLAN.md — пункты задачи\n"
                   + "\n".join(_registry(plan, k) for k in P["cp_prefix"]) + "\n")

    if P["stock_keys"]:
        stock = read("specs/stock.yaml").decode()
        doc.append("### FRAGMENT: specs/stock.yaml — разделы марок\n"
                   + "\n".join(f"#### {k}\n{_section(stock, k)}" for k in P["stock_keys"]) + "\n")

    if P["product_parts"]:
        prods = read("specs/products.yaml").decode()
        doc.append("### FRAGMENT: specs/products.yaml — детали\n"
                   + "\n".join(f"#### parts.{n}\n{_section(prods, repr(n))}" for n in P["product_parts"]) + "\n")

    for rel, marker in P.get("slices", []):
        if rel in P.get("whole", []):      # дедуп: файл уже подан целиком
            continue
        try:
            txt = read(rel).decode()
        except FileNotFoundError:
            problems.append(f"нет файла для среза: {rel}")
            continue
        i = txt.find(marker)
        if i < 0:
            problems.append(f"срез не найден: {rel} / {marker}")
            continue
        doc.append(f"### FRAGMENT: {rel} — срез от «{marker}» (полный файл выше)\n~~~~\n{txt[i:]}\n~~~~\n")

    for rel in P.get("decks", []):
        try:
            b_, h = block(rel)
        except FileNotFoundError:
            problems.append(f"нет файла деки: {rel}")
            continue
        doc.append(b_)
        manifest["files"].append({"path": rel, "sha256": h, "mode": "deck",
                                  "bytes": len(read(rel))})

    if P["config_ids"]:
        cfgs = read("specs/ptk_configs.yaml").decode()
        recs = "\n".join(_records(cfgs, i) for i in P["config_ids"])
        doc.append("### FRAGMENT: specs/ptk_configs.yaml — записи (без parts:, Д-139/3.4.1)\n" + recs + "\n")
        if P["main_id"] not in recs:
            problems.append(f"нет записи ptk_configs основного образца: {P['main_id']}")
        sp, chosen = _spec10(P["main_id"], P["spec10_neighbours"])
        doc.append(sp)
        if P["main_id"] not in chosen:
            problems.append(f"в выборке SPEC-10 нет основного образца: {P['main_id']}")
        manifest["spec10_rows"] = chosen
        doc.append("### Данные прогона\n"
                   "- Таблица SPEC-10 после `d_out_max = 203`: `python3 main.py calc` (exit 0, 2026-11-27), "
                   "57 исполнений; выгрузка — `out/specs/SPEC-10_PTK_CALC.md`.\n"
                   "- `.assy.json` венца локально НЕ строится (нет cadquery) — запросить у заказчика.\n"
                   "- Осевой порядок фаз — цитата `egm/ptk.py::phasing` (см. файл выше).\n"
                   "- `specs/ptk_designs.yaml` (шаг 2) на базе построен до смены подшипника на "
                   "NU213-ECJ — проработки в контекст НЕ подаются как актуальные.\n")

    doc.append(_model_rules())
    if P.get("absent"):
        doc.append("## Отсутствует (INS-91B §4 п.6) — по памяти не угадывать\n"
                   + "\n".join(f"- {x}" for x in P["absent"]) + "\n")

    text = "\n".join(doc)

    # самопроверка: каждый блок читается обратно и совпадает по sha
    for f in manifest["files"]:
        if f.get("mode") != "whole":
            continue
        rel, h = f["path"], f["sha256"]
        m = re.search(rf"### FILE: {re.escape(rel)}\n<!-- sha256 ([0-9a-f]{{64}}).*?\n~~~~.*?\n(.*?)\n~~~~",
                      text, re.S)
        if not m:
            problems.append(f"блок не найден в собранном тексте: {rel}")
        elif m.group(1) != h:
            problems.append(f"хэш блока не совпал: {rel}")
        elif sha(m.group(2).encode()) != h:
            problems.append(f"содержимое блока отличается от файла: {rel}")

    manifest["problems"] = problems
    if problems and not allow_missing:
        print("КОНТЕКСТ НЕ СОБРАН:")
        for p in problems:
            print(" -", p)
        return 2
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
        with open(out + ".manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=1)
        print(f"собрано: {out} ({len(text.encode())} байт), файлов: {len(manifest['files'])}")
    else:
        print(f"ok: профиль {prof}, файлов {len(manifest['files'])}, проблем {len(problems)}")
    return 0


def check(prof):
    P = PROFILES[prof]
    bad = [r for r in P["whole"] if not os.path.exists(os.path.join(ROOT, r))]
    print(f"профиль {prof}: обязательно {len(P['whole'])}, есть {len(P['whole']) - len(bad)}")
    for r in bad:
        print("  НЕТ:", r)
    for r in P["optional"]:
        if not os.path.exists(os.path.join(ROOT, r)):
            print("  нет (необязательный):", r)
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="ring", choices=sorted(PROFILES))
    ap.add_argument("--base", default="")
    ap.add_argument("--cp", default="")
    ap.add_argument("--out")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--allow-missing", action="store_true")
    ap.add_argument("--with-optional", action="store_true")
    a = ap.parse_args()
    if a.check:
        return check(a.profile)
    base = a.base or subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                                    capture_output=True, text=True).stdout.strip()
    return build(a.profile, base, a.cp or "—", a.out, a.allow_missing, a.with_optional)


if __name__ == "__main__":
    sys.exit(main())
