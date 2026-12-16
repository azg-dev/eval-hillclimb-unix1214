set -e
cd repo
grep -q '^-line two$' change.patch
grep -q '^+line TWO changed$' change.patch
grep -q '^+line four$' change.patch
printf 'line one\nline two\nline three\n' | diff - notes.txt
