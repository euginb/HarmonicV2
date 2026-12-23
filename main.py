"""Точка входа: python main.py [calc|design|all] [--publish]. Код выхода 0 — все проверки.

Шаги (Д-79): calc — шаг 1 «Расчёт» (SPEC-10, ptk_configs.yaml из ptk_input.yaml +
vendor_prices.yaml); design — шаг 2 «Проработка» (SPEC-11, ptk_designs.yaml из
ptk_design_input.yaml по ОПУБЛИКОВАННОМУ specs/ptk_configs.yaml — связка выход шага 1 →
вход шага 2); all (по умолчанию) — весь прогон, как прежде: шаг 1 → шаг 2 по его
результату → проверки products → каталог.

Конфигурация — configs/application.yaml (Д-79): пути, ссылки на пучок конфигов
(configs:), разделы продуктов (products.PTK — входы шагов 1 и 2), механизм чертежей (cad:).

out/specs/   — code-first спецификации и БД -> переносятся в specs/   (Д-79)
out/reports/ — отчёты прогона               -> переносятся в reports/ (Д-79)
--publish    — скопировать самому: reports — всегда, specs — только при коде 0.
"""
import json
import re
import shutil
import sys
from pathlib import Path

from egm import bearings, fea, doc_yaml, ptk_doc, catalog_doc, design_doc, catalog, config, naming, products, ptk, ptk_design, ptk_force, ptk_parts, ptk_profile, shaft_doc, shafts
from egm.cad import (assy as cad_assy, freecad as cad_freecad, ptk_ring, ptk_sep, ptk_spacer,
                     step as cad_step, techdraw as cad_techdraw)

ROOT = Path(__file__).resolve().parent
APP = config.load_app()                     # общий конфиг приложения (Д-79)
PATHS = APP.get("paths") or {}
SPECS = ROOT / PATHS.get("specs", "specs")      # каталоги — application.yaml (Д-79)
REPORTS = ROOT / PATHS.get("reports", "reports")
TPL = ROOT / PATHS.get("templates", "templates")
OUT = ROOT / PATHS.get("out", "out")
DEST = {"specs": SPECS, "reports": REPORTS}


def write(kind, name, text):
    """kind: 'specs' | 'reports' (Д-79)."""
    d = OUT / kind
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text, encoding="utf-8", newline="\n")


FIELD_RE = re.compile(r"\{([A-Za-z_]\w*)\}")


def fill(tpl, **kw):
    """Подстановка полей {name} шаблона за один проход -> (текст, отсутствующие поля).

    Не str.format: в шаблоне LaTeX ($D_\\text{ш}$), его скобки — не поля. Заменяются
    только переданные ключи; прочие {…} и скобки в подставленных значениях не трогаются."""
    missing = sorted(k for k in kw if "{" + k + "}" not in tpl)
    text = FIELD_RE.sub(lambda m: str(kw[m[1]]) if m[1] in kw else m[0], tpl)
    return text, missing


def fill_self_test():
    t, miss = fill(r"$D_\text{ш}$ {a} {b} {x}", a=1, b="{a}", c=0)
    assert t == r"$D_\text{ш}$ 1 {a} {x}" and miss == ["c"], (t, miss)
    return True


def _publish_xlsx():
    """Д-231: Excel-выгрузка SPEC-10 при --publish — анализ с закреплением областей."""
    import subprocess
    yml, out = DEST["specs"] / "ptk_configs.yaml", DEST["specs"] / "SPEC-10_PTK_CALC.xlsx"
    if not yml.exists():
        return
    r = subprocess.run([sys.executable, str(Path(__file__).parent / "tools" / "ptk_xlsx.py"),
                        "--yaml", str(yml), "--out", str(out)], capture_output=True, text=True)
    if r.returncode == 0:
        print(f"publish: specs/{out.name}")
        return
    err = (r.stderr or r.stdout or "").strip()
    if "openpyxl" in err:                              # Д-232: подсказка вместо трейсбека
        print("publish: xlsx пропущен — нет модуля openpyxl (SPEC-10.md и расчёт не затронуты).\n"
              "        Установить: python -m pip install openpyxl\n"
              "        PyCharm: Settings → Project: … → Python Interpreter → «+» → openpyxl → Install")
    else:
        print(f"publish: xlsx не собран — {err.splitlines()[-1][:200] if err else 'код ' + str(r.returncode)}")


def publish(ok):
    for kind, dst in DEST.items():
        if kind == "specs" and not ok:
            print("publish: specs/ не обновлены — есть непрошедшие проверки")
            continue
        src = OUT / kind
        if not src.exists():
            continue
        dst.mkdir(exist_ok=True)
        for f in sorted(src.iterdir()):
            if f.is_file():
                shutil.copy2(f, dst / f.name)
                print(f"publish: {kind}/{f.name}")
    if ok:
        _publish_xlsx()


def _table_check(text, name="SPEC-10"):
    """CP-106: таблицы Markdown — разделитель обязан совпасть с шапкой по числу колонок.

    Лишняя колонка в `|---|` не ломает прогон, но таблица разъезжается в просмотрщике
    (появляется пустая колонка, значения съезжают). Проверяется каждая таблица файла."""
    bad, L = [], text.split("\n")
    is_sep = lambda x: bool(x.startswith("|")) and not re.sub(r"[|:\-\s]", "", x)
    for i, l in enumerate(L[1:], 1):
        if is_sep(l) and L[i - 1].startswith("|"):
            a, b = L[i - 1].count("|"), l.count("|")
            if a != b:
                bad.append(f"{name}: таблица у строки {i}: шапка {a - 1} кол., разделитель {b - 1}")
    return bad


_PH_HEAD = '## Фазировка рядов и сверловка венцов (Д-19)\n\n'
_PH_TAIL = '\n| Колонка | Поле `phasing[]` | Смысл |\n|---|---|---|\n| p | — | шаг впадин венца, 360°/z |\n| g | — | 360°/НОК(z, N): наименьший поворот, при котором профиль и сверловка одновременно совпадают сами с собой; сдвиги считаются по модулю g |\n| Венцов | `ring_variants` | число разных венцов в пакете |\n| Ряд, φ | `row`, `phi` | номер ряда и фаза эксцентрика генератора относительно ряда 1 |\n| δ/p | `delta_p` | сдвиг профиля ряда относительно ряда 1 в долях шага впадин, (φ mod p)/p |\n| s | `s` | поворот сверловки относительно профиля венца (впадина 0 на 0°) в сторону φ — по нему сверлить; `s_arc_mm` — то же по дуге Ø окр. отв., мм |\n| Сепаратор | `cage` | смещение гнёзд ряда в сепараторе, φ mod 360°/n |\n| Вариант | `variant` | буква венца — группа равного сдвига сверловки s по порядку рядов (§6.4 INS-10): одинаковые буквы — одинаковые детали (одна УП, один номер) |\n\nУгловая фаза передаётся штифтами H7; болты в отверстиях с зазором фазу не держат.\n\n'


def run_ptk(prices):
    """SPEC-10: калькулятор ПТК по входу шага 1 (application.yaml → products.PTK, Д-79)."""
    try:
        lim, mounts, fast, mode = ptk.load_config(
            config.load(config.cfg_file(APP, "products.PTK.configs.input")))
    except (KeyError, ValueError, TypeError) as e:
        return [f"products.PTK.configs.input: {e!r}"]
    mats = config.load(config.cfg_file(APP, "configs.materials"))   # CP-108 (A-6.3): один источник
    res = ptk.sweep(prices["rollers"], prices.get("bearings", {}), lim, mounts, fast, mode,
                    mats=mats)
    ptk.l_cache_save()
    if ptk._L_CACHE["hit"] or ptk._L_CACHE["miss"]:
        print(f"l-кэш: попаданий {ptk._L_CACHE['hit']}, новых {ptk._L_CACHE['miss']}")
    rows = ptk.to_rows(res, mounts)
    write("specs", ptk_doc.FILE + ".yaml", ptk_doc.dump(rows))
    table, errs, warns, excl = [], [], [], []
    if len(lim.u_list) < 2:                     # CP-108 (A-5): границы одноступенчатого диапазона
        warns.append(f"u_calc: задан один u ({', '.join(str(x) for x in lim.u_list)}) — границы "
                     "одноступенчатого диапазона вырождены (u_min = u_max); для полного диапазона "
                     "задайте `limits.u_range` (CP-103, A-5)")
    warns += ptk.mreq_warn(rows)                # CP-110 (A-6.1): меньший M_req не решён, больший решён
    warns += list(ptk.CFG_WARN)                 # CP-110: дубли в перечнях u_calc
    for r in rows:
        if r["excluded"]:                                # Д-45: не молча — в конец SPEC-10
            excl.append(f"| {r['id']} | {r['u']} | {r['roller']} | {r['gen']} | {r['excluded']} |")
            continue
        m = f"{r['M']:g} ({r['M_by']})" if r["M"] else "—"
        mech = (r.get("sep_chk") or {}).get("by") or ""    # CP-121: механизм предела
        # CP-144: M_sep печатается у всех строк (раньше «—» стояло и там, где M_by = сепаратор)
        sep = ((f"{r['M_sep']:g}" + (f" ({mech})" if mech else "")
                + (f" | {r['sep_l_req']:g} | {r['sep_M_cap']:g}" if r["sep_M_cap"] else " | — | —"))
               if r["M_sep"] else "— | — | —")     # CP-116/CP-121: предел (чем), l, M_sep ≤ M_req
        web = r["sep"].get("web") if r.get("sep") else None   # CP-121: перемычка b, мм
        gen = ((r["bearing"] or "—") + (" + обод" if r["gen"] == "rim" else "")
               if r["gen"] in ("bearing", "rim") else "эксцентрик")     # CP-96
        st = ("OK" if r["ok"] else "нет") + (f" ({', '.join(r['tech'])})" if r["tech"] else "")
        lv = r.get("life") or {}
        if lv.get("ok") is None:
            l10h, t_eq, ratio = "—", "—", "—"
        else:
            ap = "≈" if lv.get("est") else ""
            l10h = f"{ap}{lv['L10h'] / 1000:,.1f}".replace(",", " ")
            t_eq = f"{lv['T_eq']:.3f}"
            ratio = f"{lv['L10h'] / lv['L_req_h']:.1f}" if lv.get("L_req_h") else "—"
        m18 = "—"
        if r.get("rim"):
            a_m = r["rim"].get("m_g") or 0.0
            b_m = 0.0
            try:
                from egm import ptk_rim18
                b_m = ptk_rim18.variant(dict(r), "web", lim=lim).get("m_g") or 0.0
            except (ValueError, KeyError, TypeError, ZeroDivisionError):
                b_m = 0.0
            m18 = f"{a_m:g} / {b_m:g}" if b_m else f"{a_m:g} / —"
        jt = r.get("joint") or {}                                     # Д-267: запас зуба в таблице
        tooth = (f"{jt['tooth_use']:.2f} {jt['tooth_by']}" if jt.get("tooth_use") is not None
                 and jt.get("tooth_ok") is not None else "—")
        table.append(f"| {r['id']} | {r['u']} | {r['roller']} | {r['Drol']} | "
                     f"{r['Drol_max'] or '—'} | "
                     f"{r['n']} | {r['z']} | {r['a_w']} | {gen} | "
                     f"{r['Dgen'] or '—'} | {r['d_root']} | "
                     f"{r['alpha_max'] or '—'} | "
                     f"{(r['holes'] + ' (' + r['mount'] + ')') if r['holes'] else '—'} | "
                     f"{r['ring_variants'] or '—'} | {r['d_bc']} | {r['d_out']} | "
                     f"{r['width']} | {r['sep_t'] or '—'} | {web or '—'} | {m} | "
                     f"{fea.cells(r)[0]} | {fea.cells(r)[1]} | {fea.ring_pos(r)} | {sep} | "
                     f"{r['M_req'] or '—'} | {l10h} | {t_eq} | {ratio} | {m18} | {r['t_hold']} | "
                     f"{(r['sep_mat'] or {}).get('ref') or '—'} | {tooth} | {st} |")
        tag = f"- u={r['u']}, {r['roller']}, {r['gen']}: "
        errs += [tag + e for e in r["errors"]]
        warns += [tag + w for w in r["warnings"]]
    lim_rows = []
    for r in rows:
        o = r.get("rim") if not r["excluded"] else None
        if not o or not o.get("B_brg"):
            continue
        need = float(r["M_req"] or 0.0) or r["M"]
        gave = float(o.get("M_B") or 0.0)
        defi = (1 - gave / need) if need else 0.0
        lim_rows.append((defi, f"| {r['id']} | {o['b']:g} | {o['B_brg']:g} | {o.get('b_over', 0):g} | "
                               f"{r['bearing']} | {o.get('C0_eff', 0):g} | {gave:g} | "
                               f"{need:g} | {r['M']:g} | {defi:+.0%} |"))
    lim_rows.sort(key=lambda x: -x[0])
    brg_lim = "\n".join(x[1] for x in lim_rows[:12]) or "—"
    cnt, n_fail = {}, 0                          # Д-209: сводка причин под таблицей Д-203
    for r in rows:
        o = r.get("rim") if not r["excluded"] else None
        if o and o.get("brg_pass") is False:
            n_fail += 1
            for c in {w.get("code") for w in o.get("brg_why") or [] if isinstance(w, dict)}:
                cnt[c] = cnt.get(c, 0) + 1
    brg_lim += (f"\n\nПодшипник не прошёл Д-200 (Д-209): строк {n_fail}"
                + (": " + ", ".join(f"{c} {cnt.get(c, 0)}" for c in bearings.CODES) if n_fail else ""))
    tpl = (TPL / "SPEC-10_PTK_CALC.md.tmpl").read_text(encoding="utf-8")
    used = {r["mount"] for r in rows if not r["excluded"] and r.get("mount")}
    subs = "\n\n".join(f"### Крепление `{k}`\n\n" + ptk.phasing_table(lim, h)
                        for k, h in mounts.items() if k in used)   # CP-136e, Д-182
    phasing = (_PH_HEAD + subs + _PH_TAIL) if subs else ""   # Д-182: у монолита (mount = MT8) раздела нет
    text, missing = fill(
        tpl,
        rows="\n".join(table),
        profile=(ptk_profile.theory_md() + "\n\n" + ptk_force.theory_md() + "\n\n"
                 + ptk.profile_table([r for r in rows if not r["excluded"]])),
        errors="\n".join(errs) or "нет", warnings="\n".join(warns) or "нет",
        n_ok=sum(r["ok"] for r in rows), n_all=len(table), n_excl=len(excl),
        tech=ptk.tech_md(),
        materials=ptk_doc.materials_md(rows, lim),
        materials_note=ptk_doc.materials_note(rows, lim),
        parts=ptk_parts.table(rows),
        excluded=("| ID | u | Тело | Генератор | Код |\n|---|---|---|---|---|\n" + "\n".join(excl))
                 if excl else "нет",
        phasing=phasing,
        mreq=ptk.mreq_table([r for r in rows if not r["excluded"]], lim, cells=fea.cells), # Д-183/Д-186
        calib_rev=fea.build_registry()["calib_rev"],
        duty_rev=getattr(lim, "duty", "") or "—",
        brg_lim=brg_lim,
        fea_apply=str(bool(lim.fea_apply)).lower(),  # CP-95
        ring_joint=getattr(lim, "ring_joint", "bolts"),
        ring_ov_mode=getattr(lim, "ring_ov_mode", "free"))   # CP-136b: подсказка в шапке
    write("specs", "SPEC-10_PTK_CALC.md", text)
    bad = [f"SPEC-10: в шаблоне нет полей {missing}"] if missing else []
    bad += _table_check(text)          # CP-106: таблицы, где разделитель не совпал с шапкой
    keys = [(r["id"], round(float(r["M_req"] or 0), 6)) for r in rows]   # CP-99: по вариантам u
    dup = sorted({k[0] for k in keys if keys.count(k) > 1})
    if dup:
        bad.append(f"ptk: одинаковые ID {dup} — одно тело под разными ключами "
                   "vendor_prices.yaml → rollers (Д-80)")
    return bad


def run_catalog(prices):
    """CP-02: CAT-01 -> catalog_hiwin_hg.yaml, пары (Д-80), отчёт проверок."""
    md = config.cfg_file(APP, "configs.catalog_md")
    db = catalog.parse_md(md.read_text(encoding="utf-8"), source=md.name)
    pairs = catalog.build_pairs(db)
    rep = catalog.validate(db, pairs, prices)
    write("specs", catalog_doc.FILE + ".yaml", catalog_doc.dump(db))
    write("specs", "catalog_hiwin_hg_pairs.json", catalog.pairs_json(pairs))
    write("reports", "catalog_report.md", catalog.report_md(db, pairs, rep))
    return [f"catalog: {e}" for e in rep["errors"]]


def run_design(cfg_rows, require=False):
    """SPEC-11: проработка выбранных исполнений, шаг 2 (Д-48).

    cfg_rows — исполнения шага 1 (ptk_configs.yaml): полный прогон — свежие из
    out/specs/, режим design — опубликованные specs/ (связь выход шага 1 → вход
    шага 2, Д-79)."""
    if not config.cfg_file(APP, "products.PTK.configs.design_input").exists():
        if require:
            return ["products.PTK.configs.design_input: файл не найден — "
                    "проработки designs[] не заданы"]
        return []
    if cfg_rows is None:
        if require:
            return ["specs/ptk_configs.yaml: не найден — сначала шаг 1: "
                    "python main.py calc --publish (Д-79)"]
        return []
    try:
        lim = ptk.load_config(
            config.load(config.cfg_file(APP, "products.PTK.configs.input")))[0]
        stock = config.cfg_file(APP, "configs.stock")
        extra = {"prods": config.load(config.cfg_file(APP, "configs.products")),
                 "bears": config.load(
                     config.cfg_file(APP, "configs.vendor_prices")).get("bearings", {}),
                 "pins": config.load(
                     config.cfg_file(APP, "configs.vendor_prices")).get("pins", {}),
                 "stock": config.load(stock) if stock.exists() else None}
        res = ptk_design.run(config.load(
            config.cfg_file(APP, "products.PTK.configs.design_input")), cfg_rows, lim, extra)
    except (KeyError, ValueError, TypeError) as e:
        return [f"входные конфиги шага 2 (Д-79): {e!r}"]
    write("specs", design_doc.FILE + ".yaml", design_doc.dump(res))
    tpl = (TPL / "SPEC-11_PTK_DESIGN.md.tmpl").read_text(encoding="utf-8")
    text, missing = fill(tpl, **ptk_design.md(res))
    write("specs", "SPEC-11_PTK_DESIGN.md", text)
    tpl12 = (TPL / "SPEC-12_SHAFTS.md.tmpl").read_text(encoding="utf-8")   # CP-91 этап 3, Д-107
    text12, miss12 = fill(tpl12, **shaft_doc.md(res))
    write("specs", "SPEC-12_SHAFTS.md", text12)
    fails = [f"SPEC-11: в шаблоне нет полей {missing}"] if missing else []
    return fails + ([f"SPEC-12: в шаблоне нет полей {miss12}"] if miss12 else [])


def main(argv):
    args = argv[1:]
    mode = "all"
    if args and args[0] in ("calc", "design", "all"):
        mode = args.pop(0)
    ptk.PROGRESS["quiet"] = "--quiet" in args                        # Д-210
    if "--l-cache-verify" in args:                                   # Д-213
        i = args.index("--l-cache-verify")
        nxt = args[i + 1] if i + 1 < len(args) else ""
        ptk._L_CACHE["verify"] = int(nxt) if nxt.isdigit() else 5
    for kind in DEST:
        shutil.rmtree(OUT / kind, ignore_errors=True)
    fails = []
    if mode in ("all", "calc"):         # шаг 1: проверки ПО + расчёт по диапазону (SPEC-10)
        for name, test in (("doc_yaml", doc_yaml.self_test), ("ptk_doc", ptk_doc.self_test),
                           ("catalog_doc", catalog_doc.self_test),
                           ("design_doc", design_doc.self_test),
                           ("config", config.self_test), ("ptk", ptk.self_test),
                           ("naming", naming.self_test),
                           ("catalog", catalog.self_test), ("products", products.self_test),
                           ("ptk_profile", ptk_profile.self_test), ("cad", ptk_ring.self_test),
                           ("fill", fill_self_test), ("step", cad_step.self_test),
                           ("freecad", cad_freecad.self_test),
                           ("fea", fea.self_test),
                           ("force", ptk_force.self_test), ("parts", ptk_parts.self_test),
                           ("sep_svg", ptk_sep.self_test), ("spacer", ptk_spacer.self_test),
                           ("assy", cad_assy.self_test),
                           ("techdraw", cad_techdraw.self_test),
                           ("techdraw_sheet", __import__("egm.cad.techdraw_sheet", fromlist=["self_test"]).self_test),
                           ("hub", __import__("egm.cad.ptk_hub", fromlist=["self_test"]).self_test),
                           ("shaft_cad", __import__("egm.cad.ptk_shaft", fromlist=["self_test"]).self_test),
                           ("materials", __import__("egm.materials", fromlist=["self_test"]).self_test),
                           ("tech_proc", __import__("egm.tech_proc", fromlist=["self_test"]).self_test),
                           ("materials_cfg", __import__("egm.materials", fromlist=["check_repo"]).check_repo),
                           ("srccheck", __import__("egm.srccheck", fromlist=["self_test"]).self_test),
                           ("join", __import__("egm.ptk_join", fromlist=["self_test"]).self_test),
                           ("shafts", shafts.self_test),
                           ("shafts_cfg", shafts.check_repo),
                           ("shaft_doc", shaft_doc.self_test),
                           ("design", ptk_design.self_test),
                           ("bearings", bearings.self_test),
                           ("bearings_catalog", bearings.check_repo)):
            try:
                test()
            except AssertionError as e:
                fails.append(f"{name}.self_test: {e!r}")
            except Exception as e:      # CP-45: не AssertionError — тоже строка в checks.md, прогон идёт
                import traceback
                f = traceback.extract_tb(e.__traceback__)[-1]
                fails.append(f"{name}.self_test: {e!r} ({f.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{f.lineno})")
        fails += fea.check_registry()      # CP-139 (Д-155): registry.yaml — производный индекс
        try:
            prods = config.load(config.cfg_file(APP, "configs.products"))
            prices = config.load(config.cfg_file(APP, "configs.vendor_prices"))
            fails += products.check_app(APP, prods)   # Д-79: разделы продуктов есть в реестре
            fails += run_ptk(prices)
            fails += [f"l-кэш --l-cache-verify: {x}" for x in ptk._L_CACHE["bad"]]   # Д-213
            _rows = ptk_doc.load_specs(OUT / "specs") if (OUT / "specs").exists() else []
            if _rows:                                  # Д-202: схема и цены каталога
                _be, _bw = bearings.validate(prices.get("bearings") or {},
                                             used={r["bearing"] for r in _rows if r.get("bearing")})
                fails += [f"bearings: {x}" for x in _be]
                print(f"bearings: записей {len(prices.get('bearings') or {})}, "
                      f"ошибок {len(_be)}, предупреждений {len(_bw)}")
            cfg_path = OUT / "specs"
            rows = ptk_doc.load_specs(cfg_path) if cfg_path.exists() else None
            if mode == "all":           # шаг 2 — по свежим исполнениям шага 1
                fails += run_design(rows)
            if cfg_path.exists():
                fails += products.check(prods,
                                        ptk_doc.load_specs(cfg_path))
            if mode == "all":
                fails += run_catalog(prices)
        except (KeyError, ValueError, TypeError) as e:
            fails.append(f"входные конфигурации: {e!r}")
    elif mode == "design":              # шаг 2 — по ОПУБЛИКОВАННОМУ шагу 1 (Д-79)
        cfg_path = SPECS
        rows = ptk_doc.load_specs(cfg_path) if cfg_path.exists() else None
        fails += run_design(rows, require=True)
    # TODO(CP-03): cost.report(); TODO(CP-04): машины по naming.MACHINES (HMC + VMC)
    write("reports", "checks.md", "# Проверки прогона (code-first, НЕ ПРАВИТЬ РУКАМИ)\n\n"
          + ("\n".join(f"- {f}" for f in fails) or "все пройдены") + "\n")
    ok = not fails
    print("OK" if ok else "FAIL", *fails, sep="\n")
    if "--publish" in args:
        publish(ok)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
