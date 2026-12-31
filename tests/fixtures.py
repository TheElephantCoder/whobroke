"""Fixture builders shaped like GitHub REST API responses.

No test in this project touches the network. Runs, workflows, and
compare responses are built here by hand.
"""

from datetime import datetime, timedelta

_counter = [0]


def make_run(
    sha,
    conclusion="success",
    status="completed",
    created_at=None,
    run_id=None,
    run_attempt=1,
    message="a commit",
    workflow_id=1,
    name="CI",
    path=".github/workflows/ci.yml",
    branch="main",
):
    _counter[0] += 1
    number = _counter[0]
    if run_id is None:
        run_id = 1000 + number
    if created_at is None:
        # Deterministic, increasing timestamps: one hour apart.
        moment = datetime(2026, 1, 1) + timedelta(hours=number)
        created_at = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "id": run_id,
        "name": name,
        "workflow_id": workflow_id,
        "path": path,
        "head_branch": branch,
        "head_sha": sha,
        "status": status,
        "conclusion": conclusion,
        "run_attempt": run_attempt,
        "created_at": created_at,
        "updated_at": created_at,
        "html_url": "https://github.com/octo/example/actions/runs/%d" % run_id,
        "head_commit": {"id": sha, "message": message},
    }


def sha(char):
    """A readable fake SHA: one hex character repeated 40 times."""
    return char * 40


def make_compare(commits, total=None, status="ahead"):
    """commits: list of (sha, message, author) tuples, oldest first."""
    entries = []
    for commit_sha, message, author in commits:
        entries.append(
            {
                "sha": commit_sha,
                "html_url": "https://github.com/octo/example/commit/" + commit_sha,
                "author": {"login": author},
                "commit": {
                    "message": message,
                    "author": {"name": author, "date": "2026-01-01T00:00:00Z"},
                },
            }
        )
    return {
        "status": status,
        "total_commits": len(entries) if total is None else total,
        "commits": entries,
        "files": [],
    }
