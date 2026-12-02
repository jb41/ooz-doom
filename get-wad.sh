#!/bin/sh
# Download the shareware Doom IWAD (episode 1, freely distributable) from archive.org into ./doom1.wad.
set -eu
cd "$(dirname "$0")"
URL="https://archive.org/download/doom1-sw1/doom-sw.zip"
ZIP_SHA256="dbc372ac5a2f80638a0e456c8125964ee0333eec5fa01da27fddb3da5ffa65bb"

if [ -f doom1.wad ]; then echo "doom1.wad is already here"; exit 0; fi
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL -o "$tmp/doom-sw.zip" "$URL"
echo "$ZIP_SHA256  $tmp/doom-sw.zip" | shasum -a 256 -c - >/dev/null
unzip -q -j "$tmp/doom-sw.zip" doom1.wad -d .
echo "doom1.wad ready ($(wc -c < doom1.wad | tr -d ' ') bytes)"
