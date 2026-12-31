"""Print a sample whobroke report from fixture data. No network.

The repo, commits, and runs below are fictional. This exists so the
sample output in the README can be reproduced exactly:

    python examples/fixture_demo.py
"""

import os
import sys

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"
    ),
)

from whobroke import analysis  # noqa: E402


def run(run_id, sha, conclusion, created_at, message):
    return {
        "id": run_id,
        "name": "CI",
        "workflow_id": 1,
        "path": ".github/workflows/ci.yml",
        "head_branch": "main",
        "head_sha": sha,
        "status": "completed",
        "conclusion": conclusion,
        "run_attempt": 1,
        "created_at": created_at,
        "updated_at": created_at,
        "html_url": "https://github.com/octo/example/actions/runs/%d" % run_id,
        "head_commit": {"id": sha, "message": message},
    }


GREEN_SHA = "3f9a1c4e8b2d47a6c0e5f1a9b3d6827c4e5f0a1b"
FIRST_RED_SHA = "7c2e5a91b4d6083f2a7c9e1b5d3046f8a2c7e9b1"

RUNS = [
    run(101, "1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d", "failure",
        "2026-01-05T09:12:00Z", "Add parser tests"),
    run(102, "1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d", "success",
        "2026-01-05T09:31:00Z", "Add parser tests"),
    run(103, GREEN_SHA, "success",
        "2026-01-05T11:02:00Z", "Tidy the changelog"),
    run(104, FIRST_RED_SHA, "failure",
        "2026-01-05T14:47:00Z", "Pin the test runner version"),
    run(105, "9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a39281706", "failure",
        "2026-01-05T16:20:00Z", "Fix a typo in the docs"),
]

# Three commits landed between the last green run and the first red
# run, but only the head commit got a run of its own.
SUSPECTS = [
    {
        "sha": "5b6a79808f9e8d7c6b5a493827160f5e4d3c2b1a",
        "message": "Update the install docs",
        "author": "octo",
        "date": "2026-01-05T12:10:00Z",
        "url": "https://github.com/octo/example/commit/5b6a79808f9e8d7c6b5a493827160f5e4d3c2b1a",
        "files": ["docs/install.md"],
    },
    {
        "sha": "6c7b8a91a0b9c8d7e6f5a4b3c2d1e0f9a8b7c6d5",
        "message": "Speed up the parser",
        "author": "octo",
        "date": "2026-01-05T13:05:00Z",
        "url": "https://github.com/octo/example/commit/6c7b8a91a0b9c8d7e6f5a4b3c2d1e0f9a8b7c6d5",
        "files": ["src/parser.py", "tests/test_parser.py"],
    },
    {
        "sha": FIRST_RED_SHA,
        "message": "Pin the test runner version",
        "author": "hubot",
        "date": "2026-01-05T14:40:00Z",
        "url": "https://github.com/octo/example/commit/" + FIRST_RED_SHA,
        "files": [".github/workflows/ci.yml"],
    },
]


def main():
    report = analysis.build_report(
        repo="octo/example",
        branch="main",
        workflow={"id": 1, "name": "CI", "path": ".github/workflows/ci.yml"},
        runs=RUNS,
        suspects=SUSPECTS,
        suspect_total=len(SUSPECTS),
    )
    sys.stdout.write(analysis.render_text(report))


if __name__ == "__main__":
    main()
