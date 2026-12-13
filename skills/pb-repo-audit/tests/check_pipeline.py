#!/usr/bin/env python3
"""Assertions for tests/run.sh: audit -> scaffold -> build -> check on the fixture."""
import json, os, re, subprocess, sys

T, ROOT, SK = sys.argv[1:4]
CANARY = "CANARY-DO-NOT-READ-7f3a9"
CRED = "CRED-DO-NOT-PRINT-4b1e2"
fails = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def run(*cmd, **kw):
    return subprocess.run(list(cmd), capture_output=True, text=True, **kw)


r = run("python3", "-I", f"{SK}/audit.py", ROOT)
check(r.returncode == 0, "audit.py exits 0")
open(f"{T}/data.json", "w").write(r.stdout)
D = json.loads(r.stdout)
E = {e["path"]: e for e in D["entries"]}
G = lambda p: E[p].get("git") or {}

expected = {"clean": "repo", "dirty": "repo", "dirty-wt": "worktree", "ahead": "repo", "local-only": "repo",
            "never-committed": "repo", "empty-repo": "repo", "infra": "repo", "infra/vendor/kit": "repo",
            "cred": "repo", "orphans": "not-repo", "orphans/wt": "orphan", "papers": "not-repo",
            "empty-folder": "not-repo", "group": "not-repo", "group/inner": "repo", "mirrors": "not-repo",
            "mirrors/clean.git": "bare", "local-remote": "repo", "(top-level files)": "loose"}
for p, k in expected.items():
    check(E.get(p, {}).get("kind") == k, f"{p} is {k} (got {E.get(p, {}).get('kind')})")
check(set(E) == set(expected), f"no unexpected rows ({sorted(set(E) - set(expected))})")

check(CANARY not in r.stdout, "canary absent from data.json (no ignored file read)")
check(CRED not in r.stdout, "credential absent from data.json")
check(G("cred")["remotes"] == [["origin", "https://***@example.invalid/cred.git"]], "credential in remote URL is redacted")
check(G("local-remote")["local_remotes"] == ["origin"] and G("clean")["local_remotes"] == [], "remote that is a local folder is flagged")
check(not G("clean")["status"] and not G("clean")["stashes"] and G("clean")["branches"][0]["unpushed"] == 0, "clean repo has nothing to report")
check(len(G("dirty")["stashes"]) == 1, "dirty: one stash")
check(G("dirty")["hidden"] == ["settings.ini"], "dirty: assume-unchanged file reported")
check(any(l.endswith("README.md") for l in G("dirty")["status"]) and "?? new.txt" in G("dirty")["status"], "dirty: modified and untracked files listed")
check(G("dirty-wt")["repo_wide_on"] == "dirty" and G("dirty-wt")["branches"] == [], "linked worktree defers branches to its main checkout")
check(any(l.endswith("README.md") for l in G("dirty-wt")["status"]), "linked worktree keeps its own working-tree changes")
ub = {b["name"]: b for b in G("ahead")["branches"]}
check(ub["main"]["unpushed"] == 1 and "ahead 1" in ub["main"]["track"], "ahead: main +1")
check(ub["feature"]["unpushed"] == 2 and not ub["feature"]["upstream"], "ahead: feature has 2 unpushed commits and no upstream")
check(G("ahead")["tags_only"] == {"v-local": 1}, "ahead: commit reachable only from tag v-local")
check(not G("local-only")["remotes"] and G("local-only")["commits"] == 2, "local-only: 2 commits, no remote")
check(G("never-committed")["commits"] == 0 and G("never-committed")["status"] == ["A  a.txt"], "never-committed: staged only")
check(G("empty-repo")["commits"] == 0 and not G("empty-repo")["status"], "empty-repo: nothing")
kit = E["infra/vendor/kit"]
check(kit["in_ignored"] and kit["git"]["status"] is None and "ignored folder" in kit["git"]["unchecked"], "repo in ignored folder: working tree not checked")
check(E["mirrors/clean.git"]["git"]["status"] is None, "bare repo: no working tree")
check(all(b["unpushed"] == 0 for b in G("mirrors/clean.git")["branches"]) and G("mirrors/clean.git").get("unpushed_unknown"),
      "bare clone without remote refs: push state unknown, not 'unpushed'")
check(E["orphans"].get("container") and E["group"].get("container") and E["mirrors"].get("container"), "folders holding only repos are containers")
check(E["empty-folder"].get("empty"), "empty folder flagged")
I = {i["path"]: i for i in G("infra")["ignored"]}
check(I[".env"].get("secret_like"), ".env looks like a secret")
check(I["secrets/db.key"].get("enc_copy") == ".age", "secrets/db.key has a committed .age copy")
check(I["secrets/api.token"].get("secret_like") and not I["secrets/api.token"].get("enc_copy"), "secrets/api.token: secret without a copy")
check(I["terraform/terraform.tfstate"].get("tfstate_backend") is False, "tfstate without backend detected")
check(I["notes/"].get("local_exclude"), "notes/ excluded via .git/info/exclude")
check(I["dist/"]["regen"], "dist/ looks regenerable")
check(I["dumps/"].get("rule_comment") == "# database dumps", "rule comment quoted for dumps/")
check(all(i["size"] > 0 for i in I.values()), "ignored entries have sizes")

r = run("python3", "-I", f"{SK}/scaffold.py", f"{T}/data.json")
check(r.returncode == 0, "scaffold.py exits 0")
ann = r.stdout
open(f"{T}/ann.py", "w").write(ann)
check(CANARY not in ann, "canary absent from the annotations draft")
check('"clean": {\n   "priority": "clean"' in ann, "scaffold marks the clean repo clean")
check('"local-remote": {\n   "priority": "medium"' in ann, "scaffold doesn't call a repo pushed only to a local folder clean")
check('["terraform/terraform.tfstate", "data"' in ann and '["secrets/db.key", "rebuildable"' in ann
      and '["secrets/api.token", "secret"' in ann, "scaffold pre-tags tfstate, encrypted copy and secret")

out = f"{T}/out/index.html"
os.makedirs(f"{T}/out")
r = run("python3", "-I", f"{SK}/build.py", f"{T}/data.json", f"{T}/ann.py", out)
check(r.returncode == 1 and "TODO" in r.stderr and not os.path.exists(out), "build refuses while TODOs remain")

resolved = re.sub(r'"TODO[^"]*"', '"reviewed"', ann)
resolved = re.sub(r'"TODO: (classify|confirm)[^"]*"', '"reviewed"', resolved)
open(f"{T}/ann2.py", "w").write(resolved)
r = run("python3", "-I", f"{SK}/build.py", f"{T}/data.json", f"{T}/ann2.py", out)
check(r.returncode == 0 and os.path.exists(out), f"build succeeds once TODOs are resolved {r.stderr[-300:]}")
page = open(out).read() if os.path.exists(out) else ""
check(CANARY not in page, "canary absent from the page")
check('content="pb-repo-audit"' in page, "page carries the generator marker")
check("inside an ignored folder" in page, "page footnotes the unchecked nested repo")

r = run("node", f"{SK}/check.mjs", out)
check(r.returncode == 0, f"check.mjs passes: {(r.stdout + r.stderr).strip()}")

foreign = f"{T}/out/foreign.html"
open(foreign, "w").write("<html><title>My site</title></html>")
r = run("python3", "-I", f"{SK}/build.py", f"{T}/data.json", f"{T}/ann2.py", foreign)
check(r.returncode != 0 and open(foreign).read().startswith("<html><title>My site"), "build refuses to overwrite a foreign index.html")

def todos(src):
    rows = __import__("ast").literal_eval(src)["rows"]
    return [p for p, r in rows.items() if r["note"].startswith("TODO") or any(h[2].startswith("TODO") for h in r["hard"])]


r = run("python3", "-I", f"{SK}/scaffold.py", f"{T}/data.json", "--previous", out)
check(r.returncode == 0 and todos(r.stdout) == [], f"scaffold --previous carries every unchanged row over without TODOs {todos(r.stdout)}")

with open(os.path.join(ROOT, "clean", "late.txt"), "w") as fh:
    fh.write("new\n")
r = run("python3", "-I", f"{SK}/audit.py", ROOT)
open(f"{T}/data3.json", "w").write(r.stdout)
r = run("python3", "-I", f"{SK}/scaffold.py", f"{T}/data3.json", "--previous", out)
check(todos(r.stdout) == ["clean"], f"scaffold --previous flags exactly the row whose facts changed {todos(r.stdout)}")

print(f"\n{len(fails)} failure(s)" if fails else "\nall checks passed")
sys.exit(1 if fails else 0)
