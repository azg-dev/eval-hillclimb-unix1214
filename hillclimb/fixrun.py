"""Restricted fixture runner: scores a model-produced bash script WITHOUT
executing it. Nothing here ever reaches a real shell, a subprocess, the
network, or any host path.

The script is parsed into simple pipelines; every stage must match one of the
fixed templates below, operating on an in-memory virtual filesystem. Anything
unrecognized fails closed (that script stops and the task verifier scores the
partial state, almost always a fail). This is deliberately conservative: a
semantically fine script outside the supported subset scores 0. That is the
price of never running generated shell on the host - do not "fix" it by adding
a real subprocess.

Supported subset (relative paths only, no `..`, no absolute or home paths):
  cd DIR                          set -e / -euo pipefail (no-op)
  mkdir -p PATH...                printf 'FMT' [> >>] PATH   (escapes: \\n \\t \\\\ %%)
  : > PATH | touch PATH           cat PATH
  mv A B                          ls DIR
  grep [-c] FIXED PATH            (fixed-string match, not regex)
  cut -dC -fN | -fN-              sort [-rn] [-tC -kN]
  uniq [-c]                       head -N | head -n N
  tail -N | tail -n N | tail -n +N
  awk '{print $N}'                awk -F, 'NR>1{sum+=$K;n++} END{printf "%.1f\\n", sum/n}' PATH
  sed 's/RE/REP/' PATH | sed -i 's/RE/REP/; s/RE2/REP2/' PATH | sed 's/RE/REP/' (stdin)
  git [-C REPO] diff              git [-C REPO] checkout -- PATH
  for f in DIR/GLOB; do mv "$f" "$f.SUFFIX"; done
Redirects: > or >> at the end of a pipeline, relative target only.
"""
import difflib
import fnmatch
import re
import shlex

# Bounds on untrusted input and work. The runner never executes anything, but
# it still parses model output, so cap every dimension of that input.
MAX_SCRIPT_BYTES = 64 * 1024      # whole reply script
MAX_STATEMENTS = 200              # pipelines per script
MAX_STAGES = 20                   # stages per pipeline
MAX_FOR_LOOP_ITEMS = 500          # renames per for-loop
MAX_LINES = 10000                 # lines carried between stages / output
MAX_FILE_BYTES = 1024 * 1024      # any virtual file
MAX_REGEX_LEN = 200               # sed pattern/replacement length


class Reject(Exception):
    """Any deviation from the supported subset."""


class FS:
    """In-memory filesystem plus minimal git state. cwd starts at the root."""

    def __init__(self):
        self.files = {}
        self.dirs = {""}
        self.git = {}
        self.cwd = ""

    def _norm(self, path):
        if not path or path.startswith("/") or path.startswith("~"):
            raise Reject(f"absolute/home path rejected: {path!r}")
        if self.cwd and not path.startswith(self.cwd + "/") and path != self.cwd:
            path = self.cwd + "/" + path
        parts = []
        for p in path.split("/"):
            if p in ("", "."):
                continue
            if p == "..":
                raise Reject(f"parent traversal rejected: {path!r}")
            parts.append(p)
        return "/".join(parts)

    def mkdir(self, path):
        n = self._norm(path)
        acc = ""
        for p in n.split("/"):
            acc = acc + "/" + p if acc else p
            self.dirs.add(acc)

    def write(self, path, text, append=False):
        n = self._norm(path)
        parent = n.rsplit("/", 1)[0] if "/" in n else ""
        if parent and parent not in self.dirs:
            raise Reject(f"no such directory for {path!r}")
        if len(text) > MAX_FILE_BYTES:
            raise Reject(f"file too large: {path!r}")
        self.files[n] = (self.files.get(n, "") + text) if append else text

    def read(self, path):
        n = self._norm(path)
        if n not in self.files:
            raise Reject(f"no such file: {path!r}")
        return self.files[n]

    def exists(self, path):
        try:
            return self._norm(path) in self.files
        except Reject:
            return False

    def move(self, a, b):
        na, nb = self._norm(a), self._norm(b)
        if na not in self.files:
            raise Reject(f"no such file: {a!r}")
        parent = nb.rsplit("/", 1)[0] if "/" in nb else ""
        if parent and parent not in self.dirs:
            raise Reject(f"no such directory for {b!r}")
        self.files[nb] = self.files.pop(na)

    def ls(self, path):
        n = self._norm(path)
        if n and n not in self.dirs:
            raise Reject(f"no such directory: {path!r}")
        pref = n + "/" if n else ""
        out = set()
        for coll in (self.dirs, self.files):
            for entry in coll:
                if entry.startswith(pref):
                    rest = entry[len(pref):]
                    if rest and "/" not in rest:
                        out.add(rest)
        return sorted(out)

    def cd(self, path):
        n = self._norm(path)
        if n not in self.dirs:
            raise Reject(f"no such directory: {path!r}")
        self.cwd = n

    def repo_of(self, repo_arg):
        repo = self._norm(repo_arg) if repo_arg else self.cwd
        if repo not in self.git:
            raise Reject(f"not a fixture git repo: {repo_arg or self.cwd!r}")
        return repo


def _printf_fmt(fmt):
    out, i = [], 0
    while i < len(fmt):
        c = fmt[i]
        if c == "\\" and i + 1 < len(fmt):
            nxt = fmt[i + 1]
            if nxt == "n":
                out.append("\n")
            elif nxt == "t":
                out.append("\t")
            elif nxt == "\\":
                out.append("\\")
            else:
                raise Reject(f"unsupported printf escape: \\{nxt}")
            i += 2
        elif c == "%":
            if fmt[i:i + 2] == "%%":
                out.append("%")
                i += 2
            else:
                raise Reject("printf format verbs other than %% are unsupported")
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _fields(line, delim, spec):
    parts = line.split(delim)
    if spec.endswith("-"):
        start = int(spec[:-1])
        return delim.join(parts[start - 1:]) if len(parts) >= start else ""
    idx = int(spec)
    return parts[idx - 1] if len(parts) >= idx else ""


_AWK_AGG = re.compile(
    r'^NR>1\{sum\+=\$(\d+);n\+\+\}\s*END\{printf\s+"%\.1f\\n",\s*sum/n\}$')
_AWK_PRINT = re.compile(r'^\{\s*print\s+\$(\d+)\s*\}$')
_SED_EXPR = re.compile(r'^s/((?:[^/\\]|\\.)*)/((?:[^/\\]|\\.)*)/$')
_FOR_LOOP = re.compile(
    r'for\s+(\w+)\s+in\s+([^\s;]+);\s*do\s+mv\s+"?\$\{?\1\}?"?\s+'
    r'"?\$\{?\1\}?\.([\w.]+)"?;\s*done')
_REDIRECT = re.compile(r'\s*(>>?)\s*([^\s>]+)\s*$')



def _split_unquoted(text, seps):
    """Split on separator characters (and '&&') outside single/double quotes."""
    parts, buf, q, i = [], [], None, 0
    while i < len(text):
        c = text[i]
        if q:
            buf.append(c)
            if c == q:
                q = None
        elif c in ("'", '"'):
            q = c
            buf.append(c)
        elif c == "&" and text.startswith("&&", i) and "&" in seps:
            parts.append("".join(buf))
            buf = []
            i += 2
            continue
        elif c in seps and c != "&":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(c)
        i += 1
    parts.append("".join(buf))
    return parts


def _split_redirect(pipeline):
    """Split a trailing unquoted > / >> redirect off the pipeline."""
    q, last = None, -1
    for i, c in enumerate(pipeline):
        if q:
            if c == q:
                q = None
        elif c in ("'", '"'):
            q = c
        elif c == ">":
            last = i
    if last == -1:
        return pipeline, None, False
    append = last > 0 and pipeline[last - 1] == ">"
    cmd = pipeline[:last - 1 if append else last].rstrip()
    target = pipeline[last + 1:].strip()
    if not target or any(ch.isspace() for ch in target):
        raise Reject(f"bad redirect target in {pipeline!r}")
    return cmd, target, append


def _num_prefix(s):
    m = re.match(r"\s*([+-]?\d+(?:\.\d+)?)", s)
    return float(m.group(1)) if m else 0.0


def _input_lines(fs, stdin_lines, path):
    return fs.read(path).splitlines() if path is not None else stdin_lines

def _run_stage(fs, args, stdin_lines):
    """One pipeline stage. Returns list of output lines (or None for fs mutations)."""
    if not args:
        raise Reject("empty stage")
    cmd, rest = args[0], args[1:]

    if cmd == "mkdir" and rest and rest[0] == "-p" and len(rest) > 1:
        for p in rest[1:]:
            fs.mkdir(p)
        return []
    if cmd == "printf" and len(rest) == 1:
        return _printf_fmt(rest[0]).splitlines()
    if cmd == ":" and not rest:
        return []
    if cmd == "touch" and len(rest) == 1:
        if not fs.exists(rest[0]):
            fs.write(rest[0], "")
        return []
    if cmd == "cat" and len(rest) == 1:
        return fs.read(rest[0]).splitlines()
    if cmd == "mv" and len(rest) == 2:
        fs.move(rest[0], rest[1])
        return []
    if cmd == "ls" and len(rest) == 1:
        return fs.ls(rest[0])
    if cmd == "grep":
        if rest and rest[0] == "-c":
            if len(rest) not in (2, 3):
                raise Reject(f"unsupported grep form: {args}")
            lines = _input_lines(fs, stdin_lines, rest[2] if len(rest) == 3 else None)
            return [str(sum(1 for ln in lines if rest[1] in ln))]
        if len(rest) in (1, 2):
            lines = _input_lines(fs, stdin_lines, rest[1] if len(rest) == 2 else None)
            return [ln for ln in lines if rest[0] in ln]
        raise Reject(f"unsupported grep form: {args}")
    if cmd == "cut":
        m = re.fullmatch(r'-d(.)', rest[0]) if rest else None
        if len(rest) in (2, 3) and m and re.fullmatch(r'-f\d+-?', rest[1]):
            lines = _input_lines(fs, stdin_lines, rest[2] if len(rest) == 3 else None)
            return [_fields(ln, m.group(1), rest[1][2:]) for ln in lines]
        raise Reject(f"unsupported cut form: {args}")
    if cmd == "sort":
        delim, key, numeric, numeric_rev, plain_rev, operand = None, None, False, False, False, None
        toks = list(rest)
        while toks:
            t = toks.pop(0)
            if t == "-rn":
                numeric_rev = True
            elif t == "-n":
                numeric = True
            elif t == "-r":
                plain_rev = True
            elif t.startswith("-t"):
                delim = t[2:] if len(t) > 2 else toks.pop(0)
            elif t.startswith("-k"):
                key = t[2:] if len(t) > 2 else toks.pop(0)
            elif t.startswith("-"):
                raise Reject(f"unsupported sort flag: {t}")
            elif operand is None:
                operand = t
            else:
                raise Reject(f"unsupported sort form: {args}")
        lines = list(_input_lines(fs, stdin_lines, operand))
        def sortkey(ln):
            v = ln
            if delim and key:
                v = _fields(ln, delim, key)
            return _num_prefix(v) if (numeric or numeric_rev) else v
        lines.sort(key=sortkey, reverse=(numeric_rev or plain_rev))
        return lines
    if cmd == "uniq":
        operand = rest[1] if len(rest) == 2 and rest[0] == "-c" else (rest[0] if len(rest) == 1 and rest[0] != "-c" else None)
        out, prev, count = [], None, 0
        for ln in _input_lines(fs, stdin_lines, operand):
            if ln == prev:
                count += 1
            else:
                if prev is not None:
                    out.append((prev, count))
                prev, count = ln, 1
        if prev is not None:
            out.append((prev, count))
        if rest and rest[0] == "-c":
            return ["%7d %s" % (c, ln) for ln, c in out]
        return [ln for ln, _ in out]
    if cmd in ("head", "tail") and rest:
        n = None
        plus = False
        operand = None
        toks = list(rest)
        if toks and re.fullmatch(r'-\d+', toks[0]):
            n = int(toks.pop(0)[1:])
        elif len(toks) >= 2 and toks[0] == "-n" and re.fullmatch(r'\+?\d+', toks[1]):
            plus = toks[1].startswith("+")
            n = int(toks[1].lstrip("+"))
            toks = toks[2:]
        if len(toks) == 1:
            operand = toks[0]
        elif toks:
            raise Reject(f"unsupported {cmd} form: {args}")
        if n is None:
            raise Reject(f"unsupported {cmd} form: {args}")
        lines = _input_lines(fs, stdin_lines, operand)
        if cmd == "head":
            return lines[:n]
        return lines[n - 1:] if plus else lines[-n:]
    if cmd == "awk":
        m = _AWK_PRINT.fullmatch(rest[0]) if len(rest) in (1, 2) else None
        if m:
            k = int(m.group(1))
            lines = _input_lines(fs, stdin_lines, rest[1] if len(rest) == 2 else None)
            return [(ln.split()[k - 1] if len(ln.split()) >= k else "")
                    for ln in lines]
        if len(rest) == 3 and re.fullmatch(r'-F.', rest[0]):
            m = _AWK_AGG.fullmatch(rest[1])
            if m:
                delim, k = rest[0][2], int(m.group(1))
                vals = []
                for ln in fs.read(rest[2]).splitlines()[1:]:
                    vals.append(float(_fields(ln, delim, str(k))))
                if not vals:
                    raise Reject("awk aggregation over zero rows")
                return ["%.1f" % (sum(vals) / len(vals))]
        raise Reject(f"unsupported awk form: {args}")
    if cmd == "sed" and rest:
        inplace, prog, target = False, None, None
        if rest[0] == "-i" and len(rest) == 3:
            inplace, prog, target = True, rest[1], rest[2]
        elif len(rest) == 2:
            prog, target = rest
        elif len(rest) == 1:
            prog = rest[0]
        if prog is None:
            raise Reject(f"unsupported sed form: {args}")
        exprs = []
        for e in prog.split(";"):
            m = _SED_EXPR.fullmatch(e.strip())
            if not m:
                raise Reject(f"unsupported sed expression: {e!r}")
            pat, rep = m.group(1), m.group(2)
            if len(pat) > MAX_REGEX_LEN or len(rep) > MAX_REGEX_LEN:
                raise Reject("sed expression too long")
            if re.search(r'[+*]\??\)[+*?]|[+*]{2}', pat):
                raise Reject("nested-quantifier sed pattern rejected")
            try:
                exprs.append((re.compile(pat), rep))
            except re.error as err:
                raise Reject(f"bad sed pattern: {err}")
        def apply(lines):
            out = []
            for ln in lines:
                for rx, rep in exprs:
                    ln = rx.sub(rep, ln, count=1)
                out.append(ln)
            return out
        if inplace:
            fs.write(target, "\n".join(apply(fs.read(target).splitlines())) + "\n")
            return []
        if target:
            return apply(fs.read(target).splitlines())
        return apply(stdin_lines)
    if cmd == "git":
        repo_arg, sub = None, rest
        if len(rest) >= 2 and rest[0] == "-C":
            repo_arg, sub = rest[1], rest[2:]
        repo = fs.repo_of(repo_arg)
        if sub == ["diff"]:
            committed = fs.git[repo]["committed"]
            out = []
            for path, old in committed.items():
                new = fs.files.get(repo + "/" + path, "")
                if new != old:
                    out.extend(difflib.unified_diff(
                        old.splitlines(True), new.splitlines(True),
                        fromfile="a/" + path, tofile="b/" + path))
            return "".join(out).splitlines()
        if len(sub) == 3 and sub[0] == "checkout" and sub[1] == "--":
            committed = fs.git[repo]["committed"]
            if sub[2] not in committed:
                raise Reject(f"path not committed: {sub[2]!r}")
            fs.write(repo + "/" + sub[2], committed[sub[2]])
            return []
        raise Reject(f"unsupported git form: {args}")
    raise Reject(f"unsupported command: {cmd!r}")


def _for_loops(fs, script):
    """Apply supported for-loop renames; return the script with loops removed."""
    def apply(m):
        _, glob, suffix = m.group(1), m.group(2), m.group(3)
        if "*" not in glob:
            raise Reject(f"unsupported for-loop glob: {glob!r}")
        d, pat = glob.rsplit("/", 1) if "/" in glob else ("", glob)
        names = [n for n in fs.ls(d if d else ".")
                 if fnmatch.fnmatchcase(n, pat)]
        if len(names) > MAX_FOR_LOOP_ITEMS:
            raise Reject(f"for-loop over {len(names)} items rejected")
        for name in names:
            src_path = d + "/" + name if d else name
            fs.move(src_path, src_path + "." + suffix)
        return " "
    return _FOR_LOOP.sub(apply, script)


def run_script(fs, script):
    """Interpret the script against fs; returns captured stdout text.

    A rejected statement kills only its own pipeline (fail closed); the next
    statement still runs, like a shell without set -e. Whatever state and
    output exist at the end are what the task verifier scores.
    """
    out_lines = []
    if len(script.encode("utf-8", "replace")) > MAX_SCRIPT_BYTES:
        return ""
    try:
        body = _for_loops(fs, script)
    except Reject:
        body = script
    for raw_pipeline in _split_unquoted(body, ";&\n")[:MAX_STATEMENTS]:
        pipeline = raw_pipeline.strip()
        if not pipeline or pipeline.startswith("#"):
            continue
        if re.fullmatch(r'set\s+-[euxo\s]*(?:pipefail)?', pipeline):
            continue
        try:
            pipeline, target, append = _split_redirect(pipeline)
            stdin_lines = []
            for stage in _split_unquoted(pipeline, "|")[:MAX_STAGES]:
                stage = stage.strip()
                if not stage:
                    raise Reject("empty pipeline stage")
                args = shlex.split(stage, posix=True)
                if not args:
                    raise Reject("empty pipeline stage")
                if args[0] == "cd" and len(args) == 2:
                    fs.cd(args[1])
                    stdin_lines = []
                    continue
                stdin_lines = _run_stage(fs, args, stdin_lines)
                if len(stdin_lines) > MAX_LINES:
                    raise Reject("pipeline output too large")
            if target is not None:
                fs.write(target, "".join(ln + "\n" for ln in stdin_lines),
                         append=append)
            else:
                out_lines.extend(stdin_lines)
        except (Reject, ValueError, re.error):
            continue
        if len(out_lines) > MAX_LINES:
            break
    return "".join(ln + "\n" for ln in out_lines[:MAX_LINES])
