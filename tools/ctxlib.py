# -*- coding: utf-8 -*-
"""Общие помощники сборки CTX-профилей для модели (`tools/mkctx_*.py`).

Профиль — отдельный скрипт `tools/mkctx_<имя>.py`: он задаёт состав и порядок разделов, а чтение
файлов, вырезки функций и таблицы по `specs/ptk_configs.yaml` берёт отсюда (Д-290 п. 3: профиль
`cp147` — первый на общей библиотеке). Сборка детерминирована: без времени, сети и случайности;
дата и база — аргументами профиля.

    import ctxlib as C
    C.rd("egm/ptk.py"), C.fn("egm/ptk.py", "tooth_check"), C.cfg_table(rows, [("ID", "id"), …])
"""
import hashlib
import json
import pathlib
import re
import subprocess

import yaml

R = pathlib.Path(__file__).resolve().parents[1]


def rd(p):
    """Текст файла репозитория (utf-8)."""
    return (R / p).read_text(encoding="utf-8")


def sh(*a):
    """stdout команды в корне репозитория (без stderr)."""
    return subprocess.run(a, cwd=R, capture_output=True, text=True).stdout.strip()


def fn(path, name):
    """Текст функции/класса `name` из `path` — до следующего def/class/# ====."""
    t = rd(path)
    m = re.search(r"(?m)^(?:def|class) " + re.escape(name) + r"\b", t)
    if not m:
        return f"(не найдено: {name} в {path})"
    nxt = re.search(r"(?m)^(?:def |class |# ====)", t[m.end():])
    end = m.end() + nxt.start() if nxt else len(t)
    return t[m.start():end].rstrip()


def fn_filter(path, skip_prefix=(), skip=()):
    """Файл без функций верхнего уровня: имя начинается с skip_prefix или входит в skip
    (например `md_*` — отчётные таблицы, `self_test`). Код между функциями сохраняется."""
    parts = re.split(r"(?m)(?=^(?:def|class) )", rd(path))
    out = []
    for p in parts:
        m = re.match(r"^(?:def|class) (\w+)", p)
        if m and (m.group(1).startswith(tuple(skip_prefix)) and skip_prefix or m.group(1) in skip):
            continue
        out.append(p)
    return "".join(out)


def lines(path, a, b):
    """Строки a…b (1-индексация, включительно)."""
    t = rd(path).split("\n")
    return "\n".join(t[a - 1:b])


def around(path, needle, before=3, after=15, maxhit=3):
    """Окна `before…after` строк вокруг первых `maxhit` вхождений `needle`."""
    t = rd(path).split("\n")
    out, hits = [], 0
    for i, ln in enumerate(t):
        if needle in ln:
            out.append(f"--- {path}:{i + 1} ---\n" + "\n".join(t[max(0, i - before):i + after]))
            hits += 1
            if hits >= maxhit:
                break
    return "\n".join(out) or f"(нет: {needle})"


def defs(path):
    """Строки «def …/class …» файла — краткий перечень."""
    return "\n".join(re.findall(r"(?m)^(?:def|class) .*", rd(path)))


def block_yaml(path, key, indent=2):
    """Блок ключа `key` yaml-файла (отступ `indent` пробелов)."""
    t = rd(path).split("\n")
    pad = " " * indent
    pat = re.compile(r"^" + pad + re.escape(key) + r":")
    out, on = [], False
    for ln in t:
        if pat.match(ln):
            on = True
        elif on and re.match(r"^" + pad + r"\S", ln):
            break
        if on:
            out.append(ln)
    return "\n".join(out) or f"(нет блока {key})"


def yml(path):
    """yaml.safe_load файла репозитория."""
    return yaml.safe_load(rd(path))


def dig(x, path, default=None):
    """Значение по точечному пути (`sep.band.t`) в словаре; нет ключа — default."""
    cur = x
    for k in path.split("."):
        if isinstance(cur, dict) and k in cur:
            cur = cur[k]
        else:
            return default
    return cur


def _cell(v):
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "да" if v else "нет"
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".")
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def cfg_table(rows, cols):
    """Markdown-таблица по строкам `ptk_configs.yaml`: cols = [(заголовок, точечный путь), …]."""
    out = ["| " + " | ".join(h for h, _ in cols) + " |",
           "|" + "|".join("---" for _ in cols) + "|"]
    for r in rows:
        out.append("| " + " | ".join(_cell(dig(r, p)) for _, p in cols) + " |")
    return "\n".join(out)


def dec_frag(key, n=2600):
    """Фрагмент решения: ключ «### Д-102» ищется как заголовок `### Д-102`, буллет `- Д-102:` и строка
    таблицы `| Д-102 |` — в DECISIONS.md, затем в DECISIONS-CP-*.md и в архиве (Д-296 п. 2)."""
    name = key.replace("#", "").strip().rstrip(":")
    pats = (f"### {name}", f"- {name}:", f"| {name} |")
    files = ["specs/DECISIONS.md"] + [p.relative_to(R).as_posix() for p in sorted((R / "specs").glob("DECISIONS-*.md"))]
    files += [p.relative_to(R).as_posix() for p in sorted((R / "specs/archive").glob("DECISIONS-*.md"))]
    for f in files:
        if not (R / f).exists():
            continue
        t = rd(f)
        for pat in pats:
            k = t.find(pat)
            if k >= 0:
                return f"({f})\n" + t[k:k + n]
    return f"(нет {key})"


def manifest(out, profile, base, date):
    """Манифест CTX рядом с файлом: sha256, байты, профиль, база, дата (Д-… формат прежний)."""
    b = pathlib.Path(out).read_bytes()
    man = pathlib.Path(str(out) + ".manifest.json")
    man.write_text(json.dumps({"file": pathlib.Path(out).name, "bytes": len(b),
                               "sha256": hashlib.sha256(b).hexdigest(), "profile": profile,
                               "base": base, "date": date}, ensure_ascii=False, indent=1), encoding="utf-8")
    return man
