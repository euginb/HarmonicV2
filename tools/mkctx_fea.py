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
    "cfg_ids": ["PTK-010-R8X21-MT8-19EF1A", "PTK-017-R5X15-MT8-D17A6B", "PTK-063-R3X9-MT8-47B801"],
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
    ap.add_argument("--date", default="2026-12-22")
    ap.add_argument("--label", default="rev22.3")
    ap.add_argument("--print-profile", action="store_true")
    a = ap.parse_args()
    if a.print_profile:
        print(json.dumps(PROFILE, ensure_ascii=False, indent=1))
        return 0
    head = git("rev-parse", "--short", "HEAD").strip()
    out = []
    add = out.append
    name = Path(a.out).stem
    add(f"""# {name} — профиль «fea»: код МКЭ-сверки (CP-144, Д-254…Д-263)

Дата: {a.date}. База диффа: **{a.base}** (main после PR rev22.1, 087057e; rev22.2 — 4409a5e), голова: **{head}** (ветка {git("branch", "--show-current").strip()}).
Профиль: {", ".join(PROFILE["full"])};
выдержки `egm/ptk_force.py` ({", ".join(PROFILE["funcs"]["egm/ptk_force.py"])});
прогон {PROFILE["run"]}; `fea/registry.yaml`; Д-249…; шаг 7 CP-139; строки конфигов {", ".join(PROFILE["cfg_ids"])}.
Модули (Д-255): `tools/fea_rows.py` — НОВЫЙ модуль МОНОЛИТА (K-mono, объёмная оболочка C3D20R);
`tools/fea_parse.py` — СТАРЫЙ модуль СБОРНОГО ВЕНЦА НА БОЛТАХ (K-free / K-pack, кольцо B32).
Не входит: {"; ".join(PROFILE["exclude"])}.
""")
    add("""
## 0. Д-263: Сен-Венан в T_m эталона (te = 0.63), главная/малая пара check; C.s1 закрыт консервативно

Ответ М rev22.3 (Д-263) на вопросы rev22.2. Патч Д-263 — HEAD ветки rev22.2 (см. §1.2), прямой коммит без PR.
- **Главное:** 13 отказов — шум у шарнира (19EF1A без отсечки дал бы 0.14 / 0.73 / 1.01 / 1.07; невязка m = 3 ряда 1 =
  0.086 % max, фаза 76°). Рост C_w1 на коротких шагах — систематическая ошибка эталона: поправка Сен-Венана к
  кручению полосы J = L·t³/3·(1 − 0.63·t/L); ring_twist = 1 без неё включать нельзя.
- **Шаг (0) до патча:** ΔC = f_T·0.63·t/L/(1 − f_T·0.63·t/L), f_T = x/(1+x), x = 6Rc²/(m²L²), L = b, m = 2:
  corr(C_w1 − 1, ΔC) = 0.997; C/(1+ΔC) 1.0069…1.0174, mean 1.0093, sd 0.0020 (порог ±2.5 %) → подтверждено.
- **Ответы М:** 1) отбор пар Д-257 не меняется; главная пара (|ref| ≥ 5 % общего max) — окно C [0.7; 1.4];
  окна по слоям — только диагностика; малая пара — |got − ref| ≤ 0.02·max|ref| векторно. 2) короткие шаги —
  поправка к эталону; C_w1 1.0…1.1 — прогноз; после поправки окно 0.97…1.06, остаток ~1 % (сдвиг t/Rc 0.124).
  3) C.s1 закрыт консервативно (ratio_tw 0.511…0.948, все < 1); пометка в метке M_s-строк. 4) ring_twist = 1
  с ring_tw_edge = 0.63; перепрогон 30 не обязателен — новые деки только для изменившихся хэшей (sweep).
  5) OQ-51 закрыт для M_ov mono после 30/30; OQ-79 открыт; s1 закрыт.
- **Патч Д-263:** `egm/ptk_force.py` (mono_infl te: ключ кэша + T_m·max(0, 1 − te·t/L); ring_rows / ring_rows_check /
  ring_unit — проброс te; self_test), `egm/fea.py` (ring_key te → cat.te; build_registry te; ring_load
  te_f = ring_tw_edge_fea 0.63, rows_w_edge, ut / rows_w с te; self_test), `egm/ptk.py` (PtkLimits ring_tw_edge 0.0,
  ring_tw_edge_fea 0.63; te в ring_unit только при ring_twist; digest — дефолты pop), `specs/ptk_input.yaml`,
  `tools/fea_rows.py` (AMP_MAJOR 0.05, RES_MINOR 0.02; major — окно C, minor — невязка; res_max_minor; self_test),
  `tools/fea_result.py` (doc.te).
- **Приёмка патча:** self_test 5/5; хэши 30 mono не изменились; calc бит в бит (ring_twist = 0, ring_tw_edge = 0);
  30 load.yaml переэкспортированы (rows_w_edge 0.63, cat.te 0.63: 19EF1A s1_h_tw 0.069379 → 0.070185, w1_tw
  5.848e−05 → 5.991e−05; C79CD0 0.022991 → 0.023711, 1.61868e−05 → 1.80463e−05); реестр 74 / calib_rev afff23ab /
  usable 61 (44 free + 17 mono harm), cat mono старых result {mode, N, tw 1.0, te 0.0}; `egm.fea --check` ok;
  `fea_inp --check` — те же 5 K-free ΣMz.
- **Дальше:** З — пересчёт check/result по .frd (30 mono): 30/30 ok, res_max_minor ≤ 0.02, C_w1 0.97…1.06,
  m = 4 1.00…1.015 → реестр; SA — карта ID при ring_twist = 1, ring_tw_edge = 0.63 (Д-172), sweep, пометка
  «s1 консервативно»; З — решение; fea_apply.
""")
    add("\n## 1. Состояние git\n\n```\n" + git("log", "--oneline", "-10") + "```\n")
    add("\n## 1.1 Диффстат " + a.base + "..HEAD\n\n```\n" + git("diff", "--stat", f"{a.base}..HEAD") + "```\n")
    add("\n## 1.2 Дифф кода " + a.base + "..HEAD (egm, tools, fea/run_queue.py)\n\n```diff\n"
        + git("diff", f"{a.base}..HEAD", "--", "egm/fea.py", "egm/ptk.py", "egm/ptk_force.py",
              "tools", "fea/run_queue.py") + "\n```\n")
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
## 11. Вопросы к М — rev22.3 (Д-263 применён: te = 0.63 в эталоне, малая пара — невязка; пересчёт check по .frd — у З)

1. **Остаток после поправки.** C/(1+ΔC) = 1.0069…1.0174 (mean 1.0093, sd 0.0020): оставить в C_w1 (per-run,
   как есть) или вычесть как систематическую поправку эталона (тогда C ≈ 1.000 ± 0.5 %)? Сдвиг — поперечный
   (t/Rc), с шагом не связан.
2. **Порядок после пересчёта.** После fea_rows / fea_result на .frd (cat.te 0.63, tw 1.0): реестр usable 74 =
   44 + 30; ключ калькулятора (ring_twist 0.0 → cat.te 0.0) → ST_EXT. Подтвердить: карта ID при ring_twist = 1,
   ring_tw_edge = 0.63 (Д-172) → D, M_w, M, ID; у кого хэш/ID изменился — sweep и новые деки; у кого нет —
   прогон переносится (ST_OK по хэшу, cat te 0.63 = калькулятор)?
3. **Малая пара — невязка.** После пересчёта у 13 (ряд 1, m = 3) ожидаем res 1.1…2.0 % ≤ 2 %. Если у строки
   res > 0.02 — разбирать строку? Порог отбора 1 % (Д-257) не меняем — m = 3 у 19EF1A (0.83 %) по-прежнему не
   считается?
4. **Метка «s1 консервативно».** Строки, где M ограничен по прочности (M_s): добавить в метку «s1 консервативно
   (МКЭ ≤ эталон, 30/30)» — достаточно текста в mark/why или отдельное поле fea-метки? fea_apply — C.w1 всем
   mono-строкам (fea_c_dead 0.02; часть C ≈ 1.00…1.04 → мёртвая зона), s1 не трогаем?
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
