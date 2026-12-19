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
    add(f"""# {name} — профиль «fea»: код МКЭ-сверки (CP-144, Д-254…Д-260)

Дата: {a.date}. База диффа: **{a.base}** (main после PR rev21.9), голова: **{head}** (ветка {git("branch", "--show-current").strip()}).
Профиль: {", ".join(PROFILE["full"])};
выдержки `egm/ptk_force.py` ({", ".join(PROFILE["funcs"]["egm/ptk_force.py"])});
прогон {PROFILE["run"]}; `fea/registry.yaml`; Д-249…; шаг 7 CP-139; строки конфигов {", ".join(PROFILE["cfg_ids"])}.
Модули (Д-255): `tools/fea_rows.py` — НОВЫЙ модуль МОНОЛИТА (K-mono, объёмная оболочка C3D20R);
`tools/fea_parse.py` — СТАРЫЙ модуль СБОРНОГО ВЕНЦА НА БОЛТАХ (K-free / K-pack, кольцо B32).
Не входит: {"; ".join(PROFILE["exclude"])}.
""")
    add("""
## 0. Прогон K-mono harm выполнен (rev21.9 → main, PR #116): 19EF1A — паритет пройден

З прогнал деку harm 19EF1A (1 дека из 30; остальные 29 mono-дек пересобраны как harm, заявки pending).
Результат в репо (a509735), .frd — в AI Drive /PTK-010-R8X21-MT8-19EF1A/M_ov-1.
- job.out: 14400 узлов, 2560 эл. C3D20R, 43141 уравнение; 39 *EQUATION (20 зубьев · 2 терма +
  3 осевых · 78 термов + 16 гармонических · 120/122 терма), 21 строка *BOUNDARY; 4424 CLOAD;
  1 инкремент, «Job finished». job.dat RF NTOOTH (totals): fx −4.466e−02, fy +4.788e−01,
  fz −3.2e−13 (в pin было ~1e−12) — вопрос 1 в §11.
- check.yaml (bc harm): ok TRUE; C_w1 = 1.0376 (w_max_fe 6.0829e−05 / w_max_ref 5.8622e−05);
  ratio m = 2: 0.9092 / 1.0059 / 0.9972 / 1.0390 (все ok); m = 4: 1.0087 / 1.0089 / 1.0089 /
  1.0087 (ok); s1_info fe 0.06574 / s1_h 0.10329 = 0.6364.
- Поле 19EF1A harm (job.frd, 80 узлов окружности r = Rc; tools/fea_pin_diag.py):
  a2(z) = −1.32e−6 + 6.18e−7·z (maxres 1.3e−6); a2(0) = −4.7e−13 ≈ 0 ✓;
  наклон 6.18e−7/мм против эталона с кручением 5.88e−7/мм (ряды 7.84e−6 … 5.37e−5) — 1.05;
  ноль z = 2.1 мм; на зубьях w(0): 0/90/180/270° −0.4…−0.8e−6, 45/135/225/315° +7.2e−6;
  u_z(z = 0): m0 −2.4e−12, m1 −7.3e−12, m2 = −1.193e−5, −1.805e−6 (96 % −(k·Rc/4)).
- result.yaml: accepted, C = {w1: 1.037649}, bc harm; реестр: calib_rev c052c732 (usable 45 =
  44 free + 19EF1A mono harm); 29 mono pin — usable false, why «pin точечный — справочно
  (Д-259)»; fea_apply: false.
- Сверка: check.yaml воспроизведён по AI Drive job.frd (расхождения got — последний бит ~1e−16);
  deck_sha 8ad8d053 — job.inp из AI Drive (CRLF) = репо-дека по содержанию.
- Проверка без ccx (check-tw: pin job.frd + эталон с кручением): 0.47 / 0.91 / 0.95 / 1.01 —
  подтвердилась прогоном harm (0.91 / 1.01 / 1.00 / 1.04).
- Приёмка Д-259 ✓: ряды 2–4 m = 2 ∈ 0.9…1.15; m = 4 ∈ 1.00…1.02; C_w1 ∈ 1.0…1.1; ряд 1 0.909.

Читать по порядку: §11 (вопросы) → §7.4 check.yaml 19EF1A → §2 build_mono / fea_rows.py /
fea_pin_diag.py → §3 ring_rows / mono_infl.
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
## 11. Вопросы к М — rev22.0 (ответ на Д-259: прогон 19EF1A harm — паритет пройден)

1. **RF NTOOTH не ноль.** pin: fx −3.3e−12, fy −1.4e−12; harm: fx −4.466e−02, fy +4.788e−01 Н,
   fz −3.2e−13. Σ CLOAD = 0 ровно (4424 сил, Σ|F| = 195.9 Н, max 0.95 Н). Причина: 16
   гармонических *EQUATION выражены через независимые степени зубьев (столбцы зубьев
   подставлены), поэтому MPC-усилие приходит и на узлы NTOOTH. Это ожидаемо и допустимо?
   Чем заменить проверку «RF NTOOTH ≈ 0» в RUN.md/report для harm; нужно ли добавить
   *NODE PRINT для другой NSET (например все узлы окружности z = 0 срединной поверхности),
   чтобы сумма RF по всем закреплённым степеням была видна в job.dat?
2. **Поле harm:** a2(0) = −4.7e−13 (ноль на торце ✓); наклон 6.18e−7/мм против 5.88e−7/мм у
   эталона с кручением (1.05); интерцепт −1.32e−6 (ноль z = 2.1 мм, 2.4 % ряда 4); на зубьях
   45° w(0) = +7.2e−6. Ряд 1 = 0.909 (в допуске ≥ 0.7, ниже прогноза 1.0). Это остаточная
   точечная податливость зубьев? Приёмку считаем пройденной и гоним 29 дек harm, или
   подправить эталон у торца (h_max, ширина полосы ряда 1)?
3. **s1_info после harm:** 0.06574 / 0.10329 = 0.6364 (было 0.6257) — кручение в s1_h не
   учтено (Вы предупреждали). Вводить C.s1 или оставить s1_info справочно до 30/30?
4. **После 30/30 ok:** включать ring_twist = 1 в калькуляторе (ring_ov → mono_infl с T_m)? M_w
   mono вырастет ×1.3…1.8 по m = 2, через ring_fit сдвинет D и ID (карта по Д-172). Порядок:
   30/30 → реестр (usable mono harm) → решение З о ring_twist → карта ID? Что с fea_apply и
   калибровкой (сейчас единственная usable mono-точка — 19EF1A, calib_rev c052c732)?
5. **OQ-79** — запись для З принята (clamp-деку не делаем). Подтвердить: после 30/30 harm
   закрываем паритет mono и переходим к ring_twist и карте ID.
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
