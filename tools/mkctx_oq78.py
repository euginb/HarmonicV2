"""Профиль «oq78» сборки контекста для внешней модели: конические / радиально-упорные
подшипники (OQ-78) — риски при текущих методах расчёта и что менять в конструкции.

    python tools/mkctx_oq78.py --base ac05485 --out /home/user/workspace/rev22.7/CTX-oq78-rev22.7-tapered.md --date 2026-12-24

В контекст идут: egm/bearings.py (validate, axial_induced, axial_hint, check, life, c_req, clear_range, thin),
выдержки egm/ptk.py (bearing, _p1, rim_pick, лимиты s0_brg/s0_peak/s0_em, фильтр Д-238) и egm/ptk_layout.py
(_brgs, pick_brg, hub_brgs, hub_brg), каталог подшипников specs/vendor_prices.yaml (50 записей), 32 строки
specs/ptk_configs.yaml (gen, bearing, rim.*), specs/duty.yaml, Д-200…Д-249 (подшипники), план (OQ-78), дифф от базы.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import yaml

R = Path(__file__).resolve().parents[1]

EXCLUDE = ["деки / .dat / .frd", "CAD-геометрия (кроме имён .08/.09/.10)", "ptk_configs целиком (только сводка по строкам)",
           "ptk_force.torque (не включён — см. §11 вопрос о контексте)", "полный DECISIONS.md вне указанных Д"]

DEC_KEYS = ("Д-200", "Д-201", "Д-202", "Д-209", "Д-211", "Д-221", "Д-238", "Д-244", "Д-249")


def git(*a):
    return subprocess.run(["git", "-C", str(R), *a], capture_output=True, text=True).stdout


def read(p):
    return (R / p).read_text(encoding="utf-8")


def funcs_of(text, names):
    lines = text.splitlines()
    out = []
    for name in names:
        rx = re.compile(rf"^def {re.escape(name)}\(")
        i = next((n for n, s in enumerate(lines) if rx.match(s)), None)
        if i is None:
            out.append(f"# нет функции {name}")
            continue
        j = next((n for n in range(i + 1, len(lines)) if re.match(r"^(def |class )", lines[n])), len(lines))
        out.append("\n".join(lines[i:j]).rstrip())
    return "\n\n".join(out)


def sections(text):
    lines = text.splitlines()
    heads = [i for i, s in enumerate(lines) if re.match(r"^#{2,3} ", s)]
    out = []
    for n, i in enumerate(heads):
        end = heads[n + 1] if n + 1 < len(heads) else len(lines)
        out.append((lines[i], "\n".join(lines[i:end]).rstrip()))
    return out


def main():
    ap = argparse.ArgumentParser(description="CTX-профиль «oq78» (конические подшипники, OQ-78)")
    ap.add_argument("--base", required=True, help="база диффа (main после PR #123, ac05485)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", default="2026-12-24")
    a = ap.parse_args()
    head = git("rev-parse", "--short", "HEAD").strip()
    branch = git("branch", "--show-current").strip()
    out = []
    add = out.append
    name = Path(a.out).stem

    vp = yaml.safe_load(read("specs/vendor_prices.yaml"))
    bears = {k: v for k, v in (vp.get("bearings") or {}).items() if isinstance(v, dict)}
    rows = yaml.safe_load(read("specs/ptk_configs.yaml"))
    rows = rows["rows"] if isinstance(rows, dict) and "rows" in rows else rows
    sys.path.insert(0, str(R))
    from egm import bearings as B  # noqa: E402  (имена axial_induced/axial_hint для сводки)
    tapered = sorted(k for k, b in bears.items() if B.axial_induced(b))
    hints = sorted(k for k, b in bears.items() if B.axial_hint(b))
    used = Counter((r.get("gen"), r.get("bearing")) for r in rows)

    add(f"""# {name} — профиль «oq78»: конические и радиально-упорные подшипники (OQ-78)

Дата: {a.date}. База диффа: **{a.base}** (main после PR #123, rev22.6 → main), голова: **{head}** (ветка {branch}).
Профиль: `egm/bearings.py` (validate, axial_induced, axial_hint, check, life, c_req, clear_range, thin);
выдержки `egm/ptk.py` (`bearing`, `_p1`, `rim_pick`, лимиты `s0_*`, фильтр Д-238); `egm/ptk_layout.py`
(`_brgs`, `pick_brg`, `hub_brgs`, `hub_brg`); каталог `specs/vendor_prices.yaml → bearings` (все {len(bears)} записей);
сводка 32 строк `specs/ptk_configs.yaml` (`gen`, `bearing`, `rim.*`); `specs/duty.yaml`; Д-200, Д-201, Д-202, Д-209,
Д-211, Д-221, Д-238, Д-244, Д-249; план (OQ-78, «конич»); дифф от базы.
Не входит: {"; ".join(EXCLUDE)}.
""")

    add(f"""
## 0. OQ-78 сейчас: что известно и что просим у М

- **Все 32 строки `specs/ptk_configs.yaml` — `gen = rim`** (обод `.18`, малый подшипник под обод): {", ".join(f"{k[1]} ×{v}" for k, v in used.most_common())}.
  Среди них конических/радиально-упорных нет; `brg_pass` — все true.
- **Д-238** (`bearings.axial_induced(b)`): конический роликовый (`design: tapered`) и радиально-упорный шариковый (`design: angular`)
  **в `gen = rim` не допускаются** — `rim_pick` пропускает `axial_induced(b)` (Д-238), `validate` даёт предупреждение;
  обод `.18` осевую силу не держит. `axial_hint` — подсказка по серии, если `design` не задан (Д-249).
- **Д-221**: в каталог добавлен `30209J2/Q` (roller, `design: tapered`, 45×85, B = 20.75 мм — общая ширина T, C 81.6, C0 76.5,
  n_lim 8000; e 0.4 / Y 1.5 / Y0 0.8 — из ответа заказчика). Ограничение записано в Д-221: конический воспринимает осевую
  односторонне (`e`, `Y`), `check()` осевую составляющую не считает — строка валидна для радиального нагружения (OQ-78).
- **Каталог:** подшипников всего {len(bears)}; `axial_induced` (design tapered|angular): {", ".join(tapered) or "—"};
  `axial_hint` (серия похожа, design не задан): {", ".join(hints) or "—"}.
- **Чего НЕТ в текущих методах:** `check()` сравнивает C0 и C с радиальной нагрузкой (P1·M), без `Fa`, `e`, `Y`, `X`, `Y0`, `X0`;
  нет парной установки (два подшипника «лицом/спиной»), осевого зазора/натяга и регулировки; нет осевой жёсткости и её влияния на
  `R_Σ`/`D_г`; `life()`/`c_req()` — `P_eq` только радиальная; `bearing()` (gen = bearing), `hub_brgs`/`hub_brg` (`.09`) и `pick_brg` (`.10`)
  **фильтра по `axial_induced` не имеют** — он есть только в `rim_pick`.

**Что просим (вопросы — §11):** (1) какие риски несёт использование конических подшипников при текущих методах расчёта;
(2) что нужно изменить в конструкции (и/или в методе), чтобы эти риски исключить; (3) какой контекст М считает достаточным
для этой задачи — что включить в следующую сборку; (4) нужны ли немедленные правки кода (guard/фильтр) или ждать ответа.
""")

    add("\n## 1. Состояние git\n\n```\n" + git("log", "--oneline", "-8") + "```\n")
    add("\n## 1.1 Диффстат " + a.base + "..HEAD\n\n```\n" + git("diff", "--stat", f"{a.base}..HEAD") + "```\n")

    btxt = read("egm/bearings.py")
    add("\n## 2. `egm/bearings.py`: константы, validate, axial_induced, axial_hint, check, life, c_req, clear_range, thin\n")
    add("\n### 2.1 Шапка и константы (строки 1–40)\n\n```\n" + "\n".join(btxt.splitlines()[:40]) + "\n```\n")
    add("\n### 2.2 Функции\n\n```\n" + funcs_of(btxt, ["axial_induced", "axial_hint", "validate", "clear_range", "thin", "duty_profile", "c_req", "life", "check"]) + "\n```\n")

    ptxt = read("egm/ptk.py")
    add("\n## 3. `egm/ptk.py`: bearing, _p1, rim_pick (выдержки)\n")
    add("\n```\n" + funcs_of(ptxt, ["bearing", "_p1", "rim_pick"]) + "\n```\n")
    rx = re.compile(r"axial_induced|rim_pick\(|GEOM_BEARING|s0_brg|s0_peak|s0_em|rim_fit_k|rim_brg_|_p1\(|hub_brg|pick_brg")
    ex = [f"{n+1}: {s}" for n, s in enumerate(ptxt.splitlines()) if rx.search(s)]
    add("\n### 3.1 `egm/ptk.py` — строки по подшипникам (лимиты s0_*, фильтр Д-238, вызовы)\n\n```\n" + "\n".join(ex) + "\n```\n")

    ltxt = read("egm/ptk_layout.py")
    add("\n## 4. `egm/ptk_layout.py`: _brgs, pick_brg, hub_brgs, hub_brg (`.09`/`.10`)\n")
    add("\n```\n" + funcs_of(ltxt, ["_brgs", "pick_brg", "hub_brgs", "hub_brg"]) + "\n```\n")
    rx2 = re.compile(r"pick_brg\(|hub_brg\(|hub_brgs\(|c09|\.09\b|\.10\b")
    ex2 = [f"{n+1}: {s}" for n, s in enumerate(ltxt.splitlines()) if rx2.search(s)]
    add("\n### 4.1 `egm/ptk_layout.py` — строки по `.09`/`.10`\n\n```\n" + "\n".join(ex2[:120]) + "\n```\n")

    add("\n## 5. Каталог подшипников `specs/vendor_prices.yaml` → bearings (все записи)\n")
    add("\n| ключ | type | series | design | d | D | B | C | C0 | n_lim | price | признак |")
    add("\n|---|---|---|---|---|---|---|---|---|---|---|---|")
    for k, b in bears.items():
        flag = "**tapered**" if str(b.get("design") or "").lower() == "tapered" else (
            "**angular**" if str(b.get("design") or "").lower() == "angular" else ("hint" if B.axial_hint(b) else ""))
        add(f"\n| {k} | {b.get('type')} | {b.get('series')} | {b.get('design')} | {b.get('d')} | {b.get('D')} | {b.get('B')} | "
            f"{b.get('C')} | {b.get('C0')} | {b.get('n_lim')} | {b.get('price')} | {flag} |")
    add("\n\nПолные записи конических/радиально-упорных (yaml):\n\n```yaml\n"
        + "\n".join(f"{k}: {json.dumps(bears[k], ensure_ascii=False)}" for k in sorted(set(tapered) | set(hints))) + "\n```\n")

    add("\n## 6. Сводка 32 строк `specs/ptk_configs.yaml` (gen, bearing, rim.*)\n")
    add("\n| id | gen | bearing | type/design | D | C0 | M | M_req | brg_pass | rim.M_B | rim.C_eff | rim.C0_eff | rim.M_ov |")
    add("\n|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        bk = r.get("bearing")
        b = bears.get(bk) or {}
        rm = r.get("rim") or {}
        add(f"\n| {r['id']} | {r.get('gen')} | {bk} | {b.get('type')}/{b.get('design')} | {b.get('D')} | {b.get('C0')} | "
            f"{r.get('M')} | {r.get('M_req')} | {rm.get('brg_pass')} | {rm.get('M_B')} | {rm.get('C_eff')} | "
            f"{rm.get('C0_eff')} | {rm.get('M_ov')} |")
    add("\n\nПо (gen, bearing): " + ", ".join(f"{g}/{k} ×{v}" for (g, k), v in used.most_common()) + ".\n")

    add("\n## 7. `specs/duty.yaml` (полностью)\n\n```yaml\n" + read("specs/duty.yaml").rstrip() + "\n```\n")

    add("\n## 8. Решения по подшипникам (Д-200…Д-249)\n")
    seen = set()
    for f in ("specs/DECISIONS-CP-136_CP-144.md", "specs/DECISIONS.md"):
        for h, body in sections(read(f)):
            for key in DEC_KEYS:
                if key in h and (f, h) not in seen:
                    seen.add((f, h))
                    add(f"\n### {f}: {h}\n\n```\n{body[:6000]}\n```\n")

    plan = read("specs/CODE_PLAN-CP-136_CP-144.md").splitlines()
    add("\n## 9. План — OQ-78 / конические\n\n```\n"
        + "\n".join(f"{n+1}: {s}" for n, s in enumerate(plan) if re.search(r"OQ-78|конич|Д-238|Д-221", s)) + "\n```\n")

    add("""
## 10. Что в модели НЕ учитывается для конических (сводка для ревью)

- `check()`: `STAT` — `C0 ≥ P1·M_t·max(s0_peak 1.5, s0_em 1.0·k_em 2.0)/1000` (только радиально);
  `LIFE` — `C ≥ c_req` с `P_eq = f_d·P1·T_eq·M`; `SPEED`, `WIDTH`, `THIN`, `FIT`. Нет `Fa`, `e`, `Y`, `X`, `Y0`, `X0`.
- `_p1` для `gen = bearing`: `1000·C0/M_B` — оценка при `s0_brg = 1`, «сверить с ptk_force.torque» (в CTX не включён).
- Парная установка/осевой зазор/регулировка, осевая жёсткость и её влияние на `R_Σ` — в модели отсутствуют.
- `axial_induced` фильтруется только в `rim_pick` (Д-238); `bearing()`, `hub_brgs`/`hub_brg`, `pick_brg` — без фильтра.

## 11. Вопросы к М — OQ-78 (rev22.7)

1. **Риски.** Если конический (или радиально-упорный) подшипник попадёт в строку — сейчас это возможно в `gen = bearing`,
   `.09` (ступица) или `.10`, т. к. фильтр Д-238 стоит только в `rim_pick`; либо если снять фильтр для `rim` — какие риски при
   текущих методах расчёта: (а) односторонняя осевая составляющая `S = Fr/(2Y)`/`e·Fr` и её замыкание на второй подшипник;
   (б) эквивалентная нагрузка `P = X·Fr + Y·Fa` вместо `P1·M`; (в) статика `P0 = X0·Fr + Y0·Fa`; (г) ресурс `L10h` и `c_req`;
   (д) парная установка, осевой зазор/натяг, регулировка; (е) осевая жёсткость и `R_Σ`/`D_г`, связь с Д-238 (обод `.18`),
   `.07`/`.01`; (ж) что ещё (скорость, нагрев, монтаж, посадка)?
2. **Конструкция.** Что нужно изменить, чтобы эти риски исключить: (i) запретить `tapered`/`angular` везде — фильтр в `bearing()`,
   `hub_brgs`, `pick_brg` + ошибка/предупреждение в `validate` (а не только `rim_pick`)? (ii) или оставить их допустимыми в
   определенных местах с парной установкой и расчётом `X/Y` — тогда какую постановку расчёта принять (формулы, коэффициенты
   `e`, `Y`, `X`, `Y0`, `X0`, статика/ресурс) и что менять в конструкции (регулировочные кольца/гайка, осевой зазор,
   податливость стенки/ступицы)? (iii) что делать с `30209J2/Q` — держать в каталоге как справочный, помечать или убрать?
3. **Контекст.** Какой контекст М считает подходящим/достаточным для этой задачи? В CTX включены: `egm/bearings.py`
   (validate, axial_induced/hint, check, life, c_req), выдержки `egm/ptk.py` (bearing, _p1, rim_pick, лимиты, фильтр Д-238),
   `egm/ptk_layout.py` (_brgs, pick_brg, hub_brgs, hub_brg), каталог 50 подшипников, сводка 32 строк, `specs/duty.yaml`,
   Д-200…Д-249, план (OQ-78), дифф. Что добавить: `ptk_force.torque` (P1 и `M_B`), `ptk_force` / `ptk_profile` (жёсткость `R_Σ`),
   CAD `.09`/`.08`/`.10`, `radial_check`, FEA `mono`, INS/SPEC по подшипникам? Прошу назвать минимально достаточный набор.
4. **Код сейчас.** Делать ли немедленные правки (guard `axial_induced` в `bearing()`/`hub_brgs`/`pick_brg`, ошибка в `validate`
   для `tapered|angular` вне `rim`), или сначала ответ М? Влияет ли это на текущие 32 строки (все `gen = rim`, подшипники
   радиальные/шариковые — не затронуты)?
""")

    text = "".join(out)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(text, encoding="utf-8")
    Path(a.out + ".manifest.json").write_text(json.dumps({
        "file": Path(a.out).name, "bytes": len(text.encode()),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "profile": "oq78", "base": a.base, "head": head, "date": a.date},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print("CTX bytes", len(text.encode()), "->", a.out)
    print("tapered:", tapered, "| hints:", hints, "| used:", dict(used))
    return 0


if __name__ == "__main__":
    sys.exit(main())
