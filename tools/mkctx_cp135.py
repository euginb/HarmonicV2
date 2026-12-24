"""Профиль «cp135» сборки контекста для внешней модели (CP-135, Д-181 / Д-251).

    python tools/mkctx_cp135.py --base 7d0f0ae --out /home/user/workspace/rev22.5/CTX-cp135-rev22.5-tooth.md

В контекст идут: tooth_check / teeth / константы / вызов в calc (выдержки egm/ptk.py),
лимиты ring_z_* из specs/ptk_input.yaml, таблица полей tooth_* по 30 строкам ptk_configs,
Д-152 / Д-181 / Д-249…Д-266, план CP-135 (rev18.6, rev21.6, rev22.5), дифф от базы.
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
    "name": "cp135",
    "funcs": {"egm/ptk.py": ["teeth", "tooth_check"]},
    "ptk_excerpt": [r"^\s+ring_z_\w+.*$", r"^\s+TOOTH_\w+.*$", r".*r\.joint\.update\(tooth_check.*$",
                    r".*r\.joint = .*$", r".*tooth_check\(.*$"],
    "decisions_from": "## Д-249",
    "exclude": ["деки / .dat / .frd", "CAD", "bearings.py", "vendor_prices.yaml", "полная ptk_configs (32 строки)",
                "FEA-цепочка (см. CTX-cp144m-…-fea.md)"],
}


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


def main():
    ap = argparse.ArgumentParser(description="CTX-профиль «cp135» (tooth_check)")
    ap.add_argument("--base", required=True, help="база диффа (main после мерджа rev22.4)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", default="2026-12-23")
    a = ap.parse_args()
    head = git("rev-parse", "--short", "HEAD").strip()
    branch = git("branch", "--show-current").strip()
    out, add = [], None
    add = out.append
    name = Path(a.out).stem
    add(f"""# {name} — профиль «cp135»: CP-135 `ptk.tooth_check` (зубья венца .01 и перемычка .07A, Д-181 / Д-251)

Дата: {a.date}. База диффа: **{a.base}** (main после PR #121, rev22.4 → main), голова: **{head}** (ветка {branch}).
Профиль: выдержки `egm/ptk.py` ({", ".join(PROFILE["funcs"]["egm/ptk.py"])}, вызов в calc);
`specs/ptk_input.yaml` (лимиты ring_z_*); таблица полей `joint.tooth_*` по 30 строкам `specs/ptk_configs.yaml`;
Д-152, Д-181, Д-249…; план CP-135 (rev18.6, rev21.6, rev22.5); дифф кода от базы.
Не входит: {"; ".join(PROFILE["exclude"])}.
""")

    # ---------- §0 свежее ----------
    rows = yaml.safe_load(read("specs/ptk_configs.yaml"))
    rows = rows["rows"] if isinstance(rows, dict) and "rows" in rows else rows
    tt = []
    for r in rows:
        j = r.get("joint") or {}
        if "tooth_ok" in j:
            tt.append((j.get("tooth_use") or 0.0, r))
    tt.sort(key=lambda x: -x[0])
    add("\n## 0. CP-135 сейчас: что в коде (Д-251, rev21.6) и что просим отревьювить\n")
    add("""
**Сделано (rev21.6, Д-251):** `egm/ptk.py: tooth_check(joint, M, u, lim, tA=None)` — проверка торцевых зубьев венца
и перемычки крышки `.07A` при моменте строки M по методу Д-181: `M_R = M·(u+1)/u` (Д-152), `K = ring_z_K = 2`;
смятие `σ = K·M_R/(N·r_m·h·Δr) ≤ ring_z_sig` (100 МПа); срез `τ = K·M_R/(N·r_m·b·Δr) ≤ ring_z_tau` (60 МПа);
изгиб `σ_b = 3·F_t·h/(Δr·b²)`, `F_t = M_R/(N·r_m) ≤ ring_z_sig`; конструктивно `b ≥ 1.8·h` (`TOOTH_BH`);
перемычка `.07A` — смятие той же формулой, срез по толщине `tA` (`τ_A = K·M_R/(N·r_m·tA·Δr)`; mono: `tA = z_h + 0.2 + 3.0 = 9.2`).
Поля в `joint` (calc, после `r.M`): `M_R, sig, tau, sig_b, tauA, tA, b_over_h, tooth_use, tooth_by, tooth_ok`;
`tooth_ok = false` → ошибка строки. `self_test` — 7 проверок.
**Открыто (вопрос М с Д-251, без ответа):** перемычка `.07A` (срез по `tA = 9.2`) ограничивает раньше зуба: при `M = M_z`
(смятие 100 МПа) `τ_A = 100·h/tA = 65.2 > 60` → её предел ≈ **0.92·M_z**; в `teeth()["M_z"]` перемычка не входит
(проверка отдельная, запас по строке M 0.74). Включать ли `τ_A` в `M_z` — метод за М.
""")
    if tt:
        lo = tt[-1][0]
        hi = tt[0][0]
        add(f"\n**Факт по 32 строкам (после Д-266, `ptk_configs.yaml` HEAD):** поля `tooth_*` у {len(tt)} строк "
            f"(2 нереализуемые — без пояса зуба); `tooth_ok` true у всех {sum(1 for _, r in tt if (r['joint'] or {}).get('tooth_ok'))}; "
            f"`tooth_use` {lo:.3f}…{hi:.3f} (max `{tt[0][1]['id']}`); ограничивает всегда **срез .07A** "
            f"({sum(1 for _, r in tt if (r['joint'] or {}).get('tooth_by') == 'срез .07A')}/{len(tt)}).\n")
    add("""
**Открытый пункт rev22.5 (план):** SA — σ_θ зоны зубьев венца по CP-135 / Д-251 (следующий кодовый пункт после ответа М
по `tooth_check`), поля в `joint`. В FEA-цепочке σ_θ считается только справочно (s1_info, гармоники m = 2…12, в C не входит).
""")

    # ---------- §1 git ----------
    add("\n## 1. Состояние git\n\n```\n" + git("log", "--oneline", "-8") + "```\n")
    add("\n## 1.1 Диффстат " + a.base + "..HEAD\n\n```\n" + git("diff", "--stat", f"{a.base}..HEAD") + "```\n")
    add("\n## 1.2 Дифф кода " + a.base + "..HEAD (egm/ptk.py, tools/mkctx_cp135.py)\n\n```diff\n"
        + git("diff", f"{a.base}..HEAD", "--", "egm/ptk.py") + "\n```\n")

    # ---------- §2 функции ----------
    for f, names in PROFILE["funcs"].items():
        add(f"\n## 2. Выдержка `{f}`: {', '.join(names)} (HEAD)\n\n```\n" + funcs_of(read(f), names) + "\n```\n")
    ptk = read("egm/ptk.py").splitlines()
    ex = [f"{n+1}: {s}" for n, s in enumerate(ptk) if any(re.match(rx, s) for rx in PROFILE["ptk_excerpt"])]
    add("\n## 2.1 `egm/ptk.py` — выдержка (лимиты ring_z_*, константы TOOTH_*, вызов tooth_check в calc)\n\n```\n"
        + "\n".join(ex) + "\n```\n")

    # ---------- §3 лимиты ----------
    inp = read("specs/ptk_input.yaml").splitlines()
    add("\n## 3. `specs/ptk_input.yaml` — строки ring_z_* / ring_joint / ring_teeth (контекст ±1)\n\n```\n"
        + "\n".join(f"{n+1}: {inp[n]}" for n in range(len(inp))
                    if any(k in inp[n] for k in ("ring_z_", "ring_joint", "ring_teeth", "ring_ov_mode"))) + "\n```\n")

    # ---------- §4 таблица зубьев ----------
    add("\n## 4. Поля `joint.tooth_*` по строкам `specs/ptk_configs.yaml` (30 с поясом зуба)\n")
    add("\n| id | M | M_by | N | r_in | r_out | Δr | r_m | M_z | tooth_use | tooth_by | σ | τ | σ_b | τ_A | tA | b/h | ok |")
    add("\n|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for _, r in tt:
        j = r["joint"]
        add(f"\n| {r['id']} | {r.get('M')} | {r.get('M_by')} | {j.get('N')} | {j.get('r_in')} | {j.get('r_out')} | "
            f"{j.get('dr')} | {j.get('rm')} | {j.get('M_z')} | {j.get('tooth_use')} | {j.get('tooth_by')} | "
            f"{j.get('sig')} | {j.get('tau')} | {j.get('sig_b')} | {j.get('tauA')} | {j.get('tA')} | {j.get('b_over_h')} | {j.get('tooth_ok')} |")
    add("\n")
    skip = [r["id"] for r in rows if not (r.get("joint") or {}).get("tooth_ok")]
    add(f"\nБез пояса зуба (2 строки, Д-250 skip): {', '.join(skip)}.\n")

    # ---------- §5 решения ----------
    dec = read("specs/DECISIONS-CP-136_CP-144.md")
    dl = dec.splitlines()
    add("\n## 5. `specs/DECISIONS-CP-136_CP-144.md` — Д-152, Д-181, Д-251 (контекст), полный текст с Д-249\n")
    for key in ("Д-152", "Д-181", "Д-251"):
        hits = [n for n, s in enumerate(dl) if key in s]
        for n in hits[:3]:
            add(f"\n### {key} — строки {max(0, n-2)+1}…{n+3}\n\n```\n" + "\n".join(dl[max(0, n-2):n+4]) + "\n```\n")
    i = next((n for n, s in enumerate(dl) if s.startswith(PROFILE["decisions_from"])), 0)
    add(f"\n### Полный текст с «{PROFILE['decisions_from']}»\n\n```\n" + "\n".join(dl[i:]) + "\n```\n")

    # ---------- §6 план ----------
    plan = read("specs/CODE_PLAN-CP-136_CP-144.md").splitlines()
    add("\n## 6. План — CP-135\n\n### 6.1 Пункты с «CP-135» в `specs/CODE_PLAN-CP-136_CP-144.md`\n\n```\n"
        + "\n".join(f"{n+1}: {s}" for n, s in enumerate(plan) if "CP-135" in s) + "\n```\n")
    j = next((n for n, s in enumerate(plan) if s.startswith("### rev21.6")), None)
    if j is not None:
        k = next((n for n in range(j + 1, len(plan)) if plan[n].startswith("### ")), len(plan))
        add(f"\n### 6.2 План rev21.6 (Д-251) — строки {j+1}…{k}\n\n```\n" + "\n".join(plan[j:k]) + "\n```\n")
    m = next((n for n, s in enumerate(plan) if s.startswith("### rev22.5")), None)
    if m is not None:
        add(f"\n### 6.3 План rev22.5 — с строки {m+1}\n\n```\n" + "\n".join(plan[m:]) + "\n```\n")

    # ---------- §7 вопросы ----------
    add("""
## 7. Вопросы к М — CP-135 (rev22.5)

1. **Ревью `tooth_check` (Д-251).** Формулы, K = 2, пределы 100 / 60 МПа, σ_b = 3·F_t·h/(Δr·b²), b ≥ 1.8·h,
   `tA = z_h + tooth_ax + tooth_floor = 9.2` (mono), поля `joint` (`M_R, sig, tau, sig_b, tauA, tA, b_over_h, tooth_use,
   tooth_by, tooth_ok`), `tooth_ok = false` → ошибка строки. Замечания? Что-то ещё нужно в `tooth_check`?
2. **Перемычка `.07A` в `M_z`.** Сейчас `teeth()["M_z"]` — только смятие/срез зуба (у A631DB `M_z` 1638.0); `τ_A` — отдельной
   проверкой в `tooth_check`, запас по строке M 0.74, `tooth_by` = «срез .07A» у всех 30 строк (предел перемычки ≈ 0.92·M_z).
   Включать ли `τ_A` в `M_z` (тогда `M_z` упадёт на ≈ 8 %, изменятся `t_hold`, `M_z`-зависимые поля и, возможно, ID / `M`)?
   Или оставить отдельной проверкой, а `M_z` не трогать?
3. **σ_θ зоны зубьев — постановка.** В Д-262 / Д-266 хвосте «σ_θ зубьев — CP-135 / Д-251 — следующий». Что именно
   считаем: (а) формула окружного напряжения у основания зуба (какой момент — изгиб `F_t` или доля `M`?), (б) поле МКЭ
   `s1_info` (σ_θ, m = 2…12 — сейчас справочно, в C не входит), (в) и то и другое с критерием C / запасом?
   Нужны: формула или постановка прогона, предел `[σ]` (тот же `ring_z_sig` 100 МПа или иной), что входит в `joint`,
   что закрывает пункт CP-135 (и как это связано с «s1 закрыт консервативно»).
4. **Вывод в отчёт.** Полей `tooth_*` сейчас нет ни в SPEC-10 (md/xlsx), ни в `reports/checks.md` — только `joint` в
   `ptk_configs.yaml`. Нужна ли колонка «Зуб: запас» / «Зуб: что ограничивает» в SPEC-10 и xlsx, или оставить в `joint`
   до решения по п. 2–3?
5. **Приёмка CP-135.** Что М считает достаточным для закрытия: `tooth_check` + ответ по `M_z` + σ_θ по формуле, или нужен
   отдельный МКЭ-прогон зуба (сектор с одним зубом, C3D10 — как в Д-194 Q4)? Если МКЭ — какая постановка и какая дека
   (у нас есть K-mono деки с полем `σ_θ` только по оболочке венца, гармоники m = 2…12 — годится ли это как σ_θ зубьев)?
6. **План rev22.5 и роли.** PR #121 (rev22.4 → main) слит (`7d0f0ae`); ветка rev22.5; `fea_apply` включён (Д-266),
   `calib_rev` 937213e1, M_w −1.0…−2.1 % у 30 строк, M/D/ID 32/32 те же. После ответа: SA — σ_θ зубьев (код);
   З — OQ-79, OQ-75, OQ-72, `n_lim` 16016, OQ-78, обод .18; М — ревью. Что ещё войти в rev22.5?
""")

    text = "".join(out)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(text, encoding="utf-8")
    Path(a.out + ".manifest.json").write_text(json.dumps({
        "file": Path(a.out).name, "bytes": len(text.encode()),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "profile": PROFILE["name"], "base": a.base, "head": head, "date": a.date},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print("CTX bytes", len(text.encode()), "->", a.out, "| tooth rows", len(tt),
          "| use range", (tt[-1][0] if tt else None), (tt[0][0] if tt else None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
