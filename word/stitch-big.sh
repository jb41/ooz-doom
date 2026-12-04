#!/bin/sh
# ./stitch-big.sh GRID_W SESSION... : like stitch-word.sh, for walls too big for one ffmpeg (1337 tiles on 64x21).
# Row by row: each row's clips are shrunk to TILE_W x TILE_H, padded to the same length and laid side by side; then the
# rows are stacked. Writes word-4k.mp4 (GRID_W x TILE_W wide) and word.mp4 (fit to 1920x1080), holding the photo HOLD s.
# A tile without a video is grey; a short last row is black on the right. Needs: ooz, jq, ffmpeg.
set -eu
[ $# -ge 2 ] || { echo "usage: $0 GRID_W SESSION..." >&2; exit 2; }
gw=$1
shift
n=$#
gh=$(( (n + gw - 1) / gw ))
TW=${TILE_W:-60} TH=${TILE_H:-44} HOLD=${HOLD:-4} JOBS=${JOBS:-4}   # even tile sizes: yuv420p needs them
mkdir -p clips rows
i=0
for s in "$@"; do
  if [ ! -s "clips/$i.mp4" ]; then
    blob=$(ooz show "$s" --json | jq -r '(.stop // .made_by.stop).data.stdout // empty')
    if [ -z "$blob" ] || ! ooz cat "$blob" | base64 -d > "clips/$i.mp4" 2>/dev/null || [ ! -s "clips/$i.mp4" ]; then
      echo "tile $i ($s): no video, grey tile" >&2
      ffmpeg -loglevel error -y -f lavfi -i "color=c=0x606060:s=320x240:d=64:r=35" -c:v libx264 -pix_fmt yuv420p "clips/$i.mp4"
    fi
  fi
  i=$((i + 1))
done
longest=0
i=0
while [ $i -lt $n ]; do
  d=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "clips/$i.mp4")
  longest=$(awk -v a="$longest" -v b="$d" 'BEGIN { print (b > a) ? b : a }')
  echo "$d" > "clips/$i.dur"
  i=$((i + 1))
done
total=$(awk -v l="$longest" -v h="$HOLD" 'BEGIN { print l + h }')

row() {   # row $1: its clips side by side, every clip shrunk, padded to the same length
  r=$1 inputs="" graph="" stack="" c=0 k=0
  while [ $c -lt "$gw" ] && [ $((r * gw + c)) -lt "$n" ]; do
    i=$((r * gw + c))
    pad=$(awk -v t="$total" -v d="$(cat clips/$i.dur)" 'BEGIN { print t - d }')
    inputs="$inputs -i clips/$i.mp4"
    graph="${graph}[${k}:v]scale=${TW}:${TH},tpad=stop_mode=clone:stop_duration=${pad}[v${k}];"
    stack="${stack}[v${k}]"
    c=$((c + 1)) k=$((k + 1))
  done
  if [ $k -eq 1 ]; then op="${stack}copy"; else op="${stack}hstack=inputs=${k}"; fi
  # shellcheck disable=SC2086
  ffmpeg -loglevel error -y $inputs -filter_complex "${graph}${op},pad=$((gw * TW)):ih:0:0:black" \
    -c:v libx264 -crf 16 -preset veryfast -pix_fmt yuv420p "rows/$r.mp4"
  echo "row $r done" >&2
}

r=0
while [ $r -lt "$gh" ]; do
  row $r &
  r=$((r + 1))
  if [ $((r % JOBS)) -eq 0 ]; then wait; fi
done
wait
r=0
while [ $r -lt "$gh" ]; do [ -s "rows/$r.mp4" ] || { echo "row $r failed" >&2; exit 1; }; r=$((r + 1)); done
inputs="" stack=""
r=0
while [ $r -lt "$gh" ]; do inputs="$inputs -i rows/$r.mp4"; stack="${stack}[$r:v]"; r=$((r + 1)); done
if [ "$gh" -eq 1 ]; then cp rows/0.mp4 word-4k.mp4; else
  # shellcheck disable=SC2086
  ffmpeg -loglevel error -y $inputs -filter_complex "${stack}vstack=inputs=$gh" -c:v libx264 -crf 22 -pix_fmt yuv420p word-4k.mp4
fi
ffmpeg -loglevel error -y -i word-4k.mp4 \
  -vf "scale=w='min(iw,1920)':h='min(ih,1080)':force_original_aspect_ratio=decrease:force_divisible_by=2" \
  -c:v libx264 -crf 23 -pix_fmt yuv420p word.mp4
echo "word-4k.mp4 ($((gw * TW))x$((gh * TH))) and word.mp4: ${gw}x${gh} from $n games" >&2
