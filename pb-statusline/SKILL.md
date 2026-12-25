---
name: pb-statusline
description: Install, update, or remove Paolo's Claude Code status line (folder@branch on the left; model · context · burn-rate-colored rate limits on the right). Use when the user asks to install / set up / wire / remove "the statusline" or "paolo's statusline", typically right after enabling this plugin.
argument-hint: "[install | remove]"
compatibility: Claude Code 2.1.153 or later, with bash and jq
---

# pb-statusline installer

This skill ships `statusline.sh` beside this file. Claude Code plugins cannot set the top-level `statusLine` setting themselves (plugin `settings.json` only supports `agent` and `subagentStatusLine`), so this skill wires it into the user's settings by hand — with a command that **looks up the installed version on every run**, so plugin updates propagate to the live status line without reinstalling.

## Install (default action)

1. Work out the command to save. Never save `$CLAUDE_PLUGIN_ROOT` or any other path under `plugins/cache/`: it contains the version, so it breaks on every update.
   - Installed as a plugin, fill in the marketplace's name and the absolute config directory (`${CLAUDE_CONFIG_DIR:-$HOME/.claude}`):

     ```bash
     "$(jq -r '.plugins["pb-statusline@<marketplace>"][0].installPath' '<config dir>/plugins/installed_plugins.json')/statusline.sh"
     ```
   - Installed with `npx skills`, it is the absolute path of the `statusline.sh` beside this file, in double quotes.
2. Preflight: `command -v jq` — if missing, stop and tell the user to install jq first (`brew install jq` or their package manager). Ensure the script is executable (`chmod +x`), then check that `echo '{}' | <command>` prints a line.
3. Merge into the **user-level** settings file at `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json`, creating it if absent and preserving every other key:

   ```json
   {
     "statusLine": {
       "type": "command",
       "command": "<command, escaped for JSON>"
     }
   }
   ```

   If a *different* `statusLine` is already configured, show it to the user and ask before overwriting. One that runs `statusline.sh` from a `pb-statusline` folder is an older install of this skill: just replace it.
4. Confirm to the user: the bar appears on the next render (no restart needed), and future script updates arrive via `claude plugin update pb-statusline` (or marketplace auto-update) with no re-install step.

## Remove

Delete the `statusLine` key from the same settings file — but only if its `command` runs this skill's `statusline.sh`. If it points elsewhere, show it and ask instead of deleting.

## What the script renders

Left-aligned `folder@branch` (worktree name when in one); right-aligned `model effort · ctx%/size · 5h%/countdown · 7d%/countdown`. Percentages are bold green/yellow/red (thresholds 50/80; the context one turns yellow past 200k tokens regardless of window size). The rate-limit countdowns are colored by burn rate — the share of the window the current pace would cover before exhausting quota: plain ≥100%, green ≥80%, yellow ≥60%, red ≥40%, bright magenta below. Rate-limit sections appear only for Claude Pro/Max subscribers; every section degrades gracefully when its data is absent.

Requirements: bash, jq, Claude Code ≥ 2.1.153 (sets `COLUMNS` for full-width alignment; older versions fall back to 120 columns).
