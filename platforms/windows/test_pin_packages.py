#!/usr/bin/env python3
"""Tests for pin_packages.py.

testdata/ holds byte-exact copies of the files the pinned mpv-winbuild-cmake
commit ships (see testdata/PROVENANCE). The end-to-end test runs the real
main() over a synthetic winbuild checkout planted from them, against this
repo's versions.json and patch series; the rest pin the pure rewrites.

Run: python3 platforms/windows/test_pin_packages.py
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
TESTDATA = HERE / "testdata"
sys.path.insert(0, str(HERE))

import pin_packages  # noqa: E402

# Where each fixture lives inside a winbuild checkout, and which component it
# carries, both derived from the driver's own tables so a new pinned package
# cannot leave the test covering a stale subset. mbedtls.cmake is upstream's
# own pinned+patched idiom: the tests read it, nothing rewrites it.
CHECKOUT_FILES = {f"{c}.cmake": f"packages/{c}.cmake" for c in pin_packages.COMPONENTS}
CHECKOUT_FILES.update({Path(r).name: r for r in pin_packages.EXTRA_COMPONENTS.values()})
CHECKOUT_FILES["CMakeLists.txt"] = "packages/CMakeLists.txt"
CHECKOUT_FILES["custom_steps.cmake"] = "cmake/custom_steps.cmake"
CHECKOUT_FILES["davs2.cmake"] = "packages/davs2.cmake"
CHECKOUT_FILES["openal-soft.cmake"] = "packages/openal-soft.cmake"
CHECKOUT_FILES["highway.cmake"] = "packages/highway.cmake"
CHECKOUT_FILES["llvm-libcxx.cmake"] = "toolchain/llvm/llvm-libcxx.cmake"
COMPONENT_FILES = {c: f"{c}.cmake" for c in pin_packages.COMPONENTS}
COMPONENT_FILES.update({c: Path(r).name for c, r in pin_packages.EXTRA_COMPONENTS.items()})
IDIOM_FIXTURE = "mbedtls.cmake"

PATCH = """diff --git a/a.c b/a.c
index 0000000..1111111 100644
--- a/a.c
+++ b/a.c
@@ -1 +1 @@
-old
+new
"""

# `ninja -t inputs mpv` lines for a few packages of the pinned winbuild's
# x86_64 graph, as ninja 1.11.1 (ubuntu-24.04, where CI builds) and 1.13.2
# print them: 1.11 names each package's phony nodes and leaves out mpv-done,
# 1.13 names CMakeFiles/<pkg>-complete instead. Both name the step stamps.
NINJA_1_11_INPUTS = """\
packages/curl
packages/curl-download
packages/curl-prefix/src/curl-stamp/curl-done
packages/curl-prefix/src/curl-stamp/curl-download
packages/curl-prefix/src/curl-stamp/curl-gitinfo.txt
packages/libass
packages/libass-download
packages/libass-prefix/src/libass-stamp/libass-done
packages/libass-prefix/src/libass-stamp/libass-download
packages/libass-prefix/src/libass-stamp/libass-gitinfo.txt
packages/mpv-download
packages/mpv-prefix/src/mpv-stamp/mpv-download
packages/mpv-prefix/src/mpv-stamp/mpv-gitinfo.txt
packages/opus-dnn
packages/opus-dnn-download
packages/opus-dnn-prefix/src/opus-dnn-stamp/opus-dnn-done
packages/opus-dnn-prefix/src/opus-dnn-stamp/opus-dnn-download
packages/opus-dnn-prefix/src/opus-dnn-stamp/opus-dnn-urlinfo.txt
packages/svtav1
packages/svtav1-download
packages/svtav1-prefix/src/svtav1-stamp/svtav1-done
packages/svtav1-prefix/src/svtav1-stamp/svtav1-download
packages/svtav1-prefix/src/svtav1-stamp/svtav1-gitinfo.txt
packages/x265
packages/x265-8+10bit
packages/x265-8+10bit-download
packages/x265-8+10bit-prefix/src/x265-8+10bit-stamp/x265-8+10bit-custominfo.txt
packages/x265-8+10bit-prefix/src/x265-8+10bit-stamp/x265-8+10bit-done
packages/x265-8+10bit-prefix/src/x265-8+10bit-stamp/x265-8+10bit-download
packages/x265-download
packages/x265-prefix/src/x265-stamp/x265-done
packages/x265-prefix/src/x265-stamp/x265-download
packages/x265-prefix/src/x265-stamp/x265-gitinfo.txt
"""
NINJA_1_13_INPUTS = """\
packages/CMakeFiles/curl-complete
packages/CMakeFiles/libass-complete
packages/CMakeFiles/mpv-complete
packages/CMakeFiles/opus-dnn-complete
packages/CMakeFiles/svtav1-complete
packages/CMakeFiles/x265-8+10bit-complete
packages/CMakeFiles/x265-complete
packages/curl-prefix/src/curl-stamp/curl-done
packages/curl-prefix/src/curl-stamp/curl-download
packages/curl-prefix/src/curl-stamp/curl-gitinfo.txt
packages/libass-prefix/src/libass-stamp/libass-done
packages/libass-prefix/src/libass-stamp/libass-download
packages/libass-prefix/src/libass-stamp/libass-gitinfo.txt
packages/mpv-prefix/src/mpv-stamp/mpv-done
packages/mpv-prefix/src/mpv-stamp/mpv-download
packages/mpv-prefix/src/mpv-stamp/mpv-gitinfo.txt
packages/opus-dnn-prefix/src/opus-dnn-stamp/opus-dnn-done
packages/opus-dnn-prefix/src/opus-dnn-stamp/opus-dnn-download
packages/opus-dnn-prefix/src/opus-dnn-stamp/opus-dnn-urlinfo.txt
packages/svtav1-prefix/src/svtav1-stamp/svtav1-done
packages/svtav1-prefix/src/svtav1-stamp/svtav1-download
packages/svtav1-prefix/src/svtav1-stamp/svtav1-gitinfo.txt
packages/x265-8+10bit-prefix/src/x265-8+10bit-stamp/x265-8+10bit-custominfo.txt
packages/x265-8+10bit-prefix/src/x265-8+10bit-stamp/x265-8+10bit-done
packages/x265-8+10bit-prefix/src/x265-8+10bit-stamp/x265-8+10bit-download
packages/x265-prefix/src/x265-stamp/x265-done
packages/x265-prefix/src/x265-stamp/x265-download
packages/x265-prefix/src/x265-stamp/x265-gitinfo.txt
"""
# What both say libmpv-2.dll links: curl dropped, opus-dnn folded into opus
# and x265's 8+10-bit build into x265.
NINJA_LINKED = ["libass", "mpv", "opus", "svtav1", "x265"]


def plant_package(build, subdir, package, info, source):
    """A configured package in a synthetic winbuild build tree: the info file
    ExternalProject writes beside the stamps, in its real shape, and a source
    tree holding one file."""
    stamp = build / subdir / f"{package}-prefix" / "src" / f"{package}-stamp"
    stamp.mkdir(parents=True)
    (stamp / f"{package}-{info}info.txt").write_text(
        "# This is a generated file and its contents are an internal implementation detail.\n"
        "# The download step will be re-executed if anything in this file changes.\n"
        "# No other meaning or use of this file is supported.\n\n"
        f"method={info}\nsource_dir={source}\nwork_dir={source.parent}\n",
        encoding="utf-8",
    )
    source.mkdir(parents=True, exist_ok=True)
    (source / "COPYING").write_text("licence\n", encoding="utf-8")


def first_word(line):
    return line.strip().split(" ", 1)[0] if line.strip() else ""


def keyword_sequence(text, keywords):
    """The keyword of each line whose first word is in `keywords`, in order."""
    return [word for word in map(first_word, text.splitlines()) if word in keywords]


def passthrough(text):
    """The lines the rewrite must leave alone: everything but the keywords it
    owns and the single GIT_REPOSITORY it retargets."""
    owned = set(pin_packages.INJECTED_KEYWORDS) | {"GIT_REPOSITORY"}
    return [line for line in text.splitlines() if first_word(line) not in owned]


def series_entries(component):
    """The repo's resolved windows series, read independently of the driver:
    series.common first, then series.<group>, comments and blanks ignored."""
    entries = []
    component_pin = json.loads((REPO / "versions.json").read_text())["components"][component]
    variant = component_pin.get("overrides", {}).get("windows", {}).get("patchSet", component_pin.get("patchSet"))
    suffix = f".{variant}" if variant else ""
    for name in (f"series.common{suffix}", f"series.{pin_packages.GROUP}{suffix}"):
        path = REPO / "patches" / component / name
        if path.is_file():
            entries += [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
                        if line.strip() and not line.startswith("#")]
    return entries


def read_tree(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*")
            if path.is_file()}


class CachedPatchTest(unittest.TestCase):
    def test_patch_content_changes_the_key_without_moving_the_source_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            pool = repo / 'patches/widget/pool'
            pool.mkdir(parents=True)
            (pool.parent / 'series.windows').write_text('fix.patch\n')
            patch = pool / 'fix.patch'
            patch.write_text('old patch')
            first = pin_packages.source_patch_key(repo, 'widget')
            patch.write_text('new patch')
            self.assertNotEqual(first, pin_packages.source_patch_key(repo, 'widget'))
            self.assertEqual(pin_packages.source_patch_key(repo, 'absent'), '-')

    def test_warm_source_and_build_reset_only_when_patch_identity_changes(self):
        driver = (HERE / 'build.sh').read_text()
        functions = driver[driver.index('drop_stamps() {'):driver.index('\ninvalidate_stale_pins\n')]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            work = root / 'work'
            source = work / 'src/lcevc_dec'
            source.mkdir(parents=True)
            subprocess.run(['git', 'init', '-q', str(source)], check=True)
            (source / 'header.h').write_text('pristine')
            subprocess.run(['git', '-C', str(source), 'add', '.'], check=True)
            subprocess.run(['git', '-C', str(source), '-c', 'user.name=Test', '-c',
                            'user.email=test@example.invalid', 'commit', '-qm', 'fixture'], check=True)
            pin = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
            build = root / 'build'
            stamp = build / 'lcevc_dec-prefix/src/lcevc_dec-stamp/built'
            helper = root / 'helper'
            helper.mkdir()
            def run(key):
                (helper / 'pin_packages.py').write_text(
                    'print(' + repr(f'lcevc_dec lcevc_dec {pin} unused {key}') + ')\n')
                subprocess.run(['bash', '-euo', 'pipefail', '-c',
                                'HERE="$1"; WORK="$2"; BUILD="$3"; ' + functions +
                                '\ninvalidate_stale_pins', 'test', str(helper), str(work), str(build)],
                               check=True, stdout=subprocess.DEVNULL)
            stamp.parent.mkdir(parents=True)
            stamp.touch()
            (source / 'header.h').write_text('obsolete patched header')
            run('first')
            self.assertEqual((source / 'header.h').read_text(), 'pristine')
            self.assertFalse(stamp.exists())
            (source / 'header.h').write_text('current patched header')
            stamp.touch()
            run('first')
            self.assertEqual((source / 'header.h').read_text(), 'current patched header')
            self.assertTrue(stamp.exists())
            run('changed')
            self.assertEqual((source / 'header.h').read_text(), 'pristine')
            self.assertFalse(stamp.exists())


class PinPackagesTest(unittest.TestCase):
    def test_optional_decoder_requires_its_sdk(self):
        text = pin_packages.enable_ffmpeg_xevd((TESTDATA / 'ffmpeg.cmake').read_text())
        for component, library in [('lcevc_dec', 'liblcevc-dec'), ('dav2d', 'libdav2d')]:
            with self.subTest(component=component):
                enabled = pin_packages.enable_ffmpeg_decoder(text, component, library)
                dependency = f'        {component}\n'
                self.assertIn(dependency, enabled)
                self.assertIn(f'        --enable-{library}\n', enabled)
                self.assertEqual(pin_packages.enable_ffmpeg_decoder(enabled, component, library), enabled)
                with self.assertRaises(SystemExit):
                    pin_packages.enable_ffmpeg_decoder(enabled.replace(dependency, ''), component, library)

    def test_windows_lcevc_clock_patch_avoids_unconditional_x86_intrinsics(self):
        patch_name = "0002-mingw-architecture-safe-clock-intrinsic.patch"
        self.assertIn(patch_name, pin_packages.resolve_series(REPO, "lcevc_dec"))
        patch = (REPO / "patches/lcevc_dec/pool" / patch_name).read_text(encoding="utf-8")
        self.assertIn("clock_win32.h", patch)
        self.assertIn("-#include <immintrin.h>", patch)
        self.assertIn("+#ifdef _MSC_VER", patch)
        self.assertIn("+#include <intrin.h>", patch)

    def test_windows_clang_uses_standard_arm_intrinsics_header(self):
        name = '0003-clang-windows-arm-neon-header.patch'
        self.assertIn(name, pin_packages.resolve_series(REPO, 'lcevc_dec'))
        patch = (REPO / 'patches/lcevc_dec/pool' / name).read_text()
        self.assertIn('+#if defined(_MSC_VER) && !defined(__clang__)', patch)
        self.assertIn(' #include <arm_neon.h>', patch)

    def test_ffmpeg_xevd_dependency_and_wrapper_are_added_together(self):
        text = (TESTDATA / "ffmpeg.cmake").read_text(encoding="utf-8")
        enabled = pin_packages.enable_ffmpeg_xevd(text)
        self.assertIn("        xevd\n", enabled)
        self.assertIn("        --enable-libxevd\n", enabled)
        self.assertEqual(pin_packages.enable_ffmpeg_xevd(enabled), enabled)
        with self.assertRaises(SystemExit):
            pin_packages.enable_ffmpeg_xevd(enabled.replace("        xevd\n", ""))

    def test_ffmpeg9_drops_removed_output_device_option(self):
        text = (TESTDATA/'ffmpeg.cmake').read_text()
        self.assertIn('--enable-opengl', text)
        updated = pin_packages.remove_ffmpeg9_obsolete_options(text)
        self.assertNotIn('--enable-opengl', updated)
        self.assertIn('--enable-libplacebo', updated)
        self.assertIn('--enable-openal', updated)
        self.assertEqual(pin_packages.remove_ffmpeg9_obsolete_options(updated), updated)

    def test_ffmpeg_patch_step_restores_sparse_fate_references(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); source = root/'source'; source.mkdir()
            def git(*args):
                return subprocess.check_output(['git', '-C', str(source), *args], text=True).strip()
            git('init', '-q')
            reference = source/'tests/ref/fate/hdr_dynamic_metadata'
            reference.parent.mkdir(parents=True); reference.write_text('before\n')
            (source/'source.c').write_text('int main(void) { return 0; }\n')
            git('add', '.')
            git('-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture')
            commit = git('rev-parse', 'HEAD')
            git('sparse-checkout', 'set', '--no-cone', '/*', '!/tests')
            self.assertFalse(reference.exists())
            patch_file = root/'ffmpeg-0001-fate.patch'
            patch_file.write_text('--- a/tests/ref/fate/hdr_dynamic_metadata\n'
                                  '+++ b/tests/ref/fate/hdr_dynamic_metadata\n'
                                  '@@ -1 +1 @@\n-before\n+after\n')
            pins = {'url': 'https://example.invalid/ffmpeg', 'ref': commit,
                    'commit': commit, 'version': 'fixture'}
            rewritten = pin_packages.rewrite((TESTDATA/'ffmpeg.cmake').read_text(), 'ffmpeg', pins, True)
            command = next(line for line in rewritten.splitlines() if line.strip().startswith('PATCH_COMMAND'))
            command = command.split('${EXEC} "', 1)[1].rsplit('"', 1)[0]
            command = command.replace('${CMAKE_CURRENT_SOURCE_DIR}', str(root))
            subprocess.run(['bash', '-c', command], cwd=source, check=True)
            self.assertEqual(reference.read_text(), 'after\n')

    def test_windows_uses_the_selected_fel_sources_and_patches(self):
        self.assertEqual(pin_packages.resolve_series(REPO, "ffmpeg"), [
            "0900-fel-common-integration.patch", "0049-fel-align-libxevd-wrapper.patch",
            "0048-libxevd-reset-for-seeking.patch", "0050-libdav2d-av2-playback.patch",
            "0081-fel-http-reuse-a-connection-only-when-safe.patch",
            "0043-seek-rescale-index-timestamps-once.patch",
            "0045-hevc-index-the-collocated-motion-field-by-its-own-sps.patch",
            "0046-hevc-reject-a-second-layer-with-id-0.patch",
            "0082-fel-http-content-range-without-a-last-byte.patch",
            "0083-http-unknown-length-clean-eof-is-eof.patch",
            "0086-hls-reuse-connections-behind-a-callers-own-stream.patch",
            "0090-dashdec-leave-libxml2s-global-state-alone.patch",
            "0091-http-bound-drain-and-check-redirect-authority.patch",
            "0084-fel-http-pace-reconnects-and-stop-at-a-final-4xx.patch",
            "0085-http-do-not-repeat-a-body-that-starts-over.patch",
            "0901-fel-windows-libssh-host-key.patch",
            "0920-pleazyng-retain-dovi-display-extensions.patch"])
        self.assertIn("0931-windows-standard-dv-host.patch", pin_packages.resolve_series(REPO, "mpv"))
        self.assertIn("0910-pleazyng-dovi-opponent-render.patch", pin_packages.resolve_series(REPO, "libplacebo"))
        self.assertIn("0902-fel-ordered-audio-tap.patch", pin_packages.resolve_series(REPO, "mpv"))
        self.assertIn("0900-fel-reject-failed-composition.patch", pin_packages.resolve_series(REPO, "libplacebo"))
        self.assertIn("libplacebo", pin_packages.COMPONENTS)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pin-packages-test-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        versions = json.loads((REPO / "versions.json").read_text(encoding="utf-8"))
        self.pins = {component: pin_packages.resolved_pins(versions, component)
                     for component in COMPONENT_FILES}
        self.winbuild = self.tmp / "mpv-winbuild-cmake"
        for fixture, relative in CHECKOUT_FILES.items():
            path = self.winbuild / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(TESTDATA / fixture, path)

    def package_text(self, component):
        return (self.winbuild / CHECKOUT_FILES[COMPONENT_FILES[component]]).read_text(
            encoding="utf-8")

    def run_main(self):
        return pin_packages.main(["--winbuild", str(self.winbuild), "--repo", str(REPO)])

    def test_fixtures_are_the_audited_upstream_bytes(self):
        # The strip-before-inject idempotency contract rests on these being
        # upstream's own bytes, so the PROVENANCE digests are enforced rather
        # than decorative.
        recorded = {}
        for line in (TESTDATA / "PROVENANCE").read_text(encoding="utf-8").splitlines():
            fields = line.strip().lstrip("#").split()
            if len(fields) == 2 and len(fields[0]) == 64:
                recorded[fields[1]] = fields[0]
        self.assertEqual(sorted(recorded), sorted([*CHECKOUT_FILES, IDIOM_FIXTURE]))
        for name, digest in recorded.items():
            with self.subTest(fixture=name):
                blob = (TESTDATA / name).read_bytes()
                self.assertEqual(hashlib.sha256(blob).hexdigest(), digest)
        for name in CHECKOUT_FILES:
            # Nothing this script injects is already in a payload file, and an
            # extra's own pin/patch keywords are single lines the strip removes
            # whole (llvm carries upstream's GIT_REMOTE_NAME/GIT_TAG, openssl
            # its GIT_REMOTE_NAME/GIT_RESET and git am PATCH_COMMAND; mbedtls
            # is the idiom, not a rewritten file). A continuation line would
            # survive the strip and skew the rewrite.
            text = (TESTDATA / name).read_text(encoding="utf-8")
            words = keyword_sequence(text, set(pin_packages.INJECTED_KEYWORDS))
            if name in {f"{c}.cmake" for c in pin_packages.COMPONENTS}:
                self.assertNotIn("GIT_RESET", words)
                self.assertNotIn("PATCH_COMMAND", words)
            lines = text.splitlines()
            for index, line in enumerate(lines):
                if first_word(line) in pin_packages.INJECTED_KEYWORDS:
                    with self.subTest(fixture=name, line=line):
                        self.assertTrue(first_word(lines[index + 1]).isupper())

    def test_rewrite_pins_every_component_to_its_resolved_commit(self):
        for component, fixture in COMPONENT_FILES.items():
            with self.subTest(component=component):
                pins = self.pins[component]
                text = (TESTDATA / fixture).read_text(encoding="utf-8")
                pinned = pin_packages.rewrite(text, component, pins, False)
                # GIT_TAG is the resolved commit, not the human ref: the tag
                # value is what lands in <pkg>-gitinfo.txt, the only graph
                # input that dirties the download step on a warm tree.
                self.assertIn(
                    '    UPDATE_COMMAND ""\n'
                    "    GIT_REMOTE_NAME origin\n"
                    f"    GIT_TAG {pins['commit']}\n"
                    f"    GIT_RESET {pins['commit']} #",
                    pinned,
                )
                self.assertNotIn("PATCH_COMMAND", pinned)
                repository = [line for line in pinned.splitlines() if "GIT_REPOSITORY" in line]
                self.assertEqual(len(repository), 1)
                self.assertIn(pins["url"], repository[0])
                self.assertTrue(repository[0].rstrip().endswith(".git"))
                # Everything but the pin block and GIT_REPOSITORY survives,
                # and a re-run over the output converges.
                self.assertEqual(passthrough(text), passthrough(pinned))
                self.assertEqual(pin_packages.rewrite(pinned, component, pins, False), pinned)

    def test_patched_block_follows_the_mbedtls_idiom(self):
        # The keyword shape upstream itself uses for a pinned+patched package,
        # taken from the mbedtls fixture rather than hardcoded here.
        idiom = {"PATCH_COMMAND", "UPDATE_COMMAND", "GIT_REMOTE_NAME", "GIT_TAG", "GIT_RESET"}
        pins = self.pins["mpv"]
        pinned = pin_packages.rewrite(
            (TESTDATA / "mpv.cmake").read_text(encoding="utf-8"), "mpv", pins, True)
        self.assertEqual(
            keyword_sequence(pinned, idiom),
            keyword_sequence((TESTDATA / IDIOM_FIXTURE).read_text(encoding="utf-8"), idiom),
        )
        # The patch step resets to the pin before applying: a step re-run on
        # its own (series-only change, or a warm-cache step cascade) must
        # converge instead of double-applying onto a patched tree.
        self.assertIn(
            "    PATCH_COMMAND ${EXEC} "
            f'"git reset --hard {pins["commit"]} -q '
            '&& git apply ${CMAKE_CURRENT_SOURCE_DIR}/mpv-*.patch"\n'
            '    UPDATE_COMMAND ""\n'
            "    GIT_REMOTE_NAME origin\n"
            f"    GIT_TAG {pins['commit']}\n"
            f"    GIT_RESET {pins['commit']} # {pins['ref']} {pins['version']}\n",
            pinned,
        )

    def test_main_rewrites_the_checkout_end_to_end(self):
        # main() is what CI runs: drive it instead of re-composing its stages,
        # so a dropped gate, a skipped EXTRA_COMPONENTS loop or an
        # unconditional write fails here.
        self.assertEqual(self.run_main(), 0)
        for component in COMPONENT_FILES:
            with self.subTest(component=component):
                pinned = self.package_text(component)
                self.assertIn(f"    GIT_TAG {self.pins[component]['commit']}\n", pinned)
                self.assertEqual(pinned.count("GIT_TAG"), 1)
        for component in (*pin_packages.COMPONENTS, *pin_packages.CUSTOM_DECODER_COMPONENTS):
            with self.subTest(staged=component):
                entries = series_entries(component)
                staged = sorted(path.name for path
                                in (self.winbuild / "packages").glob(f"{component}-*.patch"))
                self.assertEqual(
                    staged,
                    sorted(f"{component}-{index:04d}-{name}"
                           for index, name in enumerate(entries, start=1)),
                )
                self.assertEqual("PATCH_COMMAND" in self.package_text(component), bool(entries))
        for component in pin_packages.EXTRA_COMPONENTS:
            with self.subTest(extra=component):
                pinned = self.package_text(component)
                upstream = (TESTDATA / COMPONENT_FILES[component]).read_text(encoding="utf-8")
                # An extra's own patch step survives as git apply over the
                # same glob; one without a patch step gains none.
                own_patches = component in pin_packages.CUSTOM_DECODER_COMPONENTS and bool(series_entries(component))
                self.assertEqual("PATCH_COMMAND" in pinned, "PATCH_COMMAND" in upstream or own_patches)
                self.assertNotIn("git am", pinned)
        # The gates main() applies on top of the rewrite: dropping one ships a
        # configure failure (ffmpeg aarch64 cuda), a silently disabled feature
        # (vapoursynth) or a DLL without its PDB (libmpv-2.pdb capture).
        self.assertNotIn("-Dsubrandr=enabled", self.package_text("mpv"))
        self.assertIn("-Dvapoursynth=disabled", self.package_text("mpv"))
        self.assertIn(pin_packages.MPV_COPY_DEBUG + pin_packages.MPV_COPY_LIBMPV_PDB,
                      self.package_text("mpv"))
        self.assertNotIn(pin_packages.FFMPEG_CUDA_ORIGINAL, self.package_text("ffmpeg"))
        self.assertTrue(self.package_text("ffmpeg").startswith(pin_packages.FFMPEG_CUDA_GUARD))
        steps = (self.winbuild / "cmake/custom_steps.cmake").read_text(encoding="utf-8")
        self.assertNotIn(pin_packages.CHECK_GIT_ORIGINAL, steps)
        self.assertIn(pin_packages.CHECK_GIT_NEUTRALIZED, steps)
        davs2 = (self.winbuild / "packages/davs2.cmake").read_text(encoding="utf-8")
        self.assertIn(pin_packages.DAVS2_BUILD_TIME, davs2)
        xevd = self.package_text("xevd")
        self.assertIn(f"GIT_TAG {self.pins['xevd']['commit']}", xevd)
        self.assertIn("-DSET_PROF=MAIN", xevd)
        package_list = (self.winbuild / "packages/CMakeLists.txt").read_text(encoding="utf-8")
        self.assertEqual(package_list.count("    xevd\n"), 1)
        self.assertIn("        xevd\n", self.package_text("ffmpeg"))
        self.assertIn("        --enable-libxevd\n", self.package_text("ffmpeg"))
        openal = (self.winbuild / "packages/openal-soft.cmake").read_text(encoding="utf-8")
        self.assertIn("-DALSOFT_ENABLE_MODULES=OFF\n        -DCMAKE_CXX_SCAN_FOR_MODULES=OFF", openal)

        highway = (self.winbuild / "packages/highway.cmake").read_text(encoding="utf-8")
        self.assertIn(pin_packages.HIGHWAY_TESTS_STANDALONE, highway)
        self.assertIn("-nostdinc++", (self.winbuild / "toolchain/llvm/llvm-libcxx.cmake").read_text())

    def test_libcxx_bootstrap_excludes_cached_standard_headers(self):
        original = (TESTDATA / 'llvm-libcxx.cmake').read_text()
        fixed = pin_packages.isolate_libcxx_bootstrap(original)
        self.assertIn('-DCMAKE_CXX_FLAGS=-nostdinc++', fixed)
        self.assertEqual(pin_packages.isolate_libcxx_bootstrap(fixed), fixed)
        with self.assertRaises(SystemExit):
            pin_packages.isolate_libcxx_bootstrap(original.replace('-DCMAKE_CXX_COMPILER=', '-DRENAMED_COMPILER='))

    def test_main_converges_on_a_second_run(self):
        self.run_main()
        first = read_tree(self.winbuild)
        # A patch left behind by a longer series must not survive the re-run:
        # the staged-patch glob is what makes the rewrite idempotent.
        (self.winbuild / "packages" / "mpv-9999-stale.patch").write_text(PATCH)
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(first, read_tree(self.winbuild))

    def test_upstream_git_am_step_becomes_a_pinned_git_apply(self):
        # winbuild patches openssl with `git am`, which commits: build.sh would
        # read the patched HEAD as a stale pin and rebuild openssl and every
        # dependent on each warm run. The converted step keeps HEAD at the pin
        # and still applies upstream's openssl-*.patch files.
        text = (TESTDATA / "openssl.cmake").read_text(encoding="utf-8")
        self.assertIn("git am --3way ${CMAKE_CURRENT_SOURCE_DIR}/openssl-*.patch", text)
        self.assertTrue(pin_packages.upstream_patch_step(text, "openssl"))
        pins = self.pins["openssl"]
        pinned = pin_packages.rewrite(text, "openssl", pins, True)
        self.assertIn(
            "    PATCH_COMMAND ${EXEC} "
            f'"git reset --hard {pins["commit"]} -q '
            '&& git apply ${CMAKE_CURRENT_SOURCE_DIR}/openssl-*.patch"\n'
            '    UPDATE_COMMAND ""\n'
            "    GIT_REMOTE_NAME origin\n"
            f"    GIT_TAG {pins['commit']}\n"
            f"    GIT_RESET {pins['commit']} # {pins['ref']} {pins['version']}\n",
            pinned,
        )
        # upstream's master-snapshot GIT_RESET is gone, not doubled
        self.assertEqual(keyword_sequence(pinned, {"GIT_RESET"}), ["GIT_RESET"])
        self.assertTrue(pin_packages.upstream_patch_step(pinned, "openssl"))
        self.assertEqual(pin_packages.rewrite(pinned, "openssl", pins, True), pinned)

    def test_fontconfig_main_tip_becomes_the_pinned_commit(self):
        # winbuild builds fontconfig's main tip and git-ams its own patches;
        # upstream dff5c35 broke them. The rewrite pins the commit they apply
        # to, replaces upstream's GIT_TAG main and keeps the patches as git apply.
        text = (TESTDATA / "fontconfig.cmake").read_text(encoding="utf-8")
        self.assertIn("    GIT_TAG main\n", text)
        self.assertIn("git am --3way ${CMAKE_CURRENT_SOURCE_DIR}/fontconfig-*.patch", text)
        pins = self.pins["fontconfig"]
        pinned = pin_packages.rewrite(text, "fontconfig", pins, True)
        self.assertIn(
            "    PATCH_COMMAND ${EXEC} "
            f'"git reset --hard {pins["commit"]} -q '
            '&& git apply ${CMAKE_CURRENT_SOURCE_DIR}/fontconfig-*.patch"\n',
            pinned,
        )
        self.assertIn(f"    GIT_TAG {pins['commit']}\n", pinned)
        self.assertNotIn("GIT_TAG main", pinned)
        self.assertEqual(keyword_sequence(pinned, {"GIT_TAG"}), ["GIT_TAG"])
        self.assertEqual(pin_packages.rewrite(pinned, "fontconfig", pins, True), pinned)

    def test_unrecognized_upstream_patch_step_fails(self):
        # A winbuild bump that reshapes an extra's patch step must be audited,
        # not silently dropped by the strip.
        for step in ('    PATCH_COMMAND ${EXEC} sed -i s/a/b/ <SOURCE_DIR>/x.c\n',
                     '    PATCH_COMMAND ${EXEC} git am ${CMAKE_CURRENT_SOURCE_DIR}/other-*.patch\n'):
            with self.subTest(step=step), self.assertRaises(SystemExit):
                pin_packages.upstream_patch_step(step, "openssl")
        self.assertFalse(pin_packages.upstream_patch_step('    UPDATE_COMMAND ""\n', "openssl"))

    def test_check_git_fixture_matches_audited_idiom(self):
        # neutralize_check_git string-matches the exact upstream injection
        # guard; a winbuild bump that reshapes it must fail loud, not
        # silently skip.
        text = (TESTDATA / "custom_steps.cmake").read_text(encoding="utf-8")
        self.assertEqual(text.count(pin_packages.CHECK_GIT_ORIGINAL), 1)
        self.assertNotIn(pin_packages.CHECK_GIT_NEUTRALIZED, text)

    def test_ffmpeg_cuda_is_arch_gated(self):
        # The pinned release ffmpeg's ffnvcodec probe fails on
        # aarch64-w64-mingw32; the unconditional cuda enables become a
        # variable that is only set off-aarch64.
        text = (TESTDATA / "ffmpeg.cmake").read_text(encoding="utf-8")
        self.assertIn(pin_packages.FFMPEG_CUDA_ORIGINAL, text)
        gated = pin_packages.gate_ffmpeg_cuda(text)
        self.assertNotIn(pin_packages.FFMPEG_CUDA_ORIGINAL, gated)
        self.assertIn("${ffmpeg_cuda}", gated)
        self.assertTrue(gated.startswith(pin_packages.FFMPEG_CUDA_GUARD))
        # The four flags survive, exactly once, inside the guard.
        for flag in ("--enable-cuda-llvm", "--enable-cuvid", "--enable-nvdec", "--enable-nvenc"):
            self.assertEqual(gated.count(flag), 1)
        self.assertEqual(pin_packages.gate_ffmpeg_cuda(gated), gated)

    def test_mpv_master_only_options_are_stripped(self):
        # meson hard-errors on unknown options; subrandr and libcurl landed
        # after v0.41.0.
        text = (TESTDATA / "mpv.cmake").read_text(encoding="utf-8")
        self.assertIn("-Dsubrandr=enabled", text)
        self.assertIn("-Dlibcurl=enabled", text)
        self.assertIn("-Dvapoursynth=enabled", text)
        gated = pin_packages.gate_mpv_options(text)
        self.assertNotIn("-Dsubrandr", gated)
        self.assertNotIn("-Dlibcurl", gated)
        # vapoursynth flips to disabled: its import library does not satisfy
        # the pinned mpv's dllimport getVSScriptAPI reference.
        self.assertIn("-Dvapoursynth=disabled", gated)
        self.assertNotIn("-Dvapoursynth=enabled", gated)
        # Only the two master-only option lines vanish; DEPENDS entries stay.
        self.assertIn("subrandr\n", gated)
        self.assertIn("vapoursynth\n", gated)
        self.assertEqual(len(text.splitlines()) - 2, len(gated.splitlines()))
        self.assertEqual(pin_packages.gate_mpv_options(gated), gated)

    def test_libmpv_pdb_is_captured_into_mpv_debug(self):
        # lld writes libmpv-2.pdb beside the DLL in mpv's build dir, which
        # cleanup(mpv copy-package-dir) deletes. copy-binary gains one copy of
        # it into mpv-debug/, the tree copy-package-dir moves to the build
        # root's mpv-debug-*/, where package.sh packs it.
        text = (TESTDATA / "mpv.cmake").read_text(encoding="utf-8")
        self.assertEqual(text.count(pin_packages.MPV_COPY_DEBUG), 1)
        self.assertEqual(text.count(pin_packages.MPV_MOVE_DEBUG), 1)
        self.assertNotIn("libmpv-2.pdb", text)
        captured = pin_packages.capture_libmpv_pdb(text)
        self.assertIn(pin_packages.MPV_COPY_DEBUG + pin_packages.MPV_COPY_LIBMPV_PDB, captured)
        self.assertEqual(len(text.splitlines()) + 1, len(captured.splitlines()))
        # Inside copy-binary, which runs after the link, so the copy can only
        # read what the link wrote; the move to the build root comes later.
        step = captured.index("ExternalProject_Add_Step(mpv copy-binary\n")
        copy = captured.index(pin_packages.MPV_COPY_LIBMPV_PDB)
        self.assertLess(step, copy)
        self.assertLess(copy, captured.index("\n)\n", step))
        self.assertLess(copy, captured.index(pin_packages.MPV_MOVE_DEBUG))
        self.assertEqual(pin_packages.capture_libmpv_pdb(captured), captured)
        # Composes with the option gate the way main() applies both.
        gated = pin_packages.gate_mpv_options(text)
        self.assertEqual(pin_packages.capture_libmpv_pdb(gated),
                         pin_packages.gate_mpv_options(captured))

    def test_libmpv_pdb_capture_fails_on_changed_upstream_shape(self):
        text = (TESTDATA / "mpv.cmake").read_text(encoding="utf-8")
        copy, move = pin_packages.MPV_COPY_DEBUG, pin_packages.MPV_MOVE_DEBUG
        captured = pin_packages.capture_libmpv_pdb(text)
        upstream_pdb_copy = (
            "    COMMAND ${CMAKE_COMMAND} -E copy <BINARY_DIR>/libmpv-2.pdb"
            " ${CMAKE_CURRENT_BINARY_DIR}/mpv-dev/libmpv-2.pdb\n"
        )
        for name, changed in (
            ("debug copy missing", text.replace(copy, "")),
            ("debug copy duplicated", text.replace(copy, copy + copy)),
            ("debug tree not moved", text.replace(move, "")),
            ("debug tree moved twice", text.replace(move, move + move)),
            ("upstream copies the PDB itself", text.replace(copy, copy + upstream_pdb_copy)),
            ("capture duplicated", captured.replace(
                pin_packages.MPV_COPY_LIBMPV_PDB, pin_packages.MPV_COPY_LIBMPV_PDB * 2)),
        ):
            with self.subTest(name), self.assertRaises(SystemExit):
                pin_packages.capture_libmpv_pdb(changed)

    def test_davs2_build_time_is_pinned_after_configure(self):
        # version.sh writes `date` into source/version.h from configure; the
        # rewrite runs right after it, before the build compiles the header.
        text = (TESTDATA / "davs2.cmake").read_text(encoding="utf-8")
        self.assertEqual(text.count(pin_packages.DAVS2_CONFIGURE_END), 1)
        self.assertNotIn("XBUILD_TIME", text)
        pinned = pin_packages.pin_davs2_build_time(text)
        self.assertEqual(
            keyword_sequence(pinned, {"CONFIGURE_COMMAND", "COMMAND", "BUILD_COMMAND"}),
            ["CONFIGURE_COMMAND", "COMMAND", "BUILD_COMMAND"],
        )
        self.assertIn("        ${disable_asm}\n" + pin_packages.DAVS2_BUILD_TIME, pinned)
        self.assertEqual(len(text.splitlines()) + 1, len(pinned.splitlines()))
        self.assertEqual(pin_packages.pin_davs2_build_time(pinned), pinned)
        with self.assertRaises(SystemExit):
            pin_packages.pin_davs2_build_time(text.replace("${disable_asm}", "--enable-asm"))

    def test_highway_does_not_resolve_gtest_for_disabled_tests(self):
        text = (TESTDATA / "highway.cmake").read_text(encoding="utf-8")
        fixed = pin_packages.disable_highway_gtest(text)
        self.assertIn("-Dtest_standalone=true", fixed)
        self.assertEqual(fixed.replace("        -Dtest_standalone=true\n", ""), text)
        self.assertEqual(pin_packages.disable_highway_gtest(fixed), fixed)
        for changed in (text.replace("-Dtests=disabled", "-Dtests=enabled"),
                        text + "        -Dtest_standalone=false\n", text + text):
            with self.subTest(changed=changed), self.assertRaises(SystemExit):
                pin_packages.disable_highway_gtest(changed)

    def test_neutralize_check_git_suppresses_and_converges(self):
        text = (TESTDATA / "custom_steps.cmake").read_text(encoding="utf-8")
        fixed = pin_packages.neutralize_check_git(text)
        self.assertNotIn(pin_packages.CHECK_GIT_ORIGINAL, fixed)
        self.assertIn(pin_packages.CHECK_GIT_NEUTRALIZED, fixed)
        # The step must be unreachable: its commands touch the download stamp
        # and fake gitclone-lastrun.txt, which cascades warm rebuilds and can
        # adopt a wrong-pin source. The guard flip must leave the else-branch
        # (and everything else) intact.
        self.assertIn("check-git", fixed)  # step text remains, dead
        self.assertEqual(len(text.splitlines()), len(fixed.splitlines()))
        self.assertEqual(pin_packages.neutralize_check_git(fixed), fixed)

    def test_neutralize_check_git_fails_on_unknown_shape(self):
        with self.assertRaises(SystemExit):
            pin_packages.neutralize_check_git("function(force_rebuild_git _name)\n")

    def test_overrides_windows_folds_into_pins(self):
        versions = {
            "components": {
                "ffmpeg": {
                    "version": "n9.0.2",
                    "url": "https://github.com/FFmpeg/FFmpeg",
                    "ref": "n9.0.2",
                    "commit": "946fcce07b6dcd0331c8cc609192aeff5e1924f8",
                    "overrides": {"windows": {"commit": "f" * 40, "ref": "windows-branch"}},
                }
            }
        }
        pins = pin_packages.resolved_pins(versions, "ffmpeg")
        self.assertEqual(pins["commit"], "f" * 40)
        self.assertEqual(pins["ref"], "windows-branch")
        self.assertEqual(pins["url"], "https://github.com/FFmpeg/FFmpeg")

    def test_missing_commit_fails(self):
        versions = {"components": {"mpv": {"version": "v1", "url": "u", "ref": "v1"}}}
        with self.assertRaises(SystemExit):
            pin_packages.resolved_pins(versions, "mpv")

    def test_linked_packages_from_either_ninja(self):
        for name, inputs in (("1.11", NINJA_1_11_INPUTS), ("1.13", NINJA_1_13_INPUTS)):
            with self.subTest(ninja=name):
                self.assertEqual(pin_packages.linked_packages(inputs.splitlines()), NINJA_LINKED)
        # Every x265 bit-depth build folds into x265, and a not-linked package
        # is dropped wherever the graph names it.
        lines = [f"packages/{p}-prefix/src/{p}-stamp/{p}-done"
                 for p in ("mpv", "x265-10bit", "x265-10bit-lib", "vulkan", "subrandr", "nghttp3")]
        self.assertEqual(pin_packages.linked_packages(lines), ["mpv", "x265"])

    def test_linked_packages_fails_without_mpv(self):
        # A query that names no mpv step read the wrong target or a graph
        # whose layout moved; an empty or partial list must not ship.
        lines = [line for line in NINJA_1_13_INPUTS.splitlines() if "mpv" not in line]
        with self.assertRaises(SystemExit):
            pin_packages.linked_packages(lines)
        with self.assertRaises(SystemExit):
            pin_packages.linked_packages([])

    def test_licence_folders_are_the_keyed_component_names(self):
        # check --group windows requires a folder per group.json component
        # (but the build system's own, which ships no text), so the folders of
        # the pinned packages have to be those names.
        group = json.loads((HERE / "group.json").read_text(encoding="utf-8"))
        keyed = set(group["artifacts"]["libmpv-windows"]["components"]) - {pin_packages.WINBUILD_COMPONENT}
        stems = list(pin_packages.COMPONENTS) + [Path(r).stem for r in pin_packages.EXTRA_COMPONENTS.values()]
        self.assertLessEqual(keyed, {pin_packages.licence_folder(stem) for stem in stems})
        self.assertEqual(pin_packages.licence_folder("svtav1"), "svt-av1")
        self.assertEqual(pin_packages.licence_folder("nvcodec-headers"), "nv-codec-headers")
        self.assertEqual(pin_packages.licence_folder("freetype2"), "freetype2")

    def test_licence_sources_are_the_recorded_source_dirs(self):
        build = self.tmp / "x86_64"
        src = self.tmp / "src"
        for package in ("libass", "mpv", "svtav1", "x265"):
            plant_package(build, "packages", package, "git", src / package)
        opus = build / "packages" / "opus-prefix" / "src" / "opus"
        plant_package(build, "packages", "opus", "url", opus)
        for package in pin_packages.TOOLCHAIN_RUNTIME:
            plant_package(build, "toolchain", package, "git", src / package)
        self.assertEqual(
            pin_packages.licence_sources(build, NINJA_1_11_INPUTS.splitlines()),
            [("libass", src / "libass"), ("llvm", src / "llvm"), ("mingw-w64", src / "mingw-w64"),
             ("mpv", src / "mpv"), ("opus", opus), ("svt-av1", src / "svtav1"), ("x265", src / "x265")],
        )
        # ExternalProject creates every SOURCE_DIR at configure time, so an
        # empty one is a source that was never fetched or has gone.
        (opus / "COPYING").unlink()
        with self.assertRaises(SystemExit):
            pin_packages.licence_sources(build, NINJA_1_11_INPUTS.splitlines())
        shutil.rmtree(opus)
        with self.assertRaises(SystemExit):
            pin_packages.licence_sources(build, NINJA_1_11_INPUTS.splitlines())

    def test_licence_sources_need_the_package_configured(self):
        build = self.tmp / "x86_64"
        plant_package(build, "packages", "mpv", "git", self.tmp / "src" / "mpv")
        with self.assertRaises(SystemExit):
            pin_packages.licence_sources(build, ["packages/mpv-prefix/src/mpv-stamp/mpv-done",
                                                 "packages/libass-prefix/src/libass-stamp/libass-done"])

    def test_info_source_dir(self):
        text = "method=url\nsource_dir=/w/x86_64/packages/lzo-prefix/src/lzo\nwork_dir=/w/x86_64\n"
        self.assertEqual(pin_packages.info_source_dir(text), "/w/x86_64/packages/lzo-prefix/src/lzo")
        self.assertIsNone(pin_packages.info_source_dir("method=git\nwork_dir=/w/src\n"))


CREATED_IGNORED = """diff --git a/m4/extra.m4 b/m4/extra.m4
new file mode 100644
index 0000000..2222222
--- /dev/null
+++ b/m4/extra.m4
@@ -0,0 +1 @@
+dnl created by the series
"""


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def shell_functions(names):
    """The named function definitions, verbatim, from build.sh."""
    text = (HERE / "build.sh").read_text(encoding="utf-8")
    bodies = []
    for name in names:
        found = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", text, re.S | re.M)
        assert found, f"build.sh: no function {name}"
        bodies.append(found.group(0))
    return "".join(bodies)


class PatchStateTest(unittest.TestCase):
    """A warm build's cached libass source against its patch stamp: a checkout
    pinned by the real main(), a libass source whose pin this test commits,
    and a one-patch libass series staged where main() stages the real one."""

    COMMENT = "Say new, because the old word was wrong."

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="patch-state-test-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.winbuild = self.tmp / "mpv-winbuild-cmake"
        for fixture, relative in CHECKOUT_FILES.items():
            path = self.winbuild / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(TESTDATA / fixture, path)
        self.assertEqual(pin_packages.main(["--winbuild", str(self.winbuild), "--repo", str(REPO)]), 0)

        self.sources = self.tmp / "src"
        self.source = self.sources / "libass"
        self.source.mkdir(parents=True)
        git(self.source, "init", "-q")
        (self.source / "a.c").write_text("old\n", encoding="utf-8")
        # Like libass's m4/ax_pthread.m4: the series creates a file its
        # source's .gitignore covers.
        (self.source / ".gitignore").write_text("m4/\n", encoding="utf-8")
        git(self.source, "add", "a.c", ".gitignore")
        git(self.source, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "pin")
        self.commit = git(self.source, "rev-parse", "HEAD")

        # This repo's versions.json with libass pinned to the test's commit,
        # beside a copy of the driver, so its default --repo finds it.
        self.repo = self.tmp / "repo"
        (self.repo / "platforms/windows").mkdir(parents=True)
        shutil.copyfile(HERE / "pin_packages.py", self.repo / "platforms/windows/pin_packages.py")
        # pin_packages.py loads the patch-series tools at import.
        (self.repo / "scripts").mkdir()
        shutil.copyfile(HERE.parent.parent / "scripts/patches.py", self.repo / "scripts/patches.py")
        self.versions = json.loads((REPO / "versions.json").read_text(encoding="utf-8"))
        libass = self.versions["components"]["libass"]
        libass.setdefault("overrides", {}).setdefault("windows", {})["commit"] = self.commit
        (self.repo / "versions.json").write_text(json.dumps(self.versions), encoding="utf-8")

        packages = self.winbuild / "packages"
        for staged in packages.glob("libass-*.patch"):
            staged.unlink()
        self.patch = packages / "libass-0001-say-new.patch"
        self.write_patch(self.COMMENT)

        self.build = self.tmp / "build" / "x86_64"
        self.stamps = self.build / "packages/libass-prefix/src/libass-stamp"
        self.state = self.build / ".patch-state"
        self.state.mkdir(parents=True)

    def write_patch(self, comment):
        self.patch.write_text(
            "From 0000000000000000000000000000000000000000 Mon Sep 17 00:00:00 2001\n"
            "Subject: [PATCH] a: say new\n\n"
            f"{comment}\n---\n" + PATCH + CREATED_IGNORED, encoding="utf-8")

    def patched_warm_tree(self):
        """What a run that patched libass leaves for the cache: the series
        applied to the source and the patch step's stamps."""
        git(self.source, "apply", str(self.patch))
        self.stamps.mkdir(parents=True)
        for step in ("download", "patch", "configure", "build", "install", "done"):
            (self.stamps / f"libass-{step}").touch()

    def libass_state(self):
        rows = pin_packages.patch_state(self.winbuild, self.versions, self.sources,
                                        self.build, self.state)
        return {row[0]: row for row in rows}["libass"]

    def record(self, digest):
        (self.state / "libass").write_text(f"{digest}\n", encoding="utf-8")

    def test_patch_sets_digest_covers_comments_and_the_pin(self):
        sets = {row[0]: row for row in pin_packages.patch_sets(self.winbuild, self.versions)}
        _, commit, digest, patches = sets["libass"]
        self.assertEqual((commit, patches), (self.commit, [self.patch]))
        self.write_patch("A reworded comment.")
        reworded = {row[0]: row for row in pin_packages.patch_sets(self.winbuild, self.versions)}
        self.assertNotEqual(reworded["libass"][2], digest)
        self.versions["components"]["libass"]["overrides"]["windows"]["commit"] = "0" * 40
        moved = {row[0]: row for row in pin_packages.patch_sets(self.winbuild, self.versions)}
        self.assertNotIn(moved["libass"][2], (digest, reworded["libass"][2]))
        # Only packages with a patch step have a series to check.
        self.assertNotIn("mingw-w64", sets)

    def test_holds_patches_compares_the_touched_files(self):
        self.assertFalse(pin_packages.holds_patches(self.source, self.commit, [self.patch]))
        git(self.source, "apply", str(self.patch))
        (self.source / "build-output.o").write_text("objects\n", encoding="utf-8")
        self.assertTrue(pin_packages.holds_patches(self.source, self.commit, [self.patch]))
        # The source's own index is left alone.
        self.assertEqual(git(self.source, "diff", "--cached", "--name-only"), "")
        (self.source / "a.c").write_text("newer\n", encoding="utf-8")
        self.assertFalse(pin_packages.holds_patches(self.source, self.commit, [self.patch]))
        self.assertFalse(pin_packages.holds_patches(self.tmp / "missing", self.commit, [self.patch]))

    def test_patch_verdict(self):
        verdict = pin_packages.patch_verdict
        self.assertIsNone(verdict(False, "other", "d", False))
        self.assertIsNone(verdict(True, "d", "d", True))
        self.assertIsNone(verdict(True, None, "d", True))
        self.assertEqual(verdict(True, "other", "d", True)[0], "purge")
        self.assertEqual(verdict(True, "other", "d", False)[0], "purge")
        self.assertEqual(verdict(True, None, "d", False)[0], "purge")
        self.assertEqual(verdict(True, "d", "d", False)[0], "reapply")

    def test_patched_packages_reads_patch_stamps_only(self):
        self.patched_warm_tree()
        other = self.build / "packages/mpv-prefix/src/mpv-stamp"
        other.mkdir(parents=True)
        (other / "mpv-download").touch()
        self.assertEqual(pin_packages.patched_packages(self.build), {"libass"})

    def test_stamp_never_stands_beside_another_series(self):
        _, _, digest, action, patches, reason = self.libass_state()
        self.assertEqual((action, patches, reason), ("keep", str(self.patch), ""),
                         "no stamp: the patch step runs anyway")
        self.patched_warm_tree()
        self.assertEqual(self.libass_state()[3], "keep", "a tree cached before digests were kept")
        self.record(digest)
        self.assertEqual(self.libass_state()[3], "keep")
        # What winbuild's postremovebuild leaves: stamped, source at the pin.
        git(self.source, "checkout", "-q", "--", "a.c")
        self.assertEqual(self.libass_state()[3], "reapply")
        # The same with no recorded series (the 2026-10-31 cache) can't be trusted.
        (self.state / "libass").unlink()
        self.assertEqual(self.libass_state()[3], "purge")
        git(self.source, "apply", "--include=a.c", str(self.patch))
        self.record("a digest of another series")
        self.assertEqual(self.libass_state()[3], "purge")

    def test_warm_build_reapplies_libass_after_a_comment_change(self):
        # The demo: build.sh's own check_patched_sources over a warm tree.
        # Run 1 leaves the series applied and stamped and records its digest;
        # a comment-only edit to the staged libass patch then makes the next
        # warm run reset libass to the pin and drop its stamps, so the patch
        # step re-applies the series, and later runs keep what that did.
        script = shell_functions(["drop_stamps", "purge_component", "check_patched_sources"])

        def warm_run():
            env = dict(os.environ, HERE=str(self.repo / "platforms/windows"), SRC=str(self.winbuild),
                       WORK=str(self.tmp), BUILD=str(self.build))
            run = subprocess.run(["bash", "-c", f"set -euo pipefail\n{script}check_patched_sources\n"],
                                 env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            return run.stdout

        self.patched_warm_tree()
        self.assertNotIn("libass", warm_run())
        recorded = (self.state / "libass").read_text(encoding="utf-8")
        self.assertEqual(warm_run(), "", "an unchanged series keeps the warm tree")

        self.write_patch("Say new; the comment is all that changed.")
        out = warm_run()
        self.assertIn("==> libass: its patch series or pin changed since it was patched; "
                      "resetting the source and re-applying", out)
        self.assertEqual((self.source / "a.c").read_text(encoding="utf-8"), "old\n")
        self.assertEqual(sorted(p.name for p in self.stamps.iterdir()), [],
                         "every libass stamp dropped, so the patch step re-runs")
        self.assertNotEqual((self.state / "libass").read_text(encoding="utf-8"), recorded)

        # The patch step re-applies the new series; the next warm run keeps it.
        git(self.source, "apply", str(self.patch))
        for step in ("download", "patch", "configure", "build", "install", "done"):
            (self.stamps / f"libass-{step}").touch()
        self.assertEqual(warm_run(), "")

        # winbuild's postremovebuild resets the source after install (its
        # `git clean -df` keeps the ignored file the series created); the next
        # warm run re-applies the series in place and keeps every stamp.
        git(self.source, "reset", "--hard", "-q", self.commit)
        git(self.source, "clean", "-qdf")
        self.assertTrue((self.source / "m4/extra.m4").exists())
        self.assertIn("==> libass: its source is back at the pin under its patch stamp; "
                      "re-applied its series in place", warm_run())
        self.assertEqual((self.source / "a.c").read_text(encoding="utf-8"), "new\n")
        self.assertEqual(len(list(self.stamps.iterdir())), 6)
        self.assertEqual(warm_run(), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
