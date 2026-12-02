#!/bin/sh
# floor-v4-report-daily.sh: run tools/floor_v4_vs_current_report.py for one UTC day AND the two days before it (carry-forward: "open" paper outcomes of D-1 and D-2 resolve on the rerun),
# writing /data/mal/hunt-1008/push-1016/hunt29/p1/FLOOR-v4-vs-current-<day>.md (tmp + mv). Reads only the board and the recon JSON; never the osb live extract.
# Usage: floor-v4-report-daily.sh [DAY] [--switch-utc ISO] [--baseline-sol-per-day X] [--recon-v2 PATH] [--recon-v4 PATH]   (DAY is the first argument, YYYY-MM-DD; when the first argument is missing or starts with '-' DAY is yesterday UTC; a first argument that is neither a flag nor a valid date is refused with an INCOMPLETE file; all flags go to the tool for each of the 3 days, each day picks its side by the switch; --recon PATH is a single-recon override and is refused on a switch day). The GO pins the arguments, --switch-utc included.
# A good report is FLOOR-v4-vs-current-<day>.md and removes a stale FLOOR-v4-vs-current-<day>-INCOMPLETE.md. A failed run is written to ...-INCOMPLETE.md and never to the normal name; a good file
# from an earlier run is then NOT current and the line says so. Stdout: one line per day "CURRENT <path>" / "NOT CURRENT (INCOMPLETE) <path>" plus sha256. Exit code = the exit code of DAY itself.
set -u
REPO=${REPO:-$(cd "$(dirname "$0")/../.." && pwd)}
PY=${PY:-/data/mal/venv/bin/python}
OUTDIR=${OUTDIR:-/data/mal/hunt-1008/push-1016/hunt29/p1}
case "${1:-}" in
  ""|-*) DAY=$(date -u -d yesterday +%F) ;;
  *) DAY=$1; shift ;;
esac
# every failure writes a file with the reason: never a bare exit and never an empty file
mkdir -p "$OUTDIR" 2>/dev/null
case "$DAY" in
  [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) date -u -d "$DAY" +%F >/dev/null 2>&1 || DAYBAD=1 ;;
  *) DAYBAD=1 ;;
esac
if [ "${DAYBAD:-0}" = 1 ]; then
  SAFE=$(printf '%s' "$DAY" | tr -c 'A-Za-z0-9_.-' '_' | cut -c1-40)
  BAD="$OUTDIR/FLOOR-v4-vs-current-$SAFE-INCOMPLETE.md"
  printf '# FLOOR v4 vs current rule, %s: INCOMPLETE\n\nMISSING INPUT: DAY must be YYYY-MM-DD (first argument), got a value that is not a valid date.\n\nNo number was invented. Paper only; not a gate read.\n' "$SAFE" > "$BAD"
  echo "NOT CURRENT (INCOMPLETE) $BAD"
  exit 2
fi
MAINRC=0
for K in 0 1 2; do
  D=$(date -u -d "$DAY - $K day" +%F) || exit 2
  TMP=$(mktemp "$OUTDIR/.FLOOR-v4-report.XXXXXX") || exit 2
  GOOD="$OUTDIR/FLOOR-v4-vs-current-$D.md"
  BAD="$OUTDIR/FLOOR-v4-vs-current-$D-INCOMPLETE.md"
  "$PY" -B "$REPO/tools/floor_v4_vs_current_report.py" --day "$D" --out "$TMP" "$@"
  RC=$?
  # rc 0 with nothing written (e.g. --help passed through) is not a report: treat it as a failure so a good file is never replaced by an empty one
  if [ "$RC" -eq 0 ] && [ ! -s "$TMP" ]; then RC=4; fi
  # a tool that failed before it wrote anything (or an interpreter that did not start) still gets a reason in the file
  if [ "$RC" -ne 0 ] && [ ! -s "$TMP" ]; then
    printf '# FLOOR v4 vs current rule, %s: INCOMPLETE\n\nMISSING INPUT: the report tool exited %s before it wrote a report (interpreter missing, bad arguments or an uncaught error); see the job log for the one-line stderr reason. The wrapper wrote this text.\n\nNo number was invented. Paper only; not a gate read.\n' "$D" "$RC" > "$TMP"
  fi
  chmod 0644 "$TMP"
  if [ "$RC" -eq 0 ]; then
    mv "$TMP" "$GOOD" || exit 2
    rm -f "$BAD"
    echo "CURRENT $GOOD"
    sha256sum "$GOOD"
  else
    mv "$TMP" "$BAD" || exit 2
    if [ -f "$GOOD" ]; then echo "NOT CURRENT (INCOMPLETE; an older $GOOD exists and is stale) $BAD"; else echo "NOT CURRENT (INCOMPLETE) $BAD"; fi
    sha256sum "$BAD"
  fi
  if [ "$K" -eq 0 ]; then MAINRC=$RC; fi
done
exit "$MAINRC"
