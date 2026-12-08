#!/usr/bin/env python3
"""Reject compiler cache corruption, path escapes and target-runtime imports."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from host_llvm_cache import CROSS_TOOL_ALIASES, consume, installed_tool_names, llvm_recipe_sha256, prepare, refresh, restore_archive_tool_aliases, unpack


class HostCacheTest(unittest.TestCase):
    def test_cache_recipe_preserves_target_runtime_resource_version(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            recipe = root / 'toolchain/llvm/llvm.cmake'
            recipe.parent.mkdir(parents=True)
            recipe.write_text('set(clang_version "22")\nExternalProject_Add(llvm)\n')
            args = SimpleNamespace(build=root/'build', winbuild=root,
                                   archive=root/'cache.tar.gz', source=root/'llvm',
                                   image='pinned-image', sha256='a'*64, prefix=root/'install')
            with patch('host_llvm_cache.consume'):
                prepare(args)
            self.assertIn('set(clang_version "22")\n', recipe.read_text())
            self.assertIn('INSTALL_COMMAND', recipe.read_text())
            self.assertIn('--winbuild', recipe.read_text())

    def bundle(self, root, files, contents, extra=(), receipt_fields=None):
        archive = root / 'cache.tar.gz'
        receipt = {'schema': 2, 'files': files}
        receipt.update(receipt_fields or {})
        with tarfile.open(archive, 'w:gz') as tar:
            payload = json.dumps(receipt).encode()
            member = tarfile.TarInfo('receipt.json'); member.size = len(payload)
            tar.addfile(member, io.BytesIO(payload))
            for name, value in files.items():
                member = tarfile.TarInfo(name)
                if 'link' in value:
                    member.type = tarfile.SYMTYPE; member.linkname = value['link']
                    tar.addfile(member)
                else:
                    payload = contents[name]; member.size = len(payload)
                    tar.addfile(member, io.BytesIO(payload))
            for name in extra:
                tar.addfile(tarfile.TarInfo(name))
        return archive, hashlib.sha256(archive.read_bytes()).hexdigest()

    def refresh_bundle(self, root, libraries):
        contents = {'bin/llvm': b'llvm', 'bin/clang': b'clang'}
        files = {name: {'sha256': hashlib.sha256(data).hexdigest(), 'mode': 0o755}
                 for name, data in contents.items()}
        return self.bundle(root, files, contents, receipt_fields={
            'llvmCommit': 'pin', 'image': 'ubuntu-24.04', 'hostVersion': 'clang 22',
            'dynamicLibraries': libraries, 'packages': 'old'})

    def run_refresh(self, archive, libraries, version='clang 22', image='ubuntu-24.04'):
        with patch('host_llvm_cache.llvm_pin', return_value='pin'), \
             patch('host_llvm_cache.compiler_identity', return_value=version), \
             patch('host_llvm_cache.dynamic_libraries', return_value=libraries), \
             patch('host_llvm_cache.run', return_value='libz1=new'):
            refresh(SimpleNamespace(archive=archive, image=image))

    def test_refresh_rerecords_a_changed_runtime_closure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive, before = self.refresh_bundle(root, {'libz.so.1': 'a' * 64})
            self.run_refresh(archive, {'libz.so.1': 'b' * 64})
            after = hashlib.sha256(archive.read_bytes()).hexdigest()
            self.assertNotEqual(before, after)
            out = root / 'out'
            receipt = unpack(archive, after, out)
            self.assertEqual(receipt['dynamicLibraries'], {'libz.so.1': 'b' * 64})
            self.assertEqual(receipt['refreshedFrom'], before)
            self.assertEqual((out / 'bin/llvm').read_bytes(), b'llvm')

    def test_refresh_leaves_an_unchanged_closure_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, before = self.refresh_bundle(Path(temporary), {'libz.so.1': 'a' * 64})
            self.run_refresh(archive, {'libz.so.1': 'a' * 64})
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), before)

    def test_refresh_refuses_a_different_compiler_or_image(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive, before = self.refresh_bundle(Path(temporary), {'libz.so.1': 'a' * 64})
            with self.assertRaisesRegex(ValueError, 'version differs'):
                self.run_refresh(archive, {'libz.so.1': 'b' * 64}, version='clang 23')
            with self.assertRaisesRegex(ValueError, 'image differs'):
                self.run_refresh(archive, {'libz.so.1': 'b' * 64}, image='ubuntu-26.04')
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), before)

    def test_refresh_rejects_a_tampered_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            contents = {'bin/llvm': b'evil', 'bin/clang': b'clang'}
            files = {'bin/llvm': {'sha256': hashlib.sha256(b'llvm').hexdigest(), 'mode': 0o755},
                     'bin/clang': {'sha256': hashlib.sha256(b'clang').hexdigest(), 'mode': 0o755}}
            archive, _ = self.bundle(root, files, contents, receipt_fields={
                'llvmCommit': 'pin', 'image': 'ubuntu-24.04', 'hostVersion': 'clang 22',
                'dynamicLibraries': {}})
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                self.run_refresh(archive, {'libz.so.1': 'b' * 64})

    def test_cache_identity_uses_pristine_pinned_recipe_not_mutable_cmake_stamp(self):
        with tempfile.TemporaryDirectory() as temporary:
            winbuild = Path(temporary) / 'winbuild'
            recipe = winbuild / 'toolchain/llvm/llvm.cmake'
            recipe.parent.mkdir(parents=True)
            recipe.write_text('pinned LLVM configure recipe\n')
            subprocess.run(['git', '-C', str(winbuild), 'init', '-q'], check=True)
            subprocess.run(['git', '-C', str(winbuild), 'config', 'user.name', 'Test'], check=True)
            subprocess.run(['git', '-C', str(winbuild), 'config', 'user.email',
                            'test@example.invalid'], check=True)
            subprocess.run(['git', '-C', str(winbuild), 'add', 'toolchain/llvm/llvm.cmake'],
                           check=True)
            subprocess.run(['git', '-C', str(winbuild), 'commit', '-qm', 'pin recipe'],
                           check=True)
            commit = subprocess.check_output(
                ['git', '-C', str(winbuild), 'rev-parse', 'HEAD'], text=True).strip()
            with patch('host_llvm_cache.winbuild_pin', return_value=commit):
                pinned_sha = llvm_recipe_sha256(winbuild)
                recipe.write_text('generated ExternalProject CONFIGURE_COMMAND ""\n')
                self.assertEqual(llvm_recipe_sha256(winbuild), pinned_sha)
                subprocess.run(['git', '-C', str(winbuild), 'add', 'toolchain/llvm/llvm.cmake'],
                               check=True)
                subprocess.run(['git', '-C', str(winbuild), 'commit', '-qm', 'wrong recipe'],
                               check=True)
                with self.assertRaisesRegex(ValueError, 'checkout differs'):
                    llvm_recipe_sha256(winbuild)

    def test_export_keeps_the_legacy_workspace_path_from_install_logs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            real = root / 'runner' / 'workspace'
            legacy = root / 'opt/actions-runner/_work/mpv-build/mpv-build'
            real.mkdir(parents=True)
            legacy.parent.mkdir(parents=True)
            legacy.symlink_to(real, target_is_directory=True)
            prefix = legacy / 'build/windows/aarch64/install'
            installed = f'-- Installing: {prefix}/bin/llvm-readobj\n'
            log_prefix = Path(os.path.abspath(prefix))
            self.assertEqual(installed_tool_names(installed, log_prefix), {'bin/llvm-readobj'})
            canonical = real / 'build/windows/aarch64/install'
            canonical_log = f'-- Installing: {canonical}/bin/llvm-ar\n'
            self.assertEqual(installed_tool_names(canonical_log, log_prefix), {'bin/llvm-ar'})

    def test_export_discovers_required_aliases_missing_from_old_install_logs(self):
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary) / 'install'
            (prefix / 'bin').mkdir(parents=True)
            (prefix / 'bin/llvm').write_bytes(b'host compiler')
            for name in ('clang', 'clang++', 'ld.lld', 'llvm-ar', 'llvm-nm', 'llvm-readobj', *CROSS_TOOL_ALIASES):
                (prefix / 'bin' / name).symlink_to('llvm')
            discovered = installed_tool_names('-- Installing: /old/cache/install/bin/llvm\n', prefix)
            self.assertTrue({f'bin/{name}' for name in
                             ('llvm-ranlib', 'llvm-dlltool', 'llvm-rc', 'llvm-objcopy',
                              'llvm-size', 'llvm-strings', 'llvm-readelf', 'llvm-addr2line')}
                            .issubset(discovered))

    def test_resource_alias_requires_an_arm64_coff_resource(self):
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary)
            tools = prefix / 'bin'
            tools.mkdir()
            (tools / 'llvm').write_bytes(b'fixture')
            for name in CROSS_TOOL_ALIASES:
                if name != 'llvm-rc':
                    (tools / name).symlink_to('llvm')

            def wrong_architecture(command):
                self.assertEqual(command[0].name, 'aarch64-w64-mingw32-windres')
                Path(command[-1]).write_bytes(b'\x64\x86')

            with patch('host_llvm_cache.run', side_effect=wrong_architecture):
                with self.assertRaisesRegex(ValueError, 'ARM64 COFF'):
                    restore_archive_tool_aliases(prefix)
            self.assertFalse((tools / 'llvm-rc').is_symlink())

    def test_regular_host_files_and_relative_aliases_extract(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); out = root / 'out'; out.mkdir()
            binary = b'host compiler'
            files = {'bin/llvm': {'sha256': hashlib.sha256(binary).hexdigest(), 'mode': 0o755},
                     'bin/clang': {'link': 'llvm'}}
            archive, digest = self.bundle(root, files, {'bin/llvm': binary})
            unpack(archive, digest, out)
            self.assertEqual((out / 'bin/clang').read_bytes(), binary)

    def test_import_replaces_an_older_host_compiler_only_inside_its_prefix(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = root / 'install'
            (prefix / 'bin').mkdir(parents=True)
            (prefix / 'bin/llvm').write_bytes(b'older host compiler')
            (prefix / 'bin/clang').symlink_to('llvm')
            compiler = b'verified shared compiler'
            files = {
                'bin/llvm': {'sha256': hashlib.sha256(compiler).hexdigest(), 'mode': 0o755},
                'bin/clang': {'link': 'llvm'},
            }
            archive, digest = self.bundle(
                root,
                files,
                {'bin/llvm': compiler},
                receipt_fields={'winbuildCommit': 'test-pin', 'llvmRecipeSha256': 'b' * 64},
            )
            args = SimpleNamespace(
                command='install', archive=archive, sha256=digest, source=root/'llvm',
                winbuild=root/'winbuild',
                image='ubuntu-24.04', prefix=prefix,
            )
            with patch('host_llvm_cache.validate'), patch('host_llvm_cache.llvm_pin', return_value='test-pin'):
                consume(args)
            self.assertEqual((prefix / 'bin/llvm').read_bytes(), compiler)
            self.assertEqual((prefix / 'bin/clang').readlink(), Path('llvm'))
            self.assertTrue((prefix / 'host-llvm-cache-receipt.json').is_file())

    def test_wrong_archive_checksum_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); out = root / 'out'; out.mkdir()
            archive, _ = self.bundle(root, {}, {})
            with self.assertRaisesRegex(ValueError, 'archive checksum'):
                unpack(archive, '0' * 64, out)
            self.assertEqual(list(out.iterdir()), [])

    def test_wrong_file_checksum_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); out = root / 'out'; out.mkdir()
            archive, digest = self.bundle(root, {'bin/llvm': {'sha256': '0' * 64, 'mode': 0o755}}, {'bin/llvm': b'changed'})
            with self.assertRaisesRegex(ValueError, 'file checksum'):
                unpack(archive, digest, out)

    def test_paths_target_runtimes_and_external_aliases_are_rejected(self):
        for name, value in [('bin/../escaped', {'link': 'llvm'}),
                            ('lib/clang/22/lib/windows/runtime.a', {'link': 'llvm'}),
                            ('bin/clang', {'link': '/tmp/foreign'})]:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary); out = root / 'out'; out.mkdir()
                archive, digest = self.bundle(root, {name: value}, {})
                with self.assertRaises(ValueError):
                    unpack(archive, digest, out)

    def test_unrecorded_archive_entries_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); out = root / 'out'; out.mkdir()
            archive, digest = self.bundle(root, {}, {}, extra=['bin/unrecorded'])
            with self.assertRaisesRegex(ValueError, 'inventory'):
                unpack(archive, digest, out)


if __name__ == '__main__':
    unittest.main()
