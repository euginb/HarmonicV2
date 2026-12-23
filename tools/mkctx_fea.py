"""Профиль «fea» сборки контекста для внешней модели (CP-144, Д-254).

Ответ на ревью М rev21.6 («Что прислать для патча»): в контекст идут только файлы
МКЭ-цепочки и сверки — без дек целиком, .dat/.frd, CAD, bearings, vendor_prices,
ptk_design и полной таблицы конфигов (три строки: 19EF1A, D17A6B, 47B801).

    python tools/mkctx_fea.py --base 12c8dac --out /home/user/workspace/rev21.7/CTX-cp144m-rev21.7-fea.md

Профиль (PROFILE): полные файлы, выдержки функций ptk_force, файлы прогона 19EF1A
(load.yaml, result.yaml, шапка job.inp, compare из check.yaml), реестр, Д-249…,
шаг 7 CP-139, строки конфигов, дифф кода от базы.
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

PROFILE = {
    "name": "fea",
    "full": ["egm/fea.py", "tools/fea_queue.py", "fea/run_queue.py", "tools/fea_run_one.py",
             "tools/fea_decks.py", "tools/fea_result.py", "tools/ptk_xlsx.py", "tools/fea_inp.py",
             "tools/fea_rows.py", "tools/fea_parse.py",
             "tools/fea_pin_diag.py"],
    # Д-255: fea_rows.py — НОВЫЙ модуль МОНОЛИТА (K-mono, C3D20R); fea_parse.py — СТАРЫЙ модуль
    # СБОРНОГО ВЕНЦА НА БОЛТАХ (K-free / K-pack, кольцо B32)
    "funcs": {"egm/ptk_force.py": ["ring_loads", "mono_infl", "_mono_ce", "_mono_wm",
                                   "ring_rows", "ring_rows_check", "ring_unit"]},
    "ptk_excerpt": [r"^\s+fea_\w+.*$", r"^\s+fea\.ring_status.*$", r"^\s+r\.fea = fea\.marks.*$",
                    r"^\s+r\.calib_rev = .*$"],
    "cfg_ids": ["PTK-010-R8X21-MT8-19EF1A", "PTK-020-R7X21-MT8-D17A6B", "PTK-063-R4X9-MT8-97956F"],
    "run": "PTK-010-R8X21-MT8-19EF1A/M_ov-1",
    "decisions_from": "## Д-249",
    "exclude": ["деки (job.inp, кроме шапки 19EF1A)", ".dat/.frd", "CAD", "bearings.py",
                "vendor_prices.yaml", "ptk_design.py", "полная таблица ptk_configs (32 строки)"],
}


def git(*a):
    return subprocess.run(["git", "-C", str(R), *a], capture_output=True, text=True).stdout


def read(p):
    return (R / p).read_text(encoding="utf-8")


def funcs_of(text, names):
    """Выдернуть тела функций верхнего уровня по именам (до следующей def/класса)."""
    lines = text.splitlines()
    out = []
    for name in names:
        rx = re.compile(rf"^def {re.escape(name)}\(")
        i = next((n for n, s in enumerate(lines) if rx.match(s)), None)
        if i is None:
            out.append(f"# нет функции {name}")
            continue
        j = next((n for n in range(i + 1, len(lines))
                  if re.match(r"^(def |class )", lines[n])), len(lines))
        out.append("\n".join(lines[i:j]).rstrip())
    return "\n\n".join(out)


def head_until_step(text):
    lines = text.splitlines()
    out = []
    for s in lines:
        if s.startswith("*STEP") or s.startswith("*NODE"):   # шапка без узлов (K-mono — 14 тыс. строк)
            break
        out.append(s)
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="CTX-профиль «fea» (Д-254)")
    ap.add_argument("--base", required=True, help="база диффа (main после мерджа rev21.6)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", default="2026-12-23")
    ap.add_argument("--label", default="rev22.4")
    ap.add_argument("--print-profile", action="store_true")
    a = ap.parse_args()
    if a.print_profile:
        print(json.dumps(PROFILE, ensure_ascii=False, indent=1))
        return 0
    head = git("rev-parse", "--short", "HEAD").strip()
    out = []
    add = out.append
    name = Path(a.out).stem
    add(f"""# {name} — профиль «fea»: код МКЭ-сверки (CP-144, Д-254…Д-265)

Дата: {a.date}. База диффа: **{a.base}** (main после PR #119, 5eeedbf; rev22.3 → PR #120, f08972f), голова: **{head}** (ветка {git("branch", "--show-current").strip()}).
Профиль: {", ".join(PROFILE["full"])};
выдержки `egm/ptk_force.py` ({", ".join(PROFILE["funcs"]["egm/ptk_force.py"])});
прогон {PROFILE["run"]}; `fea/registry.yaml`; Д-249…; шаг 7 CP-139; строки конфигов {", ".join(PROFILE["cfg_ids"])}.
Модули (Д-255): `tools/fea_rows.py` — НОВЫЙ модуль МОНОЛИТА (K-mono, объёмная оболочка C3D20R);
`tools/fea_parse.py` — СТАРЫЙ модуль СБОРНОГО ВЕНЦА НА БОЛТАХ (K-free / K-pack, кольцо B32).
Не входит: {"; ".join(PROFILE["exclude"])}.
""")
    add("""
## 0. Rev22.3 — что сделано после ответа М (Д-263) и что просим отревьювить

**Д-264 — пересчёт check/result по готовым .frd** (З, коммит 3df8bbf; `tools/fea_recheck.py`): **30/30 ok**, accepted;
`res_max_minor` 0…0.00245 (порог 0.02; C79CD0 0.00245, D3B466 0.00203, 7335E9 0.00196); C_w1 **1.0099…1.0234**
(mean 1.0130); m = 4 1.0048…1.0111; ratio_tw 0.5007…0.9367 (min BF1F1E, max 19EF1A 0.9367); реестр 74 / usable 74
(44 free + 30 mono harm) / calib_rev **88c56908**; `egm.fea --check` ok. Связи C с шагом нет; 19EF1A C 1.0376 → 1.012633
(res 0.0, w_max_ref 6.00698e−05, w_max_fe 6.08286e−05).

**Флип ring_twist 1.0 / ring_tw_edge 0.63** (`specs/ptk_input.yaml`, `calc --publish`, коммит 434e4b9): таблица 32 строки —
**24 ID без изменений, 8 замен** (A64C79+9EA990→C4E2BB (2→1), 8ED449→B9CC31, BF1F1E→3160CF, 9094F0→819DC8 (R5x13→R5x12),
D73014→130699, C79CD0→97956F+C8E2F8 (1→2), 47B801→B9AC22); M_w ×1.45…×8.75 по 24 неизменившимся ID (мед ×1.99; 0DD01F ×2.89, 19EF1A ×1.56); M изменился у 2 строк
(462BCF 1109.9→1150.8, 018401 938.0→960.4 — M_by «венец (овализация)» → сепаратор); D 199/200/198 → 203, кроме u63 R4x9
(188); by = прочность 1 строка (19EF1A: M_s 667.9 < M_w 1206.4).

**Sweep и новые деки:** 8 новых заявок K-mono + деки (`tools/fea_queue.py`: «в очередь 8, уже посчитано 22, уже в очереди 2»);
З прогнал (коммит 8fe6eab): **8/8 ok**, res_max_minor ≤ 0.00213; C_w1 новых: C4E2BB 1.01110, B9CC31 1.01061,
3160CF 1.01866, 130699 1.01226, 819DC8 1.01380, B9AC22 1.01773, 97956F 1.02133, C8E2F8 1.02133; реестр 82 / usable 82
(44 free + 38 mono harm) / calib_rev **51c22968**; `egm.fea --check` ok. Перепрогон таблицы (5ba04e0): M_ov 30/32
«проверено» [✓w]; 2 без предела (EE7BA7, 02047B — skip Д-250); C_w1 по таблице 1.00988…1.02133; M ни у одной строки не изменился.

**Д-265 — колонка «Венец: проверка»** (`egm/fea.py: ring_pos(r)`; шаблон SPEC-10 + `main.py`, 34 кол.; xlsx `fea_ring`):
метка постановки M_ov у каждой позиции ([✓w]/[≈]/[⚠]/[н/п]); если венец задаёт M (M_by «венец (овализация)», проверено) —
суффикс «◄ ограничивает». Факт: 30 [✓w], 2 [н/п], «◄ ограничивает» — 0 строк (M_by = сепаратор у всех).

**fea_apply — не включён.** Мёртвая зона fea_c_dead 0.02 (|C − 1| > 0.02): задевает 2 строки (97956F, C8E2F8,
C_w1 1.02133) → M_w 1780.6 → 1744.3 (−2.1 %), но M_by = сепаратор → M не меняется (393.9 / 402.8). Остальные C ≤ 1.0196 —
ниже зоны. Включение меняет `_lim_digest` → l-кэш перестраивается → холодный calc ~22 мин при нулевом изменении таблицы.
""")

    add("\n## 1. Состояние git\n\n```\n" + git("log", "--oneline", "-10") + "```\n")
    add("\n## 1.1 Диффстат " + a.base + "..HEAD\n\n```\n" + git("diff", "--stat", f"{a.base}..HEAD") + "```\n")
    add("\n## 1.2 Дифф кода " + a.base + "..HEAD (egm, tools, fea/run_queue.py)\n\n```diff\n"
        + git("diff", f"{a.base}..HEAD", "--", "egm/fea.py", "egm/ptk.py", "egm/ptk_force.py",
              "main.py", "templates/SPEC-10_PTK_CALC.md.tmpl", "tools", "fea/run_queue.py") + "\n```\n")
    add("\n## 1.3 Дифф конфигов " + a.base + "..HEAD\n\n```diff\n"
        + git("diff", f"{a.base}..HEAD", "--", "specs/ptk_input.yaml", "specs/ptk_configs.yaml") + "\n```\n")
    for f in PROFILE["full"]:
        add(f"\n## 2. Файл `{f}` (HEAD)\n\n```\n" + read(f) + "\n```\n")
    for f, names in PROFILE["funcs"].items():
        add(f"\n## 3. Выдержка `{f}`: {', '.join(names)} (HEAD)\n\n```\n"
            + funcs_of(read(f), names) + "\n```\n")
    ptk = read("egm/ptk.py").splitlines()
    ex = [f"{n+1}: {s}" for n, s in enumerate(ptk)
          if any(re.match(rx, s) for rx in PROFILE["ptk_excerpt"])]
    add("\n## 4. `egm/ptk.py` — выдержка (поля fea_*, вызовы ring_status/marks/calib_rev)\n\n```\n"
        + "\n".join(ex) + "\n```\n")
    inp = read("specs/ptk_input.yaml").splitlines()
    add("\n## 5. `specs/ptk_input.yaml` — строки fea (контекст ±2)\n\n```\n"
        + "\n".join(f"{n+1}: {inp[n]}" for n in range(len(inp)) if "fea" in inp[n]) + "\n```\n")
    rowsd = yaml.safe_load(read("specs/ptk_configs.yaml"))
    rows = rowsd["rows"] if isinstance(rowsd, dict) and "rows" in rowsd else rowsd
    byid = {r.get("id"): r for r in rows}
    add("\n## 6. Строки `specs/ptk_configs.yaml` (" + str(len(rows)) + " строк всего)\n")
    for cid in PROFILE["cfg_ids"]:
        r = byid.get(cid)
        if not r:
            add(f"\n### {cid} — нет в ptk_configs\n")
            continue
        slim = {k: r.get(k) for k in ("id", "u", "roller", "bearing", "M", "M_by", "ok", "fea",
                                      "ring_ov", "calib_rev", "errors") if k in r}
        add(f"\n### {cid}\n\n```yaml\n"
            + yaml.safe_dump(slim, allow_unicode=True, sort_keys=False) + "```\n")
    st = {}
    for r in rows:
        s = (((r.get("fea") or {}).get("M_ov") or {}).get("status")) or "—"
        st[s] = st.get(s, 0) + 1
    add("\nСтатусы `fea.M_ov` по строкам: " + ", ".join(f"{k} — {v}" for k, v in sorted(st.items())) + "\n")
    run = PROFILE["run"]
    lp = f"fea/{run}/load.yaml"
    ld = yaml.safe_load(read(lp))
    add(f"\n## 7. Прогон `{run}`\n\n### 7.1 `{lp}` (HEAD)\n")
    lt = yaml.safe_dump(ld, allow_unicode=True, sort_keys=False)
    if len(lt) > 30000:                       # целиком не влезает: case 0 — полностью, прочие без тел
        ld2 = json.loads(json.dumps(ld, ensure_ascii=False))
        for c in ld2.get("cases", [])[1:]:
            c.pop("bodies", None)
            c["_note"] = "bodies опущены (4 ряда × 124 тела); см. case[0] и rows_w"
        lt = yaml.safe_dump(ld2, allow_unicode=True, sort_keys=False)
        add("(case[0] — полностью; тела case[1:] опущены, полный файл — в репозитории)\n")
    add("\n```yaml\n" + lt + "\n```\n")
    add(f"\n### 7.2 `fea/{run}/result.yaml` (K-mono, прогон 19.12, Д-255)\n\n```yaml\n"
        + read(f"fea/{run}/result.yaml") + "```\n")
    add(f"\n### 7.3 `fea/{run}/job.inp` — шапка (до первого *STEP/*NODE)\n\n```\n"
        + head_until_step(read(f"fea/{run}/job.inp")) + "\n```\n")
    add(f"\n### 7.4 `fea/{run}/check.yaml` — K-mono, basis rows (целиком)\n\n```yaml\n"
        + read(f"fea/{run}/check.yaml") + "```\n")
    dp = R / f"fea/{run}/job.dat"
    if dp.exists():
        ls_ = dp.read_text(encoding="latin-1").splitlines()
        rf = ""
        for n_, s_ in enumerate(ls_):
            if "total force" in s_:
                rf = " ".join(x.strip() for x in ls_[n_:n_ + 3] if x.strip())
        add(f"\n### 7.5 `fea/{run}/job.dat` — итог RF по NTOOTH\n\n```\n{rf}\n```\n")
    add("\n## 8. `fea/registry.yaml` (HEAD)\n\n```yaml\n" + read("fea/registry.yaml") + "```\n")
    dec = read("specs/DECISIONS-CP-136_CP-144.md").splitlines()
    i = next((n for n, s in enumerate(dec) if s.startswith(PROFILE["decisions_from"])), 0)
    add(f"\n## 9. `specs/DECISIONS-CP-136_CP-144.md` — с {PROFILE['decisions_from']}\n\n```\n"
        + "\n".join(dec[i:]) + "\n```\n")
    plan = read("specs/CODE_PLAN-CP-136_CP-144.md").splitlines()
    j = next((n for n, s in enumerate(plan) if "CP-139" in s and ("шаг 7" in s or "Принятие C" in s)), None)
    if j is None:
        j = next((n for n, s in enumerate(plan) if "CP-139" in s), 0)
    add("\n## 10. План: CP-139, шаг 7 (контекст ±12 строк)\n\n```\n"
        + "\n".join(plan[max(0, j - 12):j + 12]) + "\n```\n")
    add("""
## 11. Вопросы к М — rev22.4 (ревью Д-264/Д-265; fea_apply при C ≈ 1.01; план и роли)

1. **Ревью пересчёта (Д-264).** 30/30 ok по новому правилу (главная пара — окно C, малая — невязка ≤ 2 %);
   C_w1 1.0099…1.0234 (mean 1.0130), связи с шагом нет; m = 4 1.0048…1.0111; ratio_tw 0.5007…0.9367; остаток
   C/(1+ΔC) 1.0069…1.0174 (mean 1.0093, sd 0.0020). Принимаем модель (te 0.63, tw 1.0, C per-run)? Остаток — оставить
   в C_w1 или вычесть как систематическую поправку эталона?
2. **Новые 8 дек (sweep).** C_w1 1.0106…1.0213 (97956F / C8E2F8 = 1.02133), res ≤ 0.00213; calib_rev 51c22968,
   usable 82. Всё в пределах ожиданий? Смотреть ли 97956F / C8E2F8 отдельно (u63 R4x9 — производные C79CD0)?
3. **Метка позиции (Д-265).** `ring_pos`: колонка «Венец: проверка» в SPEC-10 и xlsx — [✓w] у всех проверенных
   позиций (даже если M_by = сепаратор), «◄ ограничивает» — когда M_by = «венец (овализация)». Такая семантика
   допустима (метка M в колонке M (огр.) — по M_by, как в В-3) или метка должна быть только у ring-limited строк?
4. **fea_apply / fea_c_dead.** При fea_c_dead 0.02 поправка не применяется ни к одной строке, влияющей на M (2 строки
   вне зоны — M по сепаратору). Включать ли `fea_apply: true` при нулевом эффекте (цена — холодный l-кэш ~22 мин)?
   Или мёртвую зону надо снизить (0.005 / 0.01): C систематически ≈ 1.01…1.02 и сейчас не применяется вовсе.
   Что предлагает М: dead = 0.005, применять C к M_w / M_s, или ждать?
5. **План rev22.4 и роли.** После ответа: SA — fea_apply / fea_c_dead, правки меток и спецификаций, CTX; З — решения
   и прогоны; М — ревью. Что ещё М считает нужным закрыть до PR rev22.4 → main (s1 / σ_θ зубьев CP-135, OQ-79, обод .18)?
""")

    text = "".join(out)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(text, encoding="utf-8")
    Path(a.out + ".manifest.json").write_text(json.dumps({
        "file": Path(a.out).name, "bytes": len(text.encode()),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "profile": PROFILE["name"], "base": a.base, "head": head, "date": a.date},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print("CTX bytes", len(text.encode()), "->", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
