set -e
git init -q repo
cd repo
printf 'line one\nline two\nline three\n' > notes.txt
git add notes.txt
git -c user.email=eval@example.invalid -c user.name=Eval commit -qm init
printf 'line one\nline TWO changed\nline three\nline four\n' > notes.txt
