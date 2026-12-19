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
    ap.add_argument("--date", default="2026-12-19")
    ap.add_argument("--label", default="rev21.7")
    ap.add_argument("--print-profile", action="store_true")
    a = ap.parse_args()
    if a.print_profile:
        print(json.dumps(PROFILE, ensure_ascii=False, indent=1))
        return 0
    head = git("rev-parse", "--short", "HEAD").strip()
    out = []
    add = out.append
    name = Path(a.out).stem
    add(f"""# {name} — профиль «fea»: код МКЭ-сверки (CP-144, Д-254…Д-261)

Дата: {a.date}. База диффа: **{a.base}** (main после PR rev22.0, 6cd848b), голова: **{head}** (ветка {git("branch", "--show-current").strip()}).
Профиль: {", ".join(PROFILE["full"])};
выдержки `egm/ptk_force.py` ({", ".join(PROFILE["funcs"]["egm/ptk_force.py"])});
прогон {PROFILE["run"]}; `fea/registry.yaml`; Д-249…; шаг 7 CP-139; строки конфигов {", ".join(PROFILE["cfg_ids"])}.
Модули (Д-255): `tools/fea_rows.py` — НОВЫЙ модуль МОНОЛИТА (K-mono, объёмная оболочка C3D20R);
`tools/fea_parse.py` — СТАРЫЙ модуль СБОРНОГО ВЕНЦА НА БОЛТАХ (K-free / K-pack, кольцо B32).
Не входит: {"; ".join(PROFILE["exclude"])}.
""")
    add("""
## 0. 19EF1A harm принят (Д-260); Д-261 — C mono относительно tw эталона, NSUP, s1_h_tw

Ответ М rev22.1 (Д-261) на вопросы rev22.0. Код Д-261 — коммит rev22.1 (см. §1.2), PR #117 (rev22.0 → main) слит (6cd848b).
- **Ответы М:** (1) RF NTOOTH ≠ 0 ожидаемо: 0.48 Н = 0.24 % Σ|F| (195.9 Н); проверка — NSET `NSUP` =
  зубья ∪ все узлы срединной окружности z = 0 (нагрузка туда не попадает, z0 > 0); приёмка
  |ΣRF_NSUP| ≤ 1e−6·Σ|F|; RF NTOOTH — справочно. (2) Ряд 1 = 0.909 — краевой эффект моментной
  теории: 1/λ = √(Rc·t)/3^¼ ≈ 20.6 мм (19EF1A: Rc·t = 77.225·9.55); полоса ряда 1 (3…24 мм) в слое,
  ряд 2 (29…50) уже вне; w(0) на зубьях = m = 4, 8, 12 и m = 0 (полуразность 3.9e−6 ≈ a4 = 3.83e−6);
  C_w1 определяется рядом 4 → на калькулятор не влияет. Критерий: Д-185 [0.7; 1.4]; диагностически
  ряды с z0 > 1.5/λ — 0.9…1.15; внутри слоя — ≥ 0.7. (3) C.s1 не вводить: сравнивать fe с
  `s1_h_tw` (ring_unit tw = 1, nu = 0) — без ccx; C.s1 только если 30/30 ratio_tw ∈ [0.7; 1.4] и
  разброс ≤ ±10 %. (4) ring_twist = 1 — проверенная модель (tw = 0 консервативен в 1.3…1.8 раза по
  m = 2); порядок: патч → 29 дек → 30/30 → реестр → карта ID tw 0→1 → решение З → fea_apply.
  (5) после 30/30 паритет mono закрыт; OQ-51 закрыт для M_ov mono; OQ-79 открыт; s1 открыт.
- **Ошибка смысла C (найдена М):** C.w1 = 1.0376 — относительно эталона с кручением (tw = 1), а
  калькулятор считает tw = 0 (податливее ~1.7×; относительно tw = 0 C ≈ 0.59). ring_key разницы не
  видел → у 19EF1A стояло [✓w] при tw = 0. Д-261: `tw` входит в cat mono-ключа (хэш не меняется);
  `s1_h` тоже при tw = 0 → в formula добавлен `s1_h_tw` (19EF1A: 0.103292 → 0.069379, w1_tw 5.848e−05).
- **Патч Д-261:** `egm/fea.py` — `ring_key(..., tw)`, `build_registry` (tw из bc у старых mono),
  `status` (та же геометрия/хэш, другая категория → ST_EXT), `ring_load` (ut = ring_unit tw_f, nu 0),
  `_ring_formula` → s1_h_tw, w1_tw; `tools/fea_inp.py` — NSET NSUP (зубья + окружность z = 0),
  *NODE PRINT NSUP RF TOTALS=YES, meta nsup, check/report/self_test; `tools/fea_rows.py` — s1_info
  formula_tw, ratio_tw; `tools/fea_result.py` — ratio_tw, tw: 1.0; `tools/fea_pin_diag.py` — max_res_z25.
- **Приёмка патча:** хэши 30 mono те же (19EF1A 5d541dabc8), formula w1/s1/s1_h те же (calc бит в бит);
  19EF1A в реестре cat {mode mono, N 8, tw 1.0}, usable; ключ калькулятора tw 0.0 → «экстраполяция»
  [⚠]; реестр 74, calib_rev c052c732 (usable 45); egm.fea --check ok; fea_inp --check — только 5
  предсуществующих K-free ΣMz.
- **19EF1A после Д-261:** load.yaml переэкспортирован; check.yaml пересчитан по прежнему job.frd
  (C_w1 1.0376, ok True); result.yaml: C 1.037649, tw 1.0, s1_info ratio 0.6364, ratio_tw 0.9475;
  дека не тронута (deck_sha 8ad8d053). pin_diag harm: maxres 1.32e−6, max_res_z25 = %.3e.
- **29 дек** пересобраны (run 3): NSET NSUP (D17A6B: %d узлов) + *NODE PRINT NSUP; 19EF1A — без изменений.

Читать по порядку: §11 (вопросы) → §1.2 (дифф Д-261) → §7.4 check.yaml 19EF1A → §2 build_mono / fea_rows.py.
""" % (d["max_res_z25"], len(nsup)))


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
## 11. Вопросы к М — rev22.1 (после Д-261: 29 дек run 3 с NSET NSUP готовы к прогону)

1. **Окно приёмки по краевому слою.** 1/λ = √(Rc·t)/3^¼ (ν = 0) — верно для моментной теории при
   линейном по z W? Для коротких шагов (u = 50/63, R3X9) ряд 2 попадает в 1.5/λ: применяем правило
   z0 > 1.5/λ → окно 0.9…1.15, иначе ≥ 0.7 (Д-185)? z0 берём из load.yaml rows_w (z0 = z_c − b/2)?
2. **Карта ID tw 0→1.** Порядок SA: пересчёт `calc` с ring_twist = 1 по 30 mono-строкам (ring_ov →
   mono_infl с T_m; ring_fit подбирает D заново) → сравнение D, M_w, M, ID; строки с изменившимся ID —
   новая запись по Д-172, старый ID → маппинг «было → стало». Подтвердить, что это правильный порядок
   и что fea_apply остаётся false до решения З; оценка, у скольких из 30 mono-строк D уменьшится
   (ожидаемо — у большинства, M_w ×1.3…1.8 по m = 2 → ring_fit подберёт меньший D)?
3. **C.s1 после 30/30.** Если ratio_tw всех 30 в [0.7; 1.4] и разброс ≤ ±10 % — вводить C.s1 =
   {w1, s1} в result.yaml? check_run/QTY допускает s1 для M_ov/1? apply_ring уже берёт C.s1 для
   M_s/s_k — включать его в ту же карту fea_apply или отдельной?
4. **fea_apply после 30/30.** Применять C.w1 ко всем mono-строкам (C ≈ 1.0…1.1, fea_c_dead 0.02 →
   M_w −3…10 %)? M_s пока без C.s1 (C_s = 1)? Подтвердить, что free/pack-строки не затрагиваются
   (их C — прежние 44 free).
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
