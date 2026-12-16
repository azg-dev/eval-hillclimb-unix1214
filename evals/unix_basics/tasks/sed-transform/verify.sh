set -e
printf '# service config\nhost = example.internal\nport = 9090\nlog_level = info\n' | diff - app.conf
