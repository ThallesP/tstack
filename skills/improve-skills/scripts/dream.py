"""Dreaming for /improve-skills: turn the user's own corrections into proposed rule edits.

  dream.py collect [--since ISO]       digest of what the user typed in T3 Code since the last review
  dream.py grep REGEX [--days N]       every message the user typed that matches, to see what repeats
  dream.py context MESSAGE_ID          the conversation around one message
  dream.py propose FILE.json           check proposals and write the brief for the judge
  dream.py judge FILE.json             record the judge's verdicts, keep the best 5 as pending
  dream.py show                        pending proposals with their diff, quotes and verdict
  dream.py approve ID...               apply pending proposals (only after the user said so)
  dream.py revise ID FILE              swap in the user's own wording, then show the new diff
  dream.py deny ID... [--reason TEXT]  drop pending proposals and never accept them again
  dream.py mark --at ISO               record a finished review

Everything printed or written is redacted first. State lives in ~/.local/state/tstack/improve-skills/.
"""
import argparse, difflib, json, os, re, shutil, sqlite3, subprocess, sys
from datetime import datetime, timedelta, timezone

HOME = os.path.expanduser("~")
T3_DB = os.environ.get("T3_DB", os.path.join(HOME, ".t3/userdata/statev2.sqlite"))
STATE_DIR = os.environ.get("DREAM_STATE", os.path.join(HOME, ".local/state/tstack/improve-skills"))
REPO = os.environ.get("DREAM_REPO", "/work/tstack")
GLOBAL_RULES = os.environ.get("DREAM_RULES", f"{HOME}/.claude/CLAUDE.md:{HOME}/.codex/AGENTS.md").split(":")
PRIVATE_WORDS = os.path.join(HOME, ".config/improve-skills/private-words.txt")
KEEP = 5
MIN_SCORE = 6
MAX_ADDED_CHARS = 1200
MAX_ADDED_CHARS_GLOBAL = 150
PATTERNS = ("corrected", "repeated", "annoyed")

SECRETS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "[secret]"),
    (re.compile(r"\b(sk|pk|rk|whsec|re|gsk|xai|npm|glpat|dop_v1|fo1|tvly|exa)[-_][A-Za-z0-9_-]{16,}"), "[secret]"),
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|xox[a-z]-[\w-]{10,}|A[KS]IA[0-9A-Z]{16}|AIza[\w-]{30,}|tskey-[\w-]{10,})"), "[secret]"),
    (re.compile(r"\beyJ[\w-]{10,}(\.[\w-]+){0,2}"), "[secret]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{12,}"), r"\1 [secret]"),
    (re.compile(r"(://[^/\s:@]*:)[^@\s/]+@"), r"\1[secret]@"),
    (re.compile(r"(/api/(webhooks|hooks)/[^/\s]+/)[\w-]+"), r"\1[secret]"),
    (re.compile(r"(?i)([?&](token|key|secret|sig|signature|code|password)=)[^&\s]+"), r"\1[secret]"),
    (re.compile(r"(?i)\b([\w-]*(?:password|passwd|senha|secret|token|api[_-]?key|private[_-]?key|passphrase|seed phrase|pin)\"?\s*[:=]\s*\"?)(?!\[secret\])[^\s\"',;]{4,}"), r"\1[secret]"),
    (re.compile(r"(?i)\b((?:password|passwd|senha|passphrase|pin)\s+(?:is|é)\s+)(?!\[secret\])[^\s\"',;]{4,}"), r"\1[secret]"),
    (re.compile(r"\b0x[0-9a-fA-F]{64}\b"), "[hex64]"),
    (re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"), "[cpf]"),
    (re.compile(r"\b(?:\d{4}[ -]){3}\d{4}\b"), "[card]"),
    (re.compile(r"\b(?=[\w+=-]*[a-z])(?=[\w+=-]*[A-Z])(?=[\w+=-]*\d)[A-Za-z0-9_+=-]{32,}"), "[secret]"),
]
PRIVATE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b|[\w.+-]+@[\w-]+\.[\w.]+|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|/home/\w+")


def redact(text):
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return text


def now():
    return datetime.now(timezone.utc)


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def fail(message):
    sys.exit(f"dream: {message}")


def path(name):
    return os.path.join(STATE_DIR, name)


def read(name, default):
    try:
        with open(path(name)) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_text(target, text):
    tmp = target + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    if os.path.exists(target):
        shutil.copymode(target, tmp)
    os.replace(tmp, target)


def write(name, value):
    write_text(path(name), json.dumps(value, ensure_ascii=False, indent=1))


def log(event, proposal, **extra):
    with open(path("log.jsonl"), "a") as f:
        f.write(json.dumps({"at": iso(now()), "event": event, **proposal, **extra}, ensure_ascii=False) + "\n")


def squash(text):
    return re.sub(r"\s+", " ", text).strip().lower()


# --- the user's messages -----------------------------------------------------------------------

def database():
    if not os.path.exists(T3_DB):
        fail(f"no T3 Code database at {T3_DB}")
    return sqlite3.connect(f"file:{T3_DB}?mode=ro", uri=True, timeout=30)


def typed_text(payload):
    """What the user typed in a message, without pasted blocks and attachment links."""
    text = payload.get("text") or ""
    text = re.sub(r"<pasted_content\b.*?</pasted_content[^>]*>", "[pasted]", text, flags=re.S)
    text = re.sub(r"!?\[[^\]]*\]\(t3-context://[^)]*\)", "[attached]", text)
    text = re.sub(r"\[[^\]]*\]\(t3-citation://[^)]*\)", "[quoted the agent]", text)
    comments = [r["text"] for r in (payload.get("context") or {}).get("records", []) if r.get("kind") == "review-comment" and r.get("text")]
    return "\n".join([text.strip(), *comments]).strip()


def typed_messages(db, since):
    """Messages a person typed (never scheduled prompts, agents, PR updates), outside this skill's own threads."""
    rows = db.execute(
        """select m.message_id, m.thread_id, m.created_at, m.payload_json, t.title, t.provider_instance_id
           from orchestration_v2_projection_messages m join orchestration_v2_projection_threads t using (thread_id)
           where m.role = 'user' and m.created_at >= ?
             and m.thread_id not in (select thread_id from orchestration_v2_projection_messages
                                     where role = 'user' and json_extract(payload_json, '$.text') like '/improve-skills%')
           order by m.created_at""", (since,))
    for message_id, thread_id, at, payload, title, provider in rows:
        payload = json.loads(payload)
        if payload.get("createdBy") != "user" or payload.get("creationSource") == "server":
            continue
        text = redact(typed_text(payload))
        if text:
            yield {"id": message_id, "thread": thread_id, "at": at, "text": text, "title": redact(title or ""), "provider": provider}


def reply_before(db, message):
    row = db.execute(
        """select payload_json from orchestration_v2_projection_messages
           where thread_id = ? and role = 'assistant' and created_at < ? order by created_at desc limit 1""",
        (message["thread"], message["at"])).fetchone()
    return redact(json.loads(row[0]).get("text") or "").strip() if row else ""


def find_message(db, prefix):
    if len(prefix) < 8:
        fail(f"message id {prefix!r} is too short")
    rows = db.execute("select message_id, created_at from orchestration_v2_projection_messages where role = 'user' and substr(message_id, 1, ?) = ? limit 2",
                      (len(prefix), prefix)).fetchall()
    if len(rows) != 1:
        return None
    return next((m for m in typed_messages(db, rows[0][1]) if m["id"] == rows[0][0]), None)


def collect(args):
    started = iso(now())
    since = args.since or read("state.json", {}).get("last_review") or iso(now() - timedelta(days=1))
    db = database()
    threads = {}
    for message in typed_messages(db, since):
        threads.setdefault(message["thread"], []).append(message)
    out = [f"# What the user typed since {since}\n"]
    denied, pending = read("denied.json", []), read("pending.json", [])
    out.append("## Denied before: never propose these or a rewording of them\n")
    out += [f"- {p['target']}: {p['title']}" + (f" (reason: {p['reason']})" if p.get("reason") else "") for p in denied] or ["none"]
    out.append("\n## Already waiting for the user\n")
    out += [f"- {p['id']} {p['target']}: {p['title']}" for p in pending] or ["none"]
    out.append("\n## Threads\n")
    for messages in threads.values():
        out.append(f"### {messages[0]['title']} ({messages[0]['provider']})\n")
        for m in messages:
            before = squash_keep_case(reply_before(db, m))[-400:]
            out.append(f"- [{m['id']}] {m['at'][:16]}" + (f"\n  agent before: …{before}" if before else ""))
            out.append("  > " + m["text"][:3000].replace("\n", "\n  > ") + "\n")
    write_text(path("digest.md"), "\n".join(out))
    print(json.dumps({"digest": path("digest.md"), "since": since, "started": started, "threads": len(threads),
                      "messages": sum(map(len, threads.values())), "pending": len(pending), "denied": len(denied)}))


def squash_keep_case(text):
    return re.sub(r"\s+", " ", text).strip()


def grep(args):
    pattern = re.compile(args.regex, re.I)
    for m in typed_messages(database(), iso(now() - timedelta(days=args.days))):
        if pattern.search(m["text"]):
            print(f"[{m['id']}] {m['at'][:16]} {m['title'][:50]}\n  > {squash_keep_case(m['text'])[:500]}")


def context(args):
    db = database()
    message = find_message(db, args.message)
    if not message:
        fail(f"no typed message {args.message}")
    before = db.execute("""select role, created_at, payload_json from orchestration_v2_projection_messages
                           where thread_id = ? and created_at <= ? order by created_at desc limit 5""", (message["thread"], message["at"])).fetchall()
    after = db.execute("""select role, created_at, payload_json from orchestration_v2_projection_messages
                          where thread_id = ? and created_at > ? order by created_at limit 4""", (message["thread"], message["at"])).fetchall()
    for role, at, payload in [*reversed(before), *after]:
        print(f"## {role} {at[:16]}\n{redact(json.loads(payload).get('text') or '')[:2500]}\n")


# --- proposals -----------------------------------------------------------------------------------

def git(*args, cwd=REPO):
    done = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    if done.returncode:
        fail(f"git {' '.join(args[:3])}: {done.stderr.strip()}")
    return done.stdout


def upstream_skills():
    return set(git("ls-tree", "--name-only", "upstream/main:skills").split())


def target_text(target):
    if target == "CLAUDE.md":
        with open(GLOBAL_RULES[0]) as f:
            return f.read()
    return git("show", f"origin/main:{target}")


def edited(text, proposal):
    if not proposal["old"]:
        return text.rstrip("\n") + "\n\n" + proposal["new"].strip("\n") + "\n"
    return text.replace(proposal["old"], proposal["new"])


def similar(a, b):
    return a["target"] == b["target"] and difflib.SequenceMatcher(None, squash(a["new"]), squash(b["new"]), autojunk=False).ratio() > 0.6


def private_words():
    try:
        with open(PRIVATE_WORDS) as f:
            return [w.strip().lower() for w in f if w.strip() and not w.startswith("#")]
    except FileNotFoundError:
        return []


def problem(db, proposal, theirs, denied, pending):
    """Why a proposal can't go to the judge, or None."""
    for field in ("title", "target", "new", "why"):
        if not isinstance(proposal.get(field), str) or not proposal[field].strip():
            return f"missing {field}"
    if not isinstance(proposal.setdefault("old", ""), str):
        return "old must be text"
    if proposal.get("pattern") not in PATTERNS:
        return f"pattern must be one of {', '.join(PATTERNS)}"

    quotes = proposal.get("evidence") or []
    if not quotes:
        return "no quote, no proposal"
    for item in quotes:
        quote = (item.get("quote") or "").strip()
        if len(quote) < 8:
            return f"quote too short: {quote!r}"
        message = find_message(db, item.get("message") or "")
        if not message:
            return f"message {item.get('message')} is not one the user typed"
        if squash(quote) not in squash(message["text"]):
            return f"not the user's exact words in {item['message']}: {quote!r}"
        item["at"], item["thread"] = message["at"], message["title"]

    target = proposal["target"]
    if target != "CLAUDE.md":
        parts = target.split("/")
        if len(parts) < 3 or parts[0] != "skills" or ".." in parts or not target.endswith(".md"):
            return "target must be CLAUDE.md or a .md file under skills/<name>/"
        if parts[1] in theirs:
            return f"{parts[1]} comes from upstream: put the preference in CLAUDE.md"
        published = f"{proposal['title']}\n{proposal['new']}"
        if PRIVATE.search(published):
            return "the repo is public: address, email, id or home path in the title or new text"
        for word in private_words():
            if re.search(rf"\b{re.escape(word)}", published, re.I):
                return f"the repo is public: {word!r} is a private word"
        if any(squash(item["quote"]) in squash(published) for item in quotes):
            return "the repo is public: don't put the user's quote in the title or new text"
        if subprocess.run(["git", "-C", REPO, "cat-file", "-e", f"origin/main:{target}"], capture_output=True).returncode:
            return f"{target} doesn't exist on origin/main"
    if redact(proposal["new"]) != proposal["new"] or redact(proposal["title"]) != proposal["title"]:
        return "looks like it contains a secret"
    if proposal["old"] and (count := target_text(target).count(proposal["old"])) != 1:
        return f"old text is in {target} {count} times, needs exactly 1"
    if target == "CLAUDE.md" and proposal["pattern"] != "annoyed":
        return "CLAUDE.md is only for what annoyed the user: put it in a skill or leave it out"
    limit = MAX_ADDED_CHARS_GLOBAL if target == "CLAUDE.md" else MAX_ADDED_CHARS
    if len(proposal["new"]) - len(proposal["old"]) > limit:
        return f"not a small edit: adds more than {limit} characters"

    for past in denied:
        if similar(proposal, past):
            return f"denied before: {past['title']}"
        shared = {squash(e["quote"]) for e in past["evidence"]} & {squash(e["quote"]) for e in quotes}
        if shared:
            return f"rests on a quote whose proposal was denied: {past['title']}"
    if any(similar(proposal, p) for p in pending):
        return "already waiting for the user"
    return None


def diff(proposal):
    text = target_text(proposal["target"])
    if proposal["old"] and text.count(proposal["old"]) != 1:
        return "(the file changed since: this edit no longer applies)"
    lines = difflib.unified_diff(text.splitlines(), edited(text, proposal).splitlines(), proposal["target"], proposal["target"], lineterm="", n=1)
    return "\n".join(lines)


def render(proposal, exact=False):
    out = [f"### {proposal['id']}: {proposal['title']}", f"`{proposal['target']}`, {proposal['pattern']}. {proposal['why']}", ""]
    out += [f"> {squash_keep_case(e['quote'])} ({e['at'][:10]}, {e['thread']})\n" for e in proposal["evidence"]]
    out += ["````diff", diff(proposal), "````"]
    if exact:
        out += ["Exact replacement text (`new`):", "````", proposal["new"], "````"]
    if "score" in proposal:
        out.append(f"Judge: {proposal['score']}/10. {proposal['reason']}")
    return "\n".join(out)


JUDGE = """# Judge these proposed rule edits

Each one changes the standing instructions a user's coding agents read in every session. Another model wrote them from
the user's own messages. You are the second opinion: don't edit anything, don't start subagents.

Score each from 0 to 10. High means: the quotes really show the user correcting an agent, repeating themselves or
getting annoyed; the edit would have prevented it; it holds beyond that one task; it is short, clear and doesn't
contradict or repeat the file it goes into. Read the target file around the edit (`git -C {repo} show origin/main:<path>`
for a skill, `{rules}` for CLAUDE.md).

When the pattern is real but the edit says more than the quotes support, don't reject it: put a narrower replacement for
the edit's added text in "new" (the whole replacement text, not a diff), a matching "title", and score that version. The user decides in the end.
Set keep to false only when the quotes are about one task and nothing more, the file already says it, it rewords something
denied below, or a skill's text names an employer, a client, a host or anything personal (that repo is public).

Reply with only this JSON, one entry per proposal:
[{{"id": "P1", "score": 7, "keep": true, "reason": "one sentence", "new": "only when you narrowed it", "title": "same"}}]

## Denied by the user before

{denied}

## Proposals

{proposals}
"""


def propose(args):
    with open(args.file) as f:
        proposals = json.load(f)
    git("fetch", "-q", "origin")
    db, theirs, denied, pending = database(), upstream_skills(), read("denied.json", []), read("pending.json", [])
    state, accepted = read("state.json", {}), []
    for proposal in proposals:
        why_not = problem(db, proposal, theirs, denied, pending + accepted)
        if why_not:
            print(f"REFUSED {proposal.get('title')}: {why_not}")
            continue
        state["next_id"] = state.get("next_id", 0) + 1
        accepted.append({**{k: proposal[k] for k in ("title", "target", "pattern", "old", "new", "why", "evidence")}, "id": f"P{state['next_id']}"})
    write("state.json", state)
    write("unjudged.json", accepted)
    if not accepted:
        print("nothing to judge")
        return
    denied_list = "\n".join(f"- {p['target']}: {p['title']}" for p in denied) or "none"
    write_text(path("judge-brief.md"), JUDGE.format(repo=REPO, rules=GLOBAL_RULES[0], denied=denied_list, proposals="\n\n".join(render(p, exact=True) for p in accepted)))
    print(f"{len(accepted)} to judge: {', '.join(p['id'] for p in accepted)}\nbrief: {path('judge-brief.md')}")


def judge(args):
    with open(args.file) as f:
        verdicts = {v["id"]: v for v in json.load(f)}
    unjudged = read("unjudged.json", [])
    missing = [p["id"] for p in unjudged if not isinstance(verdicts.get(p["id"], {}).get("score"), (int, float))]
    if missing or not unjudged:
        fail(f"no verdict for {', '.join(missing)}" if missing else "nothing is waiting for a verdict")
    db, theirs, denied = database(), upstream_skills(), read("denied.json", [])
    for p in unjudged:
        v = verdicts[p["id"]]
        if v.get("new"):
            narrowed = {**p, "new": str(v["new"]), "title": str(v.get("title") or p["title"])}
            if why_not := problem(db, narrowed, theirs, denied, []):
                print(f"{p['id']}: kept the original text, the judge's version was refused: {why_not}")
            else:
                p.update(new=narrowed["new"], title=narrowed["title"])
        p.update(score=v["score"], reason=redact(str(v.get("reason", ""))), keep=v.get("keep") is True and v["score"] >= MIN_SCORE)
    ranked = sorted(read("pending.json", []) + [p for p in unjudged if p["keep"]], key=lambda p: -p["score"])
    for p in [p for p in unjudged if not p["keep"]] + ranked[KEEP:]:
        log("dropped", p)
        print(f"dropped {p['id']} ({p['score']}/10) {p['title']}: {p['reason']}")
    write("pending.json", ranked[:KEEP])
    write("unjudged.json", [])
    for p in ranked[:KEEP]:
        print(f"pending {p['id']} ({p['score']}/10) {p['title']}")


def show(args):
    pending = read("pending.json", [])
    if any(p["target"] != "CLAUDE.md" for p in pending):
        git("fetch", "-q", "origin")
    print("\n\n".join(map(render, pending)) or "nothing pending")


# --- the user's decision -------------------------------------------------------------------------

def take(ids):
    pending = {p["id"]: p for p in read("pending.json", [])}
    unknown = [i for i in ids if i not in pending]
    if unknown:
        fail(f"not pending: {', '.join(unknown)}")
    return [pending[i] for i in dict.fromkeys(ids)]


def settle(proposal):
    write("pending.json", [p for p in read("pending.json", []) if p["id"] != proposal["id"]])


def apply_global(proposal):
    texts = {}
    for target in GLOBAL_RULES:
        with open(target) as f:
            texts[target] = f.read()
        if proposal["old"] and texts[target].count(proposal["old"]) != 1:
            return f"{target} changed since, the edit no longer applies"
    os.makedirs(path("backups"), exist_ok=True)
    for target, text in texts.items():
        shutil.copy2(target, path(f"backups/{proposal['id']}-{os.path.basename(target)}"))
        write_text(target, edited(text, proposal))
    return None


def approve(args):
    proposals = take(args.ids)
    stale = []
    for p in [p for p in proposals if p["target"] == "CLAUDE.md"]:
        if why_not := apply_global(p):
            stale.append(f"{p['id']}: {why_not}")
            continue
        settle(p)
        log("approved", p)
        print(f"applied {p['id']} to {' and '.join(GLOBAL_RULES)}")

    committed = []
    skills = [p for p in proposals if p["target"] != "CLAUDE.md"]
    if skills:
        git("fetch", "-q", "origin")
        tree = os.path.join(REPO, ".worktrees", f"dream-{now():%Y%m%d%H%M%S}")
        git("worktree", "add", "-q", "--detach", tree, "origin/main")
        try:
            for p in skills:
                target = os.path.join(tree, p["target"])
                with open(target) as f:
                    text = f.read()
                if p["old"] and text.count(p["old"]) != 1:
                    stale.append(f"{p['id']}: {p['target']} changed since, the edit no longer applies")
                    continue
                write_text(target, edited(text, p))
                git("commit", "-qam", f"{p['target'].split('/')[1]}: {p['title']}\n\nCo-Authored-By: Claude Code <noreply@anthropic.com>", cwd=tree)
                committed.append((p, git("rev-parse", "--short", "HEAD", cwd=tree).strip()))
            if committed:
                git("push", "-q", "origin", "HEAD:main", cwd=tree)
        finally:
            git("worktree", "remove", "--force", tree)
        for p, sha in committed:
            settle(p)
            log("approved", p, commit=sha)
            print(f"pushed {p['id']} as {sha}")
        if committed:
            git("pull", "-q", "--ff-only")
            subprocess.run([os.path.join(REPO, "install.sh")], check=True)
    if stale:
        fail("still pending, " + "; ".join(stale))


def revise(args):
    """The user worded it differently: keep the evidence and the verdict, swap the text."""
    pending = read("pending.json", [])
    proposal = next((p for p in pending if p["id"] == args.id), None) or fail(f"not pending: {args.id}")
    with open(args.file) as f:
        proposal["new"] = f.read().strip("\n")
    git("fetch", "-q", "origin")
    if why_not := problem(database(), proposal, upstream_skills(), [], []):
        fail(why_not)
    write("pending.json", pending)
    print(render(proposal))


def deny(args):
    denied = read("denied.json", [])
    for p in take(args.ids):
        denied.append({**p, "reason": args.reason or "", "denied_at": iso(now())})
        write("denied.json", denied)
        settle(p)
        log("denied", p, denied_because=args.reason or "")
        print(f"denied {p['id']}, it won't come back")


def mark(args):
    write("state.json", {**read("state.json", {}), "last_review": args.at})
    print(f"marked {args.at}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)

    def command(run, *arguments):
        sub = commands.add_parser(run.__name__)
        for names, options in arguments:
            sub.add_argument(*names, **options)
        sub.set_defaults(run=run)

    command(collect, (["--since"], {}))
    command(grep, (["regex"], {}), (["--days"], {"type": int, "default": 30}))
    command(context, (["message"], {}))
    command(propose, (["file"], {}))
    command(judge, (["file"], {}))
    command(show)
    command(approve, (["ids"], {"nargs": "+"}))
    command(revise, (["id"], {}), (["file"], {}))
    command(deny, (["ids"], {"nargs": "+"}), (["--reason"], {}))
    command(mark, (["--at"], {"required": True}))
    args = parser.parse_args()
    os.umask(0o077)
    os.makedirs(STATE_DIR, exist_ok=True)
    args.run(args)


if __name__ == "__main__":
    main()
