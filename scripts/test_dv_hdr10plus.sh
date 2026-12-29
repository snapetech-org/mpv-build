#!/usr/bin/env bash
# Exercise the patched code and Linux mpv thread pool using a configured
# mpv source tree, its generated-header directory, a configured FFmpeg
# source tree with libavutil.a, and a libplacebo include tree.
set -euo pipefail
if [[ $# != 4 ]]; then
  echo "usage: $0 MPV_SOURCE MPV_BUILD FFMPEG_SOURCE LIBPLACEBO_INCLUDE" >&2
  exit 2
fi
mpv=$(realpath "$1")
build=$(realpath "$2")
ff=$(realpath "$3")
pl=$(realpath "$4")
scripts=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cc=${CC:-cc}
common=(-O2 -I"$mpv" -I"$build" -I"$ff" -I"$pl" -I"$mpv/video/filter")
libs=("$ff/libavutil/libavutil.a" -lm -pthread)
"$cc" -std=c11 -Wall -Wextra -Werror "${common[@]}" "$scripts/test_dv_hdr10plus.c" "${libs[@]}" -o "$tmp/metadata"
"$tmp/metadata"
cd "$mpv"
"$cc" -std=gnu11 -D_GNU_SOURCE -ffunction-sections -fdata-sections "${common[@]}" \
  "$scripts/test_dv_hdr10plus_filter.c" video/fmt-conversion.c misc/thread_pool.c \
  misc/thread_tools.c osdep/threads-posix.c osdep/timer{,-linux}.c ta/*.c \
  -Wl,--gc-sections "${libs[@]}" -o "$tmp/filter"
"$tmp/filter"
