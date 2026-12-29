#!/usr/bin/env bash
# Pass a source tree after applying a platform series. Compile the real
# buffer helpers, including the pull-driver pause path, without a device.
set -euo pipefail
scripts="$(cd "$(dirname "$0")" && pwd)"
src="${1:?pass a patched mpv directory}/audio/out/buffer.c"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
sed -n '/^void ao_set_paused(/,/^}/p' "$src" > "$tmp/buffer_pause.inc"
sed -n '/^struct pause_pcm {/,/^struct buffer_state {/p' "$src" | sed '$d' > "$tmp/pcm.inc"
sed -n '/^double ao_get_delay(/,/^}/p' "$src" > "$tmp/delay.inc"
flags=()
if grep -q '^bool ao_has_pause_replay(' "$src"; then
    flags+=(-DTEST_PUSH_RESTART)
fi
if grep -q 'mp_sleep_ns' "$tmp/buffer_pause.inc"; then
    flags+=(-DTEST_PULL_RESTART)
fi
cc -std=c11 -Wall -Wextra "${flags[@]}" -pthread -I"$tmp" "$scripts/test_buffer_resume_clock.c" -o "$tmp/clock"
"$tmp/clock"
cc -std=c11 -Wall -Wextra -Werror -I"$tmp" "$scripts/test_pause_pcm.c" -lm -o "$tmp/pcm"
"$tmp/pcm"
