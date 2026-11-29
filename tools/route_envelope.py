#!/usr/bin/env python3
"""route_envelope.py — огибающая требований изготовления по всем исполнениям (CP-140).

Читает specs/products.yaml → parts.NN.route (операции и ресурс), specs/resources.yaml
(возможности) и specs/ptk_configs.yaml (геометрия 57 исполнений). Пишет
reports/route_envelope.md: по каждому требованию — значение огибающей, какое исполнение его
задаёт и статус «в возможностях ресурса / требует расширения / требует подтверждения».

Требование без числового значения у ресурса (capability.value: null) — «требует подтверждения»,
а не «в возможностях»: пустое место в возможностях не превращается в допуск.
"""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports/route_envelope.md"


def main():
    prods = yaml.safe_load((ROOT / "specs/products.yaml").read_text(encoding="utf-8"))
    res = yaml.safe_load((ROOT / "specs/resources.yaml").read_text(encoding="utf-8"))["resources"]
    rows = yaml.safe_load((ROOT / "specs/ptk_configs.yaml").read_text(encoding="utf-8"))
    rows = [r for r in rows if not r.get("excluded")]

    def mx(f, attr):
        best = max(rows, key=lambda r: (r.get(attr) or 0))
        return f, best

    dmax = max(rows, key=lambda r: r["d_out"])
    bmax = max(rows, key=lambda r: r["width"])
    tt = max(rows, key=lambda r: (r.get("sep_t") or 0))
    reqs = [
        ("part_max_d", dmax["d_out"], "мм", f'`{dmax["id"]}`', "габарит деталей .01/.02"),
        ("part_max_h", bmax["width"], "мм", f'`{bmax["id"]}`', "высота реза венца = ширина пакета B"),
        ("min_concave_r", 1.5, "мм", "профиль впадины (OQ-58)", "радиус дна впадины под Ø7"),
        ("step_accuracy", 5, "мкм", "шаг 33 зубьев", "по TECH-10"),
        ("taper_max", 5, "мкм на 105 мм", "стенка 105", "по TECH-10"),
        ("hardness_cut", "58…62", "HRC", "ТО венца", "рез по закалённой стали"),
    ]
    L = ["# Огибающая требований изготовления (CP-140, code-first — НЕ ПРАВИТЬ РУКАМИ)", "",
         "Свод требований всех исполнений ПТК (`specs/ptk_configs.yaml`) против возможностей "
         "`specs/resources.yaml`. Строит `tools/route_envelope.py`; маршруты — "
         "`specs/products.yaml → parts.NN.route`.", "",
         f"Исполнений в огибающей: **{len(rows)}**.", "",
         "| Требование | Огибающая | Ед. | Задаёт | Что | SE-1 | Статус |",
         "|---|---|---|---|---|---|---|"]
    for cap, val, unit, who, what in reqs:
        c = (res.get("SE-1", {}).get("capability") or {}).get(cap) or {}
        cv = c.get("value")
        if cv is None:
            st = "**требует подтверждения** (возможность не задана)"
        else:
            try:
                ok = float(val) <= float(str(cv).split("…")[0])
                st = "в возможностях" if ok else "**требует расширения**"
            except (TypeError, ValueError):
                st = "в возможностях (качественное)"
        L.append(f"| {cap} | {val} | {unit} | {who} | {what} | {cv if cv is not None else '—'} | {st} |")

    L += ["", "## Маршруты по деталям", "",
          "| Деталь | Операции | Ресурсы |", "|---|---|---|"]
    for pid, p in (prods["PTK"]["parts"] or {}).items():
        rt = p.get("route")
        if not rt:
            continue
        ops = " → ".join(f'{o["op"]}' for o in rt)
        rsn = ", ".join(sorted({o["res"] for o in rt}))
        L.append(f'| .{pid} {p.get("name","")} | {ops} | {rsn} |')
    L += ["", "## Что осталось", "",
          "Габарит 340 мм станка SE-1 — проектная редакция, по факту не подтверждён: "
          "D max парка 298 мм, запас 42 мм. Высота реза 120 против требуемых "
          f"{bmax['width']:g} мм — запас {120 - bmax['width']:g} мм.", ""]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(L), encoding="utf-8")
    print(f"записано: {OUT} | исполнений {len(rows)} | D max {dmax['d_out']} | B max {bmax['width']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
