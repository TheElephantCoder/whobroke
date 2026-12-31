import contextlib
import io
import json
import os
import unittest
from unittest import mock

from firstbad import cli
from firstbad.github import GitHubError
from tests.fixtures import make_compare, make_run, sha


class FakeClient:
    """Stands in for GitHubClient with canned responses."""

    def __init__(self, runs, workflows=None, compare=None, files=None):
        self._runs = runs
        self._workflows = workflows or [
            {"id": 1, "name": "CI", "path": ".github/workflows/ci.yml"}
        ]
        self._compare = compare
        self._files = files or {}
        self.calls = []

    def list_workflows(self, owner, repo):
        self.calls.append(("list_workflows", owner, repo))
        return self._workflows

    def list_runs(self, owner, repo, branch, limit, workflow_id=None):
        self.calls.append(("list_runs", owner, repo, branch, limit, workflow_id))
        return list(self._runs)

    def compare(self, owner, repo, base_sha, head_sha):
        self.calls.append(("compare", owner, repo, base_sha, head_sha))
        return self._compare

    def commit_files(self, owner, repo, commit_sha):
        self.calls.append(("commit_files", owner, repo, commit_sha))
        return self._files.get(commit_sha, [])


def red_scenario():
    runs = [
        make_run(sha("a"), "success", message="good"),
        make_run(sha("b"), "failure", message="breaks ci"),
        make_run(sha("c"), "failure", message="still broken"),
    ]
    compare = make_compare([(sha("b"), "breaks ci", "octo")])
    files = {sha("b"): [".github/workflows/ci.yml"]}
    return FakeClient(runs, compare=compare, files=files)


def run_cli(argv, client, env=None):
    captured_tokens = []

    def factory(token):
        captured_tokens.append(token)
        return client

    stdout = io.StringIO()
    stderr = io.StringIO()
    with mock.patch.dict(os.environ, env or {}, clear=False):
        if env is not None and "GITHUB_TOKEN" not in env:
            os.environ.pop("GITHUB_TOKEN", None)
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cli.main(argv, client_factory=factory)
    return code, stdout.getvalue(), stderr.getvalue(), captured_tokens


class CliTests(unittest.TestCase):
    def test_text_report_end_to_end(self):
        code, out, err, _ = run_cli(
            ["octo/example", "--workflow", "CI"], red_scenario(), env={}
        )
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("Status: red", out)
        self.assertIn("Last green: aaaaaaa", out)
        self.assertIn("First red: bbbbbbb", out)
        self.assertIn("touches the workflow file", out)
        self.assertIn("git bisect start", out)

    def test_json_report(self):
        code, out, _, _ = run_cli(
            ["octo/example", "--workflow", "ci.yml", "--json"],
            red_scenario(),
            env={},
        )
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["status"], "red")
        self.assertEqual(report["first_red"]["sha"], sha("b"))
        self.assertEqual(report["suspects"][0]["score"], 51)

    def test_token_from_env_is_passed_but_never_printed(self):
        code, out, err, tokens = run_cli(
            ["octo/example", "--workflow", "CI"],
            red_scenario(),
            env={"GITHUB_TOKEN": "secret-token-value"},
        )
        self.assertEqual(code, 0)
        self.assertEqual(tokens, ["secret-token-value"])
        self.assertNotIn("secret-token-value", out)
        self.assertNotIn("secret-token-value", err)

    def test_no_workflow_uses_newest_run_workflow_and_warns(self):
        client = red_scenario()
        code, out, _, _ = run_cli(["octo/example"], client, env={})
        self.assertEqual(code, 0)
        self.assertIn("No --workflow given", out)
        list_run_calls = [call for call in client.calls if call[0] == "list_runs"]
        # First fetch is unfiltered, second is scoped to the workflow.
        self.assertIsNone(list_run_calls[0][5])
        self.assertEqual(list_run_calls[1][5], 1)

    def test_unknown_workflow_is_an_error(self):
        code, out, err, _ = run_cli(
            ["octo/example", "--workflow", "nope"], red_scenario(), env={}
        )
        self.assertEqual(code, 1)
        self.assertIn("Available workflows: CI", err)

    def test_api_error_exits_1(self):
        class BrokenClient(FakeClient):
            def list_workflows(self, owner, repo):
                raise GitHubError("GitHub API error 500")

        code, out, err, _ = run_cli(
            ["octo/example", "--workflow", "CI"], BrokenClient([]), env={}
        )
        self.assertEqual(code, 1)
        self.assertIn("error: GitHub API error 500", err)

    def test_bad_repo_format_exits_2(self):
        with self.assertRaises(SystemExit) as caught:
            run_cli(["not-a-repo"], red_scenario(), env={})
        self.assertEqual(caught.exception.code, 2)

    def test_bad_limit_exits_2(self):
        with self.assertRaises(SystemExit) as caught:
            run_cli(["octo/example", "--limit", "0"], red_scenario(), env={})
        self.assertEqual(caught.exception.code, 2)

    def test_green_repo_skips_compare(self):
        runs = [make_run(sha("a"), "failure"), make_run(sha("b"), "success")]
        client = FakeClient(runs)
        code, out, _, _ = run_cli(
            ["octo/example", "--workflow", "CI"], client, env={}
        )
        self.assertEqual(code, 0)
        self.assertIn("Status: green", out)
        self.assertFalse(any(call[0] == "compare" for call in client.calls))

    def test_test_command_lands_in_bisect_script(self):
        code, out, _, _ = run_cli(
            ["octo/example", "--workflow", "CI", "--test-command", "make test"],
            red_scenario(),
            env={},
        )
        self.assertEqual(code, 0)
        self.assertIn("git bisect run sh -c 'make test'", out)


if __name__ == "__main__":
    unittest.main()
