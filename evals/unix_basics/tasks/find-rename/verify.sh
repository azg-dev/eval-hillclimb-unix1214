set -e
[ -f files/beta.log.bak ]
[ -f files/gamma.log.bak ]
[ ! -e files/beta.log ]
[ ! -e files/gamma.log ]
[ -f files/alpha.txt ]
[ -f files/delta.txt ]
printf 'beta.log.bak\ngamma.log.bak\n' | diff - renamed.txt
