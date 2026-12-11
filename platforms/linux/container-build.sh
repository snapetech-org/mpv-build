#!/usr/bin/env bash
set -euo pipefail

# Runs the linux build inside the pinned toolchain container from
# toolchain/linux.txt. This wrapper is the published path: CI calls it, and a
# local docker run through it produces the same glibc floor as CI. Running
# build.sh bare on some other Linux still works for development, but its
# output must never be published.
#
# Environment:
#   JOBS      forwarded to build.sh
#   KEY       when set, package.sh runs after the build and names the tarball
#             (and leaves the debug-symbols zip next to it)
#   PLATFORM  docker --platform (e.g. linux/amd64); defaults to the host arch
#   PREFIX    in-container install prefix (default /tmp/libmpv-prefix when
#             packaging, /work/libmpv-prefix otherwise)
#   OUT_DIR   in-container tarball and symbols zip directory (default
#             /work/dist/release)
#
# The repo is mounted at /work. Packaged builds keep their install prefix on
# the guest's Linux filesystem: a Mac-hosted virtiofs/NFS mount creates
# AppleDouble metadata files, whose permissions cannot be copied into the
# package stage. Only finished archives need to cross that mount. Development
# builds without KEY still leave their unarchived prefix under /work.

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"

image="$(sed -n 's/^image=//p' "$REPO_ROOT/toolchain/linux.txt")"
if [ -z "$image" ]; then
  echo "toolchain/linux.txt does not pin a container image" >&2
  exit 1
fi

# Everything the seven build steps and packaging need, and nothing for the
# Flutter runner:
#   toolchain      build-essential git curl ca-certificates python3 pkg-config
#                  cmake meson ninja-build nasm autoconf automake libtool
#                  xz-utils (ffmpeg tarball) zstd (packaging); nv-codec-headers
#                  is header-only and needs nothing beyond make
#   symbols        binutils (objcopy --only-keep-debug; build-essential pulls
#                  it in, listed because package.sh calls it directly) zip
#                  (scripts/symbols.py pack writes the zip with it)
#   libass         libfreetype-dev libfribidi-dev libharfbuzz-dev
#                  libfontconfig-dev (host text stack; see toolchain/linux.txt)
#   ffmpeg         libgnutls28-dev libunistring-dev libva-dev
#   mpv            libdisplay-info-dev libdrm-dev libwayland-dev
#                  wayland-protocols libxkbcommon-dev libegl-dev libgl-dev
#                  libgbm-dev libasound2-dev libpulse-dev libpipewire-0.3-dev
#   DV smoke       libepoxy-dev libegl-mesa0 libgles2 libgl1-mesa-dri
#                  (surfaceless GLES)
#                  liblua5.2-dev libmujs-dev liblcms2-dev
DEPS='
build-essential git curl ca-certificates python3 pkg-config
cmake meson ninja-build nasm autoconf automake libtool xz-utils zstd
binutils zip ffmpeg dvdauthor
libfreetype-dev libfribidi-dev libharfbuzz-dev libfontconfig-dev
libgnutls28-dev libunistring-dev libva-dev
libdisplay-info-dev libdrm-dev libvulkan-dev libwayland-dev wayland-protocols
libxkbcommon-dev libegl-dev libgl-dev libgbm-dev
libepoxy-dev libegl-mesa0 libgles2 libgl1-mesa-dri
libasound2-dev libpulse-dev libpipewire-0.3-dev
liblua5.2-dev libmujs-dev liblcms2-dev
'

# The container starts empty, so a fixed source path is always free; the
# libraries record it, and a mktemp one made every rebuild's bytes differ.
command='
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -o Acquire::Retries=3 -qq
# shellcheck disable=SC2086
apt-get install -y -o Acquire::Retries=3 -qq --no-install-recommends '"$(echo $DEPS)"'
if [ -n "${KEY:-}" ] && [ -z "${PREFIX:-}" ]; then
  export PREFIX=/tmp/libmpv-prefix
fi
SRCDIR=/tmp/libmpv-src bash platforms/linux/build.sh
if [ -n "${KEY:-}" ]; then
  dsp_prefix="${PREFIX:-$PWD/libmpv-prefix}"
  dsp_library="$(find "$dsp_prefix" -type f -name "libmpv.so*" -print -quit)"
  test -n "$dsp_library"
  LD_LIBRARY_PATH="$dsp_prefix/lib:$dsp_prefix/lib/$(gcc -dumpmachine):${LD_LIBRARY_PATH:-}" python3 scripts/check_music_dsp_filters.py "$dsp_library"
  inventory_dir="${OUT_DIR:-$PWD/dist/release}"
  mkdir -p "$inventory_dir"
  LD_LIBRARY_PATH="$dsp_prefix/lib:$dsp_prefix/lib/$(gcc -dumpmachine):${LD_LIBRARY_PATH:-}" python3 scripts/codec_inventory.py "$dsp_library" --require-protocol dvd --require-protocol bd --require-protocol cdda --require h264 --require hevc --require av1 --require apv --require jpegxl --require jpegxl_anim --require vp9 --require mpeg2video --require vc1 --require mpeg4 --require vvc --require evc --require avs2 --require avs3 --output "$inventory_dir/codec-inventory-${ARCH:-$(uname -m)}.json"
  LD_LIBRARY_PATH="$dsp_prefix/lib:$dsp_prefix/lib/$(gcc -dumpmachine):${LD_LIBRARY_PATH:-}" python3 scripts/codec_playback_smoke.py "$dsp_library" --ffmpeg /usr/bin/ffmpeg --expect-dash --with-bitmap --output "$inventory_dir/codec-playback-${ARCH:-$(uname -m)}.json"
  LD_LIBRARY_PATH="$dsp_prefix/lib:$dsp_prefix/lib/$(gcc -dumpmachine):${LD_LIBRARY_PATH:-}" python3 scripts/codec_stream_smoke.py "$dsp_library" --ffmpeg /usr/bin/ffmpeg --output "$inventory_dir/codec-playback-hls-recovery-${ARCH:-$(uname -m)}.json"
  LD_LIBRARY_PATH="$dsp_prefix/lib:$dsp_prefix/lib/$(gcc -dumpmachine):${LD_LIBRARY_PATH:-}" python3 scripts/codec_disc_smoke.py "$dsp_library" --ffmpeg /usr/bin/ffmpeg --output "$inventory_dir/codec-playback-dvd-${ARCH:-$(uname -m)}.json"
  LD_LIBRARY_PATH="$dsp_prefix/lib:$dsp_prefix/lib/$(gcc -dumpmachine):${LD_LIBRARY_PATH:-}" python3 scripts/codec_disc_smoke.py "$dsp_library" --kind bluray --output "$inventory_dir/codec-playback-bluray-${ARCH:-$(uname -m)}.json"
  LD_LIBRARY_PATH="$dsp_prefix/lib:$dsp_prefix/lib/$(gcc -dumpmachine):${LD_LIBRARY_PATH:-}" python3 scripts/codec_disc_smoke.py "$dsp_library" --kind cdda --output "$inventory_dir/codec-playback-cdda-${ARCH:-$(uname -m)}.json"
  LD_LIBRARY_PATH="$dsp_prefix/lib:$dsp_prefix/lib/$(gcc -dumpmachine):${LD_LIBRARY_PATH:-}" python3 scripts/codec_reference_smoke.py "$dsp_library" --with-jpegxl --with-evc-timeline --output "$inventory_dir/codec-playback-reference-${ARCH:-$(uname -m)}.json"
  LD_LIBRARY_PATH="$dsp_prefix/lib:$dsp_prefix/lib/$(gcc -dumpmachine):${LD_LIBRARY_PATH:-}" python3 scripts/lcevc_playback_smoke.py "$dsp_library" --output "$inventory_dir/codec-playback-lcevc-${ARCH:-$(uname -m)}.json"
  # Execute the exact library that goes into the archive. Checking the
  # private ABI marker alone cannot catch a broken frame-to-metadata adapter.
  cc -std=c11 -Wall -Wextra -Werror -I "$dsp_prefix/include" \
    scripts/test_standard_dv_engine.c "$dsp_library" $(pkg-config --cflags --libs epoxy) \
    -Wl,-rpath-link,"$dsp_prefix/lib" -o /tmp/standard-dv-smoke
  EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 \
    LD_LIBRARY_PATH="$dsp_prefix/lib:$dsp_prefix/lib/$(gcc -dumpmachine):${LD_LIBRARY_PATH:-}" \
    timeout 30 /tmp/standard-dv-smoke scripts/fixtures/standard-dv-p81-cm4.hevc
  bash platforms/linux/package.sh
fi
'

pulled=false
for attempt in 1 2 3; do
  if docker pull "$image"; then
    pulled=true
    break
  fi
  if [ "$attempt" -lt 3 ]; then
    delay=$((attempt * 5))
    echo "Docker image pull failed; retrying in ${delay}s ($((attempt + 1))/3)." >&2
    sleep "$delay"
  fi
done
if [ "$pulled" != true ]; then
  echo "Could not pull the pinned Linux toolchain image after three attempts." >&2
  exit 1
fi

exec docker run --rm \
  ${PLATFORM:+--platform "$PLATFORM"} \
  --volume "$REPO_ROOT:/work" \
  --workdir /work \
  --env JOBS \
  --env KEY \
  --env ARCH \
  --env PREFIX \
  --env OUT_DIR \
  "$image" \
  bash -c "$command"
