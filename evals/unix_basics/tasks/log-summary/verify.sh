set -e
printf '5\ndisk slow\n' | diff - answer.out
