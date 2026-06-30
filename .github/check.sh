#!/usr/bin/env bash
# check.sh FOLDER: check the skill in a folder. If something is wrong with it,
# say what and exit 1.
#
# Needs jq, yq (https://github.com/mikefarah/yq) and check-jsonschema.
set -euo pipefail

fail() {
  echo "$1"
  exit 1
}

for tool in jq yq check-jsonschema; do
  command -v "$tool" >/dev/null || fail "$tool is missing"
done
schema=$(dirname "$0")/schemas/claude-code.json

[[ -f $1/SKILL.md ]] || fail "no SKILL.md"
folder=$(basename "$(cd "$1" && pwd)")

frontmatter=$(awk '
  NR == 1 { inside = $0 == "---"; next }
  inside && $0 == "---" { inside = 0; closed = 1 }
  inside
  END { exit !closed }' "$1/SKILL.md" | yq -o=json - 2>/dev/null) || fail "the frontmatter isn't valid YAML between two lines of ---"

[[ $(jq -r .name <<< "$frontmatter" 2>/dev/null) == "$folder" ]] || fail "the name isn't $folder, like the folder"

report=$(check-jsonschema --schemafile "$schema" - <<< "$frontmatter" 2>&1) && exit
report=$(sed -nE 's/^  -::\$\.?(: )?//p' <<< "$report" | paste -sd';' - | sed 's/;/; /g')
fail "${report:-check-jsonschema failed}"
