#!/usr/bin/env bash
# Test actual resolved kernel/geometry code, without claiming GPU throughput.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source="${1:?Usage: scripts/test_pme_native_depth.sh <patched-mpv-source>}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cc -std=c11 -O2 -Wall -Wextra -Werror -Wno-unused-function \
  -I"$source/video/filter" "$root/scripts/test_pme_native_depth.c" -ldl -lm -o "$work/pixels"
"$work/pixels"
