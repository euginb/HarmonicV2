# -*- coding: utf-8 -*-
"""CTX-профиль для CP-149 (CAD поясов сепаратора hb, OQ-46) + вопросы З по L5.

Сборка: python3 tools/mkctx_cp149.py [--out <path>] [--manifest <path>]
Профиль: «cp149». База диффа — main после PR #126 (fa71961), голова — HEAD ветки.
"""
import argparse, datetime, hashlib, json, pathlib, re, subprocess

import yaml

R = pathlib.Path(__file__).resolve().parents[1]


def rd(p):
    return (R / p).read_text(encoding="utf-8")


def sh(*a):
    return subprocess.run(a, cwd=R, capture_output=True, text=True).stdout.strip()


def fn(path, name):
    t = rd(path)
    m = re.search(r"(?m)^(?:def|class) " + re.escape(name) + r"\b", t)
    if not m:
        return f"(не найдено: {name} в {path})"
    nxt = re.search(r"(?m)^(?:def |class |# ====)", t[m.end():])
    end = m.end() + nxt.start() if nxt else len(t)
    return t[m.start():end].rstrip()


def lines(path, a, b):
    t = rd(path).split("\n")
    return "\n".join(t[a - 1:b])


def around(path, needle, before=3, after=15, maxhit=3):
    t = rd(path).split("\n")
    out, hits = [], 0
    for i, ln in enumerate(t):
        if needle in ln:
            out.append(f"--- {path}:{i + 1} ---\n" + "\n".join(t[max(0, i - before):i + after]))
            hits += 1
            if hits >= maxhit:
                break
    return "\n".join(out) or f"(нет: {needle})"


def defs(path):
    return "\n".join(re.findall(r"(?m)^(?:def|class) .*", rd(path)))


def block_yaml(path, key):
    """Блок ключа верхнего уровня (2 пробела отступа) из текста yaml."""
    t = rd(path).split("\n")
    pat = re.compile(r"^  " + re.escape(key) + r":")
    out, on = [], False
    for ln in t:
        if pat.match(ln):
            on = True
        elif on and re.match(r"^  \S", ln):
            break
        if on:
            out.append(ln)
    return "\n".join(out) or f"(нет блока {key})"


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


def build():
    s = []
    A = s.append
    head = sh("git", "rev-parse", "--short", "HEAD")
    base = sh("git", "merge-base", "main", "HEAD") or "fa71961"
    A("# CTX-cp149-rev23.2-review — профиль «cp149» + ревью rev23.2: CAD поясов сепаратора (CP-149, OQ-46), "
      "отчёт rev23.1 → rev23.2, Д-291…Д-296\n")
    A("Дата: 2026-12-31. Ветка: rev23.2. Дифф: " + base + ".." + head + ".\n")
    A("Запрос к модели: `request_rev23.2_M.md` (вместе с этим файлом).\n")
    A("Дополнено rev23.2: §§9–14 — ответ М на rev23.1, отчёт о работе, Д-291…Д-296, план ред. 4 (§3/§4/§9), "
      "новый код CP-146/CP-151/CP-147 (`ptk_join`, `flange_check`, `iso9409`), `z_out` по 32 строкам.\n")
    A("Внутри: план и решения пакета CP-146…CP-150 (Д-274…Д-281); геометрия и расчёт поясов "
      "(`egm/ptk_parts.py` целиком, `egm/cad/ptk_sep.py` целиком, `egm/cad/model.py` целиком); "
      "проверки (`egm/cad/assy.py`: `sep_check`, `radial_check`, `_shape`, `export`); данные "
      "(`sep` и `sep.band` четырёх конфигураций, запись A631DB K20 из `ptk_designs.yaml`, "
      "параметры `ptk_input.yaml`); `M_sep`/`k_sep` (`egm/ptk_force.py`); `.07B` (`egm/cad/ptk_cover.py`); "
      "материалы и трубы; FEA-имена.\n")
    A("Не вошло: `egm/ptk.py` целиком (выдержки — места вызова `sep_band`), `ptk_join.py`, "
      "`ptk_layout.py` (кроме `radial_check`/`sep_check`-зависимостей), история git, полные тексты "
      "Д-267/268 (отменённые ветки штифтов).\n")

    A("\n## 1. Состояние git\n```\n" + sh("git", "log", "--oneline", "-8") + "\n```\n")
    A("\n## 2. План CP-149 и пакет\n")
    plan = rd("specs/CODE_PLAN-CP-146_CP-150.md")
    A("### 2.1 Пункт CP-149 в плане\n```\n" + "\n".join(
        ln for ln in plan.split("\n") if ("CP-149" in ln or "OQ-46" in ln or "hb" in ln)) + "\n```\n")
    m = re.search(r"(?ms)^## 5\. CP-149.*?(?=^## )", plan)
    A("\n### 2.2 Раздел 5 плана целиком\n```\n" + (m.group(0).strip() if m else "") + "\n```\n")
    A("\n### 2.3 Решения пакета (файл целиком)\n```\n" + rd("specs/DECISIONS-CP-146_CP-150.md") + "\n```\n")

    A("\n## 3. Пояса сепаратора — код\n")
    A("### 3.1 egm/ptk_parts.py целиком (separator, sep_band, sep_gap_check, spacers)\n```python\n"
      + rd("egm/ptk_parts.py") + "\n```\n")
    A("\n### 3.2 egm/cad/ptk_sep.py целиком\n```python\n" + rd("egm/cad/ptk_sep.py") + "\n```\n")
    A("\n### 3.3 egm/cad/model.py целиком (Band, Window, PartModel…)\n```python\n" + rd("egm/cad/model.py") + "\n```\n")
    A("\n### 3.4 Где считается пояс в ptk.py\n```python\n" + around("egm/ptk.py", "sep_band(", 6, 14, 4) + "\n```\n")
    A("\n### 3.5 egm/cad/assy.py — проверки и экспорт\n```python\n"
      + fn("egm/cad/assy.py", "sep_check") + "\n\n"
      + fn("egm/cad/assy.py", "radial_check") + "\n\n"
      + fn("egm/cad/assy.py", "_shape") + "\n\n"
      + fn("egm/cad/assy.py", "export") + "\n```\n")

    A("\n## 4. Данные\n")
    cfg = yaml.safe_load(rd("specs/ptk_configs.yaml"))
    want = ["id", "u", "Drol", "n", "z", "a_w", "R_sum", "Dgen", "gen", "d_root", "d_out", "d_bc", "dR",
            "hb", "band_fill", "M", "M_req", "M_sep", "M_row", "M_by", "k_sep", "sep_M_cap", "sep_why",
            "sep_mat", "sep_t", "sep_web", "sep_l_req", "ok", "errors", "warnings", "geom", "sep",
            "sep_chk", "joint", "parts", "spacer", "route", "tech", "rim"]
    A("### 4.1 ptk_configs.yaml: sep, band и связанное (19EF1A, A631DB, 462BCF, D3B466)\n")
    for suf in ("19EF1A", "A631DB", "462BCF", "D3B466"):
        r = next(x for x in cfg if str(x.get("id", "")).endswith(suf))
        sub = {k: r.get(k) for k in want if k in r}
        if isinstance(sub.get("warnings"), list) and len(sub["warnings"]) > 6:
            sub["warnings"] = sub["warnings"][:6] + [f"… ещё {len(r['warnings']) - 6}"]
        A(f"\n#### {r['id']}\n```json\n{json.dumps(sub, ensure_ascii=False, indent=1)}\n```\n")
    d = yaml.safe_load(rd("specs/ptk_designs.yaml"))
    rec = next(x for x in d if str(x.get("id", "")).endswith("A631DB") and x.get("name") == "K20")
    lay = rec.get("layout")
    rec2 = {k: v for k, v in rec.items() if k != "layout"}
    A("\n### 4.2 ptk_designs.yaml: запись A631DB K20 (без layout)\n```json\n"
      + json.dumps(rec2, ensure_ascii=False, indent=1) + "\n```\n")
    A("\n`layout`: " + json.dumps(lay, ensure_ascii=False)[:3000] + "\n")

    inp = yaml.safe_load(rd("specs/ptk_input.yaml"))
    wantk = {"sep_band_t", "sep_band_gap", "sep_gap", "row_gap", "spacer_gap", "sep_web", "sep_k",
             "edge_k", "hole12", "pin_wall", "ob_min", "seat_fit", "tau_pin", "sig_wall", "band_h_list",
             "pin_d", "pin_l", "pin_n", "s0_brg", "rim_brg_b_over", "sep_l_min", "rows"}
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
    A("\n### 4.3 ptk_input.yaml: ключи пояса и соединения (сводка значений)\n```\n"
      + "\n".join(f"{k}: {sorted(v, key=lambda z: (len(z), z))}" for k, v in sorted(res.items())) + "\n```\n")

    A("\n## 5. Соединение `.02`–`.12`: решения Д-276…Д-281 и `.07B`\n")
    t = rd("specs/DECISIONS-CP-146_CP-150.md")
    i = t.find("### Д-276.")
    A("```\n" + (t[i:] if i >= 0 else "нет Д-276") + "\n```\n")
    t = rd("specs/DECISIONS.md")
    for key in ("### Д-102", "- Д-102", "### Д-118", "### Д-150"):
        j = t.find(key)
        if j >= 0:
            seg = t[j:j + 2600]
            A("\n```\n" + seg + "\n```\n")
    A("\n### 5.1 egm/cad/ptk_cover.py (карман .07B)\n```python\n" + rd("egm/cad/ptk_cover.py") + "\n```\n")

    A("\n## 6. M_sep и k_sep (egm/ptk_force.py)\n```python\n"
      + fn("egm/ptk_force.py", "torque") + "\n\n" + fn("egm/ptk_force.py", "_strip") + "\n\n"
      + fn("egm/ptk_force.py", "_k_depth") + "\n\n" + fn("egm/ptk_force.py", "_allow") + "\n\n"
      + fn("egm/ptk_force.py", "_sep") + "\n\n" + fn("egm/ptk_force.py", "sep_check") + "\n\n"
      + fn("egm/ptk_force.py", "sep_limit") + "\n\n" + fn("egm/ptk_force.py", "sep_refs") + "\n```\n")

    A("\n## 7. Материалы и заготовки\n### 7.1 materials.yaml: 38Х2МЮА, 40Х\n```yaml\n"
      + block_yaml("specs/materials.yaml", "38Х2МЮА") + "\n" + block_yaml("specs/materials.yaml", "40Х") + "\n```\n")
    A("\n### 7.2 stock.yaml: трубы (строки с «труб»)\n```yaml\n"
      + "\n".join(ln for ln in rd("specs/stock.yaml").split("\n") if "труб" in ln)[:6000] + "\n```\n")

    A("\n## 8. FEA (CP-148/150)\n### 8.1 tools/fea_inp.py: build_mono\n```python\n"
      + fn("tools/fea_inp.py", "build_mono")[:9000] + "\n```\n")
    A("\n### 8.2 Имена модулей\n```\ntools/fea_inp.py:\n" + defs("tools/fea_inp.py")
      + "\n\ntools/fea_parse.py:\n" + defs("tools/fea_parse.py") + "\n```\n")
    A("\n### 8.3 Разбор S\n```python\n" + around("tools/fea_parse.py", "s1", 2, 8, 2) + "\n```\n")

    A("\n## 9. Ответ М на rev23.1 (`response_rev231.md`, 23 582 байта) — полный текст\n")

    def _f(txt):
        n = max([len(m) for m in re.findall(r"`+", txt)] + [2]) + 1
        return "`" * n + "\n" + txt.rstrip() + "\n" + "`" * n

    A(_f(rd("/home/user/workspace/rev23.2/in/response_rev231.md")) + "\n")

    A("\n## 10. Отчёт о проделанной работе (rev23.1 → rev23.2)\n")
    A(REPORT.strip() + "\n")

    A("\n## 11. Решения Д-291…Д-296 (`specs/DECISIONS-CP-146_CP-150.md`)\n")
    _dec = rd("specs/DECISIONS-CP-146_CP-150.md")
    _i = _dec.find("### Д-291")
    A(_f(_dec[_i:] if _i >= 0 else _dec[-22000:]) + "\n")

    A("\n## 12. План пакета (ред. 4): §3 CP-151, §4 CP-147, §9 открытые вопросы\n")
    _plan = rd("specs/CODE_PLAN-CP-146_CP-150.md")
    for _num, _t in ((3, "CP-151"), (4, "CP-147")):
        _m = re.search(r"(?ms)^## %d\. .*?(?=^## )" % _num, _plan)
        A("\n### 12.%d §%d — %s\n" % (_num - 2, _num, _t) + _f(_m.group(0) if _m else "(нет)") + "\n")
    _m = re.search(r"(?ms)^## 9\..*?(?=^## )", _plan)
    A("\n### 12.3 §9 — открытые вопросы\n" + _f(_m.group(0) if _m else "(нет)") + "\n")

    A("\n## 13. Код CP-146/CP-151/CP-147 (rev23.1–rev23.2)\n### 13.1 egm/ptk_join.py: SEP_Z, SPL\n```python\n"
      + around("egm/ptk_join.py", "SEP_Z =", 2, 22, 1) + "\n```\n")
    for _nm in ("_sep_z", "tooth_wall_min", "teeth_join", "spline_check", "splines_pick",
                "teeth_join_self_test", "spline_self_test"):
        A("\n#### %s\n```python\n" % _nm + fn("egm/ptk_join.py", _nm) + "\n```\n")
    A("\n### 13.2 egm/ptk_layout.py\n")
    for _nm in ("iso9409", "flange_check", "flange_self_test"):
        A("\n#### %s\n```python\n" % _nm + fn("egm/ptk_layout.py", _nm) + "\n```\n")
    A("\n### 13.3 egm/ptk_parts.py: sep_band\n```python\n" + fn("egm/ptk_parts.py", "sep_band") + "\n```\n")
    A("\n### 13.4 egm/ptk.py: вставка z_out в calc\n```python\n"
      + around("egm/ptk.py", "teeth_join(r.M", 8, 8, 5) + "\n```\n")

    A("\n## 14. Данные rev23.1–rev23.2\n### 14.1 specs/iso9409.yaml целиком\n```yaml\n"
      + rd("specs/iso9409.yaml") + "\n```\n")
    _rows = yaml.safe_load(rd("specs/ptk_configs.yaml"))
    _cnt, _zos, _noz = {}, [], []
    for _r in _rows:
        _zo = ((_r.get("sep") or {}).get("band") or {}).get("z_out")
        if _zo:
            _cnt[_zo["N"]] = _cnt.get(_zo["N"], 0) + 1
            _zos.append(_zo["use"])
        else:
            _noz.append(_r.get("id"))
    A("\n### 14.2 z_out в ptk_configs.yaml\n```\nстрок: %d; с z_out: %d; без: %s\n"
      "N → число конфигураций: %s; use %.3f…%.3f\n```\n"
      % (len(_rows), len(_zos), _noz, dict(sorted(_cnt.items())), min(_zos), max(_zos)))
    _az = [x for x in _rows if x.get("id") == "PTK-032-R7X20-MT8-A631DB"]
    if _az:
        A("\n### 14.3 A631DB: sep.band.z_out\n```json\n"
          + json.dumps(((_az[0].get("sep") or {}).get("band") or {}).get("z_out"), ensure_ascii=False, indent=1)
          + "\n```\n")

    A("\n## 15. Что просим\n1. Ревью ответа на rev23.1 и сделанного (`request_rev23.2_M.md`): отчёт §10, код §13, "
      "`iso9409.yaml` §14.1, трактовка ISO 9409-1, `flange_check`.\n"
      "2. Нужно ли корректировать план rev23.2: вопросы 1–6 запроса (ISO, `r_b`, подбор размера, N 8, `r_asm_z`, "
      "две конфигурации без `z_out`), порядок §3 запроса.\n"
      "3. CP-149 (CAD поясов `hb`) — по-прежнему в силе (§1–8).\n")
    A("\n## 16. Дополнения rev23.2 по ревью М (Д-297…Д-301) и недостающий контекст\n")
    A("### 16.1 Ответ М на rev23.2 (`response_rev232.md`, 18 411 байт) — полный текст\n")
    A(_f(rd("/home/user/workspace/rev23.2/in/response_rev232.md")) + "\n")
    _dec2 = rd("specs/DECISIONS-CP-146_CP-150.md")
    _i2 = _dec2.find("### Д-297")
    A("\n### 16.2 Решения Д-297…Д-301 и вопросы к З\n" + _f(_dec2[_i2:] if _i2 >= 0 else "(нет Д-297)") + "\n")
    _p2 = rd("specs/CODE_PLAN-CP-146_CP-150.md")
    _m2 = re.search(r"(?ms)^## 11\..*?(?=^## |\Z)", _p2)
    A("\n### 16.3 План §11 — правки по этапам (чек-лист)\n" + _f(_m2.group(0) if _m2 else "(нет §11)") + "\n")
    A("\n### 16.4 PtkLimits: поля зубьев, пояса, зазоров и фланца (egm/ptk.py)\n```python\n"
      + "\n".join(ln for ln in rd("egm/ptk.py").split("\n")
                  if re.match(r"\s+(ring_z_\w+|sep_z_\w+|sep_asm_gap|sep_band_t|sep_band_gap|sep_gap|row_gap|"
                              r"s09_ax|nut_D|ax_gap|hub_wall|hub_web|cup_t|out_ext|snap_h|snap_web|lip|nut_h|"
                              r"seat_wall|ring_w|fl_\w+|sep_web|sep_k|rho)\b.*=", ln)) + "\n```\n")
    A("\n### 16.5 ptk_layout: FL_BOLT, FL_AS\n```python\n" + around("egm/ptk_layout.py", "FL_BOLT =", 1, 3, 1) + "\n```\n")
    A("\n### 16.6 ptk.py: l-скан — второй вызов sep_band\n```python\n"
      + around("egm/ptk.py", "sep_band(sep, r.d_root", 12, 10, 2) + "\n```\n")
    A("\n### 16.7 ptk.py: tooth_check (сверка с tooth_wall_min)\n```python\n" + fn("egm/ptk.py", "tooth_check") + "\n```\n")
    A("\n### 16.8 specs/duty.yaml целиком\n```yaml\n" + rd("specs/duty.yaml") + "\n```\n")
    A("\n### 16.9 route: как считается h (egm/ptk.py)\n```python\n" + around("egm/ptk.py", "r.route =", 30, 6, 1) + "\n```\n")
    A("\n### 16.10 ГОСТ 6033 (шлицы): выписка табл. 2\n"
      "`specs/gost6033.yaml` — D 25…80, m 1,5 / 2 / 2,5 (69 сочетаний): D, ряд, m, z, d, d_b, "
      "d_a = D − 0.2·m, d_f = D − 2.2·m, d_f_rnd = D − 2.76·m; 70×2×34 — стандартное (A631DB). "
      "Загрузчик `ptk_join.gost6033(m, D_max, D_min)`; переход `splines_pick` на таблицу — этап 1.\n" + rd("specs/gost6033.yaml") + "\n")
    _all = yaml.safe_load(rd("specs/ptk_configs.yaml"))
    _ln = ["| id | N | KF, Н | b_i, мм | use_t | use_web | use_pk | h_web | L_z | by |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for _r in _all:
        _z = ((_r.get("sep") or {}).get("band") or {}).get("z_out")
        if _z:
            _ln.append("| %s | %d | %.1f | %.2f | %.3f | %.3f | %.3f | %.1f | %.1f | %s |" % (
                _r["id"], _z["N"], _z["KF"], _z["b_i"], _z["use_t"], _z["use_web"], _z["use_pk"],
                _z["h_web"], _z["L_z"], _z["by"]))
        else:
            _ln.append("| %s | — | — | — | — | — | — | — | — | нет сепаратора |" % _r["id"])
    A("\n### 16.11 Таблица z_out по 32 строкам (rev23.3, после Д-297)\n" + "\n".join(_ln) + "\n")
    txt = "\n".join(s) + "\n"
    return txt


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/home/user/workspace/rev23.2/CTX-cp149-rev23.2-review.md")
    ap.add_argument("--manifest", default=None)
    a = ap.parse_args()
    txt = build()
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(txt, encoding="utf-8")
    man = pathlib.Path(a.manifest or (str(out) + ".manifest.json"))
    man.write_text(json.dumps({"file": out.name, "bytes": len(txt.encode()), "sha256": hashlib.sha256(txt.encode()).hexdigest(),
                               "profile": "cp149", "base": sh("git", "rev-parse", "--short", "HEAD"),
                               "date": "2026-12-31"}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("bytes", len(txt.encode()), "lines", txt.count("\n"))
