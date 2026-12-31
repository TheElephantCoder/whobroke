"""Minimal GitHub REST client for whobroke, standard library only.

Only the read-only endpoints whobroke needs: list workflows, list
workflow runs, compare two commits, and fetch one commit's files.
The token, when present, is sent in the Authorization header and is
never included in error messages or printed anywhere.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from . import __version__

DEFAULT_BASE_URL = "https://api.github.com"


class GitHubError(Exception):
    """A GitHub API request failed in a way the user should see."""


def resolve_workflow(workflows, query):
    """Match a user supplied workflow name, file name, or id.

    Matching is case-insensitive for names and file names. Returns
    the workflow dict, or None when nothing matches.
    """
    if query is None:
        return None
    wanted = str(query).strip().lower()
    for workflow in workflows:
        if str(workflow.get("id")) == wanted:
            return workflow
        if (workflow.get("name") or "").lower() == wanted:
            return workflow
        path = workflow.get("path") or ""
        if path.lower() == wanted or path.rsplit("/", 1)[-1].lower() == wanted:
            return workflow
    return None


def summarize_workflow(workflow):
    if workflow is None:
        return None
    return {
        "id": workflow.get("id"),
        "name": workflow.get("name"),
        "path": workflow.get("path"),
    }


class GitHubClient:
    def __init__(self, token=None, base_url=DEFAULT_BASE_URL, opener=None, timeout=30):
        self._token = token or None
        self._base_url = base_url.rstrip("/")
        self._opener = opener or urllib.request.urlopen
        self._timeout = timeout

    def _headers(self):
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "whobroke/%s" % __version__,
        }
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        return headers

    def get_json(self, path, params=None):
        url = self._base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, headers=self._headers(), method="GET")
        try:
            with self._opener(request, timeout=self._timeout) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            raise GitHubError(self._describe_http_error(error)) from None
        except urllib.error.URLError as error:
            raise GitHubError("Could not reach the GitHub API: %s" % error.reason) from None
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise GitHubError("GitHub API returned a response that was not JSON.") from None

    def _describe_http_error(self, error):
        message = ""
        try:
            payload = json.loads(error.read().decode("utf-8"))
            if isinstance(payload, dict):
                message = payload.get("message") or ""
        except Exception:
            message = ""
        detail = "GitHub API error %d" % error.code
        if message:
            detail += ": " + message
        headers = error.headers or {}
        remaining = headers.get("X-RateLimit-Remaining")
        if error.code in (403, 429) and str(remaining) == "0":
            detail += (
                ". Rate limit reached. Set GITHUB_TOKEN to raise the limit, "
                "or wait and try again."
            )
        elif error.code == 404:
            detail += (
                ". Check the owner/repo name. Private repositories need "
                "GITHUB_TOKEN set to a token that can read them."
            )
        elif error.code == 401:
            detail += ". The token in GITHUB_TOKEN was rejected."
        return detail

    def list_workflows(self, owner, repo):
        data = self.get_json(
            "/repos/%s/%s/actions/workflows" % (_quote(owner), _quote(repo)),
            params={"per_page": 100},
        )
        return data.get("workflows") or []

    def list_runs(self, owner, repo, branch, limit, workflow_id=None):
        """List completed runs on a branch, newest first, up to limit.

        Pull request runs are excluded: their head branch is the
        source branch, not the branch being investigated, and mixing
        them in would corrupt the green/red boundary.
        """
        if workflow_id is not None:
            path = "/repos/%s/%s/actions/workflows/%s/runs" % (
                _quote(owner),
                _quote(repo),
                _quote(str(workflow_id)),
            )
        else:
            path = "/repos/%s/%s/actions/runs" % (_quote(owner), _quote(repo))

        runs = []
        page = 1
        while len(runs) < limit:
            per_page = min(100, limit - len(runs))
            data = self.get_json(
                path,
                params={
                    "branch": branch,
                    "status": "completed",
                    "exclude_pull_requests": "true",
                    "per_page": per_page,
                    "page": page,
                },
            )
            batch = data.get("workflow_runs") or []
            runs.extend(batch)
            if len(batch) < per_page:
                break
            page += 1
        return runs[:limit]

    def compare(self, owner, repo, base_sha, head_sha):
        path = "/repos/%s/%s/compare/%s...%s" % (
            _quote(owner),
            _quote(repo),
            _quote(base_sha),
            _quote(head_sha),
        )
        return self.get_json(path)

    def commit_files(self, owner, repo, sha):
        """Return the list of file paths changed by one commit."""
        data = self.get_json(
            "/repos/%s/%s/commits/%s" % (_quote(owner), _quote(repo), _quote(sha))
        )
        files = data.get("files") or []
        return [entry["filename"] for entry in files if entry.get("filename")]


def _quote(value):
    return urllib.parse.quote(str(value), safe="")
