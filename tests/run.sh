#!/usr/bin/env bash
# End-to-end regression test for repo-audit on a synthetic fixture.
# usage: tests/run.sh        (needs git, python3 and node)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
"$HERE/make_fixture.sh" "$T/fx" > /dev/null
python3 -I "$HERE/check_pipeline.py" "$T" "$T/fx/root" "$HERE/../repo-audit/scripts"
