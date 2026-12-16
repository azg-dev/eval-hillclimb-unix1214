"""Self-test for exec checks + ground-truth validation of the unix_basics fixtures.

Every task gets a reference solution run through the same run_deterministic path
the engine uses, so a fixture that cannot be solved (or a broken verify script)
fails here, not during a paid API run. Also covers format/timeout/setup-failure
failure modes. Run from the repo root:  python3 tests/test_unix_exec.py
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from hillclimb.checks import extract_script, run_deterministic  # noqa: E402

EVALSET = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "evals", "unix_basics", "evalset.json")

# Reference solutions: what a correct reply's script looks like per task.
REFERENCE = {
    "tree-build": """
mkdir -p project/src project/tests project/docs
printf 'print("hello")\\n' > project/src/main.py
: > project/src/utils.py
printf 'assert True\\n' > project/tests/test_main.py
printf '# Project\\n' > project/docs/README.md
""",
    "log-summary": """
grep -c ' ERROR ' app.log
awk '$2=="WARN"{sub(/^[^ ]+ [^ ]+ /,""); print}' app.log | sort | uniq -c | sort -rn | head -1 | sed 's/^ *[0-9]* //'
""",
    "git-toy-diff": """
git -C repo diff > repo/change.patch
git -C repo checkout -- notes.txt
""",
    "find-rename": """
for f in files/*.log; do mv "$f" "$f.bak"; done
ls files | grep '\\.log\\.bak$' | sort > renamed.txt
""",
    "csv-awk": """
awk -F, 'NR>1 {if ($2>max) {max=$2; name=$1} sum+=$2; n++} END {print name; printf "%.1f\\n", sum/n}' scores.csv
""",
    "sed-transform": """
sed -i 's/^host = .*/host = example.internal/; s/^port = .*/port = 9090/' app.conf
""",
}


def fenced(script):
    return "```bash\n" + script.strip() + "\n```"


def main():
    items = {i["id"]: i for i in json.load(open(EVALSET))["items"]}
    failures = []

    # 1. every fixture is solvable by its reference solution
    for item_id, script in REFERENCE.items():
        check = items[item_id]["checks"][0]
        ok = run_deterministic(check, fenced(script))
        print(f"reference {item_id}: {'PASS' if ok else 'FAIL'}")
        if not ok:
            failures.append(item_id)

    # 2. wrong work fails (tree-build reply that creates the wrong file)
    bad = "```bash\nprintf 'nope\\n' > wrong.txt\n```"
    if run_deterministic(items["tree-build"]["checks"][0], bad):
        failures.append("negative-control-passed")
        print("negative control: FAIL (wrong work passed)")
    else:
        print("negative control: PASS")

    # 3. unfenced replies are still executed (lenient extraction)
    ok = run_deterministic(items["tree-build"]["checks"][0],
                           REFERENCE["tree-build"].strip())
    print(f"unfenced extraction: {'PASS' if ok else 'FAIL'}")
    if not ok:
        failures.append("unfenced")

    # 4. timeout fails cleanly
    slow = dict(items["tree-build"]["checks"][0]); slow["timeout_s"] = 2
    if run_deterministic(slow, "```bash\nsleep 30\n```"):
        failures.append("timeout-passed")
        print("timeout: FAIL (sleep passed)")
    else:
        print("timeout: PASS")

    # 5. broken setup fails cleanly
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as fh:
        fh.write("exit 1\n")
        broken = fh.name
    bad_setup = dict(items["tree-build"]["checks"][0]); bad_setup["setup"] = broken
    if run_deterministic(bad_setup, fenced(REFERENCE["tree-build"])):
        failures.append("setup-failure-passed")
        print("setup failure: FAIL (passed)")
    else:
        print("setup failure: PASS")
    os.unlink(broken)

    # 6. extract_script basics
    assert extract_script("") == ""
    assert extract_script("```bash\nls\n```") == "ls"
    assert extract_script("plain text") == "plain text"

    if failures:
        print("FAILURES:", failures)
        return 1
    print("all exec-check self-tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
