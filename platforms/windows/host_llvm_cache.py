#!/usr/bin/env python3
"""Reuse verified Linux host LLVM tools across Windows target architectures.

Target wrappers, sysroots, runtimes, and ExternalProject stamps are never
exported. A cache hit has its own validation and installation build steps.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = 2
MAX_BYTES = 512 * 1024 * 1024
# The pinned winbuild llvm-wrapper.cmake links its target-prefixed resource
# compiler and binutils to these host tools. Old donor caches kept only llvm.
CROSS_TOOL_ALIASES = ('llvm-ranlib', 'llvm-dlltool', 'llvm-rc', 'llvm-objcopy',
                      'llvm-size', 'llvm-strings', 'llvm-readelf', 'llvm-addr2line')
REQUIRED = ('clang', 'clang++', 'ld.lld', 'llvm-ar', 'llvm-nm', 'llvm-readobj', *CROSS_TOOL_ALIASES)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def run(args):
    return subprocess.check_output(list(map(str, args)), text=True).strip()


def winbuild_pin():
    data = json.loads((ROOT / 'versions.json').read_text())['components']['mpv-winbuild-cmake']
    data = {**data, **data.get('overrides', {}).get('windows', {})}
    return data['commit']


def llvm_recipe_sha256(winbuild):
    """Hash the pristine pinned LLVM recipe, not CMake's mutable step stamp."""
    commit = winbuild_pin()
    actual = run(['git', '-C', winbuild, 'rev-parse', 'HEAD'])
    if actual != commit:
        raise ValueError('Windows build recipe checkout differs from versions.json')
    recipe = subprocess.check_output(
        ['git', '-C', str(winbuild), 'show', f'{commit}:toolchain/llvm/llvm.cmake'])
    return hashlib.sha256(recipe).hexdigest()


def compiler_identity(binary):
    return '\n'.join(line for line in run([binary, '--version']).splitlines()
                     if not line.startswith('InstalledDir:'))


def llvm_pin():
    data = json.loads((ROOT / 'versions.json').read_text())['components']['llvm']
    data = {**data, **data.get('overrides', {}).get('windows', {})}
    return data['commit']


def dynamic_libraries(binary):
    output = run(['ldd', binary])
    if 'not found' in output:
        raise ValueError('Host LLVM has unresolved runtime libraries')
    paths = re.findall(r'(?:=>\s+|^\s*)(/[^\s]+)', output, re.MULTILINE)
    return {Path(p).name: sha(Path(p).resolve()) for p in paths}


def validate_source(source):
    if not (source / '.git').exists():
        raise ValueError('Host LLVM reuse requires the pinned LLVM source checkout for target runtime builds')
    if run(['git', '-C', source, 'rev-parse', 'HEAD']) != llvm_pin():
        raise ValueError('LLVM source checkout differs from versions.json')
    if run(['git', '-C', source, 'diff', '--no-ext-diff', 'HEAD']):
        raise ValueError('LLVM source contains unrecorded changes')


def safe_host_cache_path(name):
    path = PurePosixPath(name)
    return ((len(path.parts) == 2 and path.parts[0] == 'bin' and path.name != 'llvm-config')
            or name.startswith('lib/clang/22/include/'))


def installed_tool_names(installed, prefix):
    names = set()
    prefixes = (prefix, prefix.resolve())
    for absolute in re.findall(r'^-- (?:Installing|Up-to-date): (.+)$', installed, re.MULTILINE):
        path = Path(absolute)
        for candidate in prefixes:
            try:
                relative = path.relative_to(candidate).as_posix()
            except ValueError:
                continue
            if relative.startswith('bin/') and '/' not in relative[4:]:
                names.add(relative)
            break
    # A restored cache can contain a valid imported LLVM tree whose original
    # CMake install log predates the compiler-cache exporter and never listed
    # the aliases. Enumerate the required tools from the installed prefix too;
    # the export path validates that each alias resolves to the bundled llvm.
    for name in REQUIRED:
        if (prefix / 'bin' / name).is_file():
            names.add('bin/' + name)
    return names


def restore_archive_tool_aliases(prefix):
    """Restore aliases missing from older donors and verify multicall dispatch."""
    for name in CROSS_TOOL_ALIASES:
        path = prefix / 'bin' / name
        if path.exists() or path.is_symlink():
            continue
        path.symlink_to('llvm')
        try:
            if name == 'llvm-dlltool':
                with tempfile.TemporaryDirectory() as temporary:
                    definition = Path(temporary) / 'probe.def'
                    definition.write_text('LIBRARY probe.dll\nEXPORTS\nprobe\n')
                    run([path, '-m', 'arm64', '-d', definition,
                         '-l', definition.with_suffix('.lib')])
            elif name == 'llvm-rc':
                with tempfile.TemporaryDirectory() as temporary:
                    root = Path(temporary)
                    resource = root / 'probe.rc'
                    resource.write_text('1 RCDATA { 0x1234 }\n')
                    # The real wrapper chooses GNU windres mode and ARM64
                    # from its executable name. Exercise that exact route.
                    compiler = root / 'aarch64-w64-mingw32-windres'
                    compiler.symlink_to(path.resolve())
                    output = root / 'probe.obj'
                    run([compiler, '--no-preprocess', '-i', resource, '-o', output])
                    if output.read_bytes()[:2] != b'\x64\xaa':
                        raise ValueError('LLVM resource compiler did not produce ARM64 COFF')
            else:
                run([path, '--help'])
        except (OSError, ValueError, subprocess.CalledProcessError):
            path.unlink()
            raise


def export(args):
    # Keep the lexical workspace path: cached CMake install logs name the
    # original /opt/actions-runner prefix while the hosted checkout is exposed
    # through that path as a symlink. Resolving it here would make every log
    # entry appear outside the install prefix.
    prefix = Path(os.path.abspath(args.prefix))
    stamps = Path(os.path.abspath(args.stamps))
    validate_source(args.source)
    installed = (stamps / 'llvm-install-out.log').read_text()
    restore_archive_tool_aliases(prefix)
    names = {'bin/llvm'}
    names.update(installed_tool_names(installed, prefix))
    for alias in re.findall(r'^-- Creating ([-+.\w]+)$', installed, re.MULTILINE):
        if alias != 'llvm-config':
            names.add('bin/' + alias)
    for p in (prefix / 'lib/clang/22/include').rglob('*'):
        if p.is_file():
            names.add(p.relative_to(prefix).as_posix())
    files = {}
    for name in sorted(names):
        path = prefix / name
        if path.is_symlink():
            if os.readlink(path) != 'llvm':
                if name[4:] in REQUIRED:
                    raise ValueError(f'Unexpected host tool alias: {name}')
                continue
            files[name] = {'link': 'llvm'}
        elif path.is_file():
            files[name] = {'sha256': sha(path), 'mode': path.stat().st_mode & 0o777}
        else:
            raise ValueError(f'Missing LLVM install entry: {name}')
    for name in REQUIRED:
        if 'bin/' + name not in files:
            raise ValueError(f'Missing host LLVM tool: {name}')
    metadata = {'schema': SCHEMA, 'llvmCommit': llvm_pin(),
                'winbuildCommit': winbuild_pin(),
                'llvmRecipeSha256': llvm_recipe_sha256(args.winbuild),
                'image': args.image, 'files': files,
                'hostVersion': compiler_identity(prefix / 'bin/clang'),
                'dynamicLibraries': dynamic_libraries(prefix / 'bin/llvm'),
                'packages': run(['dpkg-query', '-W', '-f=${binary:Package}=${Version}\n'])}
    args.archive.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='host-llvm-export-') as temporary:
        receipt = Path(temporary) / 'receipt.json'
        receipt.write_text(json.dumps(metadata, sort_keys=True, indent=2) + '\n')
        with tarfile.open(args.archive, 'x:gz') as archive:
            archive.add(receipt, 'receipt.json')
            for name in sorted(files):
                archive.add(prefix / name, name, recursive=False)
    print(json.dumps({'archive': str(args.archive), 'sha256': sha(args.archive),
                      'llvmCommit': llvm_pin(), 'files': len(files)}))


def unpack(archive, expected_sha, destination):
    if sha(archive) != expected_sha:
        raise ValueError('Host LLVM cache archive checksum mismatch')
    with tarfile.open(archive, 'r:gz') as bundle:
        members = bundle.getmembers()
        if len(members) > 5000 or sum(m.size for m in members) > MAX_BYTES:
            raise ValueError('Host LLVM cache exceeds extraction bounds')
        names = [m.name for m in members]
        if len(names) != len(set(names)) or 'receipt.json' not in names:
            raise ValueError('Duplicate or missing host LLVM cache entries')
        receipt_member = bundle.getmember('receipt.json')
        if not receipt_member.isfile() or receipt_member.size > 2 * 1024 * 1024:
            raise ValueError('Invalid host LLVM receipt')
        receipt = json.loads(bundle.extractfile(receipt_member).read())
        if receipt['schema'] != SCHEMA or set(names) != {'receipt.json', *receipt['files']}:
            raise ValueError('Host LLVM archive inventory differs from receipt')
        for name, info in receipt['files'].items():
            path = PurePosixPath(name)
            if not safe_host_cache_path(name) or path.is_absolute() or '..' in path.parts or '\\' in name:
                raise ValueError('Unsafe host LLVM cache path')
            member = bundle.getmember(name)
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if 'link' in info:
                if not member.issym() or info['link'] != 'llvm' or member.linkname != 'llvm' or path.parts[0] != 'bin':
                    raise ValueError('Invalid host LLVM alias')
                target.symlink_to('llvm')
            else:
                if not member.isfile():
                    raise ValueError('Host LLVM entry is not a regular file')
                with bundle.extractfile(member) as source, target.open('xb') as output:
                    shutil.copyfileobj(source, output)
                target.chmod(info['mode'] & 0o755)
                if sha(target) != info['sha256']:
                    raise ValueError('Host LLVM file checksum mismatch')
        return receipt


def validate(args, prefix, receipt):
    validate_source(args.source)
    if receipt['llvmCommit'] != llvm_pin() or receipt['image'] != args.image:
        raise ValueError('Host LLVM pin or container image differs')
    if (receipt['winbuildCommit'] != winbuild_pin()
            or receipt['llvmRecipeSha256'] != llvm_recipe_sha256(args.winbuild)):
        raise ValueError('Host LLVM build recipe differs')
    if receipt['dynamicLibraries'] != dynamic_libraries(prefix / 'bin/llvm'):
        raise ValueError('Host LLVM runtime library bytes differ')
    if compiler_identity(prefix / 'bin/clang') != receipt['hostVersion']:
        raise ValueError('Host LLVM version differs')
    resource = Path(run([prefix / 'bin/clang', '-print-resource-dir'])).resolve()
    if resource != prefix / 'lib/clang/22':
        raise ValueError('Host LLVM resource headers did not relocate')
    for name in REQUIRED:
        if not (prefix / 'bin' / name).is_file():
            raise ValueError('Required host LLVM alias missing')
    with tempfile.TemporaryDirectory(prefix='.host-llvm-probe-', dir=prefix) as temporary:
        for target, machine in [('x86_64-w64-windows-gnu', b'\x64\x86'),
                                ('aarch64-w64-windows-gnu', b'\x64\xaa')]:
            output = Path(temporary) / 'probe.obj'
            subprocess.run([str(prefix / 'bin/clang++'), '-target', target, '-ffreestanding',
                            '-nostdinc', '-isystem', str(resource / 'include'), '-x', 'c++',
                            '-c', '-', '-o', str(output)],
                           input=b'#include <stddef.h>\n#include <stdint.h>\nstruct X { size_t n; }; int f(X x) { return int(x.n); }\n', check=True)
            if output.read_bytes()[:2] != machine:
                raise ValueError('Host LLVM emitted the wrong COFF machine')


def consume(args):
    with tempfile.TemporaryDirectory(prefix='host-llvm-import-') as temporary:
        staging = Path(temporary)
        receipt = unpack(args.archive, args.sha256, staging)
        validate(args, staging, receipt)
        if args.command == 'install':
            for name, info in receipt['files'].items():
                target = args.prefix / name
                if target.exists() or target.is_symlink():
                    same = (target.is_symlink() and os.readlink(target) == info.get('link')) if 'link' in info else (target.is_file() and not target.is_symlink() and sha(target) == info['sha256'])
                    if same:
                        continue
                    if not safe_host_cache_path(name):
                        raise ValueError(f'Refusing to overwrite a non-LLVM path: {target}')
                    if target.is_symlink() and os.readlink(target) != 'llvm':
                        raise ValueError(f'Refusing to replace an unexpected compiler alias: {target}')
                    if not target.is_file() and not target.is_symlink():
                        raise ValueError(f'Refusing to replace a non-file compiler path: {target}')
            for name, info in receipt['files'].items():
                target = args.prefix / name
                if target.exists() or target.is_symlink():
                    same = (target.is_symlink() and os.readlink(target) == info.get('link')) if 'link' in info else (target.is_file() and not target.is_symlink() and sha(target) == info['sha256'])
                    if same:
                        continue
                    target.unlink()
                target.parent.mkdir(parents=True, exist_ok=True)
                if 'link' in info:
                    target.symlink_to(info['link'])
                else:
                    shutil.copy2(staging / name, target)
            # Probe the installed tools, permissions, runtime closure and header
            # discovery too; staging success alone is not installation proof.
            validate(args, args.prefix.resolve(), receipt)
            result = {'kind': 'imported-host-llvm', 'llvmCommit': llvm_pin(),
                      'winbuildCommit': receipt['winbuildCommit'],
                      'llvmRecipeSha256': receipt['llvmRecipeSha256'],
                      'archiveSha256': args.sha256, 'image': args.image,
                      'hostCompilerSha256': receipt['files']['bin/llvm']['sha256'],
                      'coffTargetsVerified': ['x86_64', 'aarch64']}
            (args.prefix / 'host-llvm-cache-receipt.json').write_text(json.dumps(result, indent=2) + '\n')
    print(f'{args.command}: verified host LLVM cache {args.sha256}')


def prepare(args):
    consume(args)
    recipe = args.winbuild / 'toolchain/llvm/llvm.cmake'
    version = re.search(r'(?m)^set\(clang_version "([0-9]+)"\)', recipe.read_text())
    if not version:
        raise ValueError('Pinned LLVM recipe does not declare its runtime resource version')
    evidence = args.build / 'host-llvm-cache'
    evidence.mkdir(parents=True, exist_ok=True)
    common = [str(Path(__file__).resolve()), '--archive', str(args.archive.resolve()),
              '--source', str(args.source.resolve()), '--image', args.image,
              '--winbuild', str(args.winbuild.resolve()), '--sha256', args.sha256]
    def quote(value):
        if any(char in value for char in ('$',';','\n','\r')):
            raise ValueError('Unsafe character in host LLVM CMake argument')
        return json.dumps(value)
    def command(verb, extra=()):
        return ' '.join(quote(x) for x in [sys.executable, common[0], verb, *common[1:], *extra])
    overlay = ('# Verified host compiler cache; target runtimes still build locally.\n'
               f'set(clang_version "{version[1]}")\n'
               'ExternalProject_Add(llvm\n'
               '    SOURCE_DIR ${SOURCE_LOCATION}\n'
               '    DOWNLOAD_COMMAND "" UPDATE_COMMAND "" PATCH_COMMAND ""\n'
               '    CONFIGURE_COMMAND ""\n'
               f'    BUILD_COMMAND {command("validate")}\n'
               f'    INSTALL_COMMAND {command("install", ["--prefix", str(args.prefix.resolve())])}\n'
               '    LOG_BUILD 1 LOG_INSTALL 1\n)\n'
               'get_property(LLVM_SRC TARGET llvm PROPERTY _EP_SOURCE_DIR)\n')
    recipe.write_text(overlay)
    print('Prepared explicit host LLVM cache validation/import steps; no donor stamps copied')


def refresh(args):
    """Re-record the runtime closure of a cached host LLVM on this host.

    The archive cache is keyed by pins and recipes, not by the host's
    packages, and install-build-dependencies.sh installs current Ubuntu
    updates: a security update to a library the compiler links (the Nov 30
    archive's on 2026-12-08) then fails every consumer's validate with
    "runtime library bytes differ" although no compiler byte changed. The
    prepare job runs this after installing the same dependencies as the build
    jobs, so the receipt it hands them describes this run's hosts; their
    validate still requires exactly that closure, the pins, the recipe and
    working COFF output. Every cached file is verified against the receipt
    first, and the compiler must still identify as the receipt says.
    """
    expected = sha(args.archive)
    with tempfile.TemporaryDirectory(prefix='host-llvm-refresh-') as temporary:
        staging = Path(temporary) / 'tree'
        staging.mkdir()
        receipt = unpack(args.archive, expected, staging)
        if receipt['llvmCommit'] != llvm_pin() or receipt['image'] != args.image:
            raise ValueError('Host LLVM pin or container image differs')
        if compiler_identity(staging / 'bin/clang') != receipt['hostVersion']:
            raise ValueError('Host LLVM version differs')
        libraries = dynamic_libraries(staging / 'bin/llvm')
        if libraries == receipt['dynamicLibraries']:
            print(f'refresh: host LLVM runtime closure unchanged ({expected})')
            return
        changed = sorted(name for name in set(libraries) | set(receipt['dynamicLibraries'])
                         if libraries.get(name) != receipt['dynamicLibraries'].get(name))
        receipt = {**receipt, 'dynamicLibraries': libraries,
                   'packages': run(['dpkg-query', '-W', '-f=${binary:Package}=${Version}\n']),
                   'refreshedFrom': expected}
        (staging / 'receipt.json').write_text(json.dumps(receipt, sort_keys=True, indent=2) + '\n')
        output = Path(temporary) / 'host-llvm.tar.gz'
        with tarfile.open(output, 'x:gz') as archive:
            archive.add(staging / 'receipt.json', 'receipt.json')
            for name in sorted(receipt['files']):
                archive.add(staging / name, name, recursive=False)
        shutil.move(str(output), str(args.archive))
    print(f'refresh: re-recorded the host runtime closure ({", ".join(changed)}); '
          f'{expected} -> {sha(args.archive)}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['export', 'validate', 'install', 'prepare', 'refresh'])
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--image', required=True)
    parser.add_argument('--prefix', type=Path)
    parser.add_argument('--stamps', type=Path)
    parser.add_argument('--sha256')
    parser.add_argument('--build', type=Path)
    parser.add_argument('--winbuild', type=Path)
    args = parser.parse_args()
    if args.command == 'refresh':
        refresh(args)
        return
    if not args.source:
        parser.error(f'{args.command} requires --source')
    if args.command == 'export':
        if not args.prefix or not args.stamps or not args.winbuild:
            parser.error('export requires --prefix, --stamps and --winbuild')
        export(args)
    else:
        if not args.winbuild or not re.fullmatch('[0-9a-f]{64}', args.sha256 or '') or (args.command == 'install' and not args.prefix):
            parser.error('consume requires --winbuild and --sha256, plus an install --prefix')
        if args.command == 'prepare':
            if not args.build or not args.winbuild or not args.prefix:
                parser.error('prepare requires --build, --winbuild and --prefix')
            prepare(args)
        else:
            consume(args)


if __name__ == '__main__':
    main()
