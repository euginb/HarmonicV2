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
             "tools/fea_decks.py", "tools/fea_result.py", "tools/ptk_xlsx.py", "tools/fea_inp.py"],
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
        if s.startswith("*STEP"):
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
    add(f"""# CTX-cp144m-{a.label}-fea — профиль «fea»: код МКЭ-сверки для патча (CP-144, Д-254)

Дата: {a.date}. База диффа: **{a.base}** (main после PR rev21.6), голова: **{head}** (ветка {git("branch", "--show-current").strip()}).
Профиль: {", ".join(PROFILE["full"])}; выдержки `egm/ptk_force.py` ({", ".join(PROFILE["funcs"]["egm/ptk_force.py"])});
прогон {PROFILE["run"]}; `fea/registry.yaml`; Д-249…; шаг 7 CP-139; строки конфигов {", ".join(PROFILE["cfg_ids"])}.
Не входит (по ревью М rev21.6): {"; ".join(PROFILE["exclude"])}.

## 0. Что сделано по ревью М rev21.6 (Д-254) и что просим патчем

Сделано в rev21.7 (подробно — Д-254 в выжимке и диффе ниже):
- `ring_load`: `phi` округляется до **9 знаков** (было 4) — причина «угол тела 2.857100° мимо узла»
  у u = 63; `fea_inp.node_of`: допуск 1e-6°, сообщение с подсказкой. Три `load.yaml` u = 63
  переэкспортированы, хэши не изменились, деки собраны (pending 3).
- `fea_result` mono: `results.w1` = |got| (МКЭ, compare section), `formula.w1` = |ref| (эталон),
  `C = |got|/|ref|`; `partial: true`. Тавтология «results.w1 = formula.w1 × C» убрана.
- Реестр: у 27 mono-прогонов `usable: false`, `partial: true`, `mode: mono`; `calib_rev` = ревизия
  только free-прогонов (44 usable). Статус `ST_PART` «проверено частично», метки [✓w] (free,
  жёсткость) / [✓m4] (mono). `fea_apply` остаётся false; в `ring_status` мёртвая зона
  `fea_c_dead` = 0.02 (`ptk_input.yaml`).
- Очередь: `fea_queue.sweep()` — stale / skip / pending; 53 stale → `fea/_stale/` (не удалены),
  2 нереализуемые → skip; `run_queue.py --list` показывает pending отдельно, `--purge-stale`.
- `ptk_xlsx`: колонки «МКЭ M» (метка по M_by), «МКЭ M_ov» (метка + статус + run), `calib_rev`
  на листах «Ключевые» и «Всё».

Просим патчем от М (вопросы в §8):
1. `rows_w`-сверка mono: `u_r` усреднять по z в [z0, z1] ряда, гармоники m = 2…6 по рядам
   против `rows_w` из `load.yaml`; приёмка C ∈ [0.7; 1.4] при амплитуде ≥ 5 % max; статус/usable
   после патча (снять `partial`).
2. Постановка `s1`: `*EL PRINT, S` / `*EL FILE, S` — σ_θ на внутренней и наружной поверхностях,
   сверка с `s_k·M` по тем же рядам; поле `C.s1` в result.yaml и `apply_ring`.
3. Подтвердить семантику `results.w1` / `formula.w1` для mono (|got| / |ref|) — или убрать поле.
4. Подтвердить `ST_PART` / [✓w] / [✓m4], исключение mono из `calib_rev`, `[н/п]` у u = 63
   (было [⚠] экстраполяция), `fea_c_dead` = 0.02 при `fea_apply: false`.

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
    add(f"\n### 7.2 `fea/{run}/result.yaml`\n\n```yaml\n" + read(f"fea/{run}/result.yaml") + "```\n")
    add(f"\n### 7.3 `fea/{run}/job.inp` — шапка (до первого *STEP)\n\n```\n"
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
    add(f"\n## 11. Вопросы к М — что просим патчем\n\n"
        f"1. **rows_w-сверка mono (главный патч).** `egm/fea.py:ring_load` уже пишет `rows_w`\n"
        f"   (`[{row, z0, z1, m:[2..6], a:[], b:[]}]`, мм на 1 Н·м) в каждом case mono: `tools/fea_parse.py`\n"
        f"   + `tools/fea_result.py`: усреднить u_r МКЭ по z в [z0, z1] каждого ряда, разложить по\n"
        f"   m = 2…6, сравнить с `rows_w` (эталон) по рядам; C = got/ref при амплитуде ≥ 5 % max,\n"
        f"   приёмка Д-185 (C ∈ [0.7; 1.4]); после патча — снять `partial`, вернуть `usable`.\n"
        f"2. **s1.** Постановка `*EL PRINT, S` (или `*EL FILE, S`): σ_θ на r_in и r_out венца по тем\n"
        f"   же рядам; сверка с `s_k·M`; поле `C.s1`, применение в `apply_ring`.\n"
        f"3. **results.w1 / formula.w1 mono** — подтвердить |got|/|ref| (Д-254) или убрать поле из схемы.\n"
        f"4. **Метки/статусы:** ST_PART, [✓w]/[✓m4], mono вне `calib_rev`, [н/п] у u = 63,\n"
        f"   `fea_c_dead` = 0.02 при `fea_apply: false` — ок или поправить.\n")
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
