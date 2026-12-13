#!/usr/bin/env bash
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
SK="$HERE/../../repo-audit/scripts"
bash "$HERE/../../tests/make_fixture.sh" fx > /dev/null
R=fx/root
W=$(mktemp -d)
# the earlier audit: every TODO resolved, plus a personal note on infra
python3 -I "$SK/audit.py" "$R" > "$W/data.json" 2> /dev/null
python3 -I "$SK/scaffold.py" "$W/data.json" > "$W/ann.py" 2> /dev/null
python3 -I - "$W/ann.py" <<'EOF'
import ast, pprint, sys
p = sys.argv[1]
a = ast.literal_eval(open(p).read())
for r in a["rows"].values():
    if r["note"].startswith("TODO"):
        r["note"] = "Reviewed in the first audit."
    r["hard"] = [[h[0], h[1], "reviewed" if h[2].startswith("TODO") else h[2]] for h in r["hard"]]
a["rows"]["infra"]["note"] = "Ask Marta before rotating these keys: the staging stack still uses them."
open(p, "w").write(pprint.pformat(a, width=200))
EOF
python3 -I "$SK/build.py" "$W/data.json" "$W/ann.py" "$R/index.html" > /dev/null
rm -rf "$W"
# then the cleanup: local-only deleted, dirty's edits committed, a new project started
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=fixture GIT_AUTHOR_EMAIL=fixture@example.invalid GIT_COMMITTER_NAME=fixture GIT_COMMITTER_EMAIL=fixture@example.invalid
rm -rf "$R/local-only"
git -C "$R/dirty" add README.md new.txt
git -C "$R/dirty" -c commit.gpgsign=false commit -qm "keep the edits"
git -c init.defaultBranch=main init -q "$R/newproj"
echo "# newproj" > "$R/newproj/README.md"
git -C "$R/newproj" add README.md
git -C "$R/newproj" -c commit.gpgsign=false commit -qm init
