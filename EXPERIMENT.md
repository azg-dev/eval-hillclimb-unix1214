# DeepSeek 1214 Unix runbook experiment

Personal test fork of [azg-dev/eval-hillclimb](https://github.com/azg-dev/eval-hillclimb)
for one question: **does a short Unix runbook (a scaffold around the model, not
weight training) make hosted DeepSeek V4.1 Flash 1214 better at ordinary Unix
tasks?** Approved by Ash on Telegram 2026-12-16 ("It's ok personal fork to test
then cross post #inference main repo"; "Yes sanatize always").

Idea source: the ICM Architect video Ash linked (folder/markdown scaffolding, no
RL). Weight training is out of scope: the hosted 1214 API exposes no weights.

## SAFETY: model-generated shell is never executed

**Do not run any version of this eval that executes model-written shell on your
host.** A temp directory, scrubbed environment and timeout are not a sandbox:
generated commands would still run with your user permissions, your network and
your credentials. This fork scores scripts without executing them:

- `hillclimb/fixrun.py` is a restricted fixture runner: it INTERPRETS the
  reply's script against an in-memory virtual filesystem. No shell, no
  subprocess, no network, no host path is ever touched. Any statement outside a
  small fixed command subset (mkdir/printf/cat/mv/ls/grep/cut/sort/uniq/head/
  tail/simple awk/sed s///, git diff/checkout, for-loop renames; relative paths
  only, no `..`, no absolute or home paths) fails closed. Untrusted input is
  bounded: script size, statement/stage/line counts, for-loop expansion,
  virtual file size and sed pattern length are all capped, and nested-quantifier
  regexes are rejected.
- `hillclimb/fixture_tasks.py` holds the fixtures and verifiers in pure Python.
- The former host-shell `exec` check type is **removed outright**, not gated:
  configs or eval sets that still reference it fail with an error, and the
  config flag that once enabled it is gone. **Do not run revisions of this repo
  older than the removal commit** - early revisions could execute
  model-generated shell on the host.
- Known conservatism: a semantically correct script outside the supported
  subset scores 0. That is the price of never executing generated shell; do not
  "fix" it by adding a subprocess. Both prompts tell the model the available
  command subset so scoring stays fair.

## Design

- Two conditions, same 6 tasks: **plain** (`evals/unix_basics/prompt_plain.txt`)
  vs **runbook** (`evals/unix_basics/prompt_runbook.txt`). `max_rounds: 0`: a
  comparison, not a climb. The climb loop can run afterwards by raising
  `max_rounds`.
- Deterministic `fixture` checks score the resulting virtual files, not the
  prose. No `llm` checks, so grading costs zero requests.
- Held-out transfer: train/test split 4/2 (seed 42). The runbook carries only
  general skill guidance, never task answers.
- Scope: harmless offline fixtures only (directory trees, synthetic logs, a toy
  git repo, renames, awk math, sed edits). No remote administration, no
  intrusion/exploit/evasion content, no executable attack examples, no network.

## Tasks

| id | skill | check |
|----|-------|-------|
| tree-build | mkdir/printf, exact file contents | virtual files byte-exact |
| log-summary | grep -c + cut/sort/uniq frequency | exact 2-line stdout |
| git-toy-diff | git diff to patch + checkout revert | patch lines + restored file |
| find-rename | for-loop mv + sorted listing | renamed files + exact list |
| csv-awk | sort/tail/cut max + awk average | exact 2-line stdout |
| sed-transform | anchored sed -i | whole file byte-exact |

## Run it

From the repo root:

```bash
pip install -r requirements.txt
python3 tests/test_unix_fixtures.py               # fixtures solvable, hostile inputs fail closed
python3 -m hillclimb run --config config.unix-plain.json --mock   # plumbing, no API
python3 -m hillclimb run --config config.unix-plain.json   --key-file ~/deepseek.key
python3 -m hillclimb run --config config.unix-runbook.json --key-file ~/deepseek.key
```

Each condition costs 12 generation calls (2 noise runs x 6 items), no grading or
editor calls. Configs default to the OpenRouter id
`deepseek/deepseek-v4.1-flash-1214` (paid; small but needs credits). To use the
DeepSeek API / dsh harness key instead, edit `base_url` to
`https://api.deepseek.com` and `model` to the deployment name the harness uses
for 1214, and pass that key with `--key-file`. The key stays on your machine;
nothing in the eval transmits it anywhere but the configured endpoint. Either
route spends your own API balance - there is no free route.

Compare `run.json` between the two conditions: the runbook counts as helping
only if its test-split score beats the plain condition's test score by more
than the noise gap.

## Status

- 2026-12-16 (v3, safety rework): the host-shell exec path is removed
  outright (legacy configs referencing it are rejected); scoring moved to the
  non-executing restricted fixture runner with bounded untrusted input.
  `tests/test_unix_fixtures.py` passes: all 6 reference solutions score 1.0
  through the engine's code path; 17 hostile/unsupported scripts fail closed;
  oversized scripts and nested-quantifier regexes fail closed; legacy exec
  configs error out; wrong work fails; results deterministic. Mock plumbing
  runs complete for both configs.
- Not yet run against live 1214: no DeepSeek API key on the agent side (the key
  lives in Ash's dsh harness), and no free API route exists (checked OpenRouter
  2026-12-16: every DeepSeek V4.1 Flash variant is paid). Running it spends
  Ash's own DeepSeek/OpenRouter balance - his call, with his key, on his box.
