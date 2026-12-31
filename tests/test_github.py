import io
import json
import unittest
import urllib.error

from firstbad.github import GitHubClient, GitHubError, resolve_workflow


class FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    """Records requests and replies from a queue of payloads."""

    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        return FakeResponse(self.payloads.pop(0))


def run_batch(count, start=0):
    return {
        "total_count": count,
        "workflow_runs": [{"id": start + number} for number in range(count)],
    }


class ClientTests(unittest.TestCase):
    def test_list_runs_paginates_until_limit(self):
        opener = FakeOpener([run_batch(100, 0), run_batch(100, 100)])
        client = GitHubClient(opener=opener)
        runs = client.list_runs("octo", "example", "main", 150, workflow_id=7)
        self.assertEqual(len(runs), 150)
        self.assertEqual(len(opener.requests), 2)
        first_url = opener.requests[0].full_url
        self.assertIn("/actions/workflows/7/runs", first_url)
        self.assertIn("branch=main", first_url)
        self.assertIn("exclude_pull_requests=true", first_url)
        self.assertIn("page=2", opener.requests[1].full_url)

    def test_list_runs_stops_on_short_page(self):
        opener = FakeOpener([run_batch(3)])
        client = GitHubClient(opener=opener)
        runs = client.list_runs("octo", "example", "main", 100)
        self.assertEqual(len(runs), 3)
        self.assertEqual(len(opener.requests), 1)

    def test_token_sent_as_header(self):
        opener = FakeOpener([{"workflows": []}])
        client = GitHubClient(token="secret-token-value", opener=opener)
        client.list_workflows("octo", "example")
        headers = dict(opener.requests[0].header_items())
        self.assertEqual(headers.get("Authorization"), "Bearer secret-token-value")

    def test_no_token_no_authorization_header(self):
        opener = FakeOpener([{"workflows": []}])
        client = GitHubClient(opener=opener)
        client.list_workflows("octo", "example")
        headers = dict(opener.requests[0].header_items())
        self.assertNotIn("Authorization", headers)

    def test_http_error_message_never_contains_token(self):
        def failing_opener(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url,
                404,
                "Not Found",
                hdrs={},
                fp=io.BytesIO(b'{"message": "Not Found"}'),
            )

        client = GitHubClient(token="secret-token-value", opener=failing_opener)
        with self.assertRaises(GitHubError) as caught:
            client.list_workflows("octo", "missing")
        self.assertIn("404", str(caught.exception))
        self.assertNotIn("secret-token-value", str(caught.exception))

    def test_rate_limit_error_suggests_token(self):
        def failing_opener(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url,
                403,
                "Forbidden",
                hdrs={"X-RateLimit-Remaining": "0"},
                fp=io.BytesIO(b'{"message": "API rate limit exceeded"}'),
            )

        client = GitHubClient(opener=failing_opener)
        with self.assertRaises(GitHubError) as caught:
            client.list_runs("octo", "example", "main", 10)
        self.assertIn("GITHUB_TOKEN", str(caught.exception))

    def test_compare_and_commit_files_paths(self):
        opener = FakeOpener(
            [
                {"status": "ahead", "total_commits": 1, "commits": []},
                {"files": [{"filename": "src/app.py"}, {"filename": "README.md"}]},
            ]
        )
        client = GitHubClient(opener=opener)
        client.compare("octo", "example", "aaa", "bbb")
        files = client.commit_files("octo", "example", "bbb")
        self.assertIn("/compare/aaa...bbb", opener.requests[0].full_url)
        self.assertEqual(files, ["src/app.py", "README.md"])


class ResolveWorkflowTests(unittest.TestCase):
    WORKFLOWS = [
        {"id": 11, "name": "CI", "path": ".github/workflows/ci.yml"},
        {"id": 22, "name": "Release", "path": ".github/workflows/release.yaml"},
    ]

    def test_match_by_name_case_insensitive(self):
        self.assertEqual(resolve_workflow(self.WORKFLOWS, "ci")["id"], 11)

    def test_match_by_file_name(self):
        self.assertEqual(resolve_workflow(self.WORKFLOWS, "release.yaml")["id"], 22)

    def test_match_by_full_path_and_id(self):
        self.assertEqual(
            resolve_workflow(self.WORKFLOWS, ".github/workflows/ci.yml")["id"], 11
        )
        self.assertEqual(resolve_workflow(self.WORKFLOWS, "22")["id"], 22)

    def test_no_match_returns_none(self):
        self.assertIsNone(resolve_workflow(self.WORKFLOWS, "nope"))


if __name__ == "__main__":
    unittest.main()
