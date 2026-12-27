"""Evidence and safe edits for /improve-dictation, against Thalles's Inlay server.

  inlay.py digest [--since ISO] [--lookback-days N]   write the digest of recent takes
  inlay.py check <changes.json>                       validate changes, count collisions, change nothing
  inlay.py apply <changes.json>                       back up preferences, then save the changes
  inlay.py revert [--revision N]                      put back the snapshot saved before an apply
  inlay.py grep REGEX [--days N]                      every take whose heard or final text matches, with context
  inlay.py mark --at ISO                              record a finished review

Endpoint and token come from ~/.config/improve-dictation/ (config.json, token).
State, backups and the changelog live in ~/.local/state/tstack/improve-dictation/.
"""
import argparse, copy, difflib, json, os, re, sys, urllib.error, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

HOME = os.path.expanduser("~")
CONFIG_DIR = os.path.join(HOME, ".config/improve-dictation")
STATE_DIR = os.path.join(HOME, ".local/state/tstack/improve-dictation")
STATE = os.path.join(STATE_DIR, "state.json")
CHANGELOG = os.path.join(STATE_DIR, "changelog.jsonl")
DEFAULT_ENDPOINT = "http://127.0.0.1:8391"
PROMPT_LIMIT = 4096
MAX_ALIASES = 8
MAX_TERMS = 500

FILLERS = {"um", "uh", "er", "like", "so", "just", "yeah", "really", "basically", "you", "know", "kind", "of", "the", "a"}
EDGE_PUNCT = re.compile(r"^[^\w@/.]+|[^\w@/]+$")


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def now():
    return datetime.now(timezone.utc)


def fail(message):
    print(message, file=sys.stderr)
    sys.exit(1)


def read_json(path, default):
    try:
        return json.load(open(path))
    except FileNotFoundError:
        return default


def write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


class Inlay:
    def __init__(self):
        config = read_json(os.path.join(CONFIG_DIR, "config.json"), {})
        self.endpoint = config.get("endpoint", DEFAULT_ENDPOINT).rstrip("/")
        token_file = os.path.expanduser(config.get("tokenFile", os.path.join(CONFIG_DIR, "token")))
        if not os.path.exists(token_file):
            fail(f"No Inlay token at {token_file}. See 'Setup' in the improve-dictation SKILL.md.")
        self.token = open(token_file).read().strip()

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.endpoint + path, data=data, method=method)
        request.add_header("Authorization", "Bearer " + self.token)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            fail(f"{method} {path} -> {e.code} {e.read().decode(errors='replace')}")
        except urllib.error.URLError as e:
            fail(f"Inlay at {self.endpoint} is unreachable: {e.reason}")

    def preferences(self):
        return self.call("GET", "/v1/preferences")

    def save_preferences(self, snapshot):
        return self.call("PUT", "/v1/preferences", snapshot)

    def generations(self, since):
        """Every take created at or after `since`, oldest first."""
        items, before = [], None
        while True:
            page = self.call("GET", "/v1/generations?limit=50" + (f"&before={before}" if before else ""))
            batch = page.get("items") or []
            items += [g for g in batch if parse_time(g["createdAt"]) >= since]
            before = page.get("nextCursor")
            if not before or not batch or parse_time(batch[-1]["createdAt"]) < since:
                break
        return sorted(items, key=lambda g: g["createdAt"])


# ---------- text helpers ----------


def words(text):
    out = []
    for raw in re.sub(r"[—–]", " ", text or "").split():
        w = EDGE_PUNCT.sub("", raw)
        if w:
            out.append(w)
    return out


def phrase_pattern(phrase):
    body = r"\s+".join(re.escape(part) for part in phrase.split())
    return re.compile(r"(?<![\w'])" + body + r"(?![\w'])", re.I)


def is_noise_swap(source, target):
    s, t = source.lower(), target.lower()
    if s == t:
        return True  # capitalization only
    if target == t and re.sub(r"[\s-]", "", s) == re.sub(r"[\s-]", "", t):
        return True  # hyphenation: close up -> close-up
    if "'" in t and "'" not in s or "'" in s and "'" not in t:
        return True  # contractions: "do not" -> "don't"
    content = " ".join(w for w in s.split() if w not in FILLERS)
    if content == t:
        return True
    if " " not in s and " " not in t:
        short, long = sorted((s, t), key=len)
        if long.startswith(short) and len(long) - len(short) <= 3:
            return True  # inflections: extension/extensions, sign/signed
        if len(s) <= 3 and len(t) <= 3:
            return True  # on/in, a/an
    has_term = any(c.isupper() or c.isdigit() for c in target)
    return not has_term and difflib.SequenceMatcher(None, s, t).ratio() < 0.5


def swaps(before, after):
    """Short word-level replacements between two texts: (heard, written) pairs."""
    a, b = words(before), words(after)
    matcher = difflib.SequenceMatcher(None, [w.lower() for w in a], [w.lower() for w in b], autojunk=False)
    out = []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op != "replace" or i2 - i1 > 3 or j2 - j1 > 3:
            continue
        source, target = " ".join(a[i1:i2]), " ".join(b[j1:j2])
        if not is_noise_swap(source, target):
            out.append((source, target))
    return out


def heard(take):
    """Text after mechanical cleanup and the dictionary, before the proofreader."""
    return (take.get("textProcessing") or {}).get("inputText") or take.get("rawText") or ""


def short_id(take):
    return take["id"][:8]


def entries(preferences):
    return [e for lst in preferences["dictionary"]["lists"] for e in lst["entries"]]


def recognition_section(prompt):
    match = re.search(r"Fix recognition errors\n(.*?)(\n\n|$)", prompt, re.S)
    return match.group(0).strip() if match else "(no 'Fix recognition errors' section)"


# ---------- digest ----------


def digest(args):
    inlay = Inlay()
    state = read_json(STATE, {})
    started = now()
    since = parse_time(args.since) if args.since else parse_time(state["lastReview"]) if state.get("lastReview") else started - timedelta(days=7)
    lookback = min(since, started - timedelta(days=args.lookback_days))
    history = inlay.generations(lookback)
    window = [g for g in history if parse_time(g["createdAt"]) >= since]
    snapshot = inlay.preferences()
    prefs = snapshot["preferences"]

    recurring = defaultdict(list)
    for take in history:
        if take.get("status") != "completed" or not take.get("finalText"):
            continue
        for source, target in set((s.lower(), t) for s, t in swaps(heard(take), take["finalText"])):
            recurring[(source, target)].append(take)
    in_window = {key: takes for key, takes in recurring.items() if any(parse_time(t["createdAt"]) >= since for t in takes)}

    lines = [
        f"# Inlay dictation digest {iso(since)} -> {iso(started)}",
        "",
        f"{len(window)} takes in the window, {len(history)} in the {args.lookback_days}-day lookback. Preferences revision {snapshot['revision']}, prompt {len(prefs['proofreadingPrompt'].encode())}/{PROMPT_LIMIT} bytes, {len(entries(prefs))}/{MAX_TERMS} terms.",
        "",
        "## Proofreader swaps seen in the window",
        "",
        "heard -> written, with how many takes in the lookback made the same swap. The heard side is after the dictionary, so these are fixes the dictionary does not make yet.",
        "",
    ]
    for (source, target), takes in sorted(in_window.items(), key=lambda kv: -len(kv[1])):
        ids = ", ".join(short_id(t) for t in takes[-4:])
        lines.append(f"- {len(takes)}x `{source}` -> `{target}` ({ids})")
    if not in_window:
        lines.append("(none)")

    lines += ["", "## Takes in the window", "", "Final text as delivered. `heard` is shown when the proofreader did not apply, so dictionary-only text went out.", ""]
    for take in window:
        processing = take.get("textProcessing") or {}
        status = take.get("status")
        proof = processing.get("status")
        lines.append(f"### {short_id(take)} {take['createdAt']} {status}, proofreading {proof}")
        if processing.get("reason"):
            lines.append(f"reason: {processing['reason']}")
        if status != "completed":
            lines.append("")
            continue
        if proof != "applied":
            lines.append(f"heard: {heard(take)}")
        lines += [f"final: {take.get('finalText') or ''}", ""]

    lines += ["## Dictionary", ""]
    for entry in entries(prefs):
        aliases = ", ".join(entry["aliases"])
        lines.append(f"- {entry['term']}" + (f" <- {aliases}" if aliases else ""))
    lines += ["", "## Cleanup prompt, recognition section", "", recognition_section(prefs["proofreadingPrompt"]), ""]

    path = os.path.join(STATE_DIR, "digest.md")
    os.makedirs(STATE_DIR, exist_ok=True)
    text = "\n".join(lines) + "\n"
    open(path, "w").write(text)
    print(json.dumps({"digest": path, "started": iso(started), "since": iso(since), "takes": len(window), "swaps": len(in_window), "revision": snapshot["revision"]}))
    if window:
        print(text, end="")


# ---------- changes ----------


def slug(term, taken):
    base = re.sub(r"[^a-z0-9]+", "-", term.lower()).strip("-") or "term"
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}-{n}", n + 1
    return candidate


def find_entry(prefs, term):
    for entry in entries(prefs):
        if entry["term"].lower() == term.lower():
            return entry
    return None


def apply_changes(prefs, changes):
    """Return (new preferences, new aliases). Exits on the first change that cannot apply."""
    prefs = copy.deepcopy(prefs)
    added = []
    for change in changes:
        op = change.get("op")
        if not change.get("evidence"):
            fail(f"{op}: every change needs evidence (take ids and what was heard).")
        if op == "add_term":
            if find_entry(prefs, change["term"]):
                fail(f"add_term: {change['term']} is already in the dictionary; use add_alias.")
            taken = {e["id"] for e in entries(prefs)}
            aliases = change.get("aliases", [])
            prefs["dictionary"]["lists"][0]["entries"].append(
                {"id": slug(change["term"], taken), "term": change["term"], "aliases": aliases, "isPriority": False}
            )
            added += [(a, change["term"], change.get("force", False), change["evidence"]) for a in aliases]
        elif op == "add_alias":
            entry = find_entry(prefs, change["term"])
            if not entry:
                fail(f"add_alias: no term {change['term']}; use add_term.")
            entry["aliases"].append(change["alias"])
            added.append((change["alias"], entry["term"], change.get("force", False), change["evidence"]))
        elif op == "remove_alias":
            entry = find_entry(prefs, change["term"])
            if not entry or change["alias"] not in entry["aliases"]:
                fail(f"remove_alias: {change['term']} has no alias {change['alias']}.")
            entry["aliases"].remove(change["alias"])
        elif op == "replace_prompt":
            prompt = prefs["proofreadingPrompt"]
            if prompt.count(change["old"]) != 1:
                fail(f"replace_prompt: old text must appear exactly once, found {prompt.count(change['old'])}.")
            prefs["proofreadingPrompt"] = prompt.replace(change["old"], change["new"])
        else:
            fail(f"Unknown op {op}. Use add_term, add_alias, remove_alias or replace_prompt.")
    return prefs, added


def validation_errors(prefs):
    errors, owner = [], {}
    all_entries = entries(prefs)
    if len(all_entries) > MAX_TERMS:
        errors.append(f"{len(all_entries)} terms, the limit is {MAX_TERMS}.")
    for entry in all_entries:
        if len(entry["aliases"]) > MAX_ALIASES:
            errors.append(f"{entry['term']} has {len(entry['aliases'])} aliases, the limit is {MAX_ALIASES}.")
        for spelling in [entry["term"], *entry["aliases"]]:
            if spelling != spelling.strip() or not spelling or "\n" in spelling:
                errors.append(f"{spelling!r} must be one nonempty line without surrounding spaces.")
            key = spelling.casefold()
            if key in owner and owner[key] != entry["term"]:
                errors.append(f"{spelling} would map to both {owner[key]} and {entry['term']}.")
            owner.setdefault(key, entry["term"])
    size = len(prefs["proofreadingPrompt"].encode())
    if size > PROMPT_LIMIT:
        errors.append(f"The cleanup prompt would be {size} bytes, the limit is {PROMPT_LIMIT}.")
    return errors


def english_words():
    try:
        return {line.strip().lower() for line in open("/usr/share/dict/words")}
    except FileNotFoundError:
        return set()


def collisions(added, history):
    """For each new alias: takes where it was heard, takes where the final text kept it (minus the ones the evidence cites as the mishearing), and whether it is an English word."""
    english = english_words()
    report = []
    for alias, term, force, evidence in added:
        pattern = phrase_pattern(alias)
        hits = [t for t in history if pattern.search(heard(t))]
        kept = [short_id(t) for t in hits if pattern.search(t.get("finalText") or "")]
        cited = [k for k in kept if k.lower() in evidence.lower()]
        report.append({
            "alias": alias, "term": term, "heard": len(hits), "kept": [k for k in kept if k not in cited], "cited": cited,
            "englishWord": " " not in alias and alias.lower() in english, "force": force,
        })
    return report


def load_changes(path):
    changes = json.load(open(path))
    return changes["changes"] if isinstance(changes, dict) else changes


def check(args, write=False):
    inlay = Inlay()
    changes = load_changes(args.changes)
    snapshot = inlay.preferences()
    prefs, added = apply_changes(snapshot["preferences"], changes)
    errors = validation_errors(prefs)
    history = inlay.generations(now() - timedelta(days=90))
    report = collisions(added, history)
    for item in report:
        if item["kept"] and not item["force"]:
            errors.append(
                f"alias {item['alias']!r} -> {item['term']}: the final text kept {item['alias']!r} as a real word in {len(item['kept'])} take(s) "
                f"({', '.join(item['kept'][:5])}). Read them: cite the ones that are this mishearing in the evidence, narrow the alias, or set \"force\": true."
            )
        if item["englishWord"] and not item["force"]:
            errors.append(
                f"alias {item['alias']!r} -> {item['term']}: {item['alias']!r} is an English word, so the dictionary would rewrite it everywhere. "
                "Use a longer phrase or a prompt example, or set \"force\": true if Thalles never says it."
            )
    size = len(prefs["proofreadingPrompt"].encode())
    if errors or not write:
        print(json.dumps({"revision": snapshot["revision"], "aliases": report, "promptBytes": size, "errors": errors}, ensure_ascii=False, indent=1))
    if errors:
        sys.exit(1)
    if not write:
        return

    backup = os.path.join(STATE_DIR, "backups", f"rev-{snapshot['revision']}.json")
    write_json(backup, snapshot)
    saved = inlay.save_preferences({"revision": snapshot["revision"], "preferences": prefs})
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(CHANGELOG, "a") as f:
        f.write(json.dumps({"at": iso(now()), "from": snapshot["revision"], "to": saved["revision"], "backup": backup, "changes": changes}, ensure_ascii=False) + "\n")
    print(f"saved revision {saved['revision']} (backup of {snapshot['revision']} at {backup})")


def revert(args):
    inlay = Inlay()
    if args.revision is None:
        log = [json.loads(line) for line in open(CHANGELOG)] if os.path.exists(CHANGELOG) else []
        if not log:
            fail("Nothing to revert: the changelog is empty.")
        args.revision = log[-1]["from"]
    backup = os.path.join(STATE_DIR, "backups", f"rev-{args.revision}.json")
    if not os.path.exists(backup):
        fail(f"No backup at {backup}.")
    current = inlay.preferences()
    restored = json.load(open(backup))["preferences"]
    saved = inlay.save_preferences({"revision": current["revision"], "preferences": restored})
    with open(CHANGELOG, "a") as f:
        f.write(json.dumps({"at": iso(now()), "from": current["revision"], "to": saved["revision"], "revertedTo": args.revision}) + "\n")
    print(f"restored the revision {args.revision} preferences as revision {saved['revision']}")


def grep(args):
    pattern = re.compile(args.regex, re.I)
    for take in Inlay().generations(now() - timedelta(days=args.days)):
        for label, text in (("heard", heard(take)), ("final", take.get("finalText") or "")):
            for m in pattern.finditer(text):
                print(short_id(take), take["createdAt"][:10], label, repr(text[max(0, m.start() - 70):m.end() + 50]))


def mark(args):
    state = read_json(STATE, {})
    state["lastReview"] = args.at or iso(now())
    write_json(STATE, state)
    print(f"marked {state['lastReview']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    d = sub.add_parser("digest")
    d.add_argument("--since")
    d.add_argument("--lookback-days", type=int, default=30)
    d.set_defaults(run=digest)
    c = sub.add_parser("check")
    c.add_argument("changes")
    c.set_defaults(run=lambda a: check(a, write=False))
    a = sub.add_parser("apply")
    a.add_argument("changes")
    a.set_defaults(run=lambda a: check(a, write=True))
    r = sub.add_parser("revert")
    r.add_argument("--revision", type=int)
    r.set_defaults(run=revert)
    g = sub.add_parser("grep")
    g.add_argument("regex")
    g.add_argument("--days", type=int, default=90)
    g.set_defaults(run=grep)
    m = sub.add_parser("mark")
    m.add_argument("--at")
    m.set_defaults(run=mark)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
