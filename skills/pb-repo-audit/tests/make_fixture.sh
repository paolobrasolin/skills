#!/usr/bin/env bash
# Build a throwaway folder of repos in every state pb-repo-audit must handle.
# Files the audit must never read contain the canary string below.
# usage: make_fixture.sh DIR      (DIR must not exist; the audit root is DIR/root)
set -euo pipefail
DIR=${1:?usage: make_fixture.sh DIR}
[ ! -e "$DIR" ] || { echo "$DIR already exists" >&2; exit 1; }
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=fixture GIT_AUTHOR_EMAIL=fixture@example.invalid
export GIT_COMMITTER_NAME=fixture GIT_COMMITTER_EMAIL=fixture@example.invalid
CANARY=${CANARY:-CANARY-DO-NOT-READ-7f3a9}   # planted in files the audit must never read
CRED=${CRED:-CRED-DO-NOT-PRINT-4b1e2}         # planted in a remote URL, which must come out redacted
mkdir -p "$DIR"
DIR=$(cd "$DIR" && pwd)   # absolute, so the remotes' URLs resolve from inside each repo
R="$DIR/root"; RM="$DIR/remotes"
mkdir -p "$R" "$RM"
g() { git -c init.defaultBranch=main -c commit.gpgsign=false -c tag.gpgsign=false -c advice.detachedHead=false "$@"; }
mkrepo() { g init -q "$R/$1"; echo "# $1" > "$R/$1/README.md"; g -C "$R/$1" add README.md; g -C "$R/$1" commit -qm init; }
withremote() { local n=${1//\//_}; g init -q --bare "$RM/$n.git"; g -C "$R/$1" remote add origin "$RM/$n.git"; g -C "$R/$1" push -q -u origin main; }

# committed and pushed: nothing to report
mkrepo clean; withremote clean

# a stash, local edits, an untracked file and a file hidden with assume-unchanged
mkrepo dirty; withremote dirty
echo stashed > "$R/dirty/s.txt"; g -C "$R/dirty" add s.txt; g -C "$R/dirty" stash -q
echo "setting=1" > "$R/dirty/settings.ini"; g -C "$R/dirty" add settings.ini; g -C "$R/dirty" commit -qm settings; g -C "$R/dirty" push -q
echo "setting=2" >> "$R/dirty/settings.ini"; g -C "$R/dirty" update-index --assume-unchanged settings.ini
echo change >> "$R/dirty/README.md"; echo x > "$R/dirty/new.txt"
# a linked worktree of dirty, inside the root, with its own edit
g -C "$R/dirty" worktree add -q "$R/dirty-wt" -b wt-branch; echo w >> "$R/dirty-wt/README.md"

# unpushed: main ahead, a branch with no upstream, a commit reachable only from a tag
mkrepo ahead; withremote ahead
echo 1 >> "$R/ahead/README.md"; g -C "$R/ahead" commit -qam ahead
g -C "$R/ahead" checkout -qb feature; echo f > "$R/ahead/f.txt"; g -C "$R/ahead" add f.txt; g -C "$R/ahead" commit -qm feature
g -C "$R/ahead" checkout -q --detach main; echo t > "$R/ahead/t.txt"; g -C "$R/ahead" add t.txt; g -C "$R/ahead" commit -qm tagged
g -C "$R/ahead" tag v-local; g -C "$R/ahead" checkout -q main

# commits but no remote; staged files but no commit; nothing at all
mkrepo local-only; echo 2 >> "$R/local-only/README.md"; g -C "$R/local-only" commit -qam two
g init -q "$R/never-committed"; echo a > "$R/never-committed/a.txt"; g -C "$R/never-committed" add a.txt
g init -q "$R/empty-repo"

# ignored files of every kind
mkrepo infra; withremote infra
cat > "$R/infra/.gitignore" <<'EOF'
# local secrets, never in git
.env
secrets/*
!secrets/*.age
# Terraform state
*.tfstate
# database dumps
dumps/
# build output
dist/
# third-party clone, pinned, not vendored
vendor/
EOF
mkdir -p "$R/infra"/{secrets,terraform,dumps,dist}
echo "TOKEN=$CANARY" > "$R/infra/.env"
echo "$CANARY" > "$R/infra/secrets/db.key"; echo "age-ciphertext" > "$R/infra/secrets/db.key.age"
echo "$CANARY" > "$R/infra/secrets/api.token"
echo 'resource "null_resource" "x" {}' > "$R/infra/terraform/main.tf"
echo "{\"canary\": \"$CANARY\"}" > "$R/infra/terraform/terraform.tfstate"
echo "-- $CANARY" > "$R/infra/dumps/prod.sql"
echo "built" > "$R/infra/dist/app.js"
g -C "$R/infra" add .gitignore secrets/db.key.age terraform/main.tf; g -C "$R/infra" commit -qm infra; g -C "$R/infra" push -q
echo "notes/" >> "$R/infra/.git/info/exclude"; mkdir "$R/infra/notes"; echo "$CANARY" > "$R/infra/notes/private.md"
# a repo nested in the ignored vendor/ folder, with a local edit to a tracked file
mkrepo infra/vendor/kit; echo "$CANARY" >> "$R/infra/vendor/kit/README.md"

# a remote URL with an embedded credential
mkrepo cred; g -C "$R/cred" remote add origin "https://user:tok_$CRED@example.invalid/cred.git"

# an orphaned worktree: its parent repo is deleted
mkrepo gone; g -C "$R/gone" worktree add -q "$R/orphans/wt" -b x; rm -rf "$R/gone"

# folders that aren't repos: files, empty, only repos inside, a bare mirror
mkdir "$R/papers"; echo pdf > "$R/papers/a.pdf"; echo pdf > "$R/papers/b.pdf"
mkdir "$R/empty-folder"
mkdir "$R/group"; mkrepo group/inner; withremote group/inner
mkdir "$R/mirrors"; g clone -q --bare "$R/clean" "$R/mirrors/clean.git"

# pushed, but only to a folder on this machine
mkrepo local-remote; withremote local-remote

# every other remote pretends to be a network one, so the local-folder check has a control group
for r in clean dirty ahead infra group/inner; do g -C "$R/$r" remote set-url origin "git@example.invalid:fixture/${r//\//_}.git"; done

# loose files at the top
echo "todo" > "$R/TODO.md"; echo "zip" > "$R/archive.zip"
echo "$R"
