# skills

[Agent Skills](https://agentskills.io) by [@paolobrasolin](https://github.com/paolobrasolin), one per branch.

Each branch holds one skill and its history. The skill is in a folder named like the branch, and only that gets installed; anything beside it, like tests, stays behind. `main` has no skills, only what installers need to find them. The folders in [`skills/`](./skills) link to the branches.

## Install

With [`npx skills`](https://github.com/vercel-labs/skills):

```bash
npx skills add paolobrasolin/skills          # choose from all of them
npx skills add paolobrasolin/skills#<name>   # just one
```

With Claude Code's plugin marketplace:

```bash
claude plugin marketplace add paolobrasolin/skills
claude plugin install <name>@paolobrasolin
```

## How it works

| Installer | Finds skills through | Installs |
|---|---|---|
| `npx skills add …/skills` | the submodules in `skills/` | the commit pinned on `main` |
| `npx skills add …/skills#<name>` | the branch | its latest commit |
| Claude Code | `.claude-plugin/marketplace.json` | the latest commit of the branch |

There are no version numbers: pushing to a skill's branch releases it.

## Change a skill

```bash
git submodule update --init skills/<name>
cd skills/<name>
git switch <name> && git pull
# edit, commit and push: that's the release
```

CI then updates `main`.

## Add a skill

Push a new branch with the skill in a folder of the same name, and a copy of the workflow that tells `main` about pushes:

```bash
git worktree add --orphan -b <name> ../<name>
cd ../<name>
git checkout origin/<another> -- .github
mkdir <name>
# write <name>/SKILL.md and commit
git push -u origin <name>
```

CI adds its submodule and its marketplace entry to `main`. The entry is described by the first sentence of the skill's `description`, and follows it when it changes.

The skill must follow the [specification](https://agentskills.io/specification), or CI leaves it out and says why. To find out before pushing, run `.github/check.sh` from `main` on its folder.

CI ignores a branch without a folder of the same name, so unfinished work can go on one like `<name>-wip`.

## Remove a skill

Delete its branch. CI removes the rest.
