set -e
[ -f project/src/main.py ]
[ -f project/src/utils.py ]
[ -f project/tests/test_main.py ]
[ -f project/docs/README.md ]
grep -qx 'print("hello")' project/src/main.py
[ ! -s project/src/utils.py ]
grep -qx 'assert True' project/tests/test_main.py
grep -qx '# Project' project/docs/README.md
