#!/bin/sh
# ./launch.sh NODE N [ooz fork options...] > sessions.txt
# Start N games from NODE in batches, and print one session ID per line. Pass --rm (ooz 0.7.0+) to keep no snapshots.
# ooz starts at most 16 sessions per fork, and Boat's $100 plan allows 30 starts a minute (a rolling window).
# 14 every 32 seconds keeps any minute at 28 or fewer. Set BATCH and PAUSE for other limits.
set -eu
[ $# -ge 2 ] || { echo "usage: $0 NODE N [ooz fork options...]" >&2; exit 2; }
node=$1 total=$2
shift 2
BATCH=${BATCH:-14} PAUSE=${PAUSE:-32}
started=0
while [ "$started" -lt "$total" ]; do
  n=$((total - started))
  [ "$n" -gt "$BATCH" ] && n=$BATCH
  ids=$(ooz fork "$node" -n "$n" -d -q "$@")
  if [ -n "$ids" ]; then printf '%s\n' "$ids"; fi
  started=$((started + $(printf '%s\n' "$ids" | grep -c .)))
  echo "$started / $total started" >&2
  if [ "$started" -lt "$total" ]; then sleep "$PAUSE"; fi
done
