#!/bin/sh
# floor-v4-report-daily.sh: run tools/floor_v4_vs_current_report.py for one UTC day and write
# /data/mal/hunt-1008/push-1016/hunt29/p1/FLOOR-v4-vs-current-<day>.md (tmp + mv). Read-only on every input.
# Usage: floor-v4-report-daily.sh [DAY] [--switch-utc ISO] [--baseline-sol-per-day X]   (DAY default: yesterday UTC)
# A report with missing input or a missing checkpoint value is moved to ...-INCOMPLETE.md (never to the normal name) and the tool's exit code is returned.
set -u
REPO=${REPO:-$(cd "$(dirname "$0")/../.." && pwd)}
PY=${PY:-/data/mal/venv/bin/python}
OUTDIR=${OUTDIR:-/data/mal/hunt-1008/push-1016/hunt29/p1}
DAY=${1:-}
if [ -z "$DAY" ]; then DAY=$(date -u -d yesterday +%F); else shift; fi
TMP=$(mktemp "$OUTDIR/.FLOOR-v4-report.XXXXXX") || exit 2
"$PY" -B "$REPO/tools/floor_v4_vs_current_report.py" --day "$DAY" --out "$TMP" "$@"
RC=$?
if [ "$RC" -eq 0 ]; then FINAL="$OUTDIR/FLOOR-v4-vs-current-$DAY.md"; else FINAL="$OUTDIR/FLOOR-v4-vs-current-$DAY-INCOMPLETE.md"; fi
chmod 0644 "$TMP"
mv "$TMP" "$FINAL" || exit 2
echo "$FINAL"
sha256sum "$FINAL"
exit "$RC"
