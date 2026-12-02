#!/bin/sh
# ./cleanup.sh BASE SESSION... : delete the Boat snapshots of the games' nodes, never the one BASE stands on.
# Every game ends with a snapshot of its sandbox; beyond the plan's included count each costs $0.056 a day.
# Once deleted, a game's node stays in ooz (its history, cost and video), but it can no longer be forked or diffed.
# Needs: ooz, jq, and the boat CLI signed in (curl -fsSL https://boat.dev/install | sh).
set -eu
[ $# -ge 2 ] || { echo "usage: $0 BASE SESSION..." >&2; exit 2; }
snapshot() { ooz show "$1" --json | jq -r '.record.rec.world.snapshot // empty'; }
keep=$(snapshot "$1")
shift
[ -n "$keep" ] || { echo "the base node has no snapshot" >&2; exit 1; }
echo "keeping $keep" >&2

on_boat=$(boat snapshots | grep -oE 'ooz-[0-9a-f]{12}' || true)
deleted=0
for s in "$@"; do
  node=$(ooz show "$s" --json | jq -r '.stop.node // .record.rec.id')
  name=$(snapshot "$node")
  [ -n "$name" ] && [ "$name" != "$keep" ] || continue
  printf '%s\n' "$on_boat" | grep -qx "$name" || continue
  if boat snapshot rm "$name" >/dev/null; then deleted=$((deleted + 1)); else echo "FAILED: $name" >&2; fi
done
echo "deleted $deleted snapshots" >&2
