# skills

[Agent Skills](https://agentskills.io), one per orphan branch. `main` holds only what installers need to find them. How that works, and how to change or add a skill, is in [README.md](./README.md).

## Rules

- Never commit skill files to `main`, and don't describe skills in its docs. A skill's docs, and the reasons for its changes, belong on its branch.
- On a skill's branch, the folder named like the branch gets installed and nothing else does. Tests, evals and the workflow that calls `main` go beside it.
- Pushing to a skill's branch releases it, so keep unfinished work on another branch. Never rewrite a skill's branch once pushed: `main` pins its commits by hash.
- Skills follow the [Agent Skills specification](https://agentskills.io/specification), and may add [Claude Code's own fields](https://code.claude.com/docs/en/skills#frontmatter-reference). CI checks both with [`.github/check.sh`](./.github/check.sh). Most agents ignore Claude Code's fields, but claude.ai refuses to upload a skill that has any.
- A skill's branch, folder, submodule, marketplace entry and frontmatter `name` are all the same. It takes a `pb-` prefix only when the bare name is already a command in some agent.
- CI makes the commits on `main` that add, bump, update or remove a skill, with [`.github/sync.sh`](./.github/sync.sh). Don't make them by hand.
- English for docs, commits and code. A skill's prose may be in any language.
