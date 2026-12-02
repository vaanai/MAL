#!/bin/sh
# floor-v4-report-daily.sh: run tools/floor_v4_vs_current_report.py for one UTC day AND the two days before it (carry-forward: "open" paper outcomes of D-1 and D-2 resolve on the rerun),
# writing /data/mal/hunt-1008/push-1016/hunt29/p1/FLOOR-v4-vs-current-<day>.md (tmp + mv). Reads only the board and the recon JSON; never the osb live extract.
# Usage: floor-v4-report-daily.sh [DAY] [--switch-utc ISO] [--baseline-sol-per-day X] [--recon-v2 PATH] [--recon-v4 PATH]   (DAY default: yesterday UTC; all flags go to the tool for each of the 3 days, each day picks its side by the switch; --recon PATH is a single-recon override and is refused on a switch day). The GO pins the arguments, --switch-utc included.
# A good report is FLOOR-v4-vs-current-<day>.md and removes a stale FLOOR-v4-vs-current-<day>-INCOMPLETE.md. A failed run is written to ...-INCOMPLETE.md and never to the normal name; a good file
# from an earlier run is then NOT current and the line says so. Stdout: one line per day "CURRENT <path>" / "NOT CURRENT (INCOMPLETE) <path>" plus sha256. Exit code = the exit code of DAY itself.
set -u
REPO=${REPO:-$(cd "$(dirname "$0")/../.." && pwd)}
PY=${PY:-/data/mal/venv/bin/python}
OUTDIR=${OUTDIR:-/data/mal/hunt-1008/push-1016/hunt29/p1}
DAY=${1:-}
if [ -z "$DAY" ]; then DAY=$(date -u -d yesterday +%F); else shift; fi
MAINRC=0
for K in 0 1 2; do
  D=$(date -u -d "$DAY - $K day" +%F) || exit 2
  TMP=$(mktemp "$OUTDIR/.FLOOR-v4-report.XXXXXX") || exit 2
  "$PY" -B "$REPO/tools/floor_v4_vs_current_report.py" --day "$D" --out "$TMP" "$@"
  RC=$?
  GOOD="$OUTDIR/FLOOR-v4-vs-current-$D.md"
  BAD="$OUTDIR/FLOOR-v4-vs-current-$D-INCOMPLETE.md"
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
