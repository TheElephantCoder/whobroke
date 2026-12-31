# Changelog

All notable changes to whobroke are documented here.

The format follows Keep a Changelog, and the project uses
semantic versioning once it reaches 1.0. Before that, minor
versions may change behavior.

## Unreleased

### Added

- Initial release. Finds the last green commit and the first red
  commit after it from GitHub Actions run history for one workflow
  and branch.
- Flaky evidence detection for commits with both passing and
  failing runs.
- Suspect commit listing via the compare API, ranked by a simple
  file path heuristic.
- Generated git bisect script, with optional `--test-command` to
  drive `git bisect run`.
- `--json` output, `--limit`, and `GITHUB_TOKEN` support read
  from the environment.
- Offline test suite built on fixture data.
