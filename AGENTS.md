## Runner policy — owner directive, 2026-11-13

Use compatible public GitHub-hosted runners first for every build, test, scan,
package, release, and maintenance job. Preserve the target OS and architecture.
Unsigned Apple builds and tests, including all mpv framework builds, run on
hosted macOS. The MacBook Air is not a build dependency for this repository.

Do not use private ephemeral JIT runners in this repository. Public
GitHub-hosted workflows build Linux x64/ARM64, Windows x64/ARM64, Android, and
unsigned Apple frameworks. The MacBook Air is not a build dependency.

A legacy `private` value in `publish.yml` is hosted-only compatibility for an
already-running release controller. New dispatches use `public`. Remove stale
private-only instructions and selectors when found. Old runs keep the workflow
revision they started with; preserve active jobs. Public pull-request code
receives no secrets and minimal permissions.

## Patch attribution

This repository is a fork of edde746/mpv-build, and most of its patches are
someone else's work. Credit it every time, so a three-way merge or a hand
port never turns another person's work into ours:

- Merge upstream with a real merge, never a squash or a re-commit of its
  files, so upstream commits keep their authors in our history.
- A patch you rebase onto our pins or port onto the FEL bases (a
  `NNNN-fel-<name>.patch` beside the original, or a header that says
  "Rebased onto" or "Ported onto") ends its header, before `---`, with:

      Originally-by: <author as in the original commit>
      Upstream: https://github.com/<owner>/<repo>/commit/<sha> (<original path>)
      Ported-by: <you> (onto ...)        or        Rebased-by: <you> (onto ...)

  `Upstream:` is the commit that added the original file
  (`git log --diff-filter=A --format=%H <ref> -- <path>`). Our own patches
  are credited the same way, with our repository's commit.
- A backport from FFmpeg, mpv, libass or any other project (a header that
  says "backport") carries `Backport-of:` with the source commit hash or pull
  request URL, its title and its author. Keep a `From:` line that names the
  original author.

`python3 scripts/patches.py check` enforces these rules; it runs in CI, at
publishing, and in `scripts/test_patches.sh`. Never weaken that check to get a
patch through: add the credit instead.
