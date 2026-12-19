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
             "tools/fea_rows.py", "tools/fea_parse.py"],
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
    add(f"""# {name} — профиль «fea»: код МКЭ-сверки (CP-144, Д-254/Д-255)

Дата: {a.date}. База диффа: **{a.base}** (main после PR rev21.6), голова: **{head}** (ветка {git("branch", "--show-current").strip()}).
Профиль: {", ".join(PROFILE["full"])};
выдержки `egm/ptk_force.py` ({", ".join(PROFILE["funcs"]["egm/ptk_force.py"])});
прогон {PROFILE["run"]}; `fea/registry.yaml`; Д-249…; шаг 7 CP-139; строки конфигов {", ".join(PROFILE["cfg_ids"])}.
Модули (Д-255): `tools/fea_rows.py` — НОВЫЙ модуль МОНОЛИТА (K-mono, объёмная оболочка C3D20R);
`tools/fea_parse.py` — СТАРЫЙ модуль СБОРНОГО ВЕНЦА НА БОЛТАХ (K-free / K-pack, кольцо B32).
Не входит: {"; ".join(PROFILE["exclude"])}.
""")
    add("""
## 0. Что сделано по патчу М Д-255 (rev21.7) и что просим проверить

Патч Д-255 применён (прямой коммит в rev21.7; подробно — Д-255 в выжимке и в диффе ниже):
- Граница модулей: СТАРЫЙ `tools/fea_parse.py` — только СБОРНЫЙ ВЕНЕЦ НА БОЛТАХ (K-free / K-pack,
  кольцо B32); НОВЫЙ `tools/fea_rows.py` — МОНОЛИТ (K-mono, объёмная оболочка C3D20R). Выбор —
  `tools/fea_run_one.py` по `"case": "K-mono"` в шапке деки; комментарии — в шапках обоих модулей.
- `tools/fea_inp.py`: `build_mono(load, nr=2, hz=4.0)` (C3D20R; полосы рядов из rows_w; зубья N на
  z = 0: u_θ = 0 через *EQUATION, u_z = 0; ν = 0; *NODE FILE U + *EL FILE S); `Deck.eqs` → *EQUATION;
  `check()` / `report()` / `self_test` — ветки K-mono. Правки SA к патчу: зубья без дублей узлов;
  число узлов C3D20 — n_el·[(nz+1)(3nr+2) + nz(nr+1)] (в сетке нет узлов (odd j, odd i)); для
  K-mono в `check()` — равновесие ΣFx/ΣFy/ΣMz.
- `tools/fea_decks.py`: mode = mono → build_mono; нереализуемые строки (Д-250) — skip; `--all --force`:
  все mono-деки пересобраны (объёмные C3D20R; старые плоские кольца B32 заменены).
- `tools/fea_result.py`: mono + basis rows (check.yaml от fea_rows) → results.w1 = max|w| МКЭ,
  formula.w1 = max|w| эталон, C = got/ref, `partial` не ставится, `s1_info` в result.yaml; старая
  ветка c_mono (basis section, B32) — partial: true.
- `egm/fea.py`: `build_registry`: `partial` по умолчанию False; ST_PART/GLOSS — «паритет кольца
  (старая дека B32), mono не проверен». Реестр пересобран, `calib_rev` = d55aa3cf (44 usable,
  27 partial) — не изменился.
- Очередь: 27 mono-заявок (done на старых B32-деках) возвращены в pending (run → run_prev, note
  Д-255); `run_queue.py --list`: pending 30 (27 mono + 3 u = 63), done 44, skip 2.
- Self-tests: `fea_inp` (сборка K-mono), `fea_rows` (синтетический .frd: u_r = cos 4θ → C_w1 = 1),
  `egm.fea` (partial по умолчанию False; mono basis rows → usable) — OK.

Просим проверить/подсказать (вопросы в §11):
1. Первый прогон 19EF1A на новой K-mono-деке: ждём RF в NTOOTH по x, y ≈ 0; C рядов 2–4 в 0.9…1.1;
   ряд 1 — выше 1.4 (гипотеза z_h, OQ-51)? Что смотреть в job.dat/job.frd первым.
2. `s1_info` после первого прогона: вводить `C.s1` или нет (местный член 2πF/(12n) в formula.s1).
3. Урезанные места патча: note «не пройдены шаги: …» у free-прогонов (m6-radial 19EF1A 0.9895);
   `report()` K-mono; self_test — достаточно так?
4. Сетка/зубья: формула числа узлов; дубли зубьев убраны; при θ = 0/90° — *BOUNDARY одной степенью.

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
    add(f"\n### 7.2 `fea/{run}/result.yaml` (старая B32-дека до Д-255; новая K-mono-дека ждёт прогона)\n\n```yaml\n"
        + read(f"fea/{run}/result.yaml") + "```\n")
    add(f"\n### 7.3 `fea/{run}/job.inp` — шапка (до первого *STEP/*NODE)\n\n```\n"
        + head_until_step(read(f"fea/{run}/job.inp")) + "\n```\n")
    chk = yaml.safe_load(read(f"fea/{run}/check.yaml")) or {}
    add(f"\n### 7.4 `fea/{run}/check.yaml` — compare и шаг load (harm, w_rad, w_abs_max)\n\n```yaml\n"
        + yaml.safe_dump({"compare": chk.get("compare"),
                          "load_step": {k: v for k, v in (chk.get("steps") or [{}])[0].items()
                                        if k in ("name", "w_abs_max", "w_rad", "harm")}},
                         allow_unicode=True, sort_keys=False) + "```\n")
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
## 11. Вопросы к М — что просим проверить/подсказать

1. **Первый прогон K-mono (19EF1A):** ждём RF в NTOOTH по x, y ≈ 0 (ряды уравновешены сами), C по
   рядам 2–4 в 0.9…1.1, ряд 1 — выше 1.4 (податливость зубьев, OQ-51)? Если ccx даст отрицательный
   якобиан — менять местами θ и r в f()?
2. **s1_info:** вводить ли `C.s1` в `apply_ring` после первого прогона и по какому отношению
   (fe / formula)?
3. **Урезано в патче SA:** note «не пройдены шаги: …» у free-прогонов (`fea_result` смотрит только
   шаг load; у 19EF1A m6-radial 0.9895 не прошла); `report()` для RUN.md K-mono; self_test для
   build_mono и fea_rows (добавлен синтетический .frd). Достаточно так?
4. **Сетка/зубья:** число узлов n_el·[(nz+1)(3nr+2)+nz(nr+1)]; дубли зубьев убраны; при θ = 0/90°
   ограничение одной степенью через *BOUNDARY — ок?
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
