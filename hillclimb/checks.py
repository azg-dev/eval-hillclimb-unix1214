"""Checks: concrete, per-input assertions (fix 1) plus deterministic floors (fix 5).

Check kinds:
  - llm:        graded by the model against the check's assertion text.
  - word_limit: deterministic; reply must stay under max_words.
  - exec:       deterministic; the reply's bash script runs in a disposable
                fixture built by the check's `setup` script, and the check
                passes iff its `verify` script exits 0. Used by the Unix
                fixtures eval: score the resulting files, never the prose.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile


def word_count(text):
    return len(text.split())


def extract_script(reply):
    """First fenced bash/sh block wins; an unfenced reply is treated as the script."""
    fence = re.search(r"```(?:bash|sh|shell)?\s*\n(.*?)```", reply, re.DOTALL)
    if fence and fence.group(1).strip():
        return fence.group(1).strip()
    return reply.strip()


def run_exec(check, reply):
    """Run the reply's script against a fresh fixture; pass iff verify exits 0.

    `setup` and `verify` are paths to bash scripts, resolved against the process
    working directory (run from the repo root, like the config paths). Both run
    inside one mktemp sandbox with a scrubbed environment and a timeout, so the
    model's script never touches the repo or the real home directory. The
    answer's stdout is saved to answer.out in the sandbox for verify scripts.
    Set HILLCLIMB_EXEC_KEEP=1 to keep sandbox dirs for debugging.
    """
    script = extract_script(reply)
    if not script:
        return False
    timeout = int(check.get("timeout_s", 30))
    sandbox = tempfile.mkdtemp(prefix="hillclimb-exec-")
    try:
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
               "HOME": sandbox, "LANG": "C.UTF-8", "TZ": "UTC"}

        def sh(argv):
            return subprocess.run(argv, cwd=sandbox, env=env, timeout=timeout,
                                  stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True)

        if sh(["bash", os.path.abspath(check["setup"])]).returncode != 0:
            return False
        answer_path = os.path.join(sandbox, "answer.sh")
        with open(answer_path, "w", encoding="utf-8") as fh:
            fh.write(script + "\n")
        answer = sh(["bash", answer_path])
        with open(os.path.join(sandbox, "answer.out"), "w", encoding="utf-8") as fh:
            fh.write(answer.stdout or "")
        return sh(["bash", os.path.abspath(check["verify"])]).returncode == 0
    except subprocess.TimeoutExpired:
        return False
    finally:
        if os.environ.get("HILLCLIMB_EXEC_KEEP") != "1":
            shutil.rmtree(sandbox, ignore_errors=True)


def run_deterministic(check, reply):
    if check["type"] == "word_limit":
        return word_count(reply) <= int(check["max_words"])
    if check["type"] == "exec":
        return run_exec(check, reply)
    raise ValueError(f"unknown deterministic check type: {check['type']}")


def _extract_json(text):
    """Pull the first JSON object out of a model response, fence-tolerant."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"no JSON object in grader response: {text[:200]!r}")
    return json.loads(text[start:end + 1])


def build_batch_grade_prompt(items_with_replies):
    """One grader call grades every reply against all of its llm checks.

    items_with_replies: list of dicts {item, reply} where item comes from the
    eval set. Returns the user-message text for the grader call.
    """
    blocks = []
    for entry in items_with_replies:
        item, reply = entry["item"], entry["reply"]
        checks = [c for c in item["checks"] if c["type"] == "llm"]
        check_lines = "\n".join(f'  - id "{c["id"]}": {c["assert"]}' for c in checks)
        blocks.append(
            f'=== ITEM "{item["id"]}" ===\n'
            f'FACTS YOU MAY RELY ON (ground truth):\n{item.get("facts", "(none)")}\n\n'
            f'CUSTOMER MESSAGE:\n{item["question"]}\n\n'
            f'ASSISTANT REPLY UNDER REVIEW:\n{reply}\n\n'
            f'CHECKS (judge each strictly; pass only if unambiguously satisfied):\n{check_lines}')
    return (
        "You are a strict eval grader. For each item below, judge each check as "
        "true (pass) or false (fail) based only on the reply and the ground-truth "
        "facts. A check fails if the reply contradicts the facts, invents details, "
        "or only partially satisfies the assertion.\n\n"
        + "\n\n".join(blocks)
        + '\n\nRespond with ONLY this JSON object, no prose:\n'
          '{"items": [{"id": "<item id>", "results": [{"id": "<check id>", "pass": true}]}]}'
    )


def parse_batch_grade_response(text):
    data = _extract_json(text)
    out = {}
    for item in data.get("items", []):
        out[item["id"]] = {r["id"]: bool(r["pass"]) for r in item.get("results", [])}
    return out
