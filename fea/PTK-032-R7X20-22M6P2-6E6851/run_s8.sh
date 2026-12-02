#!/usr/bin/env bash
# run_s8.sh — полный прогон S8 (rev17.0) для PTK-032-R7X20-22M6P2-6E6851.
#
# Что делает:
#   1) preflight: деки 6 шагов (S8: + m4/m6-radial), *NODE FILE (нужен .frd), имена шагов;
#   2) прогон каждой деки в своём каталоге S7/out/<дека>/ (ccx -i <дека>-job.inp);
#   3) контроль «Job finished» в .out (иначе — ошибка с хвостом лога);
#   4) разбор .dat + .frd через tools/fea_parse.py -> S8/out/<дека>/result.yaml
#   5) манифест с sha256 дек и сводка.
#
# Запуск (из любого каталога):
#   ./run_s8.sh                     # K-free + K-pack
#   ./run_s8.sh --all               # + M_ov-1
#   ./run_s8.sh --cases K-free      # только одна (по ключу из имени каталога)
#   ./run_s8.sh --dry-run           # ничего не запускать, показать план
#   ./run_s8.sh --no-parse          # только прогон
#   CCX=/opt/ccx_2.22/ccx ./run_s8.sh
#
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
OUT="$HERE/S8/out"
CCX="${CCX:-}"
DRY=0
PARSE=1
ALL=0
CASES=()

DEFAULT_CASES=("M_ov-1-K-free" "M_ov-1-K-pack")

die() { echo "ОШИБКА: $*" >&2; exit 1; }

usage() { sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
  case "$1" in
    --all) ALL=1; shift ;;
    --dry-run) DRY=1; shift ;;
    --no-parse) PARSE=0; shift ;;
    --out) OUT="$2"; shift 2 ;;
    --ccx) CCX="$2"; shift 2 ;;
    --cases) shift; while [ $# -gt 0 ] && [ "${1#-}" = "$1" ]; do CASES+=("$1"); shift; done ;;
    -h|--help) usage; exit 0 ;;
    *) die "неизвестный аргумент: $1 (см. --help)" ;;
  esac
done

[ ${#CASES[@]} -gt 0 ] || CASES=("${DEFAULT_CASES[@]}")
if [ "$ALL" = 1 ]; then CASES+=("M_ov-1"); fi

# --- ключ -> каталог деки
resolve_case() {
  local key="$1" d
  for d in "$HERE"/*/; do
    d=${d%/}
    case "$(basename "$d")" in
      *"$key"*) [ -f "$d/job.inp" ] && { echo "$d"; return 0; } ;;
    esac
  done
  return 1
}

# --- ccx
if [ -z "$CCX" ] && [ "$DRY" = 0 ]; then
  for b in ccx ccx_2.22 ccx_2.21 ccx_2.20 ccx.exe; do
    if command -v "$b" >/dev/null 2>&1; then CCX=$(command -v "$b"); break; fi
  done
  [ -n "$CCX" ] || die "ccx не найден в PATH; задайте CCX=/путь/к/ccx"
fi

PY=$(command -v python3 || command -v python || true)
[ -n "$PY" ] || { [ "$PARSE" = 1 ] && die "python не найден, а разбор включён (--no-parse отключает)"; }

mkdir -p "$OUT"
MAN="$OUT/manifest.txt"

echo "S8: прогон $(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "деки:  $HERE"
echo "ccx:   ${CCX:-<dry-run>}"
echo "куда:  $OUT"
echo

{ echo "# S8 manifest $(date '+%Y-%m-%d %H:%M:%S %Z')"
  echo "# ccx: ${CCX:-dry-run}"
  echo "# root: $HERE"; } > "$MAN"

FAIL=0
OK=0
SUMMARY=()

for key in "${CASES[@]}"; do
  dir=$(resolve_case "$key") || { echo "  [!] дека не найдена: $key"; FAIL=$((FAIL+1)); continue; }
  name=$(basename "$dir")
  deck="$dir/job.inp"
  work="$OUT/$name"
  job="$name-job"

  echo "== $name"

  # --- preflight
  head -3 "$deck" | grep -q "fea_inp" || { echo "  [!] в деке нет шапки tools/fea_inp.py — не наша дека"; FAIL=$((FAIL+1)); continue; }
  steps=$(grep -c "^\*STEP" "$deck")
  if [ "$steps" -ne 6 ]; then
    echo "  [!] в деке $steps шагов вместо 6 (S8 = S7 + m4-radial, m6-radial):"
    echo "      пересобрать: python tools/fea_inp.py --all"
    FAIL=$((FAIL+1)); continue
  fi
  if ! grep -q "^\*NODE FILE" "$deck"; then
    echo "  [!] нет *NODE FILE — не будет .frd, сверка по сечению невозможна (Д-169)"
    FAIL=$((FAIL+1)); continue
  fi
  if ! grep -q "^\*\* step:" "$deck"; then
    echo "  [!] нет меток «** step:» — fea_parse не сопоставит шаги с harm_expect"
    FAIL=$((FAIL+1)); continue
  fi
  if ! grep -q "NSET=NRING" "$deck"; then
    echo "  [!] нет NRING — дека не от инструмента"
    FAIL=$((FAIL+1)); continue
  fi
  sha=$(sha256sum "$deck" | awk '{print $1}')
  echo "  дек: $steps шагов, sha256 ${sha:0:16}…"
  echo "$name  $sha  $deck" >> "$MAN"

  if [ "$DRY" = 1 ]; then
    echo "  [dry] cd $work && ${CCX:-ccx} -i $job"
    SUMMARY+=("$name  dry-run  $steps шагов")
    continue
  fi

  # --- прогон
  mkdir -p "$work"
  rm -f "$work/$job".dat "$work/$job".frd "$work/$job".sta "$work/$job".cvg "$work/$job".12d
  rm -f "$work/$job".inp.dat "$work/$job".inp.sta "$work/$job".inp.cvg "$work/$job".inp.frd
  cp -f "$deck" "$work/$job.inp"
  : > "$work/$job.out"
  ( cd "$work" && "$CCX" -i "$job" > "$job.out" 2>&1 )
  rc=$?

  if [ $rc -ne 0 ]; then
    echo "  [!] ccx вернул код $rc; хвост лога:"
    tail -5 "$work/$job.out" | sed 's/^/      /'
    SUMMARY+=("$name  FAIL rc=$rc  —")
    FAIL=$((FAIL+1)); continue
  fi
  if grep -q '\*ERROR' "$work/$job.out"; then
    echo "  [!] ccx: $(grep -m1 '\*ERROR' "$work/$job.out" | sed 's/^ *//')"
    SUMMARY+=("$name  FAIL *ERROR  —")
    FAIL=$((FAIL+1)); continue
  fi
  if ! grep -q "Job finished" "$work/$job.out"; then
    echo "  [!] в .out нет «Job finished»; хвост лога:"
    tail -5 "$work/$job.out" | sed 's/^/      /'
    SUMMARY+=("$name  FAIL нет Job finished  —")
    FAIL=$((FAIL+1)); continue
  fi

  dat="$work/$job.dat"
  [ -s "$dat" ] || { echo "  [!] .dat пуст или отсутствует"; SUMMARY+=("$name  FAIL нет .dat  —"); FAIL=$((FAIL+1)); continue; }
  frd="$work/$job.frd"
  [ -s "$frd" ] || { echo "  [!] .frd пуст или отсутствует (нужен *NODE FILE)"; SUMMARY+=("$name  FAIL нет .frd  —"); FAIL=$((FAIL+1)); continue; }

  line="$name  ok  шагов: $steps"

  # --- разбор (.dat + .frd: база сверки — среднее по сечению, Д-169)
  if [ "$PARSE" = 1 ]; then
    if "$PY" "$ROOT/tools/fea_parse.py" --inp "$work/$job.inp" --dat "$dat" --frd "$frd" \
         -o "$work/result.yaml" > "$work/parse.log" 2>&1; then
      leak=$("$PY" - "$work/result.yaml" <<'PY' 2>/dev/null || true
import re,sys
t=open(sys.argv[1],encoding='utf-8').read()
v=re.findall(r'leak:\s*([0-9.eE+-]+)',t)
print(v[0] if v else '—')
PY
)
      okc=$(grep -c "basis=section ok=True" "$work/parse.log" 2>/dev/null || echo 0)
      line="$line  leak(шаг1): ${leak:-—}  сверка ok: ${okc}/6  -> $work/result.yaml"
    else
      echo "  [!] fea_parse упал, см. $work/parse.log"
      tail -3 "$work/parse.log" | sed 's/^/      /'
      line="$line  разбор FAIL"
      FAIL=$((FAIL+1))
    fi
  fi

  echo "  готово: $work"
  SUMMARY+=("$line")
  OK=$((OK+1))
done

echo
echo "── сводка ─────────────────────────────────────────────"
for l in "${SUMMARY[@]:-}"; do [ -n "$l" ] && echo "  $l"; done
echo "  успешно: $OK, ошибок: $FAIL"
echo "  результаты: $OUT"
echo "  манифест:   $MAN"

[ "$FAIL" -eq 0 ] || exit 1
