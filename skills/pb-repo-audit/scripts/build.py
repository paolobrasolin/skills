#!/usr/bin/env python3
"""Merge audit facts with annotations and write the checklist page.

usage: python3 -I build.py data.json annotations.py OUT.html [--storage-key KEY] [--dry-run]

annotations.py holds ONE Python dict literal (read with ast.literal_eval, never
executed; comments are fine). scaffold.py writes a draft of it:

{
 "footnotes": ["optional extra footer lines, HTML"],
 "rows": {
   "<path from data.json>": {
     "priority": "high" | "medium" | "low" | "clean",
     "note": "short factual note, may use `code`",
     "hard": [["<ignored path, folder/ or glob>", "secret" | "data" | "check" | "rebuildable", "why"], ...],
     "badges": ["optional", "extra", "labels"],
   },
   ...
 },
}

The build refuses to run when a row is missing or unknown, when any TODO is
left, when a tag or priority is invalid, when OUT.html exists but was not made
by this skill, or when the page would contain a URL with embedded credentials.
"""
import argparse, ast, fnmatch, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "..", "assets", "template.html")
PRIOS = ("high", "medium", "low", "clean")
TAGS = ("secret", "data", "check", "rebuildable")
KIND = {"repo": "repo", "worktree": "repo", "submodule": "repo", "bare": "repo",
        "not-repo": "not-repo", "orphan": "orphaned", "loose": "loose"}
AUTO_BADGES = {"worktree": "worktree", "submodule": "submodule", "bare": "bare repo"}


def human(n):
    n = float(n or 0)
    for u in ["B", "K", "M", "G"]:
        if n < 1024:
            return (f"{n:.1f}" if n < 10 and u != "B" else f"{n:.0f}") + u
        n /= 1024
    return f"{n:.1f}T"


def ours(path):
    head = open(path, errors="replace").read(4000)
    return 'content="pb-repo-audit"' in head or re.search(r"<title>[^<]*repo audit</title>", head) is not None


def matches(pattern, paths):
    p = pattern.rstrip("/")
    for x in paths:
        x2 = x.rstrip("/")
        if x2 == p or x2.startswith(p + "/") or fnmatch.fnmatch(x2, p):
            return True
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data")
    ap.add_argument("annotations")
    ap.add_argument("out")
    ap.add_argument("--storage-key", help="localStorage prefix for ticks (default: the root folder's name)")
    ap.add_argument("--dry-run", action="store_true", help="validate only, write nothing")
    a = ap.parse_args()

    D = json.load(open(a.data))
    A = ast.literal_eval(open(a.annotations).read())
    ann = A.get("rows", {})
    errors, warnings = [], []

    paths = [e["path"] for e in D["entries"]]
    for p in paths:
        if p not in ann:
            errors.append(f"no annotation for {p!r}")
    for p in ann:
        if p not in paths:
            errors.append(f"annotation for unknown path {p!r} (folder gone? re-run scaffold.py)")

    rows = []
    for e in D["entries"]:
        r = ann.get(e["path"])
        if r is None:
            continue
        where = e["path"]
        pr, note = r.get("priority"), r.get("note", "")
        if pr not in PRIOS:
            errors.append(f"{where}: priority must be one of {PRIOS}, got {pr!r}")
        if note.startswith("TODO") or str(pr).startswith("TODO"):
            errors.append(f"{where}: unresolved TODO in note")
        hard = []
        ignored = [i["path"] for i in ((e.get("git") or {}).get("ignored") or [])]
        for h in r.get("hard", []):
            if len(h) != 3:
                errors.append(f"{where}: hard item must be [path, tag, why], got {h!r}")
                continue
            hp, tag, why = h
            if tag not in TAGS:
                errors.append(f"{where}: tag must be one of {TAGS}, got {tag!r} for {hp!r}")
            if why.startswith("TODO"):
                errors.append(f"{where}: unresolved TODO in hard item {hp!r}")
            if e.get("git") and ignored and not matches(hp, ignored):
                warnings.append(f"{where}: hard item {hp!r} matches no ignored entry")
            hard.append([hp, tag, why])
        badges = list(r.get("badges", []))
        if e["kind"] in AUTO_BADGES:
            badges.insert(0, AUTO_BADGES[e["kind"]])
        if e.get("nested") and "nested" not in badges:
            badges.append("nested")
        if e.get("in_ignored"):
            badges.append("inside ignored folder")
        if (e.get("git") or {}).get("annex"):
            badges.append("git-annex")
        row = {"path": e["path"], "kind": KIND[e["kind"]], "priority": pr, "note": note, "hard": hard,
               "badges": badges, "git": e.get("git")}
        if e["kind"] in ("not-repo", "orphan", "loose"):
            row["size"] = human(e.get("size", 0)) + ("+" if e.get("size_capped") else "")
        if e["kind"] == "not-repo" and e.get("container"):
            row["container"] = True
        if row["git"]:
            row["git"] = {k: v for k, v in row["git"].items() if k not in ("git_dir", "common_dir")}
        rows.append(row)

    footnotes = list(A.get("footnotes", []))
    unchecked = [e["path"] for e in D["entries"] if e.get("in_ignored") and (e.get("git") or {}).get("unchecked")]
    checked_in_ignored = [e["path"] for e in D["entries"] if e.get("in_ignored") and e.get("git") and not e["git"].get("unchecked")]
    if unchecked:
        footnotes.append("<b>Not checked:</b> " + ", ".join(f"<code>{p}</code>" for p in unchecked)
                         + " live inside an ignored folder, so their working trees were left alone (git status would compare the files there). Their branches, stashes and remotes are still listed.")
    if checked_in_ignored:
        footnotes.append("<b>Borderline step, agreed beforehand:</b> <code>git status</code> ran inside "
                         + ", ".join(f"<code>{p}</code>" for p in checked_in_ignored)
                         + ", which live in ignored folders, so git compared the files there. Only names were reported.")

    home = os.path.expanduser("~")
    label = "~" + D["root"][len(home):] if D["root"].startswith(home + os.sep) else D["root"]
    payload = {"root": D["name"], "root_label": label, "storage": a.storage_key, "generated": D["generated"],
               "footnotes": footnotes, "rows": rows}
    blob = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    if re.search(r"[a-z][a-z0-9+.-]*://[^/@\s\"]+@", blob, re.I) and re.search(r"://[^/@\s\"*]+:[^/@\s\"]+@", blob):
        errors.append("the page would contain a URL with embedded credentials; redact it in data.json")

    for w in warnings:
        print("warning:", w, file=sys.stderr)
    if errors:
        print("\n".join("error: " + x for x in errors), file=sys.stderr)
        sys.exit(1)
    if a.dry_run:
        print(f"ok: {len(rows)} rows validate")
        return
    if os.path.exists(a.out) and not ours(a.out):
        sys.exit(f"refusing to overwrite {a.out}: it exists and was not made by this skill. Pick another path or ask the user.")
    html = open(TEMPLATE).read().replace("__ROOT__", D["name"]).replace("/*__DATA__*/null", blob)
    with open(a.out, "w") as fh:
        fh.write(html)
    print(f"{len(rows)} rows -> {a.out}")


if __name__ == "__main__":
    main()
