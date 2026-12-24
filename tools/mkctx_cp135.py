"""Профиль «cp135» сборки контекста для внешней модели (CP-135, Д-181 / Д-251 / Д-267).

    python tools/mkctx_cp135.py --base a7c215a --out /home/user/workspace/rev22.6/CTX-cp135-rev22.6-tooth.md --date 2026-12-24

В контекст идут: tooth_check / teeth / константы / вызов в calc (выдержки egm/ptk.py),
лимиты ring_z_* из specs/ptk_input.yaml, таблица полей tooth_* по 30 строкам ptk_configs,
Д-152 / Д-181 / Д-251…Д-267, план CP-135 (rev18.6, rev21.6, rev22.5, rev22.6), дифф от базы.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import yaml

R = Path(__file__).resolve().parents[1]

PROFILE = {
    "name": "cp135",
    "funcs": {"egm/ptk.py": ["teeth", "tooth_check"]},
    "ptk_excerpt": [r"^\s+ring_z_\w+.*$", r"^\s+TOOTH_\w+.*$", r".*r\.joint\.update\(tooth_check.*$",
                    r".*r\.joint = .*$", r".*tooth_check\(.*$", r"^L_CACHE_REV\s*=.*$"],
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
    ap = argparse.ArgumentParser(description="CTX-профиль «cp135» (tooth_check, Д-267)")
    ap.add_argument("--base", required=True, help="база диффа (main после мерджа rev22.5)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", default="2026-12-24")
    a = ap.parse_args()
    head = git("rev-parse", "--short", "HEAD").strip()
    branch = git("branch", "--show-current").strip()
    out = []
    add = out.append
    name = Path(a.out).stem
    add(f"""# {name} — профиль «cp135»: CP-135 `ptk.tooth_check` после Д-267 (зубья венца .01, перемычка .07A, σ_θ, уровни)

Дата: {a.date}. База диффа: **{a.base}** (main после PR #122, rev22.5 → main), голова: **{head}** (ветка {branch}).
Профиль: выдержки `egm/ptk.py` ({", ".join(PROFILE["funcs"]["egm/ptk.py"])}, вызов в calc);
`specs/ptk_input.yaml` (лимиты ring_z_*); таблица полей `joint.tooth_*` по 30 строкам `specs/ptk_configs.yaml`;
Д-152, Д-181, Д-249…; план CP-135 (rev21.6, rev22.5, rev22.6); дифф кода от базы.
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
    add("\n## 0. CP-135 сейчас: Д-267 (rev22.5) внесён в код; что просим отревьювить\n")
    add("""
**Сделано в Д-267 (rev22.5, `b01e48e`, ответ на ревью М по Д-251):** `egm/ptk.py: tooth_check(joint, M, u, lim, tA=None, sig_al=None, T_eq=None, f_d=None, k_em=None)`:
- смятие грани `σ = KF/(h_c·Δr) ≤ ring_z_sig` (100 МПа), `h_c = z_h − ring_z_ch` (`ring_z_ch = 0.5` — фаска зуба + кромка кармана);
- срез зуба `τ = KF/(b·Δr) ≤ ring_z_tau` (60 МПа); конструктивно `b ≥ 1.8·h` (`TOOTH_BH`);
- **срез перемычки `.07A` по дну кармана**: `τ_so = KF/(L_so·Δr)`, `L_so = 2π·r_m/N − b − 2·ring_z_gap` (≥ 0), предел 60 МПа;
- **«срез .07A» по tA снят** — `σ_A = KF/(tA·Δr)` = среднее сжатие сечения крышки (справочно, поле `sigA`), не срез;
- **основание зуба**: `σ_b = 3·KF·h/(Δr·b²)` (с K), `σ_eq = √(σ_b² + 3τ²) ≤ sig_al = ring_ov.sig_allow` (101.8);
- **σ_θ** = `(KF/2)/(t_w·π·r_m/N)`, `t_w = Δr + c_in + c_out` — справочно, поле `sig_th` (порог 0.3·[σ] в код НЕ введён);
- **уровни**: (1) усталость `M_f = max(M, f_d·T_eq)` при 100/60 МПа; (2) статика `k_em·M` при `k_em > 1` — `ring_z_sig_st` 400 / `ring_z_tau_st` 220 МПа;
  **duty НЕ подключён** (в calc `T_eq=None, f_d=None, k_em=None`) — открытый вопрос по семантике `specs/duty.yaml`;
- `M_z = min(M_c, M_t, M_so)` (смятие с `h_c`, срез зуба, срез перемычки), `M_z_st` — предел пика; `t_hold = M_z`;
- поля `joint`: `M_f, M_R, hc, lso, M_c, M_t, M_so, M_z, M_z_st, sig, tau, tau_so, sig_b, sig_eq, sigA, sig_th, tooth_use, tooth_by, tooth_ok, tA, b_over_h`;
- SPEC-10 — 35 колонок, «Зуб: запас (предел)» перед «Статус»; xlsx `KEY` += `tooth`; `L_CACHE_REV = 6`; `self_test` — 6 проверок.
- Новые лимиты: `ring_z_ch 0.5`, `ring_z_gap 0.0`, `ring_z_sig_st 400.0`, `ring_z_tau_st 220.0`, `ring_z_rf 0.5`.
""")
    if tt:
        lo, hi = tt[-1][0], tt[0][0]
        bys = Counter((r["joint"] or {}).get("tooth_by") for _, r in tt)
        okn = sum(1 for _, r in tt if (r["joint"] or {}).get("tooth_ok"))
        mzs = sorted((r["joint"] or {}).get("M_z") for _, r in tt)
        mzst = sorted((r["joint"] or {}).get("M_z_st") for _, r in tt)
        hcs = sorted({(r["joint"] or {}).get("hc") for _, r in tt})
        lso = [ (r["joint"] or {}).get("lso") for _, r in tt ]
        add(f"\n**Факт по 32 строкам (`ptk_configs.yaml` HEAD, после Д-267):** поля `tooth_*` у {len(tt)} строк "
            f"(2 нереализуемые — без пояса зуба); `tooth_ok` true у {okn}/{len(tt)}; `tooth_use` **{lo:.3f}…{hi:.3f}** "
            f"(max `{tt[0][1]['id']}`); `tooth_by`: {", ".join(f"«{k}» {v}" for k, v in bys.most_common())}. "
            f"`M_z` {mzs[0]}…{mzs[-1]} (было 1272.1…1957.4 — ×0.917 у 30), `M_z_st` {mzst[0]}…{mzst[-1]}, "
            f"`hc` = {", ".join(str(x) for x in hcs)}, `lso` {min(lso)}…{max(lso)}.\n")
    add("""
**Открыто (вопросы М, rev22.6):** (а) ревью реализации Д-267; (б) семантика duty — `T_eq` доля `M_req`, `k_em` — «аварийный момент / M_req»
(`specs/duty.yaml`: `f_d` 1.3, `k_em` 2.0), а в `tooth_check` `M_f = max(M, f_d·T_eq)` и пик `k_em·M` как абсолютные Н·м;
(в) пиковая проверка `σ_eq` основания (сейчас пик — только смятие/срез зуба/срез перемычки); (г) порог предупреждения σ_θ > 0.3·[σ]
и какой `[σ]`; (д) `K = 2` / `ring_K` при `r_f ≥ 0.5` (`ring_z_rf`); (е) приёмка CP-135 и состав rev22.6.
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
    add("\n## 2.1 `egm/ptk.py` — выдержка (лимиты ring_z_*, константы TOOTH_*, вызов tooth_check в calc, L_CACHE_REV)\n\n```\n"
        + "\n".join(ex) + "\n```\n")

    # ---------- §3 лимиты ----------
    inp = read("specs/ptk_input.yaml").splitlines()
    add("\n## 3. `specs/ptk_input.yaml` — строки ring_z_* / ring_joint / ring_teeth / ring_ov_mode\n\n```\n"
        + "\n".join(f"{n+1}: {inp[n]}" for n in range(len(inp))
                    if any(k in inp[n] for k in ("ring_z_", "ring_joint", "ring_teeth", "ring_ov_mode"))) + "\n```\n")

    # ---------- §4 таблица зубьев ----------
    add("\n## 4. Поля `joint.tooth_*` по строкам `specs/ptk_configs.yaml` (30 с поясом зуба)\n")
    add("\n| id | M | M_by | M_z | M_z_st | M_c | M_t | M_so | h_c | lso | M_f | σ | τ | τ_so | σ_b | σ_eq | σ_A | σ_θ | use | by | ok |")
    add("\n|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for _, r in tt:
        j = r["joint"]
        add(f"\n| {r['id']} | {r.get('M')} | {r.get('M_by')} | {j.get('M_z')} | {j.get('M_z_st')} | {j.get('M_c')} | {j.get('M_t')} | "
            f"{j.get('M_so')} | {j.get('hc')} | {j.get('lso')} | {j.get('M_f')} | {j.get('sig')} | {j.get('tau')} | "
            f"{j.get('tau_so')} | {j.get('sig_b')} | {j.get('sig_eq')} | {j.get('sigA')} | {j.get('sig_th')} | "
            f"{j.get('tooth_use')} | {j.get('tooth_by')} | {j.get('tooth_ok')} |")
    add("\n")
    skip = [r["id"] for r in rows if not (r.get("joint") or {}).get("tooth_ok")]
    add(f"\nБез пояса зуба (2 строки, Д-250 skip): {', '.join(skip)}.\n")

    # ---------- §5 решения ----------
    dec = read("specs/DECISIONS-CP-136_CP-144.md")
    dl = dec.splitlines()
    add("\n## 5. `specs/DECISIONS-CP-136_CP-144.md` — Д-152, Д-181, Д-251 (контекст), полный текст с Д-249 (вкл. Д-267)\n")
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
        add(f"\n### 6.3 План rev22.5 → rev22.6 — с строки {m+1}\n\n```\n" + "\n".join(plan[m:]) + "\n```\n")

    # ---------- §7 вопросы ----------
    add("""
## 7. Вопросы к М — CP-135 (rev22.6)

1. **Ревью реализации Д-267.** `egm/ptk.py: tooth_check, teeth` (выдержка §2): σ по `h_c`, τ зуба, τ_so по `L_so = 2π·r_m/N − b` (gap 0),
   `σ_b` с K, `σ_eq` против `sig_al`, `M_f = max(M, f_d·T_eq)`, пик `k_em·M` при `k_em > 1`, `sigA` / `sig_th` справочно,
   `M_z = min(M_c, M_t, M_so)`, `M_z_st`, `by` = max(σ/[σ] или τ/[τ], «(пик)»), `b < 1.8·h`. Замечания? Что-то ещё?
2. **duty.** `specs/duty.yaml`: `T_eq` — доля `M_req`, `f_d` 1.3, `k_em` 2.0 = «аварийный момент / M_req». В `tooth_check` М задал
   `M_f = max(M, f_d·T_eq)` и пик `k_em·M` как абсолютные Н·м — привязка отложена (T_eq/f_d/k_em = None). Подтвердить:
   `M_f = max(M, f_d·T_eq·M_req)` и пик `k_em·M_req`? Или `f_d` — коэффициент к M (момент строки), а T_eq — отдельный момент?
   Как именно связать поля `duty.yaml` с `tooth_check`?
3. **Пиковый σ_eq основания.** При `k_em > 1` сейчас проверяются смятие, срез зуба, срез перемычки (пределы 400/220); `σ_eq` основания
   в пиковых проверках отсутствует (только в основном уровне, против `ring_ov.sig_allow`). Добавлять `σ_eq` пика против `ring_z_sig_st` 400?
4. **σ_θ.** Поле `sig_th` считается и сохраняется, но предупреждения `σ_θ > 0.3·[σ]` в коде нет: какой `[σ]` (`ring_ov.sig_allow` 101.8 или
   `ring_z_sig` 100), порог 0.3 — верно; в строку предупреждений или только справочно? Связь с FEA `s1_info` (сейчас s1 консерв.)?
5. **K = 2 / `ring_K`.** Остаётся K = 2 при `r_f ≥ 0.5` (оценка `K ≈ 1 + k_z·e/F̄` ≈ 1.9 при k_z 3·10⁵ Н/мм, e 5 мкм), или K уточнять
   отдельным МКЭ (сектор 45° — при `tooth_use > 0.8` или уменьшении `r_f`)?
6. **Приёмка CP-135 и rev22.6.** Что ещё включить в rev22.6 (duty, порог σ_θ, пиковый σ_eq — после ответа); закрыт ли CP-135
   формулой; PR rev22.6 → main — после ответа или сейчас?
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
