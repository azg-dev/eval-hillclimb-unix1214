set -e
cat > app.conf <<'CONF'
# service config
host = 127.0.0.1
port = 8080
log_level = info
CONF
