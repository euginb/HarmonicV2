"""Сборка контекстного файла CP-144 для внешней модели.

Usage:
  python tools/mkctx_cp144m.py --base 6c04c06 --out /home/user/workspace/rev19.6/CTX-cp144m-rev19.6.md

Что входит (по требованию модели, rev19.6):
  состояние git, диффстат, полный дифф кода и конфигов, полные тексты модулей,
  включая duty.py/duty.yaml/ptk_rim18.py/ptk_doc.py, журнал Д-200…, план, шаблон SPEC-10,
  компактная таблица конфигов и сверочная таблица (ID/подшипник/M было→стало).
"""
import argparse, hashlib, json, subprocess, yaml
from pathlib import Path

R = Path(__file__).resolve().parents[1]
CODE = ["egm/bearings.py", "egm/ptk.py", "egm/ptk_rim18.py", "egm/duty.py",
        "egm/ptk_doc.py", "egm/ptk_design.py", "egm/ptk_layout.py", "main.py"]
SPECS_FULL = ["specs/ptk_input.yaml", "specs/duty.yaml", "specs/vendor_prices.yaml",
              "specs/CODE_PLAN-CP-136_CP-144.md", "templates/SPEC-10_PTK_CALC.md.tmpl"]
DIFF_SPECS = ["specs/ptk_input.yaml", "specs/vendor_prices.yaml", "specs/duty.yaml"]


def git(*a):
    return subprocess.run(["git", "-C", str(R), *a], capture_output=True, text=True).stdout


def read(p):
    return (R / p).read_text(encoding="utf-8")


def rows_of(path="specs/ptk_configs.yaml"):
    d = yaml.safe_load(read(path))
    return d["rows"] if isinstance(d, dict) and "rows" in d else d


def key(r):
    return (r.get("u"), r.get("roller"), str(r.get("mount") or r.get("holes")), r.get("gen"))


def recon(base):
    """Сверочная таблица: что изменилось между base и рабочим деревом."""
    old = yaml.safe_load(git("show", f"{base}:specs/ptk_configs.yaml"))
    old = old["rows"] if isinstance(old, dict) and "rows" in old else old
    new = rows_of()
    om, nm = {key(r): r for r in old}, {key(r): r for r in new}
    gone = [k for k in om if k not in nm]
    lines = ["| u | тело | ID было | ID стало | brg было | brg стало | M было | M стало |",
             "|---|---|---|---|---|---|---|---|"]
    for k in sorted(nm, key=lambda t: (t[0] or 0, t[1] or "")):
        a, b = om.get(k), nm[k]
        if not a:
            continue
        if (a.get("id") == b.get("id") and a.get("bearing") == b.get("bearing")
                and abs(float(a.get("M") or 0) - float(b.get("M") or 0)) <= 0.05):
            continue
        lines.append(f"| {k[0]} | {k[1]} | {a.get('id')} | {b.get('id')} | {a.get('bearing')} | "
                     f"{b.get('bearing')} | {round(float(a.get('M') or 0), 1)} | {round(float(b.get('M') or 0), 1)} |")
    return "\n".join(lines), gone, len(old), len(new)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--decisions-from", default="## Д-200")
    a = ap.parse_args()
    head = git("rev-parse", "--short", "HEAD").strip()
    out = []
    add = out.append
    add(f"""# CTX-cp144m-rev19.6 — контекст для модели (CP-144: Д-209, Д-210, подбор подшипника)

Дата: 2026-12-13. База диффа: **{a.base}**, рабочее дерево: **{head}** (ветка main, прямой коммит).
Прошлый контекст: CTX-cp144m-rev19.5.md (база 5280e65, head 9d7559a).
Приложен прошлый ответ модели (разбор rev19.5) — наш ответ на него: `response_rev196.md`.

В этом контексте есть всё, чего не хватало для патча 4d и Д-209: `egm/duty.py`,
`specs/duty.yaml`, полный `egm/ptk_rim18.py`, `egm/ptk_doc.py`, `egm/ptk_design.py`,
`egm/ptk_layout.py`, плюс сверочная таблица ID/подшипник/M по строкам.

""")
    add("\n## Состояние git\n\n```\n" + git("log", "--oneline", "-12") + "```\n")
    add("\n## Диффстат " + a.base + "..HEAD\n\n```\n" + git("diff", "--stat", f"{a.base}..HEAD") + "```\n")
    add("\n## Дифф кода\n\n```diff\n" + git("diff", f"{a.base}..HEAD", "--", "egm", "main.py", "tools", ".gitignore") + "\n```\n")
    add("\n## Дифф конфигов\n\n```diff\n" + git("diff", f"{a.base}..HEAD", "--", *DIFF_SPECS) + "\n```\n")
    for f in CODE:
        if (R / f).exists():
            add(f"\n## Файл `{f}`\n\n```\n" + read(f) + "\n```\n")
        else:
            add(f"\n## Файл `{f}` — **нет в базе**\n")
    for f in SPECS_FULL:
        if (R / f).exists():
            add(f"\n## Файл `{f}`\n\n```\n" + read(f) + "\n```\n")
        else:
            add(f"\n## Файл `{f}` — **нет в базе**\n")
    dec = read("specs/DECISIONS.md").splitlines()
    i = next((n for n, s in enumerate(dec) if s.startswith(a.decisions_from)), 0)
    add(f"\n## `specs/DECISIONS.md` строки {i+1}–{len(dec)} — журнал решений (полностью, с {a.decisions_from})\n\n```\n"
        + "\n".join(dec[i:]) + "\n```\n")
    add("\n## `specs/DECISIONS-CP-136_CP-144.md` (выжимка)\n\n```\n" + read("specs/DECISIONS-CP-136_CP-144.md") + "\n```\n")
    rows = rows_of()
    add("\n## Компактная таблица `ptk_configs.yaml` (" + str(len(rows)) + " строк)\n\n| id | u | тело | D | B | l | brg | M, Н·м |\n|---|---|---|---|---|---|---|---|\n")
    for r in rows:
        add(f"| {r.get('id')} | {r.get('u')} | {r.get('roller')} | {r.get('d_out')} | {r.get('width')} | "
            f"{r.get('l') or r.get('length') or ''} | {r.get('bearing')} | {round(float(r.get('M') or 0), 1)} |\n")
    table, gone, nold, nnew = recon(a.base)
    add(f"\n## Сверочная таблица {a.base} → HEAD (строки {nold} → {nnew}; удалено {len(gone)}: "
        + ", ".join(f"u{u} {r}" for u, r, _, _ in gone) + ")\n\n" + table + "\n")
    text = "".join(out)
    Path(a.out).write_text(text, encoding="utf-8")
    Path(a.out + ".manifest.json").write_text(json.dumps({
        "file": Path(a.out).name, "bytes": len(text.encode()),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "base": a.base, "head": head, "date": "2026-12-13"}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("CTX bytes", len(text.encode()), "->", a.out)


if __name__ == "__main__":
    main()
