# mpv-build

The Pleazyng build of libmpv brings the player, FFmpeg and platform patches together for application developers. Use this repository to pin an engine revision, produce libraries or investigate a playback regression.

[Use a package](guides/packages-and-dependencies.md#installation) · [Build from source](guides/platform-builds.md#how-to-build) · [Review patches](guides/packages-and-dependencies.md#patches) · [Debug symbols](guides/packages-and-dependencies.md#debug-symbols) · [Licensing](guides/licensing-and-provenance.md#license-1) · [All guides](guides/README.md)

## Choose an output

| Target | What the application consumes | Build inputs |
| --- | --- | --- |
| Apple | XCFrameworks through Swift Package Manager | [Package manifest](Package.swift) and [Swift build drivers](Sources/) |
| Android | Native libraries by ABI or the mpv-android AAR | [Android instructions](guides/platform-builds.md#android) |
| Linux | A prefix bundle for the target architecture | [Platform scripts](platforms/) |
| Windows | MinGW development packages | [Build guide](guides/platform-builds.md#how-to-build) |

## Integrate a build

1. Match the application’s expected revision with [versions.json](versions.json) and the output in [artifacts.json](artifacts.json). Check the platform and architecture before downloading any binary.
2. If you need a local change, review the [patch series](guides/packages-and-dependencies.md#patches) in application order. Keep the component version and its patches together when comparing builds.
3. Start with one platform. Use the [demo](guides/platform-builds.md#make-demo-app-using-the-local-build-version) to check library loading and basic playback before changing a downstream dependency. Keep the corresponding debug symbols for crash reports.

## Reproduce a failure

Record the source commit, component versions, target architecture and build driver. Separate a patch failure from a packaging problem by checking the intermediate library before embedding it. Retain the licence texts and provenance required for the selected components.

## Playback integration

The [Android](docs/android.md) and [Apple](docs/apple.md) notes describe target-specific builds. Use the [codec inventory](docs/codec-coverage.md) to check the filters and formats retained in a pruned build. Check [dynamic HDR](docs/dv-hdr10plus.md) and [motion synthesis](docs/native-motion-synthesis.md) against the output device before promising playback support. An encoded test result alone cannot confirm display signalling.

## Guides

<a id="debug-symbols"></a><a id="installation"></a><a id="layout"></a><a id="license"></a><a id="patches"></a><a id="pinning-a-commit"></a><a id="swift-package-manager"></a>

**[Packages and dependencies](guides/packages-and-dependencies.md)**

<a id="android"></a><a id="android-library-mpv-android-aar"></a><a id="how-to-build"></a><a id="make-demo-app-using-the-local-build-version"></a><a id="run-default-mpv-player"></a>

**[Platform builds](guides/platform-builds.md)**

<a id="bundled-dolby-vision-experiments"></a><a id="licence-texts-shipped-with-every-artifact"></a><a id="license"></a><a id="license-1"></a><a id="ordered-subtitle-pcm-package-receipt"></a><a id="playback-compositor-integration"></a><a id="related-projects"></a><a id="upstream-sources"></a>

**[Licensing and provenance](guides/licensing-and-provenance.md)**

[License](LICENSE) · [Issues](https://github.com/snapetech-org/mpv-build/issues)
