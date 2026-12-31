# -*- coding: utf-8 -*-
"""CTX «cp147» rev23.2 — ревью ответа М на rev23.1: полный ответ, отчёт о работе, план rev23.2.

    python3 tools/mkctx_cp147_r232.py [--out <path>] [--manifest <path>]

Собирается по живым файлам ветки rev23.2: ответ `response_rev231.md` (приложен пользователем),
Д-291…Д-296, план §3/§4/§9, новый код (`ptk_join`, `ptk_layout`, `ptk_parts`, вставка в `ptk.calc`),
`specs/iso9409.yaml`, `z_out` из `specs/ptk_configs.yaml`. Библиотека — `ctxlib`.
"""
import argparse
import json
import pathlib
import re

import ctxlib as C

DATE = "2026-12-31"
PROFILE = "cp147"
RESP = "/home/user/workspace/rev23.2/in/response_rev231.md"

REPORT = """
### 3.1 Коммиты rev23.1 (PR #128 слит в main → `4425bec`)

| Коммит | Что |
|---|---|
| `1f2f0f5` | Д-290; `tools/ctxlib.py`, `tools/mkctx_cp147.py`; `context_bundle.py` — шаблоны пакетных планов/решений в полу |
| `0927211` | Д-291…Д-296 по ответу М на rev23.1; план ред. 4 |
| `b20bebc` | правка плана + `ctxlib.dec_frag` (заголовки/буллеты/таблицы и архив) |
| `09bc145` | CP-151/CP-146: `tooth_wall_min`, `teeth_join`, `spline_check`, `splines_pick`; `sep_z_*`/`s09_ax`/`nut_D` в `PtkLimits` и `ptk_input.yaml` |
| `ca8139e` | `sep_band(..., z_out)`; `calc` заполняет `sep.band["z_out"]` по `r.M`; колонки «Зубья .02D» в `ptk_xlsx` |
| `fab933f` | результаты прогона (пользователь): `ptk_configs.yaml`, `ptk_l_cache.yaml`, `cad_report.md` |

### 3.2 Прогон `calc --publish` (32 конфигурации)

- `id`, `M`, `M_req`, `errors` (12), `ok` (20) — без изменений против прошлого прогона; новых предупреждений нет.
- `sep.band.z_out` заполнен в 30 из 32; без него `PTK-050-R6X8-MT8-02047B` и `PTK-050-R6X6-MT8-EE7BA7` — `ok: false` (`D 221 > 203`, сепаратор не строится, `sep = None`).
- Выбор N (порог `ring_z_use_fea` 0.8): 8 — 19 конфигураций, 12 — 7, 16 — 4; `use` 0.341…0.793; `h_web` 3.0 и `t_z_min` 7.0 у всех 30 (стенку утолщать не пришлось нигде).
- A631DB (K20): N 16, use 0.614 (смятие), r_zi 78.09, r_out 85.09, z_h 6.0, h_c 5.5, t_z 7.0, t_z_min 7.0, L_z 9.0, h_web 3.0, b = w_s 16.02, z0 117.0 (= `sep.length`), KF 1689.7, M_b 1102.9, flank `prism`.
- Сверка полей 30 записей (t_z = r_out − r_zi; r_zi ≤ r_out − t_z_min; L_z = z_h + h_web; z0 = sep.length; N чётное; M_b = M) — расхождений 0.

### 3.3 rev23.2 — `53fe8b0` (Д-291, `flange_check`)

- `specs/iso9409.yaml`: ряд 1, 8 размеров; `d1` — диаметр центров отверстий (31.5…160); `d2` h8 — наружный Ø пластины (40…200); `d3` H7 — центрирующее отверстие (20…100); `d4` — резьба (M5…M10); `d5` H7 = 5/6/6/6/8/8/10/10; `t1…t6` — `null` (в OCR ГОСТ Р 60.3.4.1—2017 не читаются — сверить с оригиналом таблицы 1).
- `ptk_layout.iso9409()`, `ptk_layout.flange_check(M, size=None, bolt_class="12.9", mu=0.15, S_M=1.5, k_em=None, M_b=None)`, `flange_self_test()` (вызывается из `ptk_layout.self_test()`).
- Числа (A631DB, M 1102.9, k_em 2, M_b 1102.9): 125-6-M10 12.9 → F_M 44 660 Н, M_slip 2512 Н·м, use_M 0.659, use_em 0.878 (запасы 1.52 / 1.14); 125-6-M10 10.9 → 2147 Н·м ✗; автоподбор 10.9 → 160-6-M10 (2748 Н·м, use 0.803).
- Все self-тесты (`ptk_join`, `ptk`, `ptk_layout`, `ptk_parts`) — True.

### 3.4 Что ещё НЕ сделано (открыто)

1. `shaft_flange()` и ветка `output.link = shaft_flange` в `layout` — нет; `flange_check` пока не вызывается из расчёта.
2. `.07B`/`shaft_l` по Д-292 в `ptk_layout.axial`; `covers`/`grooves` новой схемы — нет.
3. `r_asm_z` (Д-296): в `calc` проверка только по `nut_D` (`nut_D/2 + sep_asm_gap`); слагаемое `D.10/2` не подключено (D.10 известен в `layout`).
4. `axial_check` (Д-295), `radial_check` для диска ступицы — нет.
5. `splines_pick` в расчёт выхода (`.12D`/вал), `spline_check` в отчёт — не подключены.
6. `products.yaml` (`.02D`, `.12C`, `.12D`, «вал выхода», гайка-опция поз. 16), `stock.yaml` (труба `.02D`, пруток/поковка 40Х) — нет.
7. CAD: `Band(r_zi, r_out, length, L_z)` + `ToothSlot`, `sep_band_check`, TechDraw/STEP `ptk_sep` — нет.
8. SPEC-11 «Соединение» — нет; `ptk_designs.yaml` после rev23.2 не пересчитывался.
"""


def fence(txt):
    n = max([len(m) for m in re.findall(r"`+", txt)] + [2]) + 1
    return "`" * n + "\n" + txt.rstrip() + "\n" + "`" * n


def build():
    s = []
    A = s.append
    head = C.sh("git", "rev-parse", "--short", "HEAD")
    base = C.sh("git", "merge-base", "main", "HEAD") or "4425bec"
    A("# CTX-cp147-rev23.2-review — профиль «cp147»: ревью ответа М на rev23.1, отчёт о работе, план rev23.2\n")
    A(f"Дата: {DATE}. Ветка: rev23.2. Дифф: {base}..{head}.\n")
    A("Запрос к модели: `request_rev23.2_M.md` (вместе с этим файлом).\n")
    A("Внутри: полный текст ответа М на rev23.1 (`response_rev231.md`); отчёт о сделанном (rev23.1 → rev23.2); "
      "Д-291…Д-296 целиком; план §3, §4, §9 (CP-151, CP-147, открытые вопросы); новый код (`ptk_join`: "
      "`tooth_wall_min`, `teeth_join`, `spline_check`, `splines_pick`; `ptk_layout`: `iso9409`, `flange_check`; "
      "`ptk_parts.sep_band`; вставка `z_out` в `ptk.calc`); `specs/iso9409.yaml` целиком; `sep.band.z_out` "
      "A631DB и статистика по 32 строкам `ptk_configs.yaml`.\n")
    A("Не вошло: `ptk_layout` целиком (только новые функции), CAD, `SPEC-11`, полные 32 строки конфигов.\n")

    A("\n## 1. Состояние git\n```\n" + C.sh("git", "log", "--oneline", "-12") + "\n```\n")

    rp = pathlib.Path(RESP)
    A("\n## 2. Ответ М на rev23.1 (`response_rev231.md`, 23582 байта) — полный текст\n")
    A(fence(rp.read_text(encoding="utf-8")) + "\n")

    A("\n## 3. Отчёт о проделанной работе (rev23.1 → rev23.2)\n")
    A(REPORT.strip() + "\n")

    dec = C.rd("specs/DECISIONS-CP-146_CP-150.md")
    i = dec.find("### Д-291")
    A("\n## 4. Решения пакета Д-291…Д-296 (`specs/DECISIONS-CP-146_CP-150.md`)\n")
    A(fence(dec[i:] if i >= 0 else dec[-22000:]) + "\n")

    plan = C.rd("specs/CODE_PLAN-CP-146_CP-150.md")
    A("\n## 5. План пакета (ред. 4): §3 CP-151, §4 CP-147, §9 открытые вопросы\n")
    for num, title in ((3, "CP-151"), (4, "CP-147")):
        m = re.search(r"(?ms)^## %d\. .*?(?=^## )" % num, plan)
        A(f"\n### 5.{num} §{num} — {title}\n" + fence(m.group(0) if m else "(нет)") + "\n")
    m = re.search(r"(?ms)^## 9\..*?(?=^## )", plan)
    A("\n### 5.3 §9 — открытые вопросы\n" + fence(m.group(0) if m else "(нет)") + "\n")

    A("\n## 6. Код\n### 6.1 egm/ptk_join.py\n")
    for nm in ("tooth_wall_min", "teeth_join", "spline_check", "splines_pick",
               "teeth_join_self_test", "spline_self_test"):
        A(f"\n#### {nm}\n```python\n" + C.fn("egm/ptk_join.py", nm) + "\n```\n")
    A("\n### 6.2 egm/ptk_layout.py\n")
    for nm in ("iso9409", "flange_check", "flange_self_test"):
        A(f"\n#### {nm}\n```python\n" + C.fn("egm/ptk_layout.py", nm) + "\n```\n")
    A("\n### 6.3 egm/ptk_parts.py: sep_band\n```python\n" + C.fn("egm/ptk_parts.py", "sep_band") + "\n```\n")
    A("\n### 6.4 egm/ptk.py: вставка z_out в calc\n```python\n"
      + C.around("egm/ptk.py", "teeth_join(r.M", 8, 8, 5) + "\n```\n")

    A("\n## 7. Данные\n### 7.1 specs/iso9409.yaml целиком\n```yaml\n" + C.rd("specs/iso9409.yaml") + "\n```\n")

    rows = C.yml("specs/ptk_configs.yaml")
    cnt, zos, noz = {}, [], []
    for r in rows:
        zo = C.dig(r, "sep.band.z_out") or None
        if zo:
            cnt[zo["N"]] = cnt.get(zo["N"], 0) + 1
            zos.append(zo["use"])
        else:
            noz.append(r.get("id"))
    A(f"\n### 7.2 z_out в ptk_configs.yaml\n```\nстрок: {len(rows)}; с z_out: {len(zos)}; без: {noz}\n"
      f"N → число конфигураций: {dict(sorted(cnt.items()))}; use {min(zos):.3f}…{max(zos):.3f}\n```\n")
    a = [r for r in rows if r.get("id") == "PTK-032-R7X20-MT8-A631DB"]
    if a:
        A("\n### 7.3 A631DB: sep.band.z_out\n```json\n"
          + json.dumps(C.dig(a[0], "sep.band.z_out"), ensure_ascii=False, indent=1) + "\n```\n")

    return "\n".join(s) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/home/user/workspace/rev23.2/CTX-cp147-rev23.2-review.md")
    ap.add_argument("--manifest", default="/home/user/workspace/rev23.2/CTX-cp147-rev23.2-review.md.manifest.json")
    a = ap.parse_args()
    txt = build()
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(txt, encoding="utf-8")
    man = C.manifest(out, PROFILE, C.sh("git", "rev-parse", "--short", "HEAD"), DATE)
    if a.manifest:
        pathlib.Path(a.manifest).write_text(man.read_text(encoding="utf-8"), encoding="utf-8")
    print("bytes", len(txt.encode()), "lines", txt.count("\n"))
