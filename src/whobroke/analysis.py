"""Pure analysis for whobroke.

Everything in this module works on plain dictionaries shaped like the
GitHub REST API responses. Nothing here touches the network, the
filesystem, or the environment, so it can be tested offline with
fixture data.
"""

from __future__ import annotations

import re
import shlex
from collections import defaultdict

GREEN_CONCLUSIONS = {"success"}
RED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}

_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
_WORKFLOW_PATH_RE = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")

_TEST_DIR_NAMES = {"tests", "test", "__tests__", "spec", "specs", "testing"}
_BUILD_FILE_NAMES = {
    "dockerfile",
    "makefile",
    "cmakelists.txt",
    "package.json",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "pipfile",
    "pipfile.lock",
    "poetry.lock",
    "go.mod",
    "go.sum",
    "cargo.toml",
    "cargo.lock",
    "gemfile",
    "gemfile.lock",
    "composer.json",
    "composer.lock",
    "build.gradle",
    "pom.xml",
}


def short_sha(sha):
    """Return the first 7 characters of a SHA, or the value unchanged."""
    if not sha:
        return ""
    return str(sha)[:7]


def classify_run(run):
    """Classify one workflow run as "green", "red", or None (ignored).

    Only completed runs count. Success is green. Failure, timed out,
    and startup failure are red. Everything else (cancelled, skipped,
    neutral, action required, still running, and so on) is ignored
    because it says nothing reliable about the commit.
    """
    if run.get("status") != "completed":
        return None
    conclusion = run.get("conclusion")
    if conclusion in GREEN_CONCLUSIONS:
        return "green"
    if conclusion in RED_CONCLUSIONS:
        return "red"
    return None


def _run_sort_key(run):
    # Run creation time approximates commit order on a branch. The run
    # id breaks ties deterministically.
    return (run.get("created_at") or "", run.get("id") or 0)


def effective_runs(runs):
    """Collapse rerun attempts to the latest attempt of each run.

    The runs list usually exposes only the latest attempt, but fixture
    data (and some API responses) may contain several attempts of the
    same run id. For boundary detection the latest attempt is the one
    that counts. Earlier attempts still feed flaky detection, which
    looks at the uncollapsed list.
    """
    latest_by_id = {}
    without_id = []
    for run in runs:
        run_id = run.get("id")
        if run_id is None:
            without_id.append(run)
            continue
        current = latest_by_id.get(run_id)
        if current is None or _attempt_key(run) >= _attempt_key(current):
            latest_by_id[run_id] = run
    effective = list(latest_by_id.values()) + without_id
    effective.sort(key=_run_sort_key)
    return effective


def _attempt_key(run):
    return (
        run.get("run_attempt") or 1,
        run.get("updated_at") or "",
        run.get("created_at") or "",
    )


def decisive_runs(runs):
    """Return effective runs that classify as green or red, oldest first."""
    result = []
    for run in effective_runs(runs):
        verdict = classify_run(run)
        if verdict is not None:
            result.append((run, verdict))
    return result


def summarize_run(run):
    """Reduce a raw API run dict to the fields a report needs."""
    if run is None:
        return None
    head_commit = run.get("head_commit") or {}
    message = (head_commit.get("message") or "").strip()
    first_line = message.splitlines()[0] if message else ""
    return {
        "run_id": run.get("id"),
        "run_attempt": run.get("run_attempt") or 1,
        "sha": run.get("head_sha") or "",
        "short_sha": short_sha(run.get("head_sha")),
        "conclusion": run.get("conclusion"),
        "verdict": classify_run(run),
        "created_at": run.get("created_at"),
        "branch": run.get("head_branch"),
        "workflow_name": run.get("name"),
        "commit_message": first_line,
        "url": run.get("html_url"),
    }


def find_boundary(runs):
    """Find the last green run and the first red run after it.

    Only the current episode matters: if the newest decisive run is
    green, CI is green now and there is no first bad commit to hunt.
    If the newest decisive run is red, walk back over the trailing
    red runs. The first of them is the first red, and the decisive
    run just before it (if any) is the last green.

    Returns a dict with status one of "red", "green", or
    "no_decisive_runs", plus last_green and first_red run summaries
    (either may be None).
    """
    decisive = decisive_runs(runs)
    if not decisive:
        return {"status": "no_decisive_runs", "last_green": None, "first_red": None}

    newest_run, newest_verdict = decisive[-1]
    if newest_verdict == "green":
        return {
            "status": "green",
            "last_green": summarize_run(newest_run),
            "first_red": None,
        }

    index = len(decisive) - 1
    while index >= 0 and decisive[index][1] == "red":
        index -= 1
    first_red_run = decisive[index + 1][0]
    last_green_run = decisive[index][0] if index >= 0 else None
    return {
        "status": "red",
        "last_green": summarize_run(last_green_run),
        "first_red": summarize_run(first_red_run),
    }


def find_flaky(runs):
    """Find SHAs with both green and red decisive runs.

    The same commit cannot change, so opposite verdicts on one SHA
    are evidence of flakiness, infrastructure trouble, or a test that
    depends on time or outside services. All attempts count here,
    including attempts superseded by a rerun.
    """
    by_sha = defaultdict(lambda: {"green": [], "red": []})
    for run in runs:
        verdict = classify_run(run)
        sha = run.get("head_sha")
        if verdict is None or not sha:
            continue
        by_sha[sha][verdict].append(run)

    flaky = []
    for sha, verdicts in by_sha.items():
        if verdicts["green"] and verdicts["red"]:
            involved = verdicts["green"] + verdicts["red"]
            involved.sort(key=_run_sort_key)
            flaky.append(
                {
                    "sha": sha,
                    "short_sha": short_sha(sha),
                    "green_count": len(verdicts["green"]),
                    "red_count": len(verdicts["red"]),
                    "run_urls": [r.get("html_url") for r in involved if r.get("html_url")],
                    "latest_at": involved[-1].get("created_at"),
                }
            )
    flaky.sort(key=lambda item: item["latest_at"] or "", reverse=True)
    return flaky


def is_workflow_file(path):
    return bool(_WORKFLOW_PATH_RE.match(path or ""))


def is_test_file(path):
    """Heuristic: does this path look like a test file?"""
    if not path:
        return False
    parts = [part.lower() for part in path.split("/")]
    basename = parts[-1]
    if any(part in _TEST_DIR_NAMES for part in parts[:-1]):
        return True
    if basename.startswith("test_") or basename.startswith("test."):
        return True
    stem = basename.rsplit(".", 1)[0]
    if stem.endswith("_test") or stem.endswith(".test") or stem.endswith(".spec"):
        return True
    if stem.endswith("_spec"):
        return True
    if basename == "conftest.py":
        return True
    return False


def is_build_file(path):
    """Heuristic: does this path look like build or dependency config?"""
    if not path:
        return False
    lower = path.lower()
    basename = lower.rsplit("/", 1)[-1]
    if basename in _BUILD_FILE_NAMES:
        return True
    if basename.startswith("requirements") and basename.endswith(".txt"):
        return True
    if basename.startswith("dockerfile."):
        return True
    if lower.startswith(".github/actions/"):
        return True
    return False


def score_suspect(files, workflow_path=None):
    """Score one suspect commit from its changed file paths.

    The scoring is deliberately simple and transparent:
      +50  touches the workflow file being investigated
      +25  touches some other workflow file
      +30  touches test files
      +10  touches build or dependency files
      +1 per changed file, capped at +10

    files may be None when file data was not fetched; the score is
    then 0 with a reason saying so.
    """
    if files is None:
        return 0, ["file list not fetched"]
    score = 0
    reasons = []
    if workflow_path and workflow_path in files:
        score += 50
        reasons.append("touches the workflow file")
    elif any(is_workflow_file(path) for path in files):
        score += 25
        reasons.append("touches a workflow file")
    if any(is_test_file(path) for path in files):
        score += 30
        reasons.append("touches test files")
    if any(is_build_file(path) for path in files):
        score += 10
        reasons.append("touches build or dependency files")
    score += min(len(files), 10)
    if len(files) >= 5:
        reasons.append("touches %d files" % len(files))
    elif files:
        reasons.append("touches %d file%s" % (len(files), "" if len(files) == 1 else "s"))
    return score, reasons


def rank_suspects(suspects, workflow_path=None):
    """Rank suspect commit dicts by score, earliest first on ties.

    Each suspect needs at least a sha; message, author, date, url,
    and files (a list of paths, or None) are used when present.
    The input order is treated as chronological commit order.
    """
    ranked = []
    for position, suspect in enumerate(suspects):
        files = suspect.get("files")
        score, reasons = score_suspect(files, workflow_path=workflow_path)
        ranked.append(
            {
                "sha": suspect.get("sha") or "",
                "short_sha": short_sha(suspect.get("sha")),
                "message": suspect.get("message") or "",
                "author": suspect.get("author") or "",
                "date": suspect.get("date"),
                "url": suspect.get("url"),
                "files": files,
                "files_count": len(files) if files is not None else None,
                "score": score,
                "reasons": reasons,
                "_position": position,
            }
        )
    ranked.sort(key=lambda item: (-item["score"], item["_position"]))
    for item in ranked:
        del item["_position"]
    return ranked


def suspects_from_compare(compare_data, files_by_sha=None):
    """Turn a compare API response into suspect commit dicts.

    files_by_sha maps a commit SHA to its changed file paths, for
    commits whose details were fetched separately. Commits missing
    from the map get files=None.
    """
    files_by_sha = files_by_sha or {}
    suspects = []
    for entry in compare_data.get("commits") or []:
        sha = entry.get("sha") or ""
        commit = entry.get("commit") or {}
        message = (commit.get("message") or "").strip()
        first_line = message.splitlines()[0] if message else ""
        author = ""
        if entry.get("author") and entry["author"].get("login"):
            author = entry["author"]["login"]
        elif commit.get("author") and commit["author"].get("name"):
            author = commit["author"]["name"]
        date = None
        if commit.get("author"):
            date = commit["author"].get("date")
        suspects.append(
            {
                "sha": sha,
                "message": first_line,
                "author": author,
                "date": date,
                "url": entry.get("html_url"),
                "files": files_by_sha.get(sha),
            }
        )
    return suspects


def generate_bisect_script(good_sha, bad_sha, test_command=None):
    """Build a small shell script that starts a git bisect session.

    With a test command, the script also runs git bisect run with
    that command. Without one, it starts the session and prints the
    manual next steps, because whobroke cannot know how to reproduce
    a given project's CI failure locally.
    """
    for label, sha in (("good", good_sha), ("bad", bad_sha)):
        if not sha or not _SHA_RE.match(str(sha)):
            raise ValueError("invalid %s SHA: %r" % (label, sha))
    if good_sha == bad_sha:
        raise ValueError("good and bad SHAs are the same; nothing to bisect")

    lines = [
        "#!/bin/sh",
        "# Generated by whobroke. Review before running.",
        "# Last green (good): %s" % good_sha,
        "# First red (bad):   %s" % bad_sha,
        "set -eu",
        "",
        "git bisect reset >/dev/null 2>&1 || true",
        "git bisect start %s %s" % (bad_sha, good_sha),
        "",
    ]
    if test_command:
        lines += [
            "# Runs your test command at each step. It must exit 0 on",
            "# good commits and non-zero on bad ones (125 to skip).",
            "git bisect run sh -c %s" % shlex.quote(test_command),
            "",
            "# When it finishes, run: git bisect reset",
        ]
    else:
        lines += [
            "# No test command was given, so finish the bisect by hand:",
            "#   1. Run the failing check at the checked out commit.",
            "#   2. Mark it: git bisect good   or   git bisect bad",
            "#   3. Repeat until git names the first bad commit.",
            "# Or rerun whobroke with --test-command to automate this.",
            "echo 'Bisect started. Test this commit, then run git bisect good or git bisect bad.'",
            "# When it finishes, run: git bisect reset",
        ]
    return "\n".join(lines) + "\n"


def build_report(
    repo,
    branch,
    workflow,
    runs,
    suspects=None,
    suspect_total=None,
    test_command=None,
    extra_warnings=None,
):
    """Assemble the full report dict from runs and optional suspects.

    workflow is a dict with id, name, and path keys, or None.
    suspects is a list of suspect commit dicts (see rank_suspects)
    for the commits between last green and first red, or None when
    they were not fetched.
    """
    boundary = find_boundary(runs)
    flaky = find_flaky(runs)
    decisive = decisive_runs(runs)
    warnings = list(extra_warnings or [])

    last_green = boundary["last_green"]
    first_red = boundary["first_red"]
    workflow_path = workflow.get("path") if workflow else None

    ranked = []
    bisect_script = None
    if boundary["status"] == "red":
        if last_green is None:
            warnings.append(
                "No green run in the examined window. Increase --limit "
                "to look further back."
            )
        elif last_green["sha"] == first_red["sha"]:
            warnings.append(
                "Last green and first red are the same commit (%s). "
                "That points at flakiness or outside factors, not a "
                "code change between two commits, so there is nothing "
                "to bisect. Rerun the workflow to check."
                % last_green["short_sha"]
            )
        else:
            bisect_script = generate_bisect_script(
                last_green["sha"], first_red["sha"], test_command=test_command
            )
            if suspects is not None:
                ranked = rank_suspects(suspects, workflow_path=workflow_path)

    if flaky and boundary["status"] == "red":
        flaky_shas = {item["sha"] for item in flaky}
        boundary_shas = {
            summary["sha"]
            for summary in (last_green, first_red)
            if summary and summary.get("sha")
        }
        if flaky_shas & boundary_shas:
            warnings.append(
                "A boundary commit has both passing and failing runs. "
                "Treat the boundary as approximate."
            )

    if suspect_total is not None and suspects is not None and suspect_total > len(suspects):
        warnings.append(
            "Compare returned %d of %d suspect commits; the list is truncated."
            % (len(suspects), suspect_total)
        )

    return {
        "repo": repo,
        "branch": branch,
        "workflow": workflow,
        "status": boundary["status"],
        "runs_examined": len(effective_runs(runs)),
        "decisive_runs": len(decisive),
        "ignored_runs": len(effective_runs(runs)) - len(decisive),
        "last_green": last_green,
        "first_red": first_red,
        "flaky": flaky,
        "suspects": ranked,
        "suspect_total": suspect_total if suspect_total is not None else len(ranked),
        "bisect_script": bisect_script,
        "warnings": warnings,
    }


def _format_time(value):
    if not value:
        return "unknown time"
    # API timestamps look like 2026-12-30T21:04:05Z. Keep them as-is
    # apart from making the separator a space for readability.
    return str(value).replace("T", " ").replace("Z", " UTC")


def _plural(count, noun):
    return "%d %s%s" % (count, noun, "" if count == 1 else "s")


def _run_line(label, summary):
    parts = ["%s: %s" % (label, summary["short_sha"]), _format_time(summary["created_at"])]
    if summary.get("commit_message"):
        parts.append('"%s"' % summary["commit_message"])
    line = "  ".join(parts)
    if summary.get("url"):
        line += "\n    " + summary["url"]
    return line


def render_text(report):
    """Render a report dict as plain text for the terminal."""
    workflow = report.get("workflow") or {}
    workflow_label = workflow.get("name") or "unknown workflow"
    lines = [
        "whobroke: %s (branch %s, workflow %s)"
        % (report["repo"], report["branch"], workflow_label),
        "Runs examined: %d (%d decisive, %d ignored)"
        % (report["runs_examined"], report["decisive_runs"], report["ignored_runs"]),
        "",
    ]

    status = report["status"]
    if status == "no_decisive_runs":
        lines.append("Status: no decisive runs found in the examined window.")
        lines.append(
            "Cancelled, skipped, and unfinished runs do not count. "
            "Try a larger --limit or a different --workflow."
        )
    elif status == "green":
        lines.append("Status: green. The newest decisive run passed.")
        if report["last_green"]:
            lines.append(_run_line("Last green", report["last_green"]))
        lines.append("Nothing to bisect right now.")
    else:
        lines.append("Status: red. The newest decisive run failed.")
        if report["last_green"]:
            lines.append(_run_line("Last green", report["last_green"]))
        else:
            lines.append("Last green: none in the examined window")
        if report["first_red"]:
            lines.append(_run_line("First red", report["first_red"]))

    if report["flaky"]:
        lines += ["", "Flaky evidence (same commit, opposite verdicts):"]
        for item in report["flaky"]:
            lines.append(
                "  %s passed %s and failed %s"
                % (
                    item["short_sha"],
                    _plural(item["green_count"], "time"),
                    _plural(item["red_count"], "time"),
                )
            )

    if report["suspects"]:
        lines += [
            "",
            "Suspect commits (%s, ranked by heuristic score):"
            % _plural(report["suspect_total"], "commit"),
        ]
        for number, suspect in enumerate(report["suspects"], start=1):
            header = "  %d. %s score %d" % (number, suspect["short_sha"], suspect["score"])
            if suspect["message"]:
                header += '  "%s"' % suspect["message"]
            lines.append(header)
            if suspect["reasons"]:
                lines.append("     " + "; ".join(suspect["reasons"]))

    if report["warnings"]:
        lines += ["", "Warnings:"]
        for warning in report["warnings"]:
            lines.append("  - " + warning)

    if report["bisect_script"]:
        lines += ["", "Bisect script:", report["bisect_script"].rstrip("\n")]

    return "\n".join(lines) + "\n"
