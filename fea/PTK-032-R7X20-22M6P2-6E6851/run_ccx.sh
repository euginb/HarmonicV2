#!/usr/bin/env bash
# run_ccx.sh — все расчёты ccx исполнения PTK-032-R7X20-22M6P2-6E6851 (CP-139 1c, Д-170).
#
# Дека `job.inp` лежит в рабочем каталоге постановки, прогон идёт ТАМ ЖЕ:
#   ccx -i job  ->  job.dat / job.frd / job.out рядом с job.inp
# Разбор: result.yaml в том же каталоге. Номер прогона — в шапке деки `** run: N`.
#
#   ./run_ccx.sh                 # все подкаталоги с job.inp
#   ./run_ccx.sh --cases K-free  # только совпадающие по имени
#   ./run_ccx.sh --dry-run       # показать план, ничего не запускать
#   ./run_ccx.sh --no-parse      # только ccx, без разбора
#   CCX=/opt/ccx_2.22/ccx ./run_ccx.sh
#
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
CCX="${CCX:-}"; DRY=0; PARSE=1; CASES=()

die() { echo "ОШИБКА: $*" >&2; exit 1; }
usage() { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --no-parse) PARSE=0; shift ;;
    --cases) shift; while [ $# -gt 0 ] && [ "${1#-}" = "$1" ]; do CASES+=("$1"); shift; done ;;
    --ccx) CCX="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "неизвестный аргумент: $1 (см. --help)" ;;
  esac
done

for d in "$HERE"/*/; do [ -f "$d/job.inp" ] && DIRS+=("${d%/}"); done
[ ${#DIRS[@]} -gt 0 ] || die "нет ни одной деки job.inp в подкаталогах $HERE"

pick() {
  [ ${#CASES[@]} -eq 0 ] && return 0
  local n; n=$(basename "$1")
  for k in "${CASES[@]}"; do case "$n" in *"$k"*) return 0 ;; esac; done
  return 1
}

if [ -z "$CCX" ] && [ "$DRY" = 0 ]; then
  for b in ccx ccx_2.22 ccx_2.21 ccx_2.20 ccx.exe; do
    command -v "$b" >/dev/null 2>&1 && { CCX=$(command -v "$b"); break; }
  done
  [ -n "$CCX" ] || die "ccx не найден в PATH; задайте CCX=/путь/к/ccx"
fi
PY=$(command -v python3 || command -v python || true)
[ -n "$PY" ] || { [ "$PARSE" = 1 ] && die "python не найден, а разбор включён (--no-parse отключает)"; }

RUNS="$HERE/RUNS.md"
[ -f "$RUNS" ] || cat > "$RUNS" <<'MD'
# Журнал прогонов ccx

Деки и результаты — в рабочих каталогах постановки (CP-139 1c, Д-170). `job.dat`/`job.frd`
в git не входят (воспроизводимы), их sha256 — в таблице.

| прогон | дата | дека | шагов | sha256 деки | sha256 .dat | сверка ok |
|---|---|---|---|---|---|---|
MD

echo "ccx:   ${CCX:-<dry-run>}"
echo "корень: $HERE"
FAIL=0; OK=0; SUMMARY=()

for dir in "${DIRS[@]}"; do
  pick "$dir" || continue
  name=$(basename "$dir"); deck="$dir/job.inp"
  echo "== $name"
  grep -q '^\*\* fea_inp ' "$deck" || { echo "  [!] нет шапки tools/fea_inp.py"; FAIL=$((FAIL+1)); continue; }
  steps=$(grep -c '^\*STEP' "$deck")
  run=$(grep -m1 -oE '^\*\* run: *[0-9]+' "$deck" | grep -oE '[0-9]+$' || true)
  [ -n "${run:-}" ] || echo "  [!] в шапке нет «** run: N» (Д-170 п. 5)"
  sha=$(sha256sum "$deck" | awk '{print $1}')
  echo "  дек: $steps шагов, прогон ${run:-—}, sha256 ${sha:0:16}…"
  if [ "$DRY" = 1 ]; then
    echo "  [dry] cd $dir && ${CCX:-ccx} -i job"; SUMMARY+=("$name  dry-run  прогон ${run:-—}  $steps шагов"); continue
  fi

  rm -f "$dir/job.dat" "$dir/job.frd" "$dir/job.sta" "$dir/job.cvg" "$dir/job.12d" "$dir/job.inp.dat"
  ( cd "$dir" && "$CCX" -i job > job.out 2>&1 ); rc=$?
  if [ $rc -ne 0 ]; then echo "  [!] ccx вернул код $rc"; tail -5 "$dir/job.out" | sed 's/^/      /'; SUMMARY+=("$name  FAIL rc=$rc  —"); FAIL=$((FAIL+1)); continue; fi
  grep -q '^\*ERROR' "$dir/job.out" && { echo "  [!] ccx: $(grep -m1 '^\*ERROR' "$dir/job.out")"; SUMMARY+=("$name  FAIL *ERROR  —"); FAIL=$((FAIL+1)); continue; }
  grep -q "Job finished" "$dir/job.out" || { echo "  [!] в job.out нет «Job finished»"; tail -5 "$dir/job.out" | sed 's/^/      /'; SUMMARY+=("$name  FAIL нет Job finished  —"); FAIL=$((FAIL+1)); continue; }
  [ -s "$dir/job.dat" ] || { echo "  [!] job.dat пуст или отсутствует"; SUMMARY+=("$name  FAIL нет .dat  —"); FAIL=$((FAIL+1)); continue; }
  dsha=$(sha256sum "$dir/job.dat" | awk '{print $1}')
  line="$name  ok  прогон ${run:-—}  шагов: $steps"

  if [ "$PARSE" = 1 ]; then
    if [ -s "$dir/job.frd" ]; then
      "$PY" "$ROOT/tools/fea_parse.py" --inp "$deck" --dat "$dir/job.dat" --frd "$dir/job.frd" \
            -o "$dir/result.yaml" > "$dir/parse.log" 2>&1
    else
      echo "  [!] job.frd нет (нужен *NODE FILE) — разбор по краю, вердикт не засчитается"
      "$PY" "$ROOT/tools/fea_parse.py" --inp "$deck" --dat "$dir/job.dat" \
            -o "$dir/result.yaml" > "$dir/parse.log" 2>&1
    fi
    if [ $? -eq 0 ]; then
      okc=$(grep -c 'basis=section ok=True' "$dir/parse.log" 2>/dev/null || echo 0)
      line="$line  сверка ok: ${okc}"
      printf '| %s | %s | %s | %s | %s | %s | %s |\n' "${run:-—}" "$(date '+%Y-%m-%d %H:%M')" "$name" "$steps" "${sha:0:16}" "${dsha:0:16}" "${okc}" >> "$RUNS"
    else
      echo "  [!] fea_parse упал, см. $dir/parse.log"; tail -3 "$dir/parse.log" | sed 's/^/      /'
      line="$line  разбор FAIL"; FAIL=$((FAIL+1))
    fi
  fi
  echo "  готово: $dir"
  SUMMARY+=("$line"); OK=$((OK+1))
done

echo; echo "── сводка ─────────────────────────────────────────────"
for l in "${SUMMARY[@]:-}"; do [ -n "$l" ] && echo "  $l"; done
echo "  успешно: $OK, ошибок: $FAIL"
echo "  журнал: $RUNS"
[ "$FAIL" -eq 0 ] || exit 1
