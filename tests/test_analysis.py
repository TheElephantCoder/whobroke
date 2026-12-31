import json
import unittest

from whobroke import analysis
from tests.fixtures import make_compare, make_run, sha


class BoundaryTests(unittest.TestCase):
    def test_last_green_and_first_red(self):
        runs = [
            make_run(sha("a"), "success", message="good one"),
            make_run(sha("b"), "success", message="still good"),
            make_run(sha("c"), "failure", message="breaks it"),
            make_run(sha("d"), "failure", message="still broken"),
        ]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["status"], "red")
        self.assertEqual(boundary["last_green"]["sha"], sha("b"))
        self.assertEqual(boundary["first_red"]["sha"], sha("c"))

    def test_input_order_does_not_matter(self):
        runs = [
            make_run(sha("c"), "failure", created_at="2026-01-03T00:00:00Z"),
            make_run(sha("a"), "success", created_at="2026-01-01T00:00:00Z"),
            make_run(sha("b"), "failure", created_at="2026-01-02T00:00:00Z"),
        ]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["last_green"]["sha"], sha("a"))
        self.assertEqual(boundary["first_red"]["sha"], sha("b"))

    def test_earlier_red_episode_is_ignored(self):
        # Red, recovered, then red again: only the current episode counts.
        runs = [
            make_run(sha("a"), "success"),
            make_run(sha("b"), "failure"),
            make_run(sha("c"), "success"),
            make_run(sha("d"), "failure"),
            make_run(sha("e"), "failure"),
        ]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["last_green"]["sha"], sha("c"))
        self.assertEqual(boundary["first_red"]["sha"], sha("d"))

    def test_currently_green(self):
        runs = [
            make_run(sha("a"), "failure"),
            make_run(sha("b"), "success"),
        ]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["status"], "green")
        self.assertEqual(boundary["last_green"]["sha"], sha("b"))
        self.assertIsNone(boundary["first_red"])

    def test_all_red_has_no_last_green(self):
        runs = [
            make_run(sha("a"), "failure"),
            make_run(sha("b"), "failure"),
        ]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["status"], "red")
        self.assertIsNone(boundary["last_green"])
        self.assertEqual(boundary["first_red"]["sha"], sha("a"))

    def test_no_decisive_runs(self):
        runs = [make_run(sha("a"), "cancelled"), make_run(sha("b"), "skipped")]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["status"], "no_decisive_runs")
        self.assertIsNone(boundary["last_green"])
        self.assertIsNone(boundary["first_red"])

    def test_empty_history(self):
        boundary = analysis.find_boundary([])
        self.assertEqual(boundary["status"], "no_decisive_runs")


class IgnoredRunTests(unittest.TestCase):
    def test_cancelled_and_skipped_are_ignored(self):
        runs = [
            make_run(sha("a"), "success"),
            make_run(sha("b"), "cancelled"),
            make_run(sha("c"), "skipped"),
            make_run(sha("d"), "failure"),
        ]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["last_green"]["sha"], sha("a"))
        self.assertEqual(boundary["first_red"]["sha"], sha("d"))

    def test_unfinished_and_neutral_are_ignored(self):
        runs = [
            make_run(sha("a"), "success"),
            make_run(sha("b"), None, status="in_progress"),
            make_run(sha("c"), "neutral"),
            make_run(sha("d"), "action_required"),
        ]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["status"], "green")
        self.assertEqual(boundary["last_green"]["sha"], sha("a"))

    def test_timed_out_counts_as_red(self):
        runs = [
            make_run(sha("a"), "success"),
            make_run(sha("b"), "timed_out"),
        ]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["status"], "red")
        self.assertEqual(boundary["first_red"]["sha"], sha("b"))


class FlakyTests(unittest.TestCase):
    def test_same_sha_pass_and_fail_is_flaky(self):
        runs = [
            make_run(sha("a"), "success"),
            make_run(sha("b"), "failure"),
            make_run(sha("b"), "success"),
            make_run(sha("c"), "failure"),
        ]
        flaky = analysis.find_flaky(runs)
        self.assertEqual(len(flaky), 1)
        self.assertEqual(flaky[0]["sha"], sha("b"))
        self.assertEqual(flaky[0]["green_count"], 1)
        self.assertEqual(flaky[0]["red_count"], 1)

    def test_consistent_sha_is_not_flaky(self):
        runs = [
            make_run(sha("a"), "failure"),
            make_run(sha("a"), "failure"),
            make_run(sha("b"), "success"),
        ]
        self.assertEqual(analysis.find_flaky(runs), [])

    def test_ignored_conclusions_do_not_create_flakiness(self):
        runs = [
            make_run(sha("a"), "success"),
            make_run(sha("a"), "cancelled"),
        ]
        self.assertEqual(analysis.find_flaky(runs), [])


class RerunAttemptTests(unittest.TestCase):
    def test_latest_attempt_wins_for_boundary(self):
        # One run, failed then passed on rerun. The commit counts as
        # green, so the boundary moves to the next red commit.
        runs = [
            make_run(sha("a"), "success"),
            make_run(sha("b"), "failure", run_id=555, run_attempt=1),
            make_run(sha("b"), "success", run_id=555, run_attempt=2),
            make_run(sha("c"), "failure"),
        ]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["last_green"]["sha"], sha("b"))
        self.assertEqual(boundary["first_red"]["sha"], sha("c"))

    def test_superseded_attempt_still_counts_as_flaky_evidence(self):
        runs = [
            make_run(sha("b"), "failure", run_id=555, run_attempt=1),
            make_run(sha("b"), "success", run_id=555, run_attempt=2),
        ]
        flaky = analysis.find_flaky(runs)
        self.assertEqual(len(flaky), 1)
        self.assertEqual(flaky[0]["sha"], sha("b"))

    def test_attempt_order_in_input_does_not_matter(self):
        runs = [
            make_run(sha("b"), "success", run_id=555, run_attempt=2),
            make_run(sha("b"), "failure", run_id=555, run_attempt=1),
        ]
        effective = analysis.effective_runs(runs)
        self.assertEqual(len(effective), 1)
        self.assertEqual(effective[0]["conclusion"], "success")

    def test_rerun_that_still_fails_stays_red(self):
        runs = [
            make_run(sha("a"), "success"),
            make_run(sha("b"), "failure", run_id=555, run_attempt=1),
            make_run(sha("b"), "failure", run_id=555, run_attempt=2),
        ]
        boundary = analysis.find_boundary(runs)
        self.assertEqual(boundary["first_red"]["sha"], sha("b"))
        self.assertEqual(analysis.find_flaky(runs), [])


class SuspectRankingTests(unittest.TestCase):
    def test_workflow_touch_outranks_test_touch_outranks_plain(self):
        suspects = [
            {"sha": sha("a"), "message": "docs", "files": ["README.md"]},
            {"sha": sha("b"), "message": "tests", "files": ["tests/test_app.py"]},
            {
                "sha": sha("c"),
                "message": "ci",
                "files": [".github/workflows/ci.yml"],
            },
        ]
        ranked = analysis.rank_suspects(
            suspects, workflow_path=".github/workflows/ci.yml"
        )
        self.assertEqual([item["sha"] for item in ranked], [sha("c"), sha("b"), sha("a")])
        self.assertIn("touches the workflow file", ranked[0]["reasons"])
        self.assertIn("touches test files", ranked[1]["reasons"])

    def test_other_workflow_file_scores_less_than_the_workflow(self):
        score, reasons = analysis.score_suspect(
            [".github/workflows/release.yml"],
            workflow_path=".github/workflows/ci.yml",
        )
        self.assertEqual(score, 26)
        self.assertIn("touches a workflow file", reasons)

    def test_many_files_adds_capped_score(self):
        few, _ = analysis.score_suspect(["src/a.py", "src/b.py"])
        many, reasons = analysis.score_suspect(
            ["src/file%d.py" % number for number in range(40)]
        )
        self.assertEqual(few, 2)
        self.assertEqual(many, 10)
        self.assertIn("touches 40 files", reasons)

    def test_build_files_score(self):
        score, reasons = analysis.score_suspect(["pyproject.toml", "src/app.py"])
        self.assertEqual(score, 12)
        self.assertIn("touches build or dependency files", reasons)

    def test_missing_file_data_scores_zero_with_reason(self):
        ranked = analysis.rank_suspects(
            [{"sha": sha("a"), "message": "unknown", "files": None}]
        )
        self.assertEqual(ranked[0]["score"], 0)
        self.assertEqual(ranked[0]["reasons"], ["file list not fetched"])
        self.assertIsNone(ranked[0]["files_count"])

    def test_ties_keep_chronological_order(self):
        suspects = [
            {"sha": sha("b"), "message": "second", "files": ["src/b.py"]},
            {"sha": sha("a"), "message": "first", "files": ["src/a.py"]},
        ]
        ranked = analysis.rank_suspects(suspects)
        self.assertEqual([item["sha"] for item in ranked], [sha("b"), sha("a")])


class TestFileHeuristicTests(unittest.TestCase):
    def test_common_test_paths(self):
        for path in (
            "tests/test_app.py",
            "test_app.py",
            "src/app_test.go",
            "src/app.test.ts",
            "src/app.spec.js",
            "spec/app_spec.rb",
            "src/__tests__/app.js",
            "conftest.py",
        ):
            self.assertTrue(analysis.is_test_file(path), path)

    def test_non_test_paths(self):
        for path in ("src/app.py", "docs/testing.md", "src/contest.py", "README.md"):
            self.assertFalse(analysis.is_test_file(path), path)


class CompareConversionTests(unittest.TestCase):
    def test_suspects_from_compare(self):
        compare = make_compare(
            [(sha("b"), "change things\n\nlong body", "octo"), (sha("c"), "more", "hubot")]
        )
        suspects = analysis.suspects_from_compare(
            compare, files_by_sha={sha("b"): ["src/app.py"]}
        )
        self.assertEqual(len(suspects), 2)
        self.assertEqual(suspects[0]["message"], "change things")
        self.assertEqual(suspects[0]["author"], "octo")
        self.assertEqual(suspects[0]["files"], ["src/app.py"])
        self.assertIsNone(suspects[1]["files"])


class BisectScriptTests(unittest.TestCase):
    def test_script_starts_bisect_with_bad_then_good(self):
        script = analysis.generate_bisect_script(sha("a"), sha("c"))
        self.assertTrue(script.startswith("#!/bin/sh"))
        self.assertIn("git bisect start %s %s" % (sha("c"), sha("a")), script)
        self.assertNotIn("git bisect run", script)

    def test_script_with_test_command_uses_bisect_run(self):
        script = analysis.generate_bisect_script(
            sha("a"), sha("c"), test_command="python -m pytest -x"
        )
        self.assertIn("git bisect run sh -c 'python -m pytest -x'", script)

    def test_test_command_is_shell_quoted(self):
        script = analysis.generate_bisect_script(
            sha("a"), sha("c"), test_command="echo 'hi there'; rm -rf /"
        )
        # The whole command must sit inside one quoted argument.
        self.assertIn("git bisect run sh -c 'echo '\"'\"'hi there'\"'\"'; rm -rf /'", script)

    def test_same_sha_rejected(self):
        with self.assertRaises(ValueError):
            analysis.generate_bisect_script(sha("a"), sha("a"))

    def test_invalid_sha_rejected(self):
        with self.assertRaises(ValueError):
            analysis.generate_bisect_script("not a sha; rm -rf /", sha("c"))
        with self.assertRaises(ValueError):
            analysis.generate_bisect_script(sha("a"), "")


class ReportTests(unittest.TestCase):
    def _red_runs(self):
        return [
            make_run(sha("a"), "success", message="good"),
            make_run(sha("b"), "failure", message="bad"),
            make_run(sha("c"), "cancelled"),
            make_run(sha("d"), "failure", message="still bad"),
        ]

    def test_report_shape_and_json_serializable(self):
        suspects = [{"sha": sha("b"), "message": "bad", "files": ["tests/test_x.py"]}]
        report = analysis.build_report(
            repo="octo/example",
            branch="main",
            workflow={"id": 1, "name": "CI", "path": ".github/workflows/ci.yml"},
            runs=self._red_runs(),
            suspects=suspects,
            suspect_total=1,
        )
        self.assertEqual(report["status"], "red")
        self.assertEqual(report["runs_examined"], 4)
        self.assertEqual(report["decisive_runs"], 3)
        self.assertEqual(report["ignored_runs"], 1)
        self.assertEqual(report["suspects"][0]["sha"], sha("b"))
        self.assertIn("git bisect start", report["bisect_script"])
        json.dumps(report)  # must not raise

    def test_text_rendering_mentions_key_sections(self):
        suspects = [{"sha": sha("b"), "message": "bad", "files": ["tests/test_x.py"]}]
        report = analysis.build_report(
            repo="octo/example",
            branch="main",
            workflow={"id": 1, "name": "CI", "path": ".github/workflows/ci.yml"},
            runs=self._red_runs(),
            suspects=suspects,
            suspect_total=1,
        )
        text = analysis.render_text(report)
        self.assertIn("Status: red", text)
        self.assertIn("Last green: aaaaaaa", text)
        self.assertIn("First red: bbbbbbb", text)
        self.assertIn("Suspect commits", text)
        self.assertIn("Bisect script:", text)

    def test_same_sha_boundary_warns_and_skips_bisect(self):
        runs = [
            make_run(sha("a"), "success"),
            make_run(sha("b"), "success"),
            make_run(sha("b"), "failure"),
        ]
        report = analysis.build_report(
            repo="octo/example", branch="main", workflow=None, runs=runs
        )
        self.assertEqual(report["status"], "red")
        self.assertIsNone(report["bisect_script"])
        self.assertTrue(any("same commit" in w for w in report["warnings"]))
        self.assertEqual(len(report["flaky"]), 1)

    def test_no_green_warns_about_limit(self):
        runs = [make_run(sha("a"), "failure")]
        report = analysis.build_report(
            repo="octo/example", branch="main", workflow=None, runs=runs
        )
        self.assertTrue(any("--limit" in w for w in report["warnings"]))

    def test_truncated_compare_warns(self):
        suspects = [{"sha": sha("b"), "message": "bad", "files": []}]
        report = analysis.build_report(
            repo="octo/example",
            branch="main",
            workflow=None,
            runs=self._red_runs(),
            suspects=suspects,
            suspect_total=300,
        )
        self.assertTrue(any("truncated" in w for w in report["warnings"]))


if __name__ == "__main__":
    unittest.main()
