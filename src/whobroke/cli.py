"""Command line interface for whobroke."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

from . import __version__, analysis
from .github import GitHubClient, GitHubError, resolve_workflow, summarize_workflow

# Fetching per-commit file lists costs one API request per suspect.
# Cap it so a huge suspect range does not burn the whole rate limit.
MAX_COMMIT_DETAIL_FETCHES = 30

_REPO_RE = re.compile(r"^[^/\s]+/[^/\s]+$")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="whobroke",
        description=(
            "CI archaeology: find the last green commit and the first "
            "red commit after it from GitHub Actions run history, rank "
            "the suspect commits between them, and print a git bisect "
            "script. Set GITHUB_TOKEN for private repos or higher "
            "rate limits; it is read from the environment and never "
            "printed."
        ),
    )
    parser.add_argument("repo", help="repository as owner/repo, for example octo/example")
    parser.add_argument(
        "--workflow",
        metavar="NAME",
        help=(
            "workflow name, file name (ci.yml), or id. "
            "Defaults to the workflow of the newest run on the branch."
        ),
    )
    parser.add_argument("--branch", default="main", help="branch to examine (default: main)")
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        metavar="N",
        help="how many recent runs to examine (default: 100)",
    )
    parser.add_argument(
        "--test-command",
        metavar="CMD",
        help=(
            "command that reproduces the CI failure locally. When given, "
            "the bisect script runs it via git bisect run."
        ),
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--version", action="version", version="whobroke " + __version__)
    return parser


def main(argv=None, client_factory=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if not _REPO_RE.match(args.repo):
        parser.error("repo must look like owner/repo, got %r" % args.repo)
    if args.limit < 1:
        parser.error("--limit must be at least 1")
    owner, repo_name = args.repo.split("/", 1)

    factory = client_factory or (lambda token: GitHubClient(token=token))
    client = factory(os.environ.get("GITHUB_TOKEN") or None)

    try:
        report = _build_report(client, owner, repo_name, args)
    except GitHubError as error:
        print("error: %s" % error, file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        sys.stdout.write(analysis.render_text(report))
    return 0


def _build_report(client, owner, repo_name, args):
    warnings = []
    workflow = None

    if args.workflow:
        workflows = client.list_workflows(owner, repo_name)
        matched = resolve_workflow(workflows, args.workflow)
        if matched is None:
            names = ", ".join(
                sorted(w.get("name") or "?" for w in workflows)
            ) or "none found"
            raise GitHubError(
                "No workflow matching %r in %s. Available workflows: %s"
                % (args.workflow, args.repo, names)
            )
        workflow = summarize_workflow(matched)
        runs = client.list_runs(
            owner, repo_name, args.branch, args.limit, workflow_id=workflow["id"]
        )
    else:
        runs = client.list_runs(owner, repo_name, args.branch, args.limit)
        if runs:
            newest = runs[0]
            workflow_id = newest.get("workflow_id")
            workflow = {
                "id": workflow_id,
                "name": newest.get("name"),
                "path": newest.get("path"),
            }
            warnings.append(
                "No --workflow given; using %r, the workflow of the newest "
                "run on %s. Pass --workflow to choose a different one."
                % (workflow["name"], args.branch)
            )
            if workflow_id is not None:
                # Refetch so the limit applies to this workflow alone
                # instead of every workflow on the branch combined.
                runs = client.list_runs(
                    owner, repo_name, args.branch, args.limit, workflow_id=workflow_id
                )

    boundary = analysis.find_boundary(runs)
    suspects = None
    suspect_total = None

    last_green = boundary["last_green"]
    first_red = boundary["first_red"]
    if (
        boundary["status"] == "red"
        and last_green
        and first_red
        and last_green["sha"] != first_red["sha"]
    ):
        compare_data = client.compare(
            owner, repo_name, last_green["sha"], first_red["sha"]
        )
        compare_status = compare_data.get("status")
        if compare_status not in (None, "ahead", "identical"):
            warnings.append(
                "Compare status is %r, not ahead. The branch history may "
                "have been rewritten, so the suspect list may be wrong."
                % compare_status
            )
        commits = compare_data.get("commits") or []
        suspect_total = compare_data.get("total_commits")
        if suspect_total is None:
            suspect_total = len(commits)

        files_by_sha = {}
        to_fetch = commits[:MAX_COMMIT_DETAIL_FETCHES]
        for entry in to_fetch:
            sha = entry.get("sha")
            if sha:
                files_by_sha[sha] = client.commit_files(owner, repo_name, sha)
        if len(commits) > MAX_COMMIT_DETAIL_FETCHES:
            warnings.append(
                "Fetched file lists for the first %d of %d suspect commits "
                "to stay within rate limits; the rest are ranked without "
                "file data." % (MAX_COMMIT_DETAIL_FETCHES, len(commits))
            )
        suspects = analysis.suspects_from_compare(compare_data, files_by_sha)

    return analysis.build_report(
        repo=args.repo,
        branch=args.branch,
        workflow=workflow,
        runs=runs,
        suspects=suspects,
        suspect_total=suspect_total,
        test_command=args.test_command,
        extra_warnings=warnings,
    )
