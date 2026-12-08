#!/usr/bin/env bash
# Regression test for Android's pinned Git source fallback and commit check.
#
# download.sh fetches every Android source through `scripts/patches.py
# fetch-pinned` (upstream's helper replaced platforms/android/include/
# fetch-git.sh in the b3d4e66da merge). This keeps what the old test covered:
# the pins that once needed their mirror keep it, a failing primary falls back
# to the mirror, the commit pin holds either way, and an existing destination
# is never written into.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

python3 - "$root" <<'PY'
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root / "scripts"))
import keys

# A runner proxy once rejected freetype's GitLab host, and code.videolan.org
# refuses connections for minutes at a time: both keep the official GitHub
# mirror and a full commit pin.
for component, primary, mirror in (
    ("freetype", "https://gitlab.freedesktop.org/freetype/freetype", "https://github.com/freetype/freetype.git"),
    ("dav1d", None, "https://github.com/videolan/dav1d.git"),
):
    pins = keys.resolved_pins(keys.load_versions(root), component, "android")
    if primary and pins["url"] != primary:
        raise SystemExit(f"{component} primary URL changed; review the Android transport fallback")
    if pins.get("mirror") != mirror:
        raise SystemExit(f"{component} must retain the official source mirror {mirror}")
    if not re.fullmatch(r"[0-9a-f]{40}", pins.get("commit", "")):
        raise SystemExit(f"{component} fallback requires a full pinned commit")
print("freetype and dav1d keep their official mirrors and full commit pins")


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def fetch(sandbox, destination, url, mirror, ref, commit):
    (sandbox / "versions.json").write_text(json.dumps({"components": {"widget": {
        "kind": "git", "version": "1", "url": url, "mirror": mirror, "ref": ref,
        "commit": commit, "platforms": ["android"]}}}), encoding="utf-8")
    return subprocess.run([sys.executable, str(root / "scripts/patches.py"), "fetch-pinned",
                           "widget", "android", str(destination)],
                          cwd=sandbox, capture_output=True, text=True)


with tempfile.TemporaryDirectory() as tmp:
    sandbox = Path(tmp)
    (sandbox / "patches/widget").mkdir(parents=True)
    upstream = sandbox / "mirror"
    upstream.mkdir()
    git("init", "-q", "-b", "main", cwd=upstream)
    (upstream / "a.txt").write_text("one\n")
    git("add", "a.txt", cwd=upstream)
    git("-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-q", "-m", "one", cwd=upstream)
    first = git("rev-parse", "HEAD", cwd=upstream)
    (upstream / "a.txt").write_text("two\n")
    git("-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-q", "-am", "two", cwd=upstream)
    git("tag", "v2", cwd=upstream)
    second = git("rev-parse", "HEAD", cwd=upstream)
    git("config", "uploadpack.allowAnySHA1InWant", "true", cwd=upstream)
    dead = (sandbox / "missing.git").as_uri()

    # A tag the primary cannot serve comes from the mirror.
    out = sandbox / "out-tag"
    result = fetch(sandbox, out, dead, upstream.as_uri(), "v2", second)
    if result.returncode or git("rev-parse", "HEAD", cwd=out) != second:
        raise SystemExit(f"a tag pin did not fall back to the mirror:\n{result.stderr}")

    # So does a raw commit behind the tip (FEL sources name exact commits).
    out = sandbox / "out-commit"
    result = fetch(sandbox, out, dead, upstream.as_uri(), first, first)
    if result.returncode or git("rev-parse", "HEAD", cwd=out) != first:
        raise SystemExit(f"a raw commit pin did not fall back to the mirror:\n{result.stderr}")

    # The mirror answers to the same pin: a different commit is refused and
    # leaves nothing behind.
    out = sandbox / "out-mismatch"
    result = fetch(sandbox, out, dead, upstream.as_uri(), "v2", first)
    if result.returncode == 0 or out.exists():
        raise SystemExit("the mirror's tree was accepted although it is not the pinned commit")

    # An existing destination is never written into.
    out = sandbox / "out-existing"
    out.mkdir()
    (out / "keep").write_text("mine\n")
    result = fetch(sandbox, out, dead, upstream.as_uri(), "v2", second)
    if result.returncode == 0 or (out / "keep").read_text() != "mine\n" or (out / "a.txt").exists():
        raise SystemExit("fetch-pinned wrote into an existing destination")
print("Android Git source fallback uses the mirror and enforces the commit pin")
PY
