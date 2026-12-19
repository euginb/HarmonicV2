"""fea_archive — перенос результатов МКЭ из fea/ в архив fea/archive/ (Д-257).

    python tools/fea_archive.py                # показать, что будет перенесено (dry-run)
    python tools/fea_archive.py --apply        # перенести: fea/<ID> → fea/archive/<ID>
    python tools/fea_archive.py --restore      # вернуть: fea/archive/<ID> → fea/<ID>
    python tools/fea_archive.py --pattern MT8  # что искать в имени папки (по умолчанию MT8)
    python tools/fea_archive.py --self-test

Зачем: прогон K-mono с заделкой у зубьев (Д-256) дал C вне [0.7; 1.4]; Д-257 меняет ГУ зубьев
на шарнир (pin) и деки пересобираются. Папки исполнений, в имени которых есть MT8 (монолит),
переносятся в fea/archive/, чтобы новый прогон их не затёр.

Архив — три уровня вложенности (fea/archive/<ID>/<форма>/result.yaml), поэтому шаблоны
реестра и очереди (*/*/result.yaml, */*/request.yaml) архив не подхватывают: после --apply
реестр fea/registry.yaml пересобирается (write_registry), а строки этих исполнений в нём
пропадают до нового прогона. --restore возвращает папки обратно (конфликт — не переносим,
пишем в skipped). Переносятся только каталоги верхнего уровня fea/; служебные (_stale, _V,
archive) не трогаются.
"""
import argparse
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FEA = ROOT / "fea"
ARCH = FEA / "archive"
SKIP = {"archive", "_stale", "_V", "_ref"}


def candidates(fea=FEA, pat="MT8"):
    """Каталоги верхнего уровня fea/, в имени которых есть pat (служебные — мимо)."""
    if not fea.exists():
        return []
    return sorted(p for p in fea.iterdir()
                  if p.is_dir() and pat in p.name and p.name not in SKIP)


def apply(fea=FEA, arch=None, pat="MT8", dry=False):
    """fea/<ID> → fea/archive/<ID>. -> (перенесено, пропущено[(имя, причина)])."""
    arch = arch or fea / "archive"
    moved, skip = [], []
    for p in candidates(fea, pat):
        dst = arch / p.name
        if dst.exists():
            skip.append((p.name, "уже есть в архиве"))
            continue
        moved.append(p.name)
        if not dry:
            arch.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(dst))
    if not dry and moved:
        from egm import fea as feam
        feam.write_registry(fea)
    return moved, skip


def restore(fea=FEA, arch=None, pat="MT8", dry=False):
    """fea/archive/<ID> → fea/<ID>. -> (возвращено, пропущено[(имя, причина)])."""
    arch = arch or fea / "archive"
    back, skip = [], []
    for p in sorted(arch.iterdir()) if arch.exists() else []:
        if not p.is_dir() or pat not in p.name:
            continue
        dst = fea / p.name
        if dst.exists():
            skip.append((p.name, "уже есть в fea/"))
            continue
        back.append(p.name)
        if not dry:
            shutil.move(str(p), str(dst))
    if not dry and back:
        from egm import fea as feam
        feam.write_registry(fea)
    return back, skip


def self_test():
    with tempfile.TemporaryDirectory() as tmp:
        fea = Path(tmp) / "fea"
        (fea / "PTK-010-R8X21-MT8-19EF1A" / "M_ov-1").mkdir(parents=True)
        (fea / "PTK-010-R8X21-MT8-19EF1A" / "M_ov-1" / "check.yaml").write_text("x", encoding="utf-8")
        (fea / "PTK-010-R6X8-10M5P2-F95440" / "M_ov-1").mkdir(parents=True)
        (fea / "PTK-010-R6X8-10M5P2-F95440" / "M_ov-1" / "check.yaml").write_text("x", encoding="utf-8")
        names = lambda: sorted(q.parent.parent.name for q in fea.glob("*/M_ov-1/check.yaml"))
        mv, sk = apply(fea=fea, dry=True)
        assert mv == ["PTK-010-R8X21-MT8-19EF1A"] and not sk and (fea / mv[0]).exists()
        mv, sk = apply(fea=fea)
        assert mv == ["PTK-010-R8X21-MT8-19EF1A"] and not sk, (mv, sk)
        assert (fea / "archive" / mv[0] / "M_ov-1" / "check.yaml").exists()
        assert not (fea / mv[0]).exists()
        assert names() == ["PTK-010-R6X8-10M5P2-F95440"], names()
        assert "runs: []" in (fea / "registry.yaml").read_text(encoding="utf-8")
        mv2, sk = apply(fea=fea)
        assert not mv2 and not sk
        back, sk = restore(fea=fea)
        assert back == ["PTK-010-R8X21-MT8-19EF1A"] and not sk, (back, sk)
        assert names() == ["PTK-010-R6X8-10M5P2-F95440", "PTK-010-R8X21-MT8-19EF1A"], names()
    return True


def main(argv):
    ap = argparse.ArgumentParser(description="архив результатов МКЭ: fea/<ID> → fea/archive/<ID> (Д-257)")
    ap.add_argument("--apply", action="store_true", help="перенести папки в fea/archive/")
    ap.add_argument("--restore", action="store_true", help="вернуть папки из fea/archive/")
    ap.add_argument("--pattern", default="MT8", help="подстрока имени папки (по умолчанию MT8)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        print(self_test())
        return 0
    if a.apply and a.restore:
        ap.error("--apply и --restore — взаимоисключающие")
    if a.restore:
        back, sk = restore(pat=a.pattern, dry=False)
        print(f"возвращено из архива: {len(back)}")
        for name, why in sk:
            print(f"  пропущено {name}: {why}")
        return 1 if sk else 0
    dry = not a.apply
    mv, sk = apply(pat=a.pattern, dry=dry)
    tag = "будет перенесено" if dry else "перенесено в fea/archive/"
    print(f"{tag}: {len(mv)} (шаблон «{a.pattern}»)" + (" — dry-run, для переноса --apply" if dry else ""))
    for name in mv:
        print(f"  {name}")
    for name, why in sk:
        print(f"  пропущено {name}: {why}")
    if not dry and mv:
        print("реестр fea/registry.yaml пересобран (архив в него не входит)")
    return 1 if sk else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
