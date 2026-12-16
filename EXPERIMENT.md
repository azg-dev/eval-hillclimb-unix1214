# DeepSeek 1214 Unix runbook experiment

Personal test fork of [azg-dev/eval-hillclimb](https://github.com/azg-dev/eval-hillclimb)
for one question: **does a short Unix runbook (a scaffold around the model, not
weight training) make hosted DeepSeek V4.1 Flash 1214 better at ordinary Unix
tasks?** Approved by Ash on Telegram 2026-12-16 ("It's ok personal fork to test
then cross post #inference main repo").

Idea source: the ICM Architect video Ash linked (folder/markdown scaffolding, no
RL). Weight training is out of scope: the hosted 1214 API exposes no weights.

## Design

- Two conditions, same 6 tasks: **plain** (`evals/unix_basics/prompt_plain.txt`,
  one-line instruction) vs **runbook** (`evals/unix_basics/prompt_runbook.txt`,
  the same instruction plus general Unix recipes). `max_rounds: 0`: this is a
  comparison, not a climb. The climb loop can run afterwards by raising
  `max_rounds`.
- Deterministic scoring, new `exec` check type in `hillclimb/checks.py`: the
  reply's bash script runs in a disposable fixture (mktemp sandbox, scrubbed
  env, 30 s timeout, `HOME` pointed at the sandbox) built by the task's
  `setup.sh`, and the check passes iff the task's `verify.sh` exits 0. Score the
  resulting files, never how convincing the prose sounds. No `llm` checks, so
  grading costs zero requests.
- Held-out transfer: train/test split 4/2 (seed 42). The runbook carries only
  general skill guidance, never task answers, so a test-split gain means the
  scaffold transfers, not that answers leaked.
- Scope: harmless offline fixtures only (directory trees, synthetic logs, a toy
  git repo, renames, awk math, sed edits). No remote administration, no
  intrusion/exploit/evasion content, no network use.

## Tasks

| id | skill | check |
|----|-------|-------|
| tree-build | mkdir/printf, exact file contents | files exist, byte-exact lines |
| log-summary | grep -c + sort/uniq frequency | exact 2-line stdout |
| git-toy-diff | git diff to patch + checkout revert | patch lines + restored file |
| find-rename | for-loop mv + sorted listing | renamed files + exact list |
| csv-awk | awk max + average | exact 2-line stdout |
| sed-transform | anchored sed -i | whole file byte-exact |

## Run it

From the repo root (exec check paths are repo-relative, like the config paths):

```bash
pip install -r requirements.txt
python3 tests/test_unix_exec.py                 # fixtures solvable, failure modes clean
python3 -m hillclimb run --config config.unix-plain.json --mock   # plumbing, no API
python3 -m hillclimb run --config config.unix-plain.json   --key-file ~/deepseek.key
python3 -m hillclimb run --config config.unix-runbook.json --key-file ~/deepseek.key
```

Each condition costs 12 generation calls (2 noise runs x 6 items), no grading or
editor calls. Configs default to the OpenRouter id
`deepseek/deepseek-v4.1-flash-1214` (paid; small but needs credits). To use the
DeepSeek API / dsh harness key instead, edit `base_url` to
`https://api.deepseek.com` and `model` to the deployment name the harness uses
for 1214, and pass that key with `--key-file`.

Compare `run.json` between the two conditions: baseline train/test means and the
noise gaps. The runbook counts as helping only if its test-split score beats the
plain condition's test score by more than the noise gap.

## Status

- 2026-12-16: fixtures + exec checks built; `tests/test_unix_exec.py` passes
  (all 6 reference solutions score 1.0; wrong work, timeout and broken setup all
  fail cleanly); mock plumbing runs complete for both configs. Not yet run
  against live 1214: no DeepSeek API key on the agent side (the key lives in
  Ash's dsh harness), and the OpenRouter route is paid.
