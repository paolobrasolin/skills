#!/usr/bin/env bash
# Bring main up to date with the skill branches, one commit per change.
#
# A branch holds a skill in a folder with the branch's own name; a branch without
# one is ignored. A skill gets on main if it passes check.sh, and off it if its
# branch is gone.
#
# This commits but doesn't push. It exits 1 if the skill that was just pushed
# is broken, after dealing with all the others.
#
# Needs git, what check.sh needs, and all the branches: git fetch --prune first.
# shellcheck disable=SC2016 # the $names in single quotes are jq's
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

marketplace=.claude-plugin/marketplace.json
repo=${GITHUB_REPOSITORY:-paolobrasolin/skills}
url=https://github.com/$repo.git
pushed=${GITHUB_REF_NAME:-main}
status=0
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# edit MESSAGE JQ_ARGS...: change the marketplace and commit it
edit() {
  local message=$1 updated
  shift
  updated=$(jq "$@" "$marketplace")
  printf '%s\n' "$updated" > "$marketplace"
  git add "$marketplace"
  git commit --quiet -m "$message"
  echo "$message"
}

branches=$(git for-each-ref --format='%(refname:lstrip=3)' refs/remotes/origin | grep -vxE 'HEAD|main' || true)
[[ -n $branches ]] || { echo "No branches but main: is this a partial clone?" >&2; exit 2; }

for name in $branches; do
  tip=$(git rev-parse "origin/$name")
  pin=$(git rev-parse --quiet --verify "HEAD:skills/$name" || true)

  if git cat-file -e "origin/$name:$name/SKILL.md" 2>/dev/null; then
    git archive "origin/$name" "$name" | tar -x -C "$tmp"
  elif [[ -z $pin ]]; then
    echo "::notice::Ignoring $name: no $name/SKILL.md"
    continue
  fi

  if ! flaw=$(.github/check.sh "$tmp/$name"); then
    if [[ -n $pin ]]; then echo "::warning::Leaving $name at ${pin:0:7}: $flaw"; else echo "::warning::Leaving $name out: $flaw"; fi
    [[ $pushed != main && $pushed != "$name" ]] || status=1
    continue
  fi

  if [[ $pin != "$tip" ]]; then
    if [[ -n $pin ]]; then
      message="Bump $name submodule to $(git rev-parse --short=7 "$tip")"
    else
      message="Add $name submodule at $(git rev-parse --short=7 "$tip")"
      git config -f .gitmodules "submodule.$name.path" "skills/$name"
      git config -f .gitmodules "submodule.$name.url" "../${repo#*/}.git"
      git config -f .gitmodules "submodule.$name.branch" "$name"
      git add .gitmodules
      mkdir -p "skills/$name" # or git status calls it deleted
    fi
    git update-index --add --cacheinfo "160000,$tip,skills/$name"
    git commit --quiet -m "$message"
    echo "$message"
  fi

  # The marketplace describes a skill with the first sentence of its description.
  entry=$(yq --front-matter=extract .description "$tmp/$name/SKILL.md" | tr '\n' ' ' | sed -E 's/\.( .*)?$//; s/ +$//' | jq -Rc --arg name "$name" --arg url "$url" \
    '{name: $name, source: {source: "git-subdir", url: $url, path: $name, ref: $name}, description: .}')
  case $(jq --argjson entry "$entry" '[.plugins[] | select(.name == $entry.name)] | if . == [] then "missing" elif .[0] + $entry == .[0] then "current" else "stale" end' "$marketplace") in
    '"missing"') edit "Add $name entry to marketplace" --argjson entry "$entry" '.plugins += [$entry]' ;;
    '"stale"') edit "Update $name entry in marketplace" --argjson entry "$entry" '(.plugins[] | select(.name == $entry.name)) += $entry' ;;
  esac
done

for name in $(git ls-tree HEAD skills/ | awk '$2 == "commit" { sub("skills/", "", $4); print $4 }'); do
  git rev-parse --quiet --verify "origin/$name" >/dev/null && continue
  git config -f .gitmodules --remove-section "submodule.$name"
  if [[ -s .gitmodules ]]; then git add .gitmodules; else git rm --quiet --force .gitmodules; fi
  git update-index --force-remove "skills/$name"
  rmdir "skills/$name" 2>/dev/null || true
  git commit --quiet -m "Remove $name submodule"
  echo "Remove $name submodule"
done

for name in $(jq -r --arg url "$url" '.plugins[] | select(.source.url? == $url) | .name' "$marketplace"); do
  git rev-parse --quiet --verify "origin/$name" >/dev/null && continue
  edit "Remove $name entry from marketplace" --arg name "$name" 'del(.plugins[] | select(.name == $name))'
done

exit "$status"
