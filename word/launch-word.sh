#!/bin/sh
# ./launch-word.sh NODE GRID_W GRID_H WORD [N] [ooz fork options...] > sessions.txt
# Start one pixel agent per tile and print the session IDs in tile order (row by row) once all have started.
# N (default GRID_W x GRID_H) leaves the last row short, e.g. 1337 on 64x21.
# A start on a remote backend takes a while (`ooz fork -d` returns when the harness runs, ~17 s on Boat), so the
# starts overlap: a new one begins every 60/PER_MIN seconds without waiting for the others.
# PER_MIN defaults to 30, what Boat's $100 plan includes (it stops extra ones at 90 a minute).
# Each tile's ID lands in tiles/INDEX.id; a tile that already has one is skipped, so running it again fills the holes.
# A start that fails is tried again 5 times, 20 s apart.
set -eu
[ $# -ge 4 ] || { echo "usage: $0 NODE GRID_W GRID_H WORD [N] [ooz fork options...]" >&2; exit 2; }
node=$1 gw=$2 gh=$3 word=$4
shift 4
n=$((gw * gh))
case "${1:-}" in ''|-*) ;; *) n=$1; shift ;; esac
PER_MIN=${PER_MIN:-30}
gap=$(awk -v p="$PER_MIN" 'BEGIN { printf "%.2f", 60 / p }')
mkdir -p tiles

start() {   # start tile $1, retrying
  i=$1 r=$(($1 / gw)) c=$(($1 % gw)) try=1
  shift
  while :; do
    if ooz fork "$node" -n 1 -d -q -e PIXEL_ROW=$r -e PIXEL_COL=$c -e GRID_W=$gw -e GRID_H=$gh -e WORD="$word" "$@" \
        > "tiles/$i.tmp" 2>> "tiles/$i.err" && [ -s "tiles/$i.tmp" ]; then
      mv "tiles/$i.tmp" "tiles/$i.id"
      return 0
    fi
    [ "$try" -ge 5 ] && { echo "r${r}c${c}: 5 failed starts" >&2; return 1; }
    try=$((try + 1))
    sleep 20
  done
}

i=0 launched=0
while [ "$i" -lt "$n" ]; do
  if [ ! -s "tiles/$i.id" ]; then
    start "$i" "$@" &
    launched=$((launched + 1))
    [ $((launched % 20)) -eq 0 ] && echo "$launched starts begun ($((i + 1)) / $n tiles)" >&2
    sleep "$gap"
  fi
  i=$((i + 1))
done
wait
missing=0 i=0
while [ "$i" -lt "$n" ]; do
  if [ -s "tiles/$i.id" ]; then cat "tiles/$i.id"; else echo "r$((i / gw))c$((i % gw)): no session" >&2; missing=$((missing + 1)); fi
  i=$((i + 1))
done
echo "$((n - missing)) / $n tiles running" >&2
[ "$missing" -eq 0 ]
