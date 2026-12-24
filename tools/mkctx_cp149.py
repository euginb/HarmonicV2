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


def build():
    s = []
    A = s.append
    head = sh("git", "rev-parse", "--short", "HEAD")
    base = sh("git", "merge-base", "main", "HEAD") or "fa71961"
    A("# CTX-cp149-rev23.0-sep-band — профиль «cp149»: CAD поясов сепаратора (CP-149, OQ-46) и вопросы З по L5\n")
    A("Дата: 2026-12-24. Ветка: rev23.0. Дифф: " + base + ".." + head + ".\n")
    A("Запрос к модели: `request_cp149_rev23.0_M.md` (вместе с этим файлом).\n")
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

    A("\n## 9. Что просим\n1. CP-149: постановка CAD поясов по `sep.band` — см. `request_cp149_rev23.0_M.md` §2.\n"
      "2. Ответы на вопросы З: осевая цепь обечайки при снятой `.07B`; выходной интерфейс под «гайку выхода» (Д-281).\n")
    txt = "\n".join(s) + "\n"
    return txt


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/home/user/workspace/rev23.0/CTX-cp149-rev23.0-sep-band.md")
    ap.add_argument("--manifest", default=None)
    a = ap.parse_args()
    txt = build()
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(txt, encoding="utf-8")
    man = pathlib.Path(a.manifest or (str(out) + ".manifest.json"))
    man.write_text(json.dumps({"file": out.name, "bytes": len(txt.encode()), "sha256": hashlib.sha256(txt.encode()).hexdigest(),
                               "profile": "cp149", "base": sh("git", "rev-parse", "--short", "HEAD"),
                               "date": "2026-12-24"}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("bytes", len(txt.encode()), "lines", txt.count("\n"))
