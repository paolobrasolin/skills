#!/usr/bin/env bash
set -eu
bash "$(dirname "$0")/../../tests/make_fixture.sh" fx > /dev/null
cat > fx/root/index.html <<'EOF'
<!doctype html><html><head><title>Notes and projects</title></head><body><h1>Hi, I'm Sam</h1><p>Here are my projects.</p></body></html>
EOF
