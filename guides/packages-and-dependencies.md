[mpv-build](../README.md) / [Guides](README.md) / Packages and dependencies

# Packages and dependencies

- [Layout](#layout)
- [Installation](#installation)
- [Patches](#patches)

[![mpv](https://img.shields.io/badge/mpv-v0.41.0-blue.svg)](https://github.com/mpv-player/mpv)
[![ffmpeg](https://img.shields.io/badge/ffmpeg-n9.0.2-blue.svg)](https://github.com/FFmpeg/FFmpeg)
[![license](https://img.shields.io/github/license/snapetech-org/mpv-build)](https://github.com/snapetech-org/mpv-build/blob/main/LICENSE)

Linux and Android's pruned FFmpeg builds explicitly retain music EQ, shelf,
gain, stereo-width, echo and spectrum filters. Apple retains the same DSP
set. Linux publication executes generated tones through the actual linked
decoder and verifies peak, shelf and gain response before packaging; the smoke
checker is part of the content key.

One repository for every mpv supply chain Plezy ships: the upstream pins, the
patch series, and the build drivers that turn them into `libmpv` binaries for
Apple (XCFrameworks), Android (per-ABI native trees and the mpv-android AAR), Linux (prefix bundles)
and Windows (MinGW dev packages), each under `platforms/` or
`Sources/BuildScripts/`.

This repository starts with a clean history. The code it unifies came from:
the Apple driver from [edde746/MPVKit](https://github.com/edde746/MPVKit)
(a fork of [mpvkit/MPVKit](https://github.com/mpvkit/MPVKit), itself derived
from [kingslay/FFmpegKit](https://github.com/kingslay/FFmpegKit)); the Android
driver from [edde746/libmpv-android](https://github.com/edde746/libmpv-android)
(a fork of [jarnedemeulemeester/libmpv-android](https://github.com/jarnedemeulemeester/libmpv-android));
the Linux driver from Plezy's `linux/packaging`; and the Windows driver wraps a
pinned [shinchiro/mpv-winbuild-cmake](https://github.com/shinchiro/mpv-winbuild-cmake).
Development history up to the unification lives in those repositories.

snapetech-org/mpv-build is a fork of
[edde746/mpv-build](https://github.com/edde746/mpv-build) and merges its
changes regularly. Most of the patch series, build drivers and tests here are
edde746's work: upstream commits keep their authorship in this repository's
history, and a patch rebased or ported onto our pins (the `-fel` patches, and
FFmpeg's on n9.0.2 for Apple) names its upstream commit and author in
`Originally-by:` and `Upstream:` lines. Patches backported from FFmpeg, mpv or
libass credit their original authors and commits in their own headers.

## Layout

| Path | Purpose |
| ---- | ------- |
| `versions.json` | Single source of truth for component pins: upstream version, URL and hash/ref per component, with per-platform overrides. |
| `patches/<component>/` | Patch pool plus `series.common` and `series.<platform>` files; line order is the application order. |
| `toolchain/` | Per-group toolchain generation stamps (`toolchain/apple.txt`); bump one to force a full rebuild of that group without a source change. |
| `scripts/` | `patches.py` (series resolution/validation/application, and `fetch-pinned`), `keys.py` (content-addressed binary keys and the publish gate), `extract.py` (the shared extractor the host regression harnesses slice production code with), and their regression tests. |
| `artifacts.json` | Committed manifest of the published binaries, one section per platform group. |
| `Package.swift` | SwiftPM manifest, rendered from the apple section of `artifacts.json`. |
| `Sources/BuildScripts/` | The Apple build driver (SwiftPM package that compiles and packages the XCFrameworks). |
| `platforms/` | The Android, Linux and Windows build drivers, one `group.json`-defined group per directory; `platforms/android/lib/` is the mpv-android library (JNI glue and Kotlin API) packed into the AAR. |

## Installation

### Swift Package Manager

```
https://github.com/snapetech-org/mpv-build.git
```

SwiftPM consumers moving from `edde746/MPVKit` change the package URL and pin a
commit of this repository; product names and the Apple build flow are
unchanged. Existing `edde746/MPVKit` pins keep resolving from that repository's
`binaries` release, which stays published.

### License

The packages ship as GPL builds. See [FFmpeg details](https://github.com/FFmpeg/FFmpeg/blob/master/LICENSE.md) and [mpv details](https://github.com/mpv-player/mpv/blob/master/Copyright).

### Pinning a commit

Every push to `main` publishes the binaries that commit needs, so a consumer can
pin any commit and get artifacts built from exactly its sources. In Xcode, add
the package with `Branch/Commit` -> the commit SHA (`kind = revision` in
`project.pbxproj`); semver tags keep working for anyone who wants them.

Binaries are content-addressed: an asset name carries a 12-character key derived
from the component's pins in `versions.json`, its resolved patch series, the
build flags, the platform tuple, the build driver and the toolchain generation.
Assets are therefore immutable, and each platform group publishes to its own
rolling prerelease:
[`binaries-apple`](https://github.com/snapetech-org/mpv-build/releases/tag/binaries-apple),
`binaries-android`, `binaries-linux` and `binaries-windows`. A semver release
is a tag plus notes and carries no assets of its
own. `artifacts.json` records which asset belongs to which library in which
group, and `scripts/keys.py verify` is the gate that keeps every commit on
`main` pinnable:

```bash
# what this working tree needs, and whether it is already published
python3 scripts/keys.py keys --platform-group apple
python3 scripts/keys.py stale --platform-group apple
# fail if the committed manifest or Package.swift do not describe this tree
python3 scripts/keys.py verify --platform-group apple
```

A commit that touches only `patches/mpv/*` moves libmpv's key alone, so CI
compiles libmpv and restores libass and FFmpeg from their published thin
install trees. Editing the build driver moves every key, on purpose:
under-invalidating would ship stale binaries. To force a full rebuild without a
source change -- a new Xcode or SDK, a miscompile -- bump the generation in
`toolchain/apple.txt`.

### Debug symbols

The android, linux and windows groups also publish one debug-symbols zip per
variant, so a crash tracker (Sentry or a compatible one) can name the libmpv
and FFmpeg frames of a crash in the shipped binaries. Each zip holds, at its
root, the debug files of the binaries that variant ships. A tracker pairs them
by identity, never by file name: the ELF GNU build-id, or the CodeView GUID
and age a DLL records and its PDB carries.

| Group | Asset, per variant | Contents |
| --- | --- | --- |
| android | `mpv-android-<key>-<abi>-symbols.zip` | a debug ELF for every `.so` in the AAR's `jni/<abi>/`, under the same name (`libc++_shared.so` only when the NDK holds its unstripped copy) |
| linux | `libmpv-linux-<key>-<arch>-symbols.zip` | a debug ELF for every shared library in the tarball |
| windows | `libmpv-windows-<key>-<arch>-symbols.zip` | `libmpv-2.pdb`, the PDB of `libmpv-2.dll` |

The key is the one of the artifact they describe (its `symbolsPattern` in
`group.json`; for the AAR, one zip per ABI of the tarballs it packs). They
upload beside it and are recorded in its `artifacts.json` entry, the checksum
being the zip's sha256:

```json
"libmpv-linux": {
  "key": "<key>",
  "prebuilt": {"x86_64": {"asset": "libmpv-linux-<key>-x86_64.tar.zst", "checksum": "<sha256>"}},
  "symbols": {"x86_64": {"asset": "libmpv-linux-<key>-x86_64-symbols.zip", "checksum": "<sha256>"}}
}
```

`keys.py stale` and `verify` treat an entry without every variant's symbols as
unpublished, and recording a binary whose symbols zip is missing fails.
Packaging never zips debug files by hand: `scripts/symbols.py pack` refuses a
debug file whose identity differs from its shipped binary's or that carries no
symbols, and writes a reproducible zip (sorted members, mode 0644, 2020-01-01
mtimes), because a rebuilt key has to reproduce its published bytes.

```bash
# identities, spelled the way the tracker spells them
python3 scripts/symbols.py id libmpv-2.dll libmpv-2.pdb
# the candidate with <shipped>'s identity and the most debug information
python3 scripts/symbols.py match <shipped> <candidate>...
# a checked, reproducible zip of the debug files
python3 scripts/symbols.py pack out.zip --pair <shipped> <debug> [--pair <shipped> <debug>]...
```

## Patches

Each patched component keeps its patches in one platform-neutral pool with
per-platform series files:

```
patches/<component>/pool/<name>.patch   the patch bytes
patches/<component>/series.common       applied on every platform, first
patches/<component>/series.<platform>   applied after series.common
```

```bash
# validate every pool and series file, and that versions.json's `platforms`
# arrays agree with the groups that actually build each component
python3 scripts/patches.py check
# the ordered series one platform applies
python3 scripts/patches.py resolve mpv apple
# prove the series still applies to a source tree
python3 scripts/patches.py apply mpv apple <srcdir> --check
# acquire the exact source this repository pins and apply its series
python3 scripts/patches.py fetch-pinned mpv apple <srcdir>
```

CI applies every nonempty series against the exact sources `versions.json`
pins, so a version bump that breaks a patch fails before anything builds.

`fetch-pinned` is the one implementation of the pin contract, and the host
regression harnesses below call it instead of each carrying their own copy: it
resolves the override-aware pin, acquires the source the way the pin's `kind`
says -- a `git` pin is shallow-cloned at its `ref` and `HEAD` is proven against
the pinned `commit`; an `archive` pin is downloaded, checked against the pinned
`sha256` and unpacked with its single top directory stripped -- and then applies
the resolved series. The harnesses that build against a source tree also accept
an already-patched source directory as their first argument, which is how they
run offline. The harnesses that slice the patch files directly need no source
tree at all, and `test_patches.sh`, `test_extract.sh`, `test_keys.sh` and
`test_symbols.sh` are regression tests of the Python tools themselves rather
than of a source tree: `patches.py`'s series rules and archive fetching,
`extract.py`'s slicing and hunk parsing over the whole pool, `keys.py`'s
content keys and gates, and `symbols.py`'s identities, matching and zips over
synthetic ELF, PE and PDB files (plus a real linked ELF where `cc`, `readelf`
and `objcopy` link one). `test_apple_merge.sh` (macOS with Xcode) runs the
publish job's XCFramework merge, `scripts/merge_xcframeworks.py`, twice over
the same tiny per-platform frameworks and requires byte-identical zips: a
rebuilt apple key has to reproduce the merged assets already published under
its name.

[All guides](README.md) · [Back to mpv-build](../README.md)
