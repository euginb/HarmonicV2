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
    ap.add_argument("--label", default="rev22.2")
    ap.add_argument("--print-profile", action="store_true")
    a = ap.parse_args()
    if a.print_profile:
        print(json.dumps(PROFILE, ensure_ascii=False, indent=1))
        return 0
    head = git("rev-parse", "--short", "HEAD").strip()
    out = []
    add = out.append
    name = Path(a.out).stem
    add(f"""# {name} — профиль «fea»: код МКЭ-сверки (CP-144, Д-254…Д-262)

Дата: {a.date}. База диффа: **{a.base}** (main после PR rev22.1, 087057e), голова: **{head}** (ветка {git("branch", "--show-current").strip()}).
Профиль: {", ".join(PROFILE["full"])};
выдержки `egm/ptk_force.py` ({", ".join(PROFILE["funcs"]["egm/ptk_force.py"])});
прогон {PROFILE["run"]}; `fea/registry.yaml`; Д-249…; шаг 7 CP-139; строки конфигов {", ".join(PROFILE["cfg_ids"])}.
Модули (Д-255): `tools/fea_rows.py` — НОВЫЙ модуль МОНОЛИТА (K-mono, объёмная оболочка C3D20R);
`tools/fea_parse.py` — СТАРЫЙ модуль СБОРНОГО ВЕНЦА НА БОЛТАХ (K-free / K-pack, кольцо B32).
Не входит: {"; ".join(PROFILE["exclude"])}.
""")
    add("""
## 0. Прогон K-mono harm 30/30 (Д-262): 17 ok, 13 отказов — только ряд 1 m = 3; C_w1 1.031…1.142; C.s1 не вводим

Коммит пользователя 395b662 «Результаты прогона МКЭ и перерасчета»; PR #118 (rev22.1 → main) слит (087057e).
- **Прогон:** 29 mono-дек harm (run 3, NSET NSUP) + 19EF1A — все ok; реестр 74, calib_rev afff23ab, usable 61
  (44 free + 17 mono harm); 30 mono pin — unusable, справочно; `egm.fea --check` ok.
- **check.yaml:** ok 17, fail 13; все 13 — единственная пара (ряд 1, m = 3), ratio 0.125…0.656 (D17A6B 0.125,
  017FB9 0.257, 01859D 0.373, A631DB 0.378, 41FA20 0.448, 7335E9 0.459, EEC489 0.476, 4E5345 0.513,
  462BCF 0.566, 0BD6F9 0.592, 3D594A 0.600, 8EEE22 0.653, 018401 0.656). Амплитуда m = 3 = 1.3…2.3 % max
  (порог 1 % Д-257 проходит); ряды 2–4 m = 3 0.749…1.202. У 19EF1A m = 3 не считается (0.8 % < 1 %) → ok.
- **m = 2:** 0.864…1.165 (120 значений); ряды 2–4 0.985…1.165; вне слоя (z0 > 1.5/λ, 59) 0.985…1.163 —
  окно 0.9…1.15 нарушает только C79CD0 ряд 4 = 1.163 (D3B466 1.141 — в окне); внутри слоя ≥ 0.7 ✓.
- **m = 4:** 1.005…1.011. **C_w1:** 1.0312…1.1420, med 1.0605; 27/30 ≤ 1.10; > 1.10: D5277B 1.0986,
  D3B466 1.1250, C79CD0 1.1420 — короткие шаги (шаг рядов 11…12 мм).
- **s1:** ratio_tw 0.511…0.948, med 0.673, ≥ 0.7 у 7/30 → условие Д-261 не выполнено → C.s1 не вводим;
  s1_h_tw — эталон (консервативен 1.05…1.95 раза).
- **Слой:** 1/λ 20…25 мм; z0/λ ряд 1 0.09…0.22, ряд 2 0.58…1.64, ряд 3 1.07…3.06, ряд 4 1.56…4.48.
- Код rev22.2 не менялся (только спеки Д-262/план и mkctx). Читать: §11 → §9 (Д-262) → §8 (реестр) → §1.2.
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
## 11. Вопросы к М — rev22.2 (прогон K-mono harm 30/30 измерен: 17 ok, 13 fail)

1. **Критерий для (ряд 1, m = 3).** Все 13 отказов — эта пара: ratio 0.125…0.656 при амплитуде m = 3 =
   1.3…2.3 % max (ряды 2–4 m = 3: 0.749…1.202). Предлагаем: окно ряда (0.7…1.4 Д-185, по слоям 0.9…1.15 /
   ≥ 0.7) — только для гармоник с амплитудой ≥ 5 % max (m = 2, 4); для мелких — абсолютная невязка
   |got − ref| ≤ 0.05·max|ref|. Так считать ok? (тогда 30/30 ok после пересчёта check) Или мелкие
   гармоники вне критерия ряда 1, или у m = 3 другая природа в ряду 1?
2. **Короткие шаги.** C_w1 1.099 / 1.125 / 1.142 (D5277B, D3B466, C79CD0; шаг рядов 11…12 мм) — 3 строки
   > 1.10; у C79CD0 ряд 4 (z0 = 1.56·λ) m = 2 = 1.163 — вне окна 0.9…1.15. Это допускается (C_w1 учитывает)
   или на коротких шагах нужна доп. поправка (ширина шага / зуб)? Порог приёмки C_w1 1.0…1.1 оставляем?
3. **C.s1 закрыт?** ratio_tw 0.511…0.948, med 0.673, ≥ 0.7 у 7/30 → условие Д-261 (30/30 ∈ [0.7; 1.4],
   разброс ≤ ±10 %) не выполнено → C.s1 не вводим, s1_h_tw — эталон (консервативен 1.05…1.95 раза).
   Подтвердить, что s1 закрываем без C.s1 (или ждать C_s > 1 на других N / формах)?
4. **После ring_twist = 1.** ring_fit при tw = 1 уменьшит D → изменятся t/Rc, хэши, возможно ID → МКЭ
   прогоны stale. Перепрогон 30 mono дек обязателен (новые hash, NSUP-деки заново) или C_w1 (1.03…1.14)
   переносится на новую геометрию как поправка? Порядок: карта ID tw 0→1 (Д-172) → решение З →
   fea_apply C.w1 (fea_c_dead 0.02 → M_w −3…12 %). Подтвердить.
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
