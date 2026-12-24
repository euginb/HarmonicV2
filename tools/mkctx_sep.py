"""Профиль «sep» (пакет CP-146…CP-150, доработки сепаратора): конструктивы L1…L4,
штифтовое соединение `.02`–`.12`, зубцовая сборка по образцу Д-189, CAD-модули и планы.

    python tools/mkctx_sep.py --base 7191cab --out /home/user/workspace/rev22.9/CTX-sep-rev22.9-separator.md --date 2026-12-24

В контекст идут: план CP-146…CP-150 и выжимка Д-274/Д-275; решения по конструктивам (Д-72, Д-73,
Д-92, Д-96, Д-100, Д-102) и по зубцовой сборке (Д-152, Д-189, Д-194, Д-195, Д-267, Д-268, Д-272);
код: egm/ptk_join.py (целиком), функции egm/ptk_layout.py (layout, _to_l3, _one, axial, join_cad,
cad_parts), egm/ptk.py (joint_code, tooth_check, _duty_tooth, _sep_at, sep_scan), egm/ptk_design.py
(select, design, run), egm/cad/ptk_sep.py, ptk_hub.py, ptk_ring.py, ptk_collar.py, model.py (целиком),
функции egm/cad/assy.py (plan, sep_check, _layout_inst, items); сводка 6 записей specs/ptk_designs.yaml;
строки specs/ptk_input.yaml по соединению/сепаратору; дифф от базы.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

R = Path(__file__).resolve().parents[1]

EXCLUDE = ["полный DECISIONS.md вне указанных Д", "INS-10/SPEC-10/SPEC-11 целиком",
           "деки FEA и результаты (.dat/.frd)", "egm/ptk_force.py, ptk_profile.py (по запросу М)",
           "все 32 строки specs/ptk_configs.yaml", "стемпы/история git"]

DEC_BULLETS = ("Д-72", "Д-73", "Д-92", "Д-96", "Д-100", "Д-102")
DEC_SECTIONS = ("Д-152", "Д-189", "Д-194", "Д-195", "Д-267", "Д-268", "Д-272")
DEC_FILES = ("specs/DECISIONS-CP-136_CP-144.md", "specs/DECISIONS.md",
             "specs/archive/DECISIONS-FEA-3-ring-mono.md", "specs/archive/DECISIONS-FEA-1-prep.md",
             "specs/archive/DECISIONS-2026-12.md")


def git(*a):
    return subprocess.run(["git", "-C", str(R), *a], capture_output=True, text=True).stdout


def read(p):
    return (R / p).read_text(encoding="utf-8")


def nlines(p):
    return len(read(p).splitlines())


def cut(txt, n=16000):
    if len(txt) <= n:
        return txt
    return txt[:n] + f"\n... [обрезано: всего {len(txt)} символов, показано {n}]"


def funcs_of(text, names, limit=16000):
    lines = text.splitlines()
    out = []
    for name in names:
        rx = re.compile(rf"^def {re.escape(name)}\(")
        i = next((n for n, s in enumerate(lines) if rx.match(s)), None)
        if i is None:
            out.append(f"# нет функции {name}")
            continue
        j = next((n for n in range(i + 1, len(lines)) if re.match(r"^(def |class )", lines[n])), len(lines))
        out.append(cut("\n".join(lines[i:j]).rstrip(), limit))
    return "\n\n".join(out)


def sections(text):
    lines = text.splitlines()
    heads = [i for i, s in enumerate(lines) if re.match(r"^#{2,4} ", s)]
    out = []
    for n, i in enumerate(heads):
        end = heads[n + 1] if n + 1 < len(heads) else len(lines)
        out.append((lines[i], "\n".join(lines[i:end]).rstrip()))
    return out


def find_dec(key):
    """Полный текст решения: буллет `- Д-XX:` в DECISIONS.md или секция `### …Д-XX…`."""
    hits = []
    for f in DEC_FILES:
        try:
            txt = read(f)
        except OSError:
            continue
        for s in txt.splitlines():
            if s.startswith(f"- {key}:") or s.startswith(f"- {key} —"):
                hits.append((f, cut(s, 9000)))
        rx = re.compile(rf"^#{{2,4}} .*\b{re.escape(key)}\b")
        for h, body in sections(txt):
            if rx.match(h):
                hits.append((f, cut(body, 7000)))
    return hits


def main():
    ap = argparse.ArgumentParser(description="CTX-профиль «sep» (пакет CP-146…CP-150, доработки сепаратора)")
    ap.add_argument("--base", required=True, help="база диффа (main перед rev22.9, 7191cab)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", default="2026-12-24")
    a = ap.parse_args()
    head = git("rev-parse", "--short", "HEAD").strip()
    branch = git("branch", "--show-current").strip()
    name = Path(a.out).stem
    out = []
    add = out.append

    recs = yaml.safe_load(read("specs/ptk_designs.yaml")) or []
    inp_lines = read("specs/ptk_input.yaml").splitlines()
    rx_inp = re.compile(r"(?i)\bjoin\b|join_order|pin_|sep_|ob_min|pin_wall|seat_fit|ring_joint|cage")
    inp_ex = [f"{n+1}: {s}" for n, s in enumerate(inp_lines) if rx_inp.search(s)]

    add(f"""# {name} — профиль «sep»: пакет CP-146…CP-150 (доработки сепаратора)

Дата: {a.date}. База диффа: **{a.base}** (main после PR #125, rev22.8 → main), голова: **{head}** (ветка {branch}).
Что внутри: план CP-146…CP-150 (Д-274) и выжимка Д-274/Д-275; решения по конструктивам L1…L4
(Д-72, Д-73, Д-92, Д-96, Д-100, Д-102) и по зубцовой сборке (Д-152, Д-189, Д-194, Д-195, Д-267, Д-268, Д-272);
код: `egm/ptk_join.py`, `egm/cad/ptk_sep.py`, `ptk_hub.py`, `ptk_ring.py`, `ptk_collar.py`, `model.py`
(целиком), выдержки `egm/ptk_layout.py` (layout, _to_l3, _one, axial, join_cad, cad_parts),
`egm/ptk.py` (joint_code, tooth_check, _duty_tooth, _sep_at, sep_scan), `egm/ptk_design.py`
(select, design, run), `egm/cad/assy.py` (plan, sep_check, _layout_inst, items); сводка 6 записей
`specs/ptk_designs.yaml`; строки `specs/ptk_input.yaml` по соединению; дифф от базы.
Не входит: {"; ".join(EXCLUDE)}.

**Задание М — в отдельном файле `request_sep_rev22.9_M.md`**: (1) оценка плана; (2) распределение работ
З / М / SA; (3) вопросы по существу — зубцовая сборка и судьба L2/L3/L4; (4) достаточность контекста.
""")

    add("\n## 1. Состояние git\n\n```\n" + git("log", "--oneline", "-8") + "```\n")
    add("\n## 1.1 Диффстат " + a.base + "..HEAD\n\n```\n" + git("diff", "--stat", f"{a.base}..HEAD") + "```\n")

    add("\n## 2. План и выжимка пакета CP-146…CP-150\n")
    add("\n### 2.1 `specs/CODE_PLAN-CP-146_CP-150.md` (целиком)\n\n```\n" + read("specs/CODE_PLAN-CP-146_CP-150.md").rstrip() + "\n```\n")
    add("\n### 2.2 `specs/DECISIONS-CP-146_CP-150.md` (целиком)\n\n```\n" + read("specs/DECISIONS-CP-146_CP-150.md").rstrip() + "\n```\n")

    add("""
## 3. Конструктивы L1…L4 — суть (сводка по Д-73, Д-72, Д-92, Д-96, Д-102)

| Код | Состав | Соединение `.02`–`.12` | Примечание |
|---|---|---|---|
| L1 | стакан `.02A` монолитом (обечайка + дно одной деталью) | соединения нет | — |
| L2 | `.02B` обечайка с буртом (толстостенная труба) + ступица `.12A` с опорным ободом | **collar**: обод `.12A` входит в отверстие бурта `.02B`, посадка по цилиндру (`seat_fit` H7/js6); крепление — радиальные штифты по делению окон через бурт (Д-102 п. 2, ред. 2026-11-07) | дно-лист `.13` и осевые штифты через бурт — ветка без output (Д-92/Д-94/Д-95, CANCELLED 2026-11-06) |
| L3 | `.02C` обечайка без бурта (тонкостенная труба) + дно-вставка `.12B` | **insert**: `.12B` вставляется внутрь обечайки; `.12B` — бурт-упор; радиальные штифты через стенку `.02C` в плоскости окон, одна установка SM-1 (ось C) | маршрут weld — только `.02C` (Д-73) |
| L4 | `.02C` + кольцо-бурт `.14` в выходном торце + ступица `.12A` с ободом | **ring**: один комплект радиальных штифтов насквозь через стенку `.02C` и кольцо `.14` в гнёзда обода `.12A` по делению окон; обод `.12A` — в отверстии кольца `.14` (посадка по цилиндру) | дно-листа `.13` нет (Д-102 п. 2) |

- **Порядок выбора** (Д-100): `designs[].layout` — список `[L4, L3, L2]`; берётся первый проходящий.
- **Вырождение L2/L4 → L3** (Д-102 п. 4): `r_h = da/2` подшипника `.09`; `r0` — отверстие бурта `.02B`
  (L2) / кольца `.14` (L4); `s_об = r0 − r_h`; разделение на детали имеет смысл, только если
  `s_об ≥ max(hole12 + pin_wall, ob_min)` — гнездо штифта с перемычкой целиком лежит в ободе; иначе
  калькулятор отказывается от L2/L4 и берёт L3 (сам подставляет, если L3 не в списке).
- **Буквы исполнений** — `products.yaml → parts.<NN>.variants` (key → буква), в SPEC-11 «Детали» — с буквами (Д-73).
- **Терминология** (Д-102, Д-104): «фланец» — только на выходном торце ступицы (передача выходного момента);
  к опорному ободу `.12A` слово «фланец» не применяется.

### 3.1 Решения по конструктивам — полные тексты
""")
    for key in DEC_BULLETS:
        for f, body in find_dec(key):
            add(f"\n**{key}** — `{f}`:\n\n```\n{body}\n```\n")

    add("\n## 4. Решения по зубцовой сборке (образец Д-189) и МКЭ сепаратора\n")
    for key in DEC_SECTIONS:
        for f, body in find_dec(key):
            add(f"\n### {key} — `{f}`\n\n```\n{body}\n```\n")

    add("\n## 5. Код\n")
    add("\n### 5.1 `egm/ptk_join.py` — соединение `.02`–`.12`: схемы, штифты, выбор (целиком, строк: %d)\n\n```python\n" % nlines("egm/ptk_join.py")
        + cut(read("egm/ptk_join.py").rstrip(), 60000) + "\n```\n")
    add("\n### 5.2 `egm/ptk_layout.py` — layout, _to_l3, _one, axial, join_cad, cad_parts\n\n```python\n"
        + funcs_of(read("egm/ptk_layout.py"), ["layout", "_to_l3", "_one", "axial", "join_cad", "cad_parts"]) + "\n```\n")
    add("\n### 5.3 `egm/ptk.py` — joint_code, tooth_check, _duty_tooth, _sep_at, sep_scan\n\n```python\n"
        + funcs_of(read("egm/ptk.py"), ["joint_code", "tooth_check", "_duty_tooth", "_sep_at", "sep_scan"]) + "\n```\n")
    add("\n### 5.4 `egm/ptk_design.py` — select, design, run\n\n```python\n"
        + funcs_of(read("egm/ptk_design.py"), ["select", "design", "run"]) + "\n```\n")
    add("\n### 5.5 `egm/cad/ptk_sep.py` — сепаратор (обечайка `.02`, штифты, пояс), целиком\n\n```python\n"
        + cut(read("egm/cad/ptk_sep.py").rstrip(), 40000) + "\n```\n")
    add("\n### 5.6 `egm/cad/ptk_hub.py` — ступица `.12` / дно-вставка `.12B` / обод `.12A` / фланец, целиком\n\n```python\n"
        + cut(read("egm/cad/ptk_hub.py").rstrip(), 40000) + "\n```\n")
    add("\n### 5.7 `egm/cad/ptk_ring.py` — кольцо-бурт `.14` и монолит-венец, целиком\n\n```python\n"
        + cut(read("egm/cad/ptk_ring.py").rstrip(), 30000) + "\n```\n")
    add("\n### 5.8 `egm/cad/ptk_collar.py` — кольцо `.14`/collar, целиком\n\n```python\n"
        + cut(read("egm/cad/ptk_collar.py").rstrip(), 20000) + "\n```\n")
    add("\n### 5.9 `egm/cad/assy.py` — plan, sep_check, _layout_inst, items\n\n```python\n"
        + funcs_of(read("egm/cad/assy.py"), ["plan", "sep_check", "_layout_inst", "items"]) + "\n```\n")
    add("\n### 5.10 `egm/cad/model.py` — примитивы CAD (целиком)\n\n```python\n"
        + cut(read("egm/cad/model.py").rstrip(), 20000) + "\n```\n")

    add("\n## 6. Данные\n")
    add("\n### 6.1 `specs/ptk_designs.yaml` — сводка 6 записей\n")
    add("\n| id | name | ok | layout | join.scheme | pins | r_j | ring r0/r1/L | tubes | hub_d / hub_l |")
    add("\n|---|---|---|---|---|---|---|---|---|---|")
    for r in recs:
        L = r.get("layout") or {}
        j = (L.get("join") or {}).get("pick") or {}
        pins = j.get("pins") or {}
        tube = (L.get("blank") or {}).get("tube") or {}
        cup = L.get("cup") or {}
        rg = j.get("ring") or {}
        gm = j.get("geom") or {}
        add(f"\n| {r.get('id')} | {r.get('name')} | {r.get('ok')} | {L.get('code')} | {j.get('scheme')} | "
            f"{pins.get('n')}×Ø{pins.get('d')} l{pins.get('l')} | {gm.get('r_j')} | "
            f"{rg.get('r0')}/{rg.get('r1')}/{rg.get('L')} | {tube.get('D')}×{tube.get('s')} | "
            f"{cup.get('hub_d')} / {cup.get('hub_l')} |")
    add("\n\nПримечание: `ok: false` у записей — по валу/шпонке выхода, не по конструктивам L (см. `errors` записи).\n")

    add("\n### 6.2 `specs/ptk_input.yaml` — строки по соединению `.02`–`.12` и сепаратору\n\n```\n" + "\n".join(inp_ex[:160]) + "\n```\n")

    add("""
## 7. FEA-часть пакета (CP-148…CP-150) — модули (имена, без тел)

- `egm/fea.py` — реестр прогонов, нагрузка, экспорт: plan/check_run/registry/export (см. §7.1 — сигнатуры).
- `tools/fea_rows.py` — строки нагрузок (V_j, F) для деки сепаратора: `--export --mode sep` (Д-195).
- `tools/fea_parse.py` — разбор `.frd`/`.dat` в `result.yaml`; напряжений в `job.dat` нет (Д-185, CP-150).
- Постановка Р-3 — Д-195 (полная модель 360°, 8 положений генератора, приёмка `C ∈ [0.7; 1.4]`).

### 7.1 Сигнатуры
""")
    import ast
    for f in ("egm/fea.py", "tools/fea_rows.py", "tools/fea_parse.py"):
        try:
            t = ast.parse(read(f))
            sig = []
            for n in t.body:
                if isinstance(n, ast.FunctionDef):
                    sig.append(f"def {n.name}({', '.join(a.arg for a in n.args.args)})")
                elif isinstance(n, ast.ClassDef):
                    sig.append(f"class {n.name}")
            add(f"\n- `{f}`: " + "; ".join(sig[:60]) + "\n")
        except Exception as e:  # noqa: BLE001
            add(f"\n- `{f}`: не разобрано ({e})\n")

    add("""
## 8. Что не вошло и что просим

Не вошло (см. шапку): полный DECISIONS.md, INS-10/SPEC-10/SPEC-11 целиком, деки FEA, `ptk_force.py`/`ptk_profile.py`,
все 32 строки `ptk_configs.yaml`, история git.

Что просим — в `request_sep_rev22.9_M.md`: (1) оценка плана CP-146…CP-150; (2) распределение работ З / М / SA;
(3) существо: зубцовая сборка (где зубья, N, z_h, z_b, осевой замок, демонтаж) и судьба L2/L3/L4;
(4) достаточность контекста — что добавить/убрать в следующей сборке.
""")

    text = "".join(out)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(text, encoding="utf-8")
    Path(a.out + ".manifest.json").write_text(json.dumps({
        "file": Path(a.out).name, "bytes": len(text.encode()),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "profile": "sep", "base": a.base, "head": head, "date": a.date},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print("CTX bytes", len(text.encode()), "lines", text.count("\n"), "->", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
