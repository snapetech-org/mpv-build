## Runner policy — owner directive, 2026-12-04

Use all available compatible capacity: ephemeral JIT, free GitHub-hosted, and
paid GitHub-hosted runners. Select based on live readiness, workload trust,
native OS and architecture, queue delay, and remaining billing allowance.
Preserve platform coverage, reuse immutable verified outputs, and avoid
duplicate execution. A configured label is not proof of live capacity.

For trusted main builds, the publish workflow keeps compatible hosted fallback
and can route its Apple jobs to the admitted private Apple JIT pool when a
fresh capacity receipt selects it. Other jobs retain their native hosted or
architecture-matched routes. Public pull-request code remains on disposable
hosted runners with minimal permissions and no secrets; never widen JIT access
for untrusted code. Old runs keep the workflow revision they started with.
Apple JIT native builds use the runner's verified per-job NFS work directory
for checkout, temporary files and build outputs; the local APFS floor and
installed simulators remain intact.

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
