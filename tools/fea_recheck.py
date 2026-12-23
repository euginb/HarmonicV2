"""fea_recheck — пересчёт check.yaml + result.yaml по имеющимся .frd без ccx (Д-263).

Когда дека, ГУ и сетка не менялись, а поменялся эталон rows_w или критерий приёмки
(Д-263: Сен-Венан в T_m — ring_tw_edge_fea 0.63 в rows_w и cat.te; малая пара — по
невязке |got − ref| ≤ 2 % общего max, RES_MINOR), решать снова не нужно: check.yaml
и result.yaml пересобираются из того же job.frd.

    python tools/fea_recheck.py                  # все K-mono-заявки с job.frd
    python tools/fea_recheck.py --dry-run        # план: у кого .frd есть, у кого нет
    python tools/fea_recheck.py --id PTK-010-R8X21-MT8-19EF1A   # одна (или префикс ID)
    python tools/fea_recheck.py --force          # не проверять пару дека ↔ прогон
    python tools/fea_recheck.py --base <папка>   # другая папка прогонов (тест)
    python tools/fea_recheck.py --self-test

По каждому fea/<ID>/M_ov-1:
  1) пара «дека ↔ прогон»: sha256(job.inp) как есть, LF и CRLF == request.run.deck_sha
     (дека могла ходить через Windows: в репо LF, прогон по CRLF);
  2) tools/fea_rows.py --inp job.inp --frd job.frd -o check.yaml; перед заменой сверка
     w_max_fe с прежним check.yaml — тот же .frd (иначе отказ, check.yaml не тронут);
  3) tools/fea_result.py --request request.yaml --no-registry → result.yaml;
  4) один раз fea.write_registry() и сводка приёмки Д-263.

Только K-mono (монолит, объёмная дека C3D20R, Д-255). Сборный венец на болтах
(K-free / K-pack, кольцо B32) разбирает СТАРЫЙ tools/fea_parse.py — не этот инструмент.
.frd в репозиторий не входит (fea/**/job.frd в .gitignore) — запускать там, где они лежат.
"""
import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from egm import fea                                    # noqa: E402

ROWS = ROOT / "tools/fea_rows.py"
RESULT = ROOT / "tools/fea_result.py"

# ожидание приёмки Д-263 (диагностика, не критерий приёмки): C_w1 0.97…1.06, m = 4 1.00…1.015
C_LO, C_HI = 0.97, 1.06
M4_LO, M4_HI = 1.000, 1.015
RES_MAX = 0.02          # = tools/fea_rows.py: RES_MINOR (Д-263)


def sha_cands(p):
    """sha256 файла: как есть, только LF и только CRLF (переводы строк — не смена деки)."""
    b = Path(p).read_bytes()
    bn = b.replace(b"\r\n", b"\n")
    return {hashlib.sha256(x).hexdigest() for x in (b, bn, bn.replace(b"\n", b"\r\n"))}


def is_mono(deck):
    """K-mono (монолит, объёмная дека) — по шапке деки, как в tools/fea_run_one.py."""
    return '"case": "K-mono"' in Path(deck).read_text(encoding="utf-8", errors="replace")[:20000]


def select(base, ids=()):
    """K-mono-заявки папки прогонов: [(каталог M_ov-1, request.yaml)]."""
    out = []
    for d in sorted(Path(base).glob("*/M_ov-1")):
        rp = d / "request.yaml"
        if not (rp.exists() and (d / "job.inp").exists() and (d / "load.yaml").exists()):
            continue
        name = d.parent.name
        if ids and not any(name == i or name.startswith(i) for i in ids):
            continue
        if not is_mono(d / "job.inp"):
            continue
        out.append((d, rp))
    return out


def m4_range(chk):
    """min/max ratio гармоники m = 4 по рядам check.yaml (Диагностика Д-263)."""
    v = []
    for r in chk.get("rows") or []:
        h = (r.get("harm") or {}).get(4)
        if isinstance(h, dict) and h.get("ratio") is not None:
            v.append(float(h["ratio"]))
    return (min(v), max(v)) if v else (None, None)


def _load(p):
    return (yaml.safe_load(Path(p).read_text(encoding="utf-8")) or {}) if Path(p).exists() else {}


def _fmt(x, nd=6):
    return f"{x:.{nd}f}" if isinstance(x, (int, float)) else "—"


def summary(done):
    """Таблица и сводка приёмки по пересчитанным каталогам; -> число ok."""
    print("сводка приёмки (Д-263):")
    print(f"{'ID':30} {'ok':>4} {'C_w1':>10} {'res_min':>8} {'m = 4':>15} {'status':>9} {'te':>5}")
    nok, cs, rms, m4s = 0, [], [], []
    outside, m4out = [], []
    for d in done:
        ch, rs = _load(d / "check.yaml"), _load(d / "result.yaml")
        ok = bool(ch.get("ok"))
        nok += ok
        c = (rs.get("C") or {}).get("w1")
        rmax = ch.get("res_max_minor")
        lo, hi = m4_range(ch)
        if isinstance(c, (int, float)):
            cs.append(c)
            if not C_LO <= c <= C_HI:
                outside.append(d.parent.name)
        if isinstance(rmax, (int, float)):
            rms.append(rmax)
        if lo is not None:
            m4s += [lo, hi]
            if lo < M4_LO or hi > M4_HI:
                m4out.append(d.parent.name)
        print(f"{d.parent.name:30} {('да' if ok else 'нет'):>4} {_fmt(c):>10} {_fmt(rmax, 5):>8} "
              f"{(f'{lo:.4f}…{hi:.4f}' if lo is not None else '—'):>15} "
              f"{(rs.get('status') or '—'):>9} {_fmt(rs.get('te'), 2):>5}")
    if cs:
        print(f"ok {nok}/{len(done)}; C_w1 {min(cs):.4f}…{max(cs):.4f}; "
              f"res_max_minor ≤ {max(rms) if rms else 0:.5f}; "
              f"m = 4 {min(m4s):.4f}…{max(m4s):.4f}" if m4s else
              f"ok {nok}/{len(done)}; C_w1 {min(cs):.4f}…{max(cs):.4f}")
    if outside:
        print(f" ! C_w1 вне {C_LO}…{C_HI}: {', '.join(outside)}")
    if m4out:
        print(f" ! m = 4 вне {M4_LO}…{M4_HI}: {', '.join(m4out)}")
    if rms and max(rms) > RES_MAX:
        print(f" ! res_max_minor > {RES_MAX}: см. строки выше")
    return nok


def main(argv):
    ap = argparse.ArgumentParser(
        description="пересчёт check.yaml + result.yaml по имеющимся .frd без ccx (Д-263)")
    ap.add_argument("--id", action="append", default=[], help="ID или префикс ID (можно несколько)")
    ap.add_argument("--base", default="", help="папка прогонов (по умолчанию fea/)")
    ap.add_argument("--dry-run", action="store_true", help="план без пересчёта")
    ap.add_argument("--force", action="store_true", help="не проверять пару дека ↔ прогон")
    ap.add_argument("--no-registry", action="store_true", help="не пересобирать реестр")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    base = Path(a.base).resolve() if a.base else ROOT / "fea"
    items = select(base, a.id)
    if not items:
        print("K-mono-заявок нет" + (f" по --id {', '.join(a.id)}" if a.id else ""))
        return 0
    todo, nofrd, bad_pair = [], [], []
    for d, rp in items:
        f = d / "job.frd"
        if not (f.exists() and f.stat().st_size):
            nofrd.append(d.parent.name)
            continue
        if not a.force:
            dsha = ((_load(rp).get("run") or {}).get("deck_sha") or "")
            if dsha and dsha not in sha_cands(d / "job.inp"):
                bad_pair.append(d.parent.name)
                continue
        todo.append((d, rp))
    print(f"K-mono-заявок: {len(items)}; с job.frd: {len(todo)}; без .frd: {len(nofrd)}"
          + (f"; дека ≠ прогон: {len(bad_pair)}" if bad_pair else ""))
    for n in nofrd:
        print(f" - нет .frd: {n}")
    for n in bad_pair:
        print(f" ! дека ≠ прогон (run.deck_sha): {n} (--force — не проверять)")
    if a.dry_run:
        for d, _ in todo:
            print(f" [dry] {d.parent.name}: check.yaml + result.yaml по job.frd")
        return 0
    done, fails = [], []
    for i, (d, rp) in enumerate(todo, 1):
        name = d.parent.name
        print(f"[{i}/{len(todo)}] {name}")
        old = _load(d / "check.yaml")
        newp = d / "check.new.yaml"
        rc = subprocess.call([sys.executable, str(ROWS), "--inp", str(d / "job.inp"),
                              "--frd", str(d / "job.frd"), "-o", str(newp)])
        if rc != 0 or not newp.exists():
            fails.append((name, "fea_rows упал (см. вывод выше)"))
            newp.unlink(missing_ok=True)
            continue
        new = _load(newp)
        w_old, w_new = old.get("w_max_fe"), new.get("w_max_fe")
        if (w_old is not None and isinstance(w_new, (int, float))
                and abs(w_new - float(w_old)) > 1e-9 * abs(float(w_old))):
            fails.append((name, f"w_max_fe {w_new:.4g} ≠ прежний {float(w_old):.4g} — другой .frd?"))
            newp.unlink(missing_ok=True)
            continue
        os.replace(newp, d / "check.yaml")
        rc2 = subprocess.call([sys.executable, str(RESULT), "--request", str(rp), "--no-registry"])
        if rc2 != 0:
            fails.append((name, "fea_result упал (см. вывод выше)"))
            continue
        done.append(d)
    if done and not a.no_registry:
        fea.write_registry(base)
        reg = fea.build_registry(base)
        us = sum(1 for x in reg.get("runs", []) if x.get("usable"))
        print(f"реестр {Path(base).name}/registry.yaml пересобран: runs {len(reg.get('runs', []))}, "
              f"usable {us}, calib_rev {reg.get('calib_rev')}")
    nok = summary(done) if done else 0
    for n, why in fails:
        print(f" ! {n}: {why}")
    good = bool(done) and not fails and not nofrd and not bad_pair and nok == len(done)
    if good:
        print(f"итог: {nok}/{len(done)} ok — приёмка Д-263 пройдена")
    else:
        print(f"итог: ok {nok}/{len(todo)}, отказов {len(fails)}, без .frd {len(nofrd)}, "
              f"дека ≠ прогон {len(bad_pair)}")
    return 0 if good else 1


def self_test():
    with tempfile.TemporaryDirectory() as t:
        p, q = Path(t) / "a.inp", Path(t) / "b.inp"
        p.write_bytes(b"x\r\ny\r\n")
        q.write_bytes(b"x\ny\n")
        assert sha_cands(p) == sha_cands(q), "LF/CRLF должны давать один набор sha"
        assert len(sha_cands(p)) == 2, sha_cands(p)
        m = Path(t) / "j.inp"
        m.write_text('** fea_inp {"case": "K-mono"}\n', encoding="utf-8")
        assert is_mono(m) and not is_mono(q), "K-mono — по шапке деки"
    assert m4_range({"rows": [{"row": 4, "harm": {4: {"ratio": 1.005}}}]}) == (1.005, 1.005)
    it = select(ROOT / "fea")
    assert it and all(is_mono(d / "job.inp") for d, _ in it), "K-mono-заявки не найдены"
    nf = sum(1 for d, _ in it if (d / "job.frd").exists())
    print(f"self-test OK: K-mono-заявок {len(it)}, с job.frd {nf}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
