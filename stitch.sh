#!/bin/sh
# ./stitch.sh SESSION... : pull each game's video from the ooz store and tile them into grid.mp4.
# Every game prints its MP4 (base64) on stdout and its result on stderr; ooz keeps both as blobs on this computer.
# When a game ends, its tile freezes and turns green (reached the exit), red (died) or grey (ran out of moves).
# Needs: ooz, jq, ffmpeg. The number of sessions must be a square (9, 16, 100, ...).
set -eu
[ $# -gt 0 ] || { echo "usage: $0 SESSION..." >&2; exit 2; }
n=$#
side=$(awk -v n="$n" 'BEGIN { s = int(sqrt(n) + 0.5); print (s * s == n) ? s : 0 }')
[ "$side" -gt 0 ] || { echo "$n videos do not make a square grid" >&2; exit 2; }
HOLD=2                                   # seconds every tile stays on its end card after the longest game
# The grid is scaled down to fit in 1920x1080, keeping its aspect (10x10 of 320x240 tiles becomes 1440x1080).
FIT="scale=w='min(iw,1920)':h='min(ih,1080)':force_original_aspect_ratio=decrease:force_divisible_by=2"

blob() { ooz show "$1" --json | jq -r "(.stop // .made_by.stop).data.$2"; }
mkdir -p clips
i=0 longest=0
for s in "$@"; do
  ooz cat "$(blob "$s" stdout)" | base64 -d > "clips/$i.mp4"
  outcome=$(ooz cat "$(blob "$s" stderr)" | sed -n 's/^E1M1 \([a-z-]*\) .*/\1/p' | tail -1)
  case "$outcome" in exit) color=green ;; dead) color=red ;; *) color=gray ;; esac
  dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "clips/$i.mp4")
  echo "$i $color $dur" >> clips/.meta.$$
  longest=$(awk -v a="$longest" -v b="$dur" 'BEGIN { print (b > a) ? b : a }')
  echo "$s: ${outcome:-?} (${dur}s)"
  i=$((i + 1))
done

inputs="" graph="" stack=""
while read -r i color dur; do
  pad=$(awk -v l="$longest" -v d="$dur" -v h="$HOLD" 'BEGIN { print l - d + h }')
  inputs="$inputs -i clips/$i.mp4"
  graph="$graph[$i:v]tpad=stop_mode=clone:stop_duration=$pad,drawbox=c=$color@0.5:t=fill:enable='gte(t,$dur)'[v$i];"
  stack="$stack[v$i]"
done < clips/.meta.$$
rm -f clips/.meta.$$

layout="" r=0
while [ $r -lt "$side" ]; do
  c=0
  while [ $c -lt "$side" ]; do layout="$layout|$((c * 320))_$((r * 240))"; c=$((c + 1)); done
  r=$((r + 1))
done

# shellcheck disable=SC2086
ffmpeg -loglevel error -y $inputs -filter_complex "${graph}${stack}xstack=inputs=$n:layout=${layout#|}:fill=black,$FIT" \
  -c:v libx264 -crf 23 -pix_fmt yuv420p grid.mp4
echo "grid.mp4: ${side}x${side} from $n games"
