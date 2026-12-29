# HDR10+ metadata on Dolby Vision compatibility frames

The FEL patch series for Android, Windows and Linux runs the meter inside
mpv's existing `format=dolbyvision=no` filter. This is a compatibility
route for decoded limited-range BT.2020 non-constant-luminance PQ with
Dolby side data. It accepts 10-bit planar 4:2:0 LE and P010 LE. It leaves
native playback, authored HDR10+, hardware surfaces, full-range IPT,
HLG, SDR and unsupported pixel layouts alone. A preceding
`format=hdr10plus=no` stays authoritative through the chain.

The filter measures the decoded base picture. It carries no discarded
enhancement-layer residual. Per-picture MaxSCL, average, distribution and
bright fraction are computed for the actual raster. When an applicable
CM 2.9 Level 2 target is present, the mapper fits a bounded monotonic
highlight curve from slope, offset and power. This approximation omits
the remaining creative controls and CM 4.0 trims. Otherwise the output
contains measurements alone. There is no claim of equivalence to the
original Dolby grade.

The generated AVFrame side data supplies libplacebo's HDR mapping. HDMI
or system compositor delivery of HDR10+ requires a separate compatible
output path and verification at the display. Never infer it from side data.

For large pictures a filter-local mpv pool processes disjoint pairs of rows
with up to six workers including the caller. Every job finishes before the
frame is forwarded. Three consecutive overruns disable measurement for the
lifetime of that filter. Decode and the original static HDR fallback continue.

## Linux host test

After applying the Linux series, configure mpv and FFmpeg and build
libavutil. Provide the directory containing mpv's generated config.h and
the include directory containing libplacebo/config.h.

```sh
bash scripts/test_dv_hdr10plus.sh "$MPV_SRC" "$MPV_BUILD" "$FFMPEG_SRC" "$PL_INCLUDE"
```

The tests cover both pixel layouts, malformed extension offsets, the CM 4.0
exclusion, the HDR10+ T.35 round trip, source precedence, filter suppression
and byte equality between the 4K threaded filter and the serial reference.
