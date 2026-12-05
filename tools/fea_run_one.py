"""Один расчёт МКЭ по заявке (точка расширения, Д-184).

Заявка уже содержит ключ и параметры постановки. Сюда подключается решатель конкретного
исполнения (скрипт препроцессора/решателя/постпроцессора); на выходе — result.yaml по
схеме egm/fea.py (REQ) со status accepted и C = МКЭ/формула, затем registry пересобирается.
"""
import argparse
import sys
from pathlib import Path

import yaml


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--request", required=True)
    a = ap.parse_args(argv)
    req = yaml.safe_load(Path(a.request).read_text(encoding="utf-8")) or {}
    print(f"заявка {req.get('config')} · {req.get('form')} · hash {req['key']['hash']}")
    print("решатель не подключён: заполните tools/fea_run_one.py (Д-184),")
    print("результат — fea/<ID>/<форма>/result.yaml по схеме egm/fea.py")
    return 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
