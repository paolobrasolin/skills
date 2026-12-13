#!/usr/bin/env python3
"""Draft annotations.py from audit facts, with a digest of each row's facts as comments.

usage: python3 -I scaffold.py data.json [--previous OLD_index.html] > annotations.py

- Rows with nothing flagged come out finished ("clean").
- Everything that needs judgment carries a TODO; build.py refuses to run until
  every TODO is resolved, so no row can slip through unreviewed.
- Ignored entries get a suggested tag from their hints: committed encrypted copy
  -> rebuildable, secret-looking name -> secret, Terraform state without a
  backend -> data, anything else -> check plus a TODO to classify it.
- With --previous, annotations are carried over from an earlier page for rows
  whose facts did not change; changed rows keep the old note behind a TODO.
"""
import argparse, json, os, re, sys
from collections import OrderedDict

NOISE = re.compile(r"(^|/)(\.claude/|\.DS_Store)$")
AUTO_BADGES = {"worktree", "submodule", "bare repo", "nested", "inside ignored folder", "git-annex"}


def human(n):
    n = float(n or 0)
    for u in ["B", "K", "M", "G"]:
        if n < 1024:
            return (f"{n:.1f}" if n < 10 and u != "B" else f"{n:.0f}") + u
        n /= 1024
    return f"{n:.1f}T"


def s(x):
    return json.dumps(x, ensure_ascii=False)


def clean_comment(text):
    return str(text).replace("\n", "⏎").replace("\r", "")


def significant(status):
    return [l for l in status or [] if not (l.startswith("??") and NOISE.search(l[3:]))]


def unpushed(g):
    out = [f"{b['name']} +{b['unpushed']}" + (f" ({b['track']})" if b["track"] else " (no upstream)" if not b["upstream"] else "")
           for b in g.get("branches", []) if b["unpushed"] or "gone" in b["track"]]
    if g.get("detached_unique"):
        out.append(f"detached HEAD +{g['detached_unique']}")
    if g.get("tags_only"):
        out.append("tags only: " + ", ".join(f"{t} {n}" for t, n in g["tags_only"].items()))
    return out


def fingerprint(kind, g, regen_now=None):
    """Facts that, when changed, need a human look. regen_now lets an old page's ignored
    entries be judged by the current classifier, so a classifier change alone isn't a change."""
    if not g:
        return (kind,)
    regen_now = regen_now or {}
    ign = sorted(i["path"] for i in (g.get("ignored") or []) if not regen_now.get(i["path"], i.get("regen")))
    return (kind, tuple(sorted(significant(g.get("status")))),
            tuple(sorted((b["name"], b["unpushed"]) for b in g.get("branches", []) if b["unpushed"])),
            len(g.get("stashes") or []), tuple(sorted((g.get("tags_only") or {}).items())), tuple(ign),
            len(g.get("hidden") or []), g.get("status") is None)


def what_changed(a, b):
    names = ["kind", "working tree", "unpushed", "stashes", "tags", "ignored files", "hidden files", "checked"]
    return ", ".join(n for n, x, y in zip(names, a, b) if x != y) or "facts"


def matches(pattern, paths):
    """True when an annotation path (exact, folder/ prefix or glob) covers one of the ignored paths."""
    import fnmatch
    p = pattern.rstrip("/")
    return any(x.rstrip("/") == p or x.startswith(p + "/") or fnmatch.fnmatch(x.rstrip("/"), p) for x in paths)


def suggest_hard(ignored):
    items = []
    for i in ignored:
        if i.get("regen"):
            continue
        p = i["path"]
        if i.get("enc_copy"):
            items.append([p, "rebuildable", f"plaintext of the committed {i['enc_copy']} copy"])
        elif "tfstate_backend" in i:
            items.append([p, "rebuildable", "the state lives in the configured backend"] if i["tfstate_backend"]
                         else [p, "data", "only copy of the Terraform state: no backend is configured"])
        elif i.get("secret_like"):
            items.append([p, "secret", ""])
        elif i.get("local_exclude"):
            items.append([p, "data", "TODO: confirm (excluded via .git/info/exclude, which is never pushed)"])
        else:
            hint = "; ".join(x for x in [i.get("rule_comment"), ("mentioned in " + ", ".join(i["refs"])) if i.get("refs") else None,
                                         "data-like name" if i.get("data_like") else None] if x)
            items.append([p, "check", "TODO: classify" + (f" ({hint})" if hint else "")])
    # collapse big same-tag groups under one parent folder into a single item
    groups = OrderedDict()
    for it in items:
        parent = os.path.dirname(it[0].rstrip("/"))
        groups.setdefault((parent, it[1], it[2].split(" (")[0]), []).append(it)
    out = []
    for (parent, tag, why), its in groups.items():
        if parent and len(its) >= 6:
            out.append([parent + "/", tag, f"{len(its)} entries: " + why])
        else:
            out += its
    return out


def suggest(e):
    g, kind = e.get("git"), e["kind"]
    if kind == "orphan":
        return {"priority": "high", "note": f"Linked worktree whose parent repo ({e.get('gitdir')}) no longer exists: git can't open it, so its files are unversioned.", "hard": []}
    if kind == "loose":
        return {"priority": "low", "note": "TODO: describe what matters among: " + ", ".join(x["name"] for x in e["items"][:12]), "hard": []}
    if kind == "not-repo":
        if e.get("empty"):
            return {"priority": "low", "note": "Empty folder.", "hard": []}
        if e.get("container"):
            return {"priority": "low", "note": f"Only holds repos (separate rows).", "hard": []}
        return {"priority": "low", "note": f"TODO: describe ({e.get('files')} files, {human(e.get('size'))}: " + ", ".join(e["items"][:8]) + ")", "hard": []}
    if g.get("error"):
        return {"priority": "high", "note": f"TODO: {g['error']}", "hard": []}
    hard = suggest_hard(g.get("ignored") or [])
    sig, up = significant(g.get("status")), unpushed(g)
    annex = g.get("annex") or {}
    annex_gap = annex.get("not_on_special_remote", 0) - annex.get("testremote_like", 0)
    high = ((g["commits"] == 0 and g.get("status")) or (not g["remotes"] and g["commits"])
            or any(b["unpushed"] for b in g.get("branches", [])) or g.get("detached_unique")
            or any(h[1] == "data" for h in hard) or annex_gap > 0)
    medium = sig or g.get("stashes") or g.get("hidden") or g.get("tags_only") or any(h[1] in ("secret", "check") for h in hard)
    offdisk = [n for n, _u in g["remotes"] if n not in (g.get("local_remotes") or [])]
    if g["remotes"] and not offdisk:
        medium = True  # pushed only to a folder on this machine
    if not (high or medium or hard or g.get("status") is None) and g["remotes"] and g["commits"]:
        return {"priority": "clean", "note": "", "hard": []}
    if g["commits"] == 0 and not g.get("status"):
        return {"priority": "low", "note": "Empty repo: no commits, no files.", "hard": hard}
    return {"priority": "high" if high else "medium" if medium else "low", "note": "TODO", "hard": hard}


def digest(e):
    g, lines = e.get("git"), []
    kind = e["kind"]
    if kind in ("not-repo", "orphan", "loose"):
        lines.append(f"{kind} · {human(e.get('size'))}" + (f" · {e.get('files')} files" if e.get("files") is not None else ""))
        if kind == "loose":
            lines += [f"  {x['name']} [{human(x['size'])}]" + (f" -> {x['link']}" if x.get("link") else "") for x in e["items"][:30]]
        else:
            if e.get("gitdir"):
                lines.append(f"gitdir (missing): {e['gitdir']}")
            if e.get("nested_repos"):
                lines.append(f"nested repos inside: {e['nested_repos']} (separate rows)")
            lines.append("items: " + ", ".join(e.get("items", [])[:25]) + (" …" if e.get("n_items", 0) > 25 else ""))
        return lines
    rem = ", ".join(f"{n} {u}" for n, u in g.get("remotes", [])) or "NO REMOTE"
    lines.append(f"{kind}{' (nested in ' + str(e.get('parent')) + ')' if e.get('nested') else ''} · {rem}")
    lines.append(f"HEAD {g.get('head')} · {g.get('commits')} commits · last commit {g.get('last_commit')} · last fetch {g.get('last_fetch') or 'never'}")
    if g.get("unchecked"):
        lines.append(f"working tree NOT checked: {g['unchecked']}")
    if g.get("repo_wide_on"):
        lines.append(f"linked worktree: branches/stashes/tags are on {g['repo_wide_on']}")
    if g.get("local_remotes"):
        lines.append(f"LOCAL remote(s) {', '.join(g['local_remotes'])}: a folder on this machine, a backup only if it's on another disk")
    if g.get("unpushed_unknown"):
        lines.append(f"UNKNOWN push state: {g['unpushed_unknown']}")
    st = g.get("status") or []
    if st:
        sig = significant(st)
        lines.append(f"status ({len(st)} lines, {len(sig)} significant):")
        lines += [f"    {l}" for l in st[:15]] + ([f"    … +{len(st) - 15} more"] if len(st) > 15 else [])
    for x in g.get("stashes") or []:
        lines.append(f"stash: {x}")
    for x in unpushed(g):
        lines.append(f"UNPUSHED: {x}")
    if g.get("hidden"):
        lines.append(f"hidden from status: {', '.join(g['hidden'][:8])}")
    for w in g.get("worktrees") or []:
        lines.append(f"worktree: {w}")
    for sm in g.get("submodules") or []:
        lines.append(f"submodule: {sm.strip()}")
    if g.get("annex"):
        a = g["annex"]
        lines.append(f"annex: {a['keys']} keys, {a['local_objects']} local objects, special remotes {a['special_remotes']}, "
                     f"{a['not_on_special_remote']} not on a special remote ({a['testremote_like']} look like 1 MiB testremote leftovers)")
    ign = g.get("ignored") or []
    regen = [i for i in ign if i.get("regen")]
    if regen:
        lines.append(f"ignored, regenerable-looking: {len(regen)} entries, {human(sum(i['size'] for i in regen))}: "
                     + ", ".join(i["path"] for i in regen[:10]) + (" …" if len(regen) > 10 else ""))
    for i in [i for i in ign if not i.get("regen")][:60]:
        flags = [k for k in ("secret_like", "data_like", "local_exclude", "global_exclude") if i.get(k)]
        if i.get("enc_copy"):
            flags.append(f"committed {i['enc_copy']} copy")
        if "tfstate_backend" in i:
            flags.append("backend configured" if i["tfstate_backend"] else "NO backend")
        extra = [f"rule {i['rule']}" if i.get("rule") else "", i.get("rule_comment") or "",
                 ("refs " + ", ".join(i["refs"])) if i.get("refs") else ""]
        lines.append(f"ignored: {i['path']} [{human(i['size'])}] {' '.join(flags)} | " + " | ".join(x for x in extra if x))
    if len([i for i in ign if not i.get("regen")]) > 60:
        lines.append("ignored: … more non-regenerable entries, see data.json")
    return lines


def load_previous(path):
    html = open(path, errors="replace").read()
    i = html.find("const DATA = ")
    if i < 0:
        sys.exit(f"{path}: no audit data found (not a page made by this skill?)")
    data, _ = json.JSONDecoder().raw_decode(html, i + len("const DATA = "))
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data")
    ap.add_argument("--previous", help="an earlier index.html made by this skill, to carry annotations over")
    a = ap.parse_args()
    D = json.load(open(a.data))
    prev, prev_date, gone = {}, None, []
    if a.previous and os.path.exists(a.previous):
        P = load_previous(a.previous)
        prev_date = P.get("generated")
        prev = {r["path"]: r for r in P.get("rows", [])}
        now = {e["path"] for e in D["entries"]}
        gone = sorted(p for p in prev if p not in now)

    out = ["{", f" # Annotations for {D['root']} (audit of {D['generated']}). Resolve every TODO, then run build.py.",
           " # Tags: secret = credentials/keys · data = exists nowhere else · check = unclear origin · rebuildable = a tracked script or download recreates it.",
           " # Priorities: high = real work or data only on this disk · medium = local edits, stashes, secrets · low = minor · clean = nothing to do."]
    if prev:
        out.append(f" # Carried over from the page of {prev_date}; rows whose facts changed are marked TODO.")
    if gone:
        out.append(" # Gone since the previous page (tell the user): " + ", ".join(gone))
    out += [' "footnotes": [],', ' "rows": {']
    todo = 0
    for e in D["entries"]:
        p = e["path"]
        ann = suggest(e)
        old = prev.get(p)
        if old:
            old_kind = old.get("kind")
            kind_map = {"repo": "repo", "worktree": "repo", "submodule": "repo", "bare": "repo", "not-repo": "not-repo", "orphan": "orphaned", "loose": "loose"}
            regen_now = {i["path"]: i.get("regen") for i in ((e.get("git") or {}).get("ignored") or [])}
            fp_old = fingerprint(old_kind, old.get("git"), regen_now)
            fp_new = fingerprint(kind_map[e["kind"]], e.get("git"))
            same = fp_old == fp_new
            ign_now = [i["path"] for i in ((e.get("git") or {}).get("ignored") or [])]
            kept = [h for h in old.get("hard", []) if not e.get("git") or matches(h[0], ign_now)]
            badges = [b for b in old.get("badges", []) if b not in AUTO_BADGES]
            if same:
                ann = {"priority": old["priority"], "note": old.get("note", ""), "hard": kept, "badges": badges}
            else:
                why = what_changed(fp_old, fp_new)
                known = {h[0] for h in kept}
                ann = {"priority": old["priority"], "note": f"TODO(changed since {prev_date}: {why}; review): " + old.get("note", ""),
                       "hard": kept + [h for h in ann["hard"] if h[0] not in known], "badges": badges}
        ann.setdefault("badges", [])
        if ann["note"].startswith("TODO") or any(h[2].startswith("TODO") for h in ann["hard"]):
            todo += 1
        out.append("")
        out.append(f"  # ── {clean_comment(p)}")
        out += [f"  #    {clean_comment(l)}" for l in digest(e)]
        out.append(f"  {s(p)}: {{")
        out.append(f"   \"priority\": {s(ann['priority'])},")
        out.append(f"   \"note\": {s(ann['note'])},")
        if ann["hard"]:
            out.append("   \"hard\": [")
            out += [f"    [{s(h[0])}, {s(h[1])}, {s(h[2])}]," for h in ann["hard"]]
            out.append("   ],")
        else:
            out.append("   \"hard\": [],")
        out.append(f"   \"badges\": {s(ann['badges'])},")
        out.append("  },")
    out += [" },", "}"]
    print("\n".join(out))
    print(f"scaffold: {len(D['entries'])} rows, {todo} need review" + (f", {len(gone)} gone since {prev_date}" if gone else ""), file=sys.stderr)


if __name__ == "__main__":
    main()
