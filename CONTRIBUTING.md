# Contributing to whobroke

Thanks for looking. This is a small, early project, so the bar is
simple: keep it small, keep it working, keep it honest.

## Setup

Python 3.10 or newer. There are no runtime dependencies and the
project intends to stay that way: standard library only.

```sh
git clone https://github.com/TheElephantCoder/whobroke.git
cd whobroke
python3 -m pip install -e .
```

## Running the tests

```sh
python3 -m unittest discover -s tests -t . -v
```

All tests run offline against fixture data in `tests/fixtures.py`.
Please keep it that way. If a change needs new API behavior, shape
the fixture like the real GitHub REST response and test the pure
analysis or the client with a fake opener, as the existing tests
do. Do not add tests that call the real API.

The sample output in the README comes from
`python examples/fixture_demo.py`. If your change alters the
output format, update the README sample to match the demo output
exactly.

## Code layout

- `src/whobroke/analysis.py`: pure functions over plain
  dictionaries. Boundary detection, flaky detection, suspect
  ranking, bisect script generation, report rendering. No network,
  no filesystem, no environment access.
- `src/whobroke/github.py`: the minimal GitHub REST client. This
  is the only module that talks to the network.
- `src/whobroke/cli.py`: argument parsing and wiring the two
  together.

New analysis logic belongs in `analysis.py` with tests. New API
calls belong in `github.py`.

## Ground rules

- Standard library only. No new dependencies, runtime or test.
- Never print, log, or include the `GITHUB_TOKEN` value in errors.
- Read-only API usage. whobroke must never mutate anything on
  GitHub.
- Heuristics must stay transparent. If you change suspect scoring,
  update the README numbers and say why in the pull request.
- Plain, honest wording in docs and output. Say what the tool
  does not know.
- Keep pull requests focused. One change per pull request, with
  tests for behavior changes.

## Reporting bugs

Include the command you ran (without your token), the output or
error, and roughly what the run history looked like: how many
runs, whether reruns or cancelled runs were involved, and whether
the branch history was rewritten. A small fixture that reproduces
the problem in a test is the fastest path to a fix.
