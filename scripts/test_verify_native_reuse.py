#!/usr/bin/env python3
import copy
import unittest
from verify_native_reuse import (
    ANDROID_JOBS, APPLE_JOBS, APPLE_PLATFORMS, validate_apple_slices, validate_run,
)


class NativeReuseTests(unittest.TestCase):
    def setUp(self):
        self.run = dict(
            repository={"full_name": "snapetech-org/mpv-build"},
            head_repository={"full_name": "snapetech-org/mpv-build"},
            head_branch="main", event="workflow_dispatch", path=".github/workflows/ci.yml",
            status="completed", conclusion="success", head_sha="a" * 40)
        self.jobs = [{"name": name, "conclusion": "success"} for name in ANDROID_JOBS]

    def apple_inputs(self, publish=True):
        run = dict(self.run, id=42)
        jobs = []
        if publish:
            run.update(path=".github/workflows/publish.yml", display_title="action:build:pool:public",
                       conclusion="failure")
            jobs.append(dict(name="Patch regression tests", conclusion="success"))
            jobs.append(dict(name="Publish apple", conclusion="failure"))
        prefix = "Build apple " if publish else "Build ordered PCM apple "
        jobs.extend(dict(name=prefix + p, conclusion="success") for p in APPLE_PLATFORMS)
        artifacts = [dict(name="apple-" + p, id=i, expired=False, size_in_bytes=100,
                          workflow_run=dict(id=run["id"], head_sha=run["head_sha"]),
                          digest="sha256:" + "f" * 64) for i, p in enumerate(APPLE_PLATFORMS, 1)]
        return run, jobs, artifacts

    def test_apple_slice_inputs_are_distinct_from_publication_authority(self):
        for publish in (False, True):
            run, jobs, files = self.apple_inputs(publish)
            files.append(dict(name="apple-assembled", id=999))
            self.assertEqual(validate_apple_slices(run, jobs, files[::-1], "snapetech-org/mpv-build"),
                             ("a" * 40, [1, 2, 3, 4, 5, 6]))
            with self.assertRaises(ValueError):
                validate_run(run, jobs, "snapetech-org/mpv-build", "apple")
            for i in range(1, 7):
                with self.assertRaises(ValueError):
                    validate_apple_slices(run, jobs[:-i], files, "snapetech-org/mpv-build")

    def test_no_apple_reassembly_during_publication_or_from_untrusted_sources(self):
        run, jobs, files = self.apple_inputs()
        for change in (dict(status="queued"), dict(status="in_progress"), dict(head_branch="topic"),
                       dict(head_repository={"full_name": "fork/mpv-build"}), dict(event="pull_request"),
                       dict(path=".github/workflows/other.yml"), dict(display_title="action:ci:pool:public")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_apple_slices(dict(run, **change), jobs, files, "snapetech-org/mpv-build")
        for bad in (jobs[1:], jobs + jobs, [jobs[0], dict(jobs[1], conclusion="success")] + jobs[2:],
                    jobs[:-1] + [dict(jobs[-1], conclusion="failure")]):
            with self.assertRaises(ValueError):
                validate_apple_slices(run, bad, files, "snapetech-org/mpv-build")

    def test_apple_slice_artifacts_are_bound_to_one_run(self):
        run, jobs, files = self.apple_inputs()
        for change in (dict(id=2), dict(expired=True), dict(size_in_bytes=0), dict(digest=None),
                       dict(workflow_run=dict(id=42, head_sha="b" * 40)),
                       dict(workflow_run=dict(id=43, head_sha="a" * 40))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_apple_slices(run, jobs, [dict(files[0], **change)] + files[1:], "snapetech-org/mpv-build")
        for bad in (files[:5], files + files):
            with self.assertRaises(ValueError):
                validate_apple_slices(run, jobs, bad, "snapetech-org/mpv-build")

    def test_verified_apple_assembly_can_be_reused(self):
        jobs = [{"name": name, "conclusion": "success"} for name in APPLE_JOBS]
        self.assertEqual(validate_run(self.run, jobs, "snapetech-org/mpv-build", "apple"), "a" * 40)
        for conclusion in ("failure", "cancelled", "skipped", None):
            with self.subTest(conclusion=conclusion):
                with self.assertRaises(ValueError):
                    validate_run(self.run, [{"name": next(iter(APPLE_JOBS)), "conclusion": conclusion}],
                                 "snapetech-org/mpv-build", "apple")
        with self.assertRaises(ValueError):
            validate_run(self.run, jobs + jobs, "snapetech-org/mpv-build", "apple")

    def test_platform_sources_cannot_substitute_for_each_other(self):
        apple = [{"name": name, "conclusion": "success"} for name in APPLE_JOBS]
        for jobs, platform in ((self.jobs, "apple"), (apple, "android"), (apple, "unknown")):
            with self.subTest(platform=platform):
                with self.assertRaises(ValueError):
                    validate_run(self.run, jobs, "snapetech-org/mpv-build", platform)

    def test_success(self):
        self.assertEqual(validate_run(self.run, self.jobs, "snapetech-org/mpv-build"), "a" * 40)

    def test_reject_untrusted_or_unfinished_source(self):
        for key, value in [
            ("head_repository", {"full_name": "fork/mpv-build"}),
            ("repository", {"full_name": "fork/mpv-build"}),
            ("head_branch", "feature"), ("event", "pull_request"),
            ("path", ".github/workflows/other.yml"), ("status", "in_progress"),
            ("conclusion", "failure"), ("head_sha", "../main"),
        ]:
            with self.subTest(key=key):
                run = copy.deepcopy(self.run)
                run[key] = value
                with self.assertRaises(ValueError):
                    validate_run(run, self.jobs, "snapetech-org/mpv-build")

    def test_every_abi_and_aar_must_succeed(self):
        for index in range(len(self.jobs)):
            with self.subTest(index=index):
                for conclusion in ("failure", "cancelled", "skipped", None):
                    jobs = copy.deepcopy(self.jobs)
                    jobs[index]["conclusion"] = conclusion
                    with self.assertRaises(ValueError):
                        validate_run(self.run, jobs, "snapetech-org/mpv-build")
                with self.assertRaises(ValueError):
                    validate_run(self.run, self.jobs[:index] + self.jobs[index + 1:], "snapetech-org/mpv-build")

    def test_ambiguous_duplicate_job_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_run(self.run, self.jobs + [self.jobs[0]], "snapetech-org/mpv-build")


if __name__ == "__main__":
    unittest.main()
