[mpv-build](../README.md) / [Guides](README.md) / Licensing and provenance

# Licensing and provenance

- [Related Projects](#related-projects)
- [License](#license)
- [Playback compositor integration](#playback-compositor-integration)

## Related Projects

* [moltenvk-build](https://github.com/mpvkit/moltenvk-build)
* [libplacebo-build](https://github.com/mpvkit/libplacebo-build)
* [libdovi-build](https://github.com/mpvkit/libdovi-build)
* [libshaderc-build](https://github.com/mpvkit/libshaderc-build)
* [libluajit-build](https://github.com/mpvkit/libluajit-build)
* [libass-build](https://github.com/mpvkit/libass-build)
* [libbluray-build](https://github.com/mpvkit/libbluray-build)

<a id="license-1"></a>

## License

The bundles (`frameworks`, `xcframeworks`), which include both `libmpv` and `FFmpeg` libraries, are licensed under the GPL v3.0.

### Licence texts shipped with every artifact

Every published artifact carries `licenses/<component>/`: the licence texts of
each component linked into it, copied unchanged from the source tree the build
compiled (root `COPYING*`/`LICENSE*`/`NOTICE*` files, vendored subtrees such as
libplacebo's `3rdparty/` and libjxl's Brotli, Highway and Little CMS, licence
comments cut out of header-only sources, and every crate libdovi links).
`scripts/licenses.py collect` gathers them and fails the build when a component
yields no text; `scripts/licenses.py check --group <group>` runs at packaging
and fails unless every component in the group's `group.json` has its folder.

- Linux: `licenses/` beside `lib/` and `include/` in the tarball.
- Android: `licenses/` in each ABI tarball, merged into the AAR's
  `assets/licenses/`. Only arm64 links the Qualcomm AI Runtime headers, so only
  its tarball carries `qairt/`; packaging passes `--without qairt` elsewhere.
- Windows: `licenses/` beside `libmpv-2.dll`, from the packages
  `pin_packages.py --print-licence-sources` finds in the winbuild graph.
- Apple: `Sources/_MPVKit/licenses/`, committed and bundled by SwiftPM into
  every app that links MPVKit. `python3 scripts/licenses.py apple` regenerates
  it from the Apple pins; CI runs `apple --check` and fails when it is stale.

The decoder notices under `share/licenses/pleazyng-codecs/` (dav2d, xevd,
davs2, uavs3d, LCEVC, libjxl and the disc readers) are still staged alongside
for the consumers that read that layout.

### Bundled Dolby Vision experiments

Normal Android, Linux and Windows engines include the pinned Profile 7 FEL
implementation. PlezyNG's saved Settings preference controls activation and
remains off by default. Device/pixel qualification is reported independently
from engine availability. Apple keeps its existing mpv pin; PlezyNG bundles a
separate, lazily loaded Apple runtime in the ordinary app package.

`versions.json` selects the `fel` patch series for the three affected platforms.
These series retain the existing production playback changes, rebased onto the
FEL sources; they do not use the earlier Android prototype that removed the
MediaCodec callback and OSD paths. The Android AAR carries matching installed
FFmpeg headers and all four ABI identities. Linux keeps the Ubuntu 24.04 client
ABI and builds pinned HDR protocol definitions; package validation rejects
unresolved runtime symbols. Content keys include the selected patch series.

### Ordered subtitle PCM package receipt

Final package inspection schema 2 requires the complete additive tap ABI:
`mpv_plezy_audio_tap_version`, `mpv_plezy_audio_tap_enable`,
`mpv_plezy_audio_tap_read`, and `mpv_plezy_audio_tap_read_next`. Every packaged
native member and every Apple architecture must expose all four. Windows
inspection distinguishes PE exports from imported names; ELF default symbol
versions are supported. The receipt binds the archive and individual member
hashes, and records the exact required symbol set. Older one-symbol receipts
cannot satisfy immutable reuse or PlezyNG promotion. The inspection scripts are
content-key inputs, so this stronger contract changes affected artifact names.
These source changes did not run builds, symbol inspection, packaging or CI;
static exports alone do not qualify execution or device performance.

## Playback compositor integration

Normal Android builds include `--vo-mediacodec-letterbox-fill` and the
per-video-frame delayed subtitle presentation path, including the bundled FEL
engine. Opaque margins and zero subtitle delay remain the engine defaults;
embedders select device-specific compositor behavior.

Apple AVFoundation builds include the libplacebo/MoltenVK GLSL stage, with
display-sized output and `keepaspect=no` stretching for ambient lighting.
Dolby Vision, Core Image zoom/pan, composited OSD and background iOS/tvOS frames
retain the original path; the stage reports these runtime exclusions.

### Upstream sources

[edde746](https://github.com/edde746) contributed these changes to upstream
mpv-build; Pleazyng independently integrated them with its motion, clock,
ordered PCM, neural and FEL patches. This does not imply participation in or
endorsement of this fork. Sources:
[Apple shader stage](https://github.com/edde746/mpv-build/commit/2b23527),
[stretch geometry](https://github.com/edde746/mpv-build/commit/9929c5e),
[letterbox control](https://github.com/edde746/mpv-build/commit/bc87af7),
[early subtitle queue](https://github.com/edde746/mpv-build/commit/98452a9),
and [unchanged-frame presentation](https://github.com/edde746/mpv-build/commit/8958474).

Source regression checks pass on Linux. Published binary qualification and
app dependency updates are tracked separately; source integration alone is
not a claim that an updated app has shipped.

Headless macOS qualification also exposed an ordered-PCM teardown deadlock:
Cocoa destroys a temporary client during initialization while the core is
locked. Patch 0170 skips the disable call for clients that never owned a tap,
preserving producer retirement for actual tap owners. New Apple binaries must
include this fix before the shader-enabled app pin is promoted.

Apple assembly verifies every architecture in the packaged framework with
`python3 scripts/verify_avf_shaders.py dist/release/Libmpv.xcframework.zip`.
The check requires the stage's exported functions and Vulkan/Metal imports
from its own object, rejecting fallback implementations that export the same
function names. It reads archive entries directly without flattening macOS
framework symlinks.

For real headless GPU playback qualification, run
`bash scripts/qa_avf_shader_playback.sh <Libmpv.xcframework.zip> <task-output-directory>`
on a Metal-capable Mac. See [the retained-input playback probe](../scripts/avf_shader_playback/README.md).
The probe covers initialization, hardware decoding, actual shader rendering,
ambient-style stretching and shutdown.

[All guides](README.md) · [Back to mpv-build](../README.md)
