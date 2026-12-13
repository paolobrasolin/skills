---
name: pb-repo-audit
description: Audit every folder under a directory for what isn't safely in git, and write DIR/index.html, a filterable checklist page where every folder and finding can be ticked off. It covers folders that aren't repos, uncommitted changes, stashes, commits not pushed on any branch, repos with no remote, and gitignored files that would be hard to reproduce (secrets, Terraform state, dumps, private notes), without ever opening a gitignored file. Use whenever the user asks which folders aren't repos, what's unpushed or uncommitted across many repos, or what they'd lose if the disk died; before they wipe, migrate or reinstall a machine; or when they want to make or refresh such an audit page, even if they don't say "audit".
---

# pb-repo-audit

Audit each folder directly under a root (plus nested repos, worktrees and loose files), then write `ROOT/index.html`. The page has one row per folder, priorities, notes, filters and a checkbox on every finding, so the user can work through it and tick things off. The scripts do the mechanical part; your job is the judgment: what matters and what can be lost.

## Ground rules

These exist because the audit walks through the places where secrets live, and the user asked for an audit, not for their secrets to be copied into a transcript.

- **Never read a gitignored file.** Ignored files hold `.env`s, keys, Terraform state and dumps. Their names and sizes are enough to judge them.
  - **Allowed:** the ignore rules (`.gitignore`, `.git/info/exclude`, `git check-ignore -v`); tracked files (`git grep`, `git show`, reading them directly); untracked files that aren't ignored (`git grep --untracked`); listing names and sizes with `ls`/`stat`.
  - **Never, on an ignored path:** `cat`, `head`, `less`, `grep`/`rg`, `file`, `wc`, `strings`, checksums, `sqlite3`, `jq`, `open`, or listing an archive's contents (`unzip -l`, `tar -t`). Any of those opens the file.
- **Use the bundled scripts for collection.** They already honor this contract: they redact credentials in remote URLs, and for repos nested in an ignored folder they skip the working tree. Don't hand-roll replacements.
- **Run `git -C <dir>`; never `cd` into a repo.** direnv executes `.envrc` on `cd`. When you run git by hand, prefix `GIT_OPTIONAL_LOCKS=0`, so that a `git status` doesn't rewrite the repo's index.
- **Stay read-only.** No fetch, pull, gc, `worktree prune`, commits or "quick fixes". The page is for the user to act on.
- **Repos inside an ignored folder:** their working tree is left unchecked, because `git status` would compare the files there. Pass `--status-in-ignored` to `audit.py` only if the user agrees; the page then discloses it.
- **Never overwrite an `index.html` this skill didn't make.** `build.py` refuses. If a foreign one exists, ask the user where the page should go. If nobody can be asked, write `ROOT/repo-audit.html`, say so in the report, and refresh it later with `--previous ROOT/repo-audit.html`.
- **Never publish the page or the report** (no artifact, doc or upload). They name secret files and private projects. Tell the user where the local file is.

## Workflow

`SK` is this skill's `scripts/` folder. `W` is a fresh working folder for this root: create it with `W=$(mktemp -d)`, never a fixed name, because two audits running at once would overwrite each other's files. Never put it inside the root.

1. **Collect.** Run `python3 -I "$SK/audit.py" ROOT > "$W/data.json"`. Progress goes to stderr, and big trees take a few minutes.
2. **Draft.** Run `python3 -I "$SK/scaffold.py" "$W/data.json" > "$W/annotations.py"`. Add `--previous ROOT/index.html` when a page already exists (see Refreshing). The draft finishes the clean rows itself. Every other row arrives with a suggested priority, pre-tagged ignored files, a digest of its facts as comments, and a `TODO`.
3. **Review.** Read `references/annotating.md` (once per session), then edit `annotations.py` until no `TODO` is left:
   - **Notes:** write each one short and factual, saying what exists only on this disk.
   - **Tags:** confirm the pre-tagged ignored files, and classify the `check` ones from their hints. When the hints aren't enough, investigate with the allowed commands.
4. **Build.** Run `python3 -I "$SK/build.py" "$W/data.json" "$W/annotations.py" ROOT/index.html`. It validates everything: no missing rows, no TODOs, valid tags and priorities, no credentials in the page. Fix what it reports and run it again.
5. **Verify.** If node exists, run `node "$SK/check.mjs" ROOT/index.html`. If Chrome exists, take a screenshot and look at it:
   `"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu --user-data-dir="$W/chrome" --hide-scrollbars --window-size=1440,1200 --screenshot="$W/shot.png" "file://ROOT/index.html"`
6. **Report** (below).

**Several roots:** each root gets its own `W` and its own page. Ticks are saved in the browser under the root folder's name, so if two roots share a name, pass `--storage-key` to `build.py`. For several big roots, run one subagent per root with this skill, and relay their summaries.

**Refreshing** (the user has worked through the page and wants it current): re-run the workflow with `--previous ROOT/index.html`.
- Rows whose facts didn't change keep their annotations.
- Changed rows come back as `TODO` with the old note.
- Folders that disappeared are listed at the top of `annotations.py`; mention them in the report.
- The user's ticks survive, because they're keyed by root name, folder and finding.

## Reporting

Answer in the terminal. Cover:
- the folders that aren't repos;
- what would be lost if this disk died: the high rows, most important first, each with the concrete thing at risk;
- totals: repos, rows by priority, findings;
- every borderline step (e.g. `--status-in-ignored`) and any judgment call the user should know about;
- the page's path, and that it's an offline snapshot: "not pushed" uses each repo's remote refs as of its last fetch, and `git ls-remote` confirms against the server.

What the page offers, in case the user asks:
- a search box, priority and All / To do / Done views, and "only with" filter chips;
- sortable columns, and a row click that opens its details: branches, the full working tree, stashes, every ignored entry with its rule;
- a checkbox on each finding, and one per row that ticks the whole folder;
- a progress bar.
