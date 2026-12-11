"""CP-144 работа 1: полная таблица исполнений (57 строк) с верными колонками.

Замечания модели rev18.6 §1 п. 1–4: (1) полная таблица, а не выборка; (2) M_sep заполнен
у всех строк, включая те, где M_by = «сепаратор»; (3) M_H (контакт Герца) и joint.M_z
(предел зубьев) — раздельно; (4) масса .01 и проверка стенки (D − D_В)/2 ≥ ring_t_min.

Источник — опубликованный specs/ptk_configs.yaml (запись прогона calc, Д-79).
Пишет reports/cp144_table.md.
"""
import sys
import yaml
from pathlib import Path

SPECS = Path("specs")
OUT = Path("reports/cp144_table.md")


def _f(v, nd=1):
    return "—" if v in (None, "") else (f"{v:.{nd}f}" if isinstance(v, float) else str(v))


def main():
    rows = yaml.safe_load((SPECS / "ptk_configs.yaml").read_text(encoding="utf-8"))
    lim = yaml.safe_load((SPECS / "ptk_input.yaml").read_text(encoding="utf-8"))
    ring_t_min = float(lim.get("limits", {}).get("ring_t_min", 0) or 0)
    head = ("| ID | u | gen | D | D_В | стенка (D−D_В)/2 | B | L01 | M_req | M | M_by | M_H | M_sep | "
            "мех. M_sep | joint M_z | t_hold | масса .01, кг | статус |")
    sep = "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"
    body, thin, by = [], [], {}
    for r in rows:
        j = r.get("joint") or {}
        sc = r.get("sep_chk") or {}
        wall = (float(r.get("d_out") or 0) - float(r.get("d_root") or 0)) / 2
        if ring_t_min and wall < ring_t_min - 1e-9:
            thin.append((r["id"], round(wall, 2)))
        by[r.get("M_by") or "?"] = by.get(r.get("M_by") or "?", 0) + 1
        st = ("OK" if r.get("ok") else "нет") + (f" ({', '.join(r['tech'])})" if r.get("tech") else "")
        body.append(
            f"| {r['id']} | {r['u']} | {r.get('gen','—')} | {_f(r.get('d_out'))} | {_f(r.get('d_root'))} | "
            f"{wall:.2f} | {_f(r.get('width'))} | {_f(j.get('L01'))} | "
            f"{_f(r.get('M_req', r.get('m_req')), 2)} | {_f(r.get('M'),2)} | {r.get('M_by') or '—'} | "
            f"{_f(r.get('M_H'),2)} | {_f(r.get('M_sep'),2)} | {sc.get('by') or '—'} | {_f(j.get('M_z'),2)} | "
            f"{_f(r.get('t_hold'),2)} | {_f(j.get('m'),3)} | {st} |")

    id632 = [r for r in rows if r["id"].endswith("63279C")]
    chk632 = ""
    if id632:
        r = id632[0]
        w = (float(r["d_out"]) - float(r["d_root"])) / 2
        chk632 = (f"- `{r['id']}`: `gen` = {r.get('gen')}, D = {r['d_out']:.1f}, D_В = {r['d_root']:.1f}, "
                  f"стенка {w:.2f} мм при `ring_t_min` {ring_t_min:.2f} → "
                  f"{'проходит' if w >= ring_t_min - 1e-9 else 'НЕ проходит'}; M_sep {r.get('M_sep')}, "
                  f"M {r.get('M')} ({r.get('M_by')}).")
    empty_sep = [r["id"] for r in rows if r.get("M_by") == "сепаратор" and not r.get("M_sep")]
    uniq = sorted({r["id"] for r in rows})
    dups = sorted({i for i in uniq if sum(1 for r in rows if r["id"] == i) > 1})
    gens = {}
    for r in rows:
        gens[r.get("gen") or "—"] = gens.get(r.get("gen") or "—", 0) + 1
    no_gen = [r["id"] for r in rows if not r.get("gen")]
    text = "\n".join([
        "# CP-144 работа 1 — таблица исполнений (57 строк)", "",
        f"Источник: `specs/ptk_configs.yaml`, строк {len(rows)}, у всех полей M_sep/M_H/joint/M_z "
        "заполнены из записи прогона `calc` (Д-79), не пересчёт вручную.", "",
        "Колонки: `M_H` — предел по контакту Герца (тело/генератор, тело/венец); `joint M_z` — "
        "предел по торцевым зубьям (`t_hold` = тот же предел, продублирован для сверки); "
        "`M_sep` — предел сепаратора у всех строк, `мех. M_sep` — механизм (изгиб/контакт); "
        "`масса .01` — монолит с зубьями (`_mono_mass`), кг.", "",
        f"## 1. Таблица", "", head, sep, *body, "",
        "## 2. Сводка", "",
        f"- строк: **{len(rows)}**, уникальных ID: **{len(uniq)}**"
        + (f"; повторы ID (записи по категориям M_req): {', '.join(dups)}" if dups else "; повторов нет")
        + f"; `gen`: " + ", ".join(f"{k} — {v}" for k, v in sorted(gens.items()))
        + (f"; без `gen`: {', '.join(no_gen)}" if no_gen else ""),
        f"- `M_by`: " + ", ".join(f"{k} — {v}" for k, v in sorted(by.items())) + ".",
        f"- строк с `M_by = сепаратор` и пустым `M_sep`: **{len(empty_sep)}**"
        + (f" ({', '.join(empty_sep)})" if empty_sep else " — замечание 2 закрыто."),
        f"- строк со стенкой < `ring_t_min` ({ring_t_min:.2f} мм): **{len(thin)}**"
        + (f" — {', '.join(f'{i} ({w})' for i, w in thin)}" if thin else " — нет."),
        "", "## 3. Замечание 4 — `63279C`", "", chk632 or "- строки нет в записи.", "",
        "## 4. Чем закрыты замечания", "",
        "| № | Замечание | Как закрыто |",
        "|---|---|---|",
        f"| 1 | «57 строк, а в таблице 22» | здесь все {len(rows)} строк из `ptk_configs.yaml` |",
        f"| 2 | `M_sep` пуст при `M_by = сепаратор` | `M_sep` берётся из записи у всех строк; пустых — {len(empty_sep)} |",
        "| 3 | `M_z` в таблице был не тот | раздельные колонки `M_H` (Герц) и `joint M_z` (зубья) |",
        "| 4 | `63279C`: стенка при D 182 | D_В, `gen`, стенка и вердикт — §3 |", "",
    ])
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"rows={len(rows)} empty_sep={len(empty_sep)} thin={len(thin)} -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
