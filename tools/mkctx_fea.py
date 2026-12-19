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
    add(f"""# {name} — профиль «fea»: код МКЭ-сверки (CP-144, Д-254…Д-258)

Дата: {a.date}. База диффа: **{a.base}** (main после PR rev21.8), голова: **{head}** (ветка {git("branch", "--show-current").strip()}).
Профиль: {", ".join(PROFILE["full"])};
выдержки `egm/ptk_force.py` ({", ".join(PROFILE["funcs"]["egm/ptk_force.py"])});
прогон {PROFILE["run"]}; `fea/registry.yaml`; Д-249…; шаг 7 CP-139; строки конфигов {", ".join(PROFILE["cfg_ids"])}.
Модули (Д-255): `tools/fea_rows.py` — НОВЫЙ модуль МОНОЛИТА (K-mono, объёмная оболочка C3D20R);
`tools/fea_parse.py` — СТАРЫЙ модуль СБОРНОГО ВЕНЦА НА БОЛТАХ (K-free / K-pack, кольцо B32).
Не входит: {"; ".join(PROFILE["exclude"])}.
""")
    add("""
## 0. Прогон K-mono pin выполнен (rev21.8 → main, PR #115): результаты, поле m = 2, вопросы

З прогнал 30 pin-дек K-mono (bc = pin, Д-257; 30 прежних clamp-прогонов — в fea/archive/).
Все 30 — ccx ok (1 инкремент, «Job finished»). Очередь: pending 0, done 74, skip 2, failed 0.
Реестр пересобран: calib_rev d55aa3cf (usable — только 44 free; 30 mono usable: false,
why «mono: ГУ pin (Д-257), паритет не пройден: C вне [0.7, 1.4] — не калибровать (Д-258)»).
SPEC-10 / ptk_configs: M_ov у 30 mono-строк — [н/п], fea_apply: false.

19EF1A (M_ov-1, bc pin):
- job.out: 14400 узлов, 2560 эл. C3D20R, 43157 уравнений; 20 SPC (u_θ на 0/90/180/270° — 4 зуба
  × 5 узлов по толщине); 24 MPC / 275 термов (20 *EQUATION — зубья 45/135/225/315° по 2 терма
  + 3 многоузловых *EQUATION по 78 термов по u_z на окружности z = 0); 4424 CLOAD.
- job.dat: RF по NTOOTH (totals): fx −3.33e−12, fy −1.39e−12, fz −4.67e−13 → 0 ✓.
- check.yaml: ok false; C_w1 = 0.5714 (w_max_fe 5.9138e−05 / w_max_ref 1.0350e−04);
  ratio m = 2: 0.2586 / 0.5005 / 0.5211 / 0.5535 (вне [0.7; 1.4]); m = 4: 1.0143 / 1.0028 /
  1.0028 / 1.0143 (ok); s1_info fe 0.06463 / s1_h 0.10329 = 0.6257.
- По всем 30 прогонам: m = 4 — 30/30 ok, 1.000…1.020 (медиана 1.006/1.008);
  m = 2 — 30/30 вне: ratio 0.156…0.614 (медианы 0.261 / 0.347 / 0.357 / 0.368);
  C_w1 0.184…0.626 (медиана 0.384; clamp было 0.049…0.327, медиана 0.114);
  s1_info ratio 0.228…0.626.
- Поле 19EF1A (job.frd, 80 узлов окружности, срединная поверхность r = Rc; tools/fea_pin_diag.py):
  a2(z) = −4.93e−6 + 6.42e−7·z (maxres 1.0e−6) — ноль при z ≈ 7.7 мм, наклон 0.607 эталона
  (1.058e−6/мм); на торце z = 0 w ≠ 0: a2(0) = −4.90e−6, b2 = −0.22e−6; на зубьях
  w(0) = −5.3e−6 (θ = 0°) и +6.3e−6 (θ = 45°); u_θ на зубьях = 0 (1.7e−21);
  u_z(z = 0): m0 −9e−13, m1 4.8e−12, m2 = −1.205e−5, −1.81e−6 (97 % требования −(k·Rc/4));
  m = 4: a4 = −3.81e−6 (z = 0 и 105), −3.88e−6 (z = 13.5) — постоянен по z.
- Эталон m = 2 (ring_rows): nt = 8 — 1.429e−5…9.785e−5 (ноль z = 0, наклон 1.058e−6/мм);
  nt = 0 (свободно) — −1.665e−4, −5.546e−5, +5.546e−5, +1.665e−4 (ноль z = 52.5,
  наклон 4.27e−6/мм). МКЭ — ни то ни другое: шарнир со сдвинутым нулём (z ≈ 7.7) и наклоном 0.61.

Вывод: патч Д-257 сработал (u_z свободен, жёсткие m = 0/1 сняты точно), но прогноз М (m = 2
0.9…1.1; C_w1 ≈ 1.0 ± 5 %) не подтвердился — сдвиг ×3.4, а не ×5; 3D-модель ~1.6× жёстче
эталона по m = 2. Вопросы — §11.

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
## 11. Вопросы к М — rev21.9 (ответ на Д-257: прогон pin, 30 позиций)

1. **m = 2: гипотеза Д-257 не подтвердилась.** pin сдвинул m = 2 с 0.18…0.23 (19EF1A) до
   0.26…0.55; по 30 прогонам C_w1 0.049…0.327 → 0.184…0.626 (медиана 0.384); прогноз был
   0.9…1.1. Поле 19EF1A: профиль m = 2 по z линеен, ноль при z ≈ 7.7 мм (не 0), наклон 0.607
   эталона; на торце w ≠ 0: a2(0) = −4.90e−6 cos2θ (на зубьях −5.3e−6 / +6.3e−6); u_θ на
   зубьях = 0; u_z(z = 0) = −1.205e−5 = 97 % требования −(k·Rc/4); жёсткие m = 0/1 у u_z
   ~1e−12; m = 4 — 30/30 1.000…1.020 и по z постоянен.
   Чем объяснить 0.61 и сдвиг нуля на 7.7 мм: (а) ГУ — u_θ = 0 в 8 радиальных линиях (5 узлов
   по толщине) не есть шарнир-линия w(0) ≡ 0 (между зубьями w(0) ≠ 0); (б) жёсткость 3D-оболочки
   по m = 2 выше полубезмембранной теории (EI_m = t·Rc²/m⁴) при t/Rc = 0.124 — m = 4 член
   EI_m·w'''' не нагружает и теорию не проверяет; (в) что ещё?
2. **Чем ставить паритет в 3D?** Вариант деки «шарнир-линия»: u_r = 0 на окружности z = 0
   (все 80 узлов срединной поверхности) при тех же u_θ = 0 на зубьях — проверить, даёт ли это
   m = 2 ≈ 1.0 (тогда разница только в ГУ). Или u_r = 0 на трёх радиальных узлах? Слово до
   прогона З.
3. **Если 3D верна, а эталон m = 2 — нет:** что менять в mono_infl / rows_w для m = 2 (EI_m,
   km, граничное условие) и какой C_w1 брать в приёмку?
4. **Порог/приёмка:** по правилу Д-257 `ok` = m = 2 (m = 4 проходит у всех 30, m = 2 — ни у
   кого); C.s1 не вводим (s1_info/s1_h = 0.228…0.626). Оставить ok = false у всех 30 до ответа?
5. **OQ-79 (осевое закрепление торца A):** нужна ли справочная clamp-дека 19EF1A (запас) и
   что записать в OQ-79 для З?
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
