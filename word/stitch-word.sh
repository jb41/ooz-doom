#!/bin/sh
# ./stitch-word.sh GRID_W SESSION... : tile the pixel agents' videos into word.mp4, row by row, GRID_W tiles a row.
# Pass the sessions in tile order: (row 0, col 0), (row 0, col 1), ... A missing tile at the end stays black.
# No colours: the last frame of every video is the photo, so the end freezes on it for HOLD seconds instead.
# Needs: ooz, jq, ffmpeg.
set -eu
[ $# -ge 2 ] || { echo "usage: $0 GRID_W SESSION..." >&2; exit 2; }
gw=$1
shift
n=$#
gh=$(( (n + gw - 1) / gw ))
HOLD=${HOLD:-4}
FIT="scale=w='min(iw,1920)':h='min(ih,1080)':force_original_aspect_ratio=decrease:force_divisible_by=2"

mkdir -p clips
i=0 longest=0
for s in "$@"; do
  blob=$(ooz show "$s" --json | jq -r '(.stop // .made_by.stop).data.stdout // empty')
  if [ -n "$blob" ] && ooz cat "$blob" | base64 -d > "clips/$i.mp4" 2>/dev/null && [ -s "clips/$i.mp4" ]; then :; else
    # no video (the harness failed): a grey tile, neither ink nor paper, so it does not fake the word
    echo "tile $i ($s): no video, grey tile" >&2
    ffmpeg -loglevel error -y -f lavfi -i "color=c=0x606060:s=320x240:d=${MISSING_S:-64}:r=35" -c:v libx264 -pix_fmt yuv420p "clips/$i.mp4"
  fi
  dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "clips/$i.mp4")
  echo "$i $dur" >> clips/.meta.$$
  longest=$(awk -v a="$longest" -v b="$dur" 'BEGIN { print (b > a) ? b : a }')
  i=$((i + 1))
done

inputs="" graph="" stack="" layout=""
while read -r i dur; do
  pad=$(awk -v l="$longest" -v d="$dur" -v h="$HOLD" 'BEGIN { print l - d + h }')
  inputs="$inputs -i clips/$i.mp4"
  graph="$graph[$i:v]tpad=stop_mode=clone:stop_duration=$pad[v$i];"
  stack="$stack[v$i]"
  layout="$layout|$(( (i % gw) * 320 ))_$(( (i / gw) * 240 ))"
done < clips/.meta.$$
rm -f clips/.meta.$$

# shellcheck disable=SC2086
ffmpeg -loglevel error -y $inputs -filter_complex \
  "${graph}${stack}xstack=inputs=$n:layout=${layout#|}:fill=black,pad=$((gw * 320)):$((gh * 240)):0:0:black,$FIT" \
  -c:v libx264 -crf 23 -pix_fmt yuv420p word.mp4
echo "word.mp4: ${gw}x${gh} from $n games, holding the photo for ${HOLD}s"
