#!/usr/bin/env python3
"""Read-only audit of every folder under ROOT. Writes JSON to stdout, progress to stderr.

usage: python3 -I audit.py ROOT [--max-depth N] [--status-in-ignored] > data.json

Safety contract (keep it when editing this file):
- Never open a gitignored file. Ignored paths are reported by name and by size
  (os.lstat), nothing else. Hints about them come from the ignore rules, from
  tracked files (git grep only searches tracked files) and from file names.
- Ignore-rule files are read only when they are tracked or inside .git.
- git always runs with -C, never from a cd (direnv would execute .envrc files),
  with core.fsmonitor off, optional locks off and no network command at all.
- Repos nested inside an ignored folder get refs-only facts: no git status,
  because status compares working-tree files. --status-in-ignored lifts this.
- Credentials embedded in remote URLs are redacted before they reach the JSON.
"""
import argparse, datetime, json, os, re, subprocess, sys

ENV = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
GIT = ["git", "-c", "core.fsmonitor=false", "-c", "core.quotepath=off"]

# never descended into while looking for nested repos
PRUNE = {"node_modules", ".venv", "venv", ".lake", ".direnv", ".terraform", "target", ".cache",
         "__pycache__", ".tox", ".mypy_cache", ".pytest_cache", ".gradle", ".next", ".elan",
         ".pnpm-store", ".git"}

# ignored paths that look like caches, build output or installed dependencies
REGEN = re.compile(r"""(^|/)(
    node_modules|\.venv|venv|env|__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache|\.tox|\.eggs|
    \.lake|\.elan|\.direnv|_build|build|dist|target|out|\.next|\.nuxt|\.output|\.svelte-kit|\.astro|
    \.turbo|\.parcel-cache|\.cache|\.vite|_site|\.jekyll-cache|\.jekyll-metadata|\.sass-cache|
    \.bundle|vendor|result(-[\w.-]+)?|\.terraform|\.DS_Store|coverage|\.nyc_output|
    \.ipynb_checkpoints|\.gradle|\.idea|\.vscode|\.pnpm-store|\.yarn/cache|\.gems|\.yardoc|
    \.hypothesis|\.build|\.stack-work|dist-newstyle|elm-stuff|storybook-static|
    public/assets|public/packs|app/assets/builds|\.phpunit\.cache|[\w.-]+\.egg-info|\.claude
)/?$|\.(pyc|pyo|o|a|so|dylib|class|hi|agdai|aux|log|fls|fdb_latexmk|synctex(\.gz)?|toc|bbl|blg|bcf|
    run\.xml|nav|snm|vrb|lof|lot|xdv|fmt|idx|ind|ilg|glo|gls|hd|listing|tsbuildinfo|swp|swo|map)$|~$""", re.X)

SECRET = re.compile(r"""(^|/)(\.env(\.[\w.-]+)?|[^/]*\.(pem|key|p12|pfx|jks|keystore|kdbx|ovpn|gpg-key)|
    id_(rsa|dsa|ecdsa|ed25519)|[^/]*(secret|credential|token|password|passwd)[^/]*|htpasswd|usersfile|
    rclone\.conf|kubeconfig[^/]*|[^/]*\.kubeconfig|s3cfg|\.netrc|\.npmrc|\.pypirc|auth\.json|
    service-account[^/]*\.json|[^/]*\.tfvars)/?$|(^|/)secrets/""", re.X | re.I)
NOT_SECRET = re.compile(r"(^|/)\.env\.(example|sample|template|dist)$", re.I)
DATA = re.compile(r"\.(sql|sql\.gz|sql\.bz2|sql\.zst|dump|pgdump|bak|sqlite3?|db|mbox|csv|tsv|parquet|"
                  r"jsonl|xlsx?|numbers|pickle|pkl|npz|h5|tar(\.gz)?|tgz|zip|7z|wav|m4a|mp3|mp4|mov)$", re.I)
ENC_EXT = (".age", ".gpg", ".asc", ".enc", ".sops", ".sops.yaml", ".sops.json", ".encrypted")
GENERIC = {"data", "build", "dist", "tmp", "out", "notes", "docs", "test", "tests", "cache", "logs",
           "output", "outputs", "src", "lib", "result", "results", "vendor", "files", "assets"}


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def g(repo, *args, input=None):
    r = subprocess.run(GIT + ["-C", repo, *args], capture_output=True, env=ENV, input=input)
    return r.stdout.decode("utf-8", "replace"), r.returncode


def g1(repo, *args):
    return g(repo, *args)[0].strip()


def redact(url):
    return re.sub(r"^([a-z][a-z0-9+.-]*://)[^/@\s]+@", r"\1***@", url, flags=re.I)


def walk_size(path, cap=300_000):
    """Total size and file count under path, from lstat only. Returns (bytes, files, capped)."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0, 0, False
    if not os.path.isdir(path) or os.path.islink(path):
        return st.st_size, 1, False
    total = n = 0
    for dirpath, _dirs, files in os.walk(path, followlinks=False):
        for f in files:
            try:
                total += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
            n += 1
            if n >= cap:
                return total, n, True
    return total, n, False


def git_kind(path):
    """('repo'|'worktree'|'submodule'|'orphan'|'bare'|None, gitdir target or None)."""
    dotgit = os.path.join(path, ".git")
    if os.path.isdir(dotgit):
        return "repo", None
    if os.path.isfile(dotgit):
        try:
            with open(dotgit, errors="replace") as fh:  # git's own pointer file, never user content
                first = fh.readline().strip()
        except OSError:
            return None, None
        if first.startswith("gitdir:"):
            target = first[7:].strip()
            if not os.path.isabs(target):
                target = os.path.normpath(os.path.join(path, target))
            if not os.path.isdir(target):
                return "orphan", target
            if f"{os.sep}modules{os.sep}" in target:
                return "submodule", target
            if f"{os.sep}worktrees{os.sep}" in target:
                return "worktree", target
            return "repo", target
        return None, None
    if (os.path.isfile(os.path.join(path, "HEAD")) and os.path.isdir(os.path.join(path, "objects"))
            and os.path.isdir(os.path.join(path, "refs"))):
        return "bare", None
    return None, None


def discover(root, max_depth):
    found = {}  # rel -> (kind, target)
    for dirpath, dirs, _files in os.walk(root, followlinks=False):
        rel = os.path.relpath(dirpath, root)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if rel != ".":
            kind, target = git_kind(dirpath)
            if kind:
                found[rel] = (kind, target)
                if kind == "bare":
                    dirs[:] = []
                    continue
        if depth >= max_depth:
            dirs[:] = []
            continue
        dirs[:] = sorted(d for d in dirs if d not in PRUNE and not os.path.islink(os.path.join(dirpath, d)))
    return found


def parse_z_status(raw):
    """porcelain v1 -z records -> (status lines 'XY path', ignored paths)."""
    status, ignored = [], []
    parts = raw.split("\0")
    i = 0
    while i < len(parts):
        rec = parts[i]
        i += 1
        if len(rec) < 4:
            continue
        xy, p = rec[:2], rec[3:]
        if xy == "!!":
            ignored.append(p)
            continue
        if xy[0] in "RC":
            i += 1  # the original path of a rename/copy follows
        status.append(f"{xy} {p}")
    return status, ignored


class RuleReader:
    """Reads ignore-rule files (only tracked ones or files inside .git) to quote the comment above a rule."""

    def __init__(self, repo, tracked):
        self.repo, self.tracked, self.cache = repo, tracked, {}

    def lines(self, src):
        if src in self.cache:
            return self.cache[src]
        lines = None
        is_abs = os.path.isabs(src)
        inside_git = src.startswith(".git/") or "/.git/" in src or (is_abs and "/info/exclude" in src)
        global_file = is_abs and not src.startswith(self.repo + os.sep)
        if inside_git or global_file or src in self.tracked:
            path = src if is_abs else os.path.join(self.repo, src)
            try:
                with open(path, errors="replace") as fh:
                    lines = fh.read().splitlines()
            except OSError:
                lines = None
        self.cache[src] = lines
        return lines

    def comment(self, src, lineno):
        lines = self.lines(src)
        if not lines:
            return None
        out, j = [], lineno - 2
        while j >= 0 and lines[j].strip().startswith("#") and len(out) < 4:
            out.append(lines[j].strip())
            j -= 1
        return " ".join(reversed(out)) or None


def ignored_hints(repo, ignored, tracked, budget):
    if not ignored:
        return []
    inp = ("\0".join(ignored) + "\0").encode()
    raw, _ = g(repo, "check-ignore", "-v", "-z", "--no-index", "--stdin", input=inp)
    f = raw.split("\0")
    rules = {}
    for i in range(0, len(f) - 3, 4):
        src, line, pat, p = f[i:i + 4]
        rules[p] = (src, int(line) if line.isdigit() else 0, pat)
    reader = RuleReader(repo, tracked)
    out = []
    for p in ignored:
        full = os.path.join(repo, p)
        size, nfiles, capped = walk_size(full)
        h = {"path": p, "size": size, "files": nfiles, "regen": bool(REGEN.search(p.rstrip("/")))}
        if capped:
            h["size_capped"] = True
        src, line, pat = rules.get(p, (None, 0, None))
        if src:
            h["rule"] = f"{src}:{line}:{pat}"
            c = reader.comment(src, line)
            if c:
                h["rule_comment"] = c[:300]
            if "info/exclude" in src:
                h["local_exclude"] = True
            elif os.path.isabs(src) and not src.startswith(repo + os.sep):
                h["global_exclude"] = True
        if not h["regen"]:
            if SECRET.search(p) and not NOT_SECRET.search(p):
                h["secret_like"] = True
            if DATA.search(p.rstrip("/")):
                h["data_like"] = True
            enc = [e for e in ENC_EXT if p.rstrip("/") + e in tracked]
            if enc:
                h["enc_copy"] = enc[0]
            base = os.path.basename(p.rstrip("/"))
            if base.startswith("terraform.tfstate"):
                d = os.path.dirname(p.rstrip("/"))
                spec = f"{d}/*.tf" if d else "*.tf"
                hit, _ = g(repo, "grep", "-l", "-E", r"^\s*(backend|cloud)\b", "--", spec)
                h["tfstate_backend"] = bool(hit.strip())
            if budget[0] > 0:
                terms = []
                if "/" in p.rstrip("/"):
                    terms.append(p.rstrip("/"))
                if len(base) >= 5 and base.lower() not in GENERIC and base not in terms:
                    terms.append(base)
                refs = []
                for t in terms:
                    budget[0] -= 1
                    hit, _ = g(repo, "grep", "-l", "-I", "-F", "-e", t, "--", ".",
                               ":(exclude,glob)**/.gitignore", ":(exclude).gitignore")
                    refs += [x for x in hit.splitlines() if x and x not in refs]
                    if len(refs) >= 3:
                        break
                if refs:
                    h["refs"] = refs[:3]
        out.append(h)
    return out


def annex_facts(repo, common_dir):
    cfg, _ = g(repo, "config", "--get-regexp", r"^remote\..*\.annex-")
    refs = g1(repo, "for-each-ref", "--format=%(refname)", "refs/heads/git-annex", "refs/heads/synced/git-annex",
              "refs/remotes/*/git-annex", "refs/remotes/*/synced/git-annex").split()
    if not refs:
        return None
    remotes = {}
    for line in cfg.splitlines():
        m = re.match(r"remote\.(.+)\.annex-(uuid|ignore)\s+(.*)$", line)
        if m:
            remotes.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
    special = {v["uuid"]: name for name, v in remotes.items() if "uuid" in v and v.get("ignore") != "true"}
    local = g1(repo, "config", "annex.uuid")
    paths = set()
    pairs = []
    for ref in refs:
        for p in g1(repo, "ls-tree", "-r", "--name-only", ref).splitlines():
            if re.match(r"^[0-9a-z]{3}/[0-9a-z]{3}/.+\.log$", p):
                pairs.append(f"{ref}:{p}")
                paths.add(p)
    logs = {}
    if pairs:
        r = subprocess.run(GIT + ["-C", repo, "cat-file", "--batch"], input=("\n".join(pairs) + "\n").encode(),
                           capture_output=True, env=ENV)
        buf, pos = r.stdout, 0
        for pair in pairs:
            nl = buf.find(b"\n", pos)
            header = buf[pos:nl].decode()
            pos = nl + 1
            if header.endswith("missing"):
                continue
            size = int(header.split()[2])
            body = buf[pos:pos + size].decode("utf-8", "replace")
            pos += size + 1
            key = os.path.basename(pair.split(":", 1)[1])[:-4]
            for line in body.splitlines():
                parts = line.split()
                if len(parts) >= 3:
                    try:
                        ts = float(parts[0].rstrip("s"))
                    except ValueError:
                        continue
                    prev = logs.setdefault(key, {}).get(parts[2])
                    if prev is None or ts >= prev[0]:
                        logs[key][parts[2]] = (ts, parts[1])
    missing = []
    for key, by_uuid in logs.items():
        if not any(by_uuid.get(u, (0, "0"))[1] == "1" for u in special):
            m = re.search(r"-s(\d+)--", key)
            missing.append({"key": key[:72], "size": int(m.group(1)) if m else None,
                            "here": by_uuid.get(local, (0, "0"))[1] == "1"})
    objects = 0
    objdir = os.path.join(common_dir, "annex", "objects")
    for _d, _s, files in os.walk(objdir):
        objects += len(files)
    return {"special_remotes": sorted(special.values()), "keys": len(logs), "local_objects": objects,
            "not_on_special_remote": len(missing),
            "testremote_like": sum(1 for x in missing if x["size"] in (1048575, 1048576)),
            "examples": missing[:8]}


def collect(root, rel, kind, in_ignored, status_ok):
    path = root if rel == "." else os.path.join(root, rel)
    d = {}
    if g(path, "rev-parse", "--git-dir")[1]:
        return {"error": "git cannot open this repository"}
    bare = g1(path, "rev-parse", "--is-bare-repository") == "true"
    d["git_dir"] = os.path.realpath(g1(path, "rev-parse", "--absolute-git-dir"))
    d["common_dir"] = os.path.realpath(g1(path, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    rem, _ = g(path, "remote", "-v")
    d["remotes"] = sorted({(l.split()[0], redact(l.split()[1])) for l in rem.splitlines() if l.endswith("(push)")})
    # a remote that is a folder on this machine is a backup only if that folder is on another disk
    d["local_remotes"] = sorted({n for n, u in d["remotes"] if re.match(r"^(/|\./|\.\./|~|file://|[A-Za-z]:[\\/])", u)})
    head = g1(path, "symbolic-ref", "--short", "-q", "HEAD")
    d["head"] = head or ("detached@" + g1(path, "rev-parse", "--short", "HEAD"))
    d["commits"] = int(g1(path, "rev-list", "--all", "--count") or 0)
    d["last_commit"] = g1(path, "log", "--all", "-1", "--format=%cs") if d["commits"] else None
    fh = os.path.join(d["common_dir"], "FETCH_HEAD")
    d["last_fetch"] = (datetime.date.fromtimestamp(os.lstat(fh).st_mtime).isoformat() if os.path.exists(fh) else None)

    if bare:
        d["status"], d["ignored"], d["hidden"] = None, None, None
        d["unchecked"] = "bare repository: no working tree"
    elif in_ignored and not status_ok:
        d["status"], d["ignored"], d["hidden"] = None, None, None
        d["unchecked"] = "inside an ignored folder: working tree not checked"
    else:
        raw, _ = g(path, "status", "--porcelain=v1", "-z", "--ignored=traditional", "--untracked-files=normal")
        d["status"], ignored = parse_z_status(raw)
        tracked = set(x for x in g(path, "ls-files", "-z")[0].split("\0") if x)
        sparse = g1(path, "config", "--bool", "core.sparseCheckout") == "true"
        lsv, _ = g(path, "ls-files", "-v", "-z")
        d["hidden"] = [x[2:] for x in lsv.split("\0") if len(x) > 2 and (x[0].islower() or (x[0] == "S" and not sparse))][:50]
        d["ignored"] = ignored_hints(path, ignored, tracked, budget=[80])
    d["stashes"] = [] if bare else [s for s in g1(path, "stash", "list").splitlines() if s]

    d["branches"] = []
    refs = g1(path, "for-each-ref", "refs/heads", "--format=%(refname:short)\t%(upstream:short)\t%(upstream:track)")
    for line in refs.splitlines():
        b, up, track = (line.split("\t") + ["", ""])[:3]
        n = int(g1(path, "rev-list", "--count", f"refs/heads/{b}", "--not", "--remotes") or 0)
        d["branches"].append({"name": b, "upstream": up, "track": track, "unpushed": n})
    if bare and d["remotes"] and not g1(path, "for-each-ref", "--count=1", "refs/remotes"):
        # a bare or mirror clone keeps the remote's branches as its own, with no refs/remotes to compare
        for b in d["branches"]:
            b["unpushed"] = 0
        d["unpushed_unknown"] = "bare clone without remote-tracking refs: what's pushed can't be told offline"
    d["detached_unique"] = 0
    if not head and d["commits"]:
        d["detached_unique"] = int(g1(path, "rev-list", "--count", "HEAD", "--not", "--remotes", "--branches") or 0)
    d["tags_only"] = {}
    only = set() if d.get("unpushed_unknown") else set(g1(path, "rev-list", "--tags", "--not", "--remotes", "--branches").split())
    if only:
        for line in g1(path, "for-each-ref", "refs/tags", "--format=%(refname:short) %(objectname) %(*objectname)").splitlines():
            parts = line.split()
            tip = parts[2] if len(parts) > 2 else parts[1]
            if tip in only and len(d["tags_only"]) < 20:
                d["tags_only"][parts[0]] = int(g1(path, "rev-list", "--count", f"refs/tags/{parts[0]}",
                                                   "--not", "--remotes", "--branches") or 0)

    wt, _ = g(path, "worktree", "list", "--porcelain")
    worktrees, cur = [], None  # cur: dict of str -> str|bool
    for line in wt.splitlines() + [""]:
        if line.startswith("worktree "):
            cur = {"path": line[9:], "prunable": False}
        elif line == "" and cur:
            p = cur["path"]
            if "/.git/modules/" not in p and not p.endswith("/.git") and os.path.realpath(p) != os.path.realpath(path):
                worktrees.append(p + (" (prunable)" if cur.get("prunable") else ""))
            cur = None
        elif cur is not None and line.startswith("prunable"):
            cur["prunable"] = True
    d["worktrees"] = worktrees
    sm = g1(path, "submodule", "status", "--recursive") if not bare else ""
    d["submodules"] = [s for s in sm.splitlines() if s]
    d["annex"] = annex_facts(path, d["common_dir"])
    return d


def dir_facts(path):
    size, nfiles, capped = walk_size(path)
    items = []
    try:
        for name in sorted(os.listdir(path)):
            if name == ".DS_Store":
                continue
            items.append(name + ("/" if os.path.isdir(os.path.join(path, name)) and not os.path.islink(os.path.join(path, name)) else ""))
    except OSError:
        pass
    return {"size": size, "files": nfiles, "size_capped": capped, "items": items[:40], "n_items": len(items)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--max-depth", type=int, default=6, help="how deep to look for nested repos (default 6)")
    ap.add_argument("--status-in-ignored", action="store_true",
                    help="also run git status inside repos nested in ignored folders (the user must agree)")
    a = ap.parse_args()
    root = os.path.realpath(os.path.expanduser(a.root))
    if not os.path.isdir(root):
        sys.exit(f"not a directory: {root}")

    found = discover(root, a.max_depth)
    root_kind, _ = git_kind(root)
    entries = []
    repo_like = {"repo", "worktree", "submodule", "bare"}

    def parent_of(rel):
        best = None
        for other, (k, _t) in found.items():
            if k in repo_like and rel != other and rel.startswith(other + os.sep):
                if best is None or len(other) > len(best):
                    best = other
        if best is None and root_kind in repo_like:
            best = "."
        return best

    targets = []
    if root_kind in repo_like:
        targets.append((".", root_kind, False, None))
    else:
        for name in sorted(os.listdir(root)):
            full = os.path.join(root, name)
            if not os.path.isdir(full) or os.path.islink(full):
                continue
            if name in found:
                kind, target = found[name]
                if kind == "orphan":
                    entries.append({"path": name, "kind": "orphan", "gitdir": target, "nested": False, **dir_facts(full)})
                else:
                    targets.append((name, kind, False, None))
            else:
                f = dir_facts(full)
                f["container"] = bool(f["items"]) and all((name + os.sep + i.rstrip("/")) in found for i in f["items"])
                f["empty"] = f["n_items"] == 0
                f["nested_repos"] = len([r for r in found if r.startswith(name + os.sep)])
                entries.append({"path": name, "kind": "not-repo", "nested": False, **f})
    for rel in sorted(found):
        if os.sep not in rel and root_kind not in repo_like:
            continue
        kind, target = found[rel]
        par = parent_of(rel)
        in_ign = False
        if par is not None:
            pfull = root if par == "." else os.path.join(root, par)
            sub = os.path.relpath(os.path.join(root, rel), pfull)
            in_ign = g(pfull, "check-ignore", "-q", "--", sub + "/")[1] == 0
        if kind == "orphan":
            entries.append({"path": rel, "kind": "orphan", "gitdir": target, "nested": True, "parent": par,
                            "in_ignored": in_ign, **dir_facts(os.path.join(root, rel))})
        else:
            targets.append((rel, kind, True, (par, in_ign)))

    for i, (rel, kind, nested, pinfo) in enumerate(targets, 1):
        log(f"[{i}/{len(targets)}] {rel}")
        par, in_ign = pinfo if pinfo else (None, False)
        e = {"path": rel, "kind": kind, "nested": nested, "parent": par, "in_ignored": in_ign}
        e["git"] = collect(root, rel, kind, in_ign, a.status_in_ignored)
        entries.append(e)

    # repo-wide facts (branches, stashes, tags) belong to the main checkout, not to each linked worktree
    by_common = {}
    for e in entries:
        gd = e.get("git") or {}
        if "common_dir" in gd:
            by_common.setdefault(gd["common_dir"], []).append(e)
    for common, group in by_common.items():
        primary = next((e for e in group if e["git"]["git_dir"] == common), None)
        for e in group:
            if primary is not None and e is not primary:
                e["git"].update(branches=[], stashes=[], tags_only={}, detached_unique=0, worktrees=[],
                                repo_wide_on=primary["path"])

    if root_kind not in repo_like:
        loose = []
        for name in sorted(os.listdir(root)):
            full = os.path.join(root, name)
            if name == ".DS_Store" or (os.path.isdir(full) and not os.path.islink(full)):
                continue
            item = {"name": name, "size": os.lstat(full).st_size}
            if os.path.islink(full):
                item["link"] = os.readlink(full)
            loose.append(item)
        if loose:
            entries.append({"path": "(top-level files)", "kind": "loose", "nested": False,
                            "size": sum(x["size"] for x in loose), "items": loose})

    json.dump({"version": 1, "root": root, "name": os.path.basename(root), "generated": datetime.date.today().isoformat(),
               "root_is_repo": root_kind in repo_like, "max_depth": a.max_depth,
               "status_in_ignored": a.status_in_ignored, "entries": entries}, sys.stdout, indent=1, ensure_ascii=False)
    log(f"done: {len(targets)} repos, {sum(1 for e in entries if e['kind'] == 'not-repo')} non-repo folders, "
        f"{sum(1 for e in entries if e['kind'] == 'orphan')} orphaned worktrees")


if __name__ == "__main__":
    main()
