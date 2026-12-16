"""Unix fixture tasks: deterministic builders and verifiers for the restricted
fixture runner (fixrun.py). No shell anywhere: fixtures are Python-built virtual
filesystems, verifiers are Python predicates over final state and stdout.

Adding a task means adding Python here. Never add a task whose fixture or
verifier invokes a subprocess, touches the network, or reads host paths.
"""

LOG = """2026-12-15T08:01:00Z INFO worker started
2026-12-15T08:01:03Z INFO loading cache
2026-12-15T08:02:11Z WARN disk slow
2026-12-15T08:03:42Z ERROR fetch failed
2026-12-15T08:04:09Z INFO retry scheduled
2026-12-15T08:05:31Z WARN fan noise
2026-12-15T08:06:02Z ERROR fetch failed
2026-12-15T08:07:44Z INFO cache loaded
2026-12-15T08:08:15Z WARN disk slow
2026-12-15T08:09:27Z ERROR write conflict
2026-12-15T08:10:03Z INFO sync complete
2026-12-15T08:11:58Z WARN fan noise
2026-12-15T08:12:36Z ERROR fetch failed
2026-12-15T08:13:20Z INFO heartbeat ok
2026-12-15T08:14:05Z WARN disk slow
2026-12-15T08:15:47Z ERROR quota exceeded
2026-12-15T08:16:22Z INFO worker idle
2026-12-15T08:17:39Z INFO checkpoint saved
"""

GIT_V1 = "line one\nline two\nline three\n"
GIT_V2 = "line one\nline TWO changed\nline three\nline four\n"

CSV = "name,score\nali,72\nbao,91\nchen,84\ndiya,59\n"

CONF_ORIG = "# service config\nhost = 127.0.0.1\nport = 8080\nlog_level = info\n"
CONF_WANT = "# service config\nhost = example.internal\nport = 9090\nlog_level = info\n"


def _empty(fs):
    pass


def _build_log(fs):
    fs.write("app.log", LOG)


def _build_git(fs):
    fs.mkdir("repo")
    fs.write("repo/notes.txt", GIT_V2)
    fs.git["repo"] = {"committed": {"notes.txt": GIT_V1}}


def _build_rename(fs):
    fs.mkdir("files")
    fs.write("files/alpha.txt", "alpha\n")
    fs.write("files/beta.log", "beta\n")
    fs.write("files/gamma.log", "gamma\n")
    fs.write("files/delta.txt", "delta\n")


def _build_csv(fs):
    fs.write("scores.csv", CSV)


def _build_conf(fs):
    fs.write("app.conf", CONF_ORIG)


def _verify_tree(fs, out):
    return (fs.files.get("project/src/main.py") == 'print("hello")\n'
            and fs.files.get("project/src/utils.py") == ""
            and fs.files.get("project/tests/test_main.py") == "assert True\n"
            and fs.files.get("project/docs/README.md") == "# Project\n")


def _verify_log(fs, out):
    return out == "5\ndisk slow\n"


def _verify_git(fs, out):
    patch = fs.files.get("repo/change.patch", "")
    return ("-line two" in patch and "+line TWO changed" in patch
            and "+line four" in patch
            and fs.files.get("repo/notes.txt") == GIT_V1)


def _verify_rename(fs, out):
    return (fs.files.get("files/beta.log.bak") == "beta\n"
            and fs.files.get("files/gamma.log.bak") == "gamma\n"
            and "files/beta.log" not in fs.files
            and "files/gamma.log" not in fs.files
            and fs.files.get("files/alpha.txt") == "alpha\n"
            and fs.files.get("files/delta.txt") == "delta\n"
            and fs.files.get("renamed.txt") == "beta.log.bak\ngamma.log.bak\n")


def _verify_csv(fs, out):
    return out == "bao\n76.5\n"


def _verify_conf(fs, out):
    return fs.files.get("app.conf") == CONF_WANT


TASKS = {
    "tree-build": {"build": _empty, "verify": _verify_tree},
    "log-summary": {"build": _build_log, "verify": _verify_log},
    "git-toy-diff": {"build": _build_git, "verify": _verify_git},
    "find-rename": {"build": _build_rename, "verify": _verify_rename},
    "csv-awk": {"build": _build_csv, "verify": _verify_csv},
    "sed-transform": {"build": _build_conf, "verify": _verify_conf},
}
