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
    add(f"""# {name} — профиль «fea»: код МКЭ-сверки (CP-144, Д-254/Д-255/Д-256)

Дата: {a.date}. База диффа: **{a.base}** (main после PR rev21.7), голова: **{head}** (ветка {git("branch", "--show-current").strip()}).
Профиль: {", ".join(PROFILE["full"])};
выдержки `egm/ptk_force.py` ({", ".join(PROFILE["funcs"]["egm/ptk_force.py"])});
прогон {PROFILE["run"]}; `fea/registry.yaml`; Д-249…; шаг 7 CP-139; строки конфигов {", ".join(PROFILE["cfg_ids"])}.
Модули (Д-255): `tools/fea_rows.py` — НОВЫЙ модуль МОНОЛИТА (K-mono, объёмная оболочка C3D20R);
`tools/fea_parse.py` — СТАРЫЙ модуль СБОРНОГО ВЕНЦА НА БОЛТАХ (K-free / K-pack, кольцо B32).
Не входит: {"; ".join(PROFILE["exclude"])}.
""")
    add("""
## 0. Прогон K-mono выполнен (rev21.7 → main, PR #114): результаты и что просим проверить

З прогнал 30 mono-дек K-mono (C3D20R, tools/fea_rows.py); 44 free-деки — без изменений.
Очередь: pending 0, done 74, skip 2 (Д-250), failed 0. Реестр пересобран (--check ok):
calib_rev = d55aa3cf (44 free usable; 30 mono — usable: false, «C вне [0.7, 1.4] — модель
неверна, не калибровать», partial: false). SPEC-10 / ptk_configs: метка M_ov у 30 строк — [н/п]
(«не проверено»), fea_apply: false.

Итог 19EF1A (M_ov-1, check.yaml basis rows):
- job.out: 14400 узлов, 2560 эл. C3D20R, 43120 уравнений; 60 SPC (40 u_z + 20 u_θ *BOUNDARY),
  20 *EQUATION; 4424 сосредоточенных сил; ccx 2.22 — 1 инкремент, «Job finished», отрицательного
  якобиана нет.
- job.dat: RF по NTOOTH (totals): fx −8.299e−13, fy −3.353e−13, fz −4.799e−13 → 0 ✓.
- check.yaml: ok false; C_w1 = 0.2577 (w_max_fe 2.6675e−05 / w_max_ref 1.0350e−04).
- Отбор приёмки (|ref| ≥ 5 % max = amp_min 4.940e−06) в 19EF1A пропускает ТОЛЬКО m = 2
  (эталон m = 4 амплитудой 3.81e−06 ниже порога — ratio у m = 4 в check.yaml не считается).
  ratio m = 2: row1 −0.004016, row2 0.18261, row3 0.192259, row4 0.225161 — все вне [0.7; 1.4].
- Сырое m = 4 (вне фильтра): got/ref = 1.0154 / 1.0024 / 1.0023 / 1.0138.
- По всем 30 прогонам: C_w1 0.0486…0.3268 (медиана 0.1142), ok false у всех; ratio m = 2:
  row1 −0.038…0.044, row2 0.011…0.249, row3 0.020…0.259, row4 0.025…0.304;
  m = 4 got/ref по 120 парам: медианное отклонение 0.67 %, максимум 2.05 %;
  s1_info ratio 0.131…0.282 (19EF1A: fe 0.05138 / formula 0.18246 = 0.282).
- Нагрузка (*CLOAD): радиальные гармоники m = 0, 4, 8, 12, 16 (кратные 4; m = 2 по всем 16 телам
  гасится фазами 0/90/180/270: 7.63 на ряд × (1, −1, 1, −1) = 0); эталон rows_w m = 2 =
  1.43e−05…9.79e−05 — доминирует (в 25 раз больше m = 4). Проверка ring_rows: при nt = 0 (без pin)
  m = 2 антисимметричен (row1 = −row4, row2 = −row3, ±0.115 безразм.) — весь m = 2 эталона от
  pin «зубья держат m» в mono_infl (N = 8: (2m) % N = 4 ≠ 0 → w = 0 на z = 0).
  МКЭ даёт row1 ≈ 0 (0.02 эталона) и rows 2–4 = 0.18…0.23 эталона при той же фазе.
  Вопросы — §11.

Читать по порядку: §11 (вопросы) → §7.4 check.yaml 19EF1A → §2 fea_rows.py / fea_inp.py build_mono →
§3 ring_rows / mono_infl / _mono_ce.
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
## 11. Вопросы к М — что просим проверить/подсказать

1. **m = 2: эталон (pin) или МКЭ (зубья)?** В rows_w m = 2 доминирует (1.43e−05…9.79e−05 против
   3.81e−06 у m = 4) и целиком сидит на pin в mono_infl (N = 8: (2m) % N ≠ 0 → w = 0 на z = 0):
   при nt = 0 ring_rows даёт антисимметричный m = 2 (±0.115 безразм.). МКЭ-дека: 8 зубьев —
   u_θ = 0 и u_z = 0 в 8 узлах на z = 0, u_r свободен; получилось row1 ≈ 0 (0.02 эталона) и
   rows 2–4 = 0.18…0.23 эталона при той же фазе (все 30 прогонов, C_w1 0.049…0.327). Что верно:
   pin w = 0 (тогда где ошибка 3D-деки — или 3D-условия зубьев так не моделируют pin?) или
   3D-зубья (тогда как считать rows_w m = 2)? Как связаны «(2m) % N ≠ 0 → зубья держат» и
   3D-условия u_θ = 0, u_z = 0?
2. **Порог приёмки** |ref| ≥ 5 % max (amp_min = 0.05·max = 4.94e−06) при таком эталоне отбирает
   только m = 2; m = 4 (сходится на 0.7…2 % по всем 120 парам) в приёмку не попадает — `ok`
   сейчас = только m = 2. Заменить порог на 5 % от max по гармонике (или по ряду)?
3. **s1_info:** fe / formula = 0.131…0.282 (19EF1A 0.05138 / 0.18246 = 0.282) — вводить ли C.s1
   после этого прогона, и с каким определением?
4. **30 mono-результатов:** сейчас все returned / usable: false («C вне [0.7, 1.4] — модель
   неверна, не калибровать»), calib_rev = d55aa3cf (только 44 free), fea_apply: false. Так и
   оставить до вашего ответа по п.1–2?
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
