"""Digest recent Claude Code and Codex sessions for /improve-skills.

Writes digest.md with: skills used, the user's own messages (with the agent
reply they answered), and commands/scripts agents ran by hand in two or more
runs. A run is a session on one day, so a scheduled thread that reruns
daily counts once per day. Repeats are counted over a lookback window but
only reported when they show up again inside the review window.

  digest.py [--since ISO] [--lookback-days N] [--out DIR]   write the digest
  digest.py --mark [--at ISO]                                record a finished review
"""
import argparse, glob, hashlib, json, os, re, sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

HOME = os.path.expanduser("~")
STATE = os.path.join(HOME, ".local/state/tstack/improve-skills.json")
SELF = "improve-skills"

NOISE = re.compile(
    r"^(<local-command|<system-reminder|<environment_context|<user_instructions|# AGENTS\.md|<INSTRUCTIONS>"
    r"|<task-notification|<cross-session|Caveat:|\[Request interrupted|Act as the review sub-agent"
    r"|Delegated task node:|You are one of two independent reviewers|Provider context handoff|Context handoff"
    r"|You are a |You are reviewing|Generate a title that will help|You generate concise git branch names)"
)
SCRIPT_EXT = re.compile(r"\.(py|ts|mts|mjs|js|sh|go)$")
SCRATCH = re.compile(r"^(/tmp/|/work/tmp|" + re.escape(HOME) + r"/(work/tmp|\.cache/|tmp/|scratch)|.*/scratch/)")


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def now():
    return datetime.now(timezone.utc)


def read_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def text_of(content):
    if isinstance(content, str):
        return content
    out = []
    for b in content or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "tool_result":
            return None
        if b.get("type") in ("text", "input_text", "output_text"):
            out.append(b.get("text", ""))
    return "\n".join(out)


def strip_reminders(t):
    return re.sub(r"<system-reminder>.*?</system-reminder>", "", t, flags=re.S).strip()


def shape(cmd):
    """Normalize a command so reruns with different ids/paths/numbers collide."""
    s = cmd.strip()
    s = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<uuid>", s)
    s = re.sub(r"\b[0-9a-f]{7,40}\b", "<hex>", s)
    s = re.sub(r"\d+", "N", s)
    s = re.sub(r"(/tmp|/work/tmp[\w-]*|~/.cache)/[\w./-]+", r"\1/<path>", s)
    s = re.sub(r"\s+", " ", s)
    return s[:220]


READ = re.compile(r"^(cd|pwd|cat|nl|head|tail|echo|printf|ls|wc|true|sleep|sed -n|rg --files|git (-C \S+ )?(diff|log|show|status|rev-parse))\b")
SKILL_SCRIPT = re.compile(r"^(python3? (-I )?)?\S*/skills/[\w-]+/scripts/")
SCRIPTS_VAR = re.compile(r"^(\w+)=(\S*/skills/[\w-]+/scripts(/[\w.-]+)?/?)$")


def nothing_to_script(cmd):
    """Plain reads (cat, nl, git diff...), at most one call of an existing skill script among them: nothing new to script.
    `S=~/.agents/skills/x/scripts; python3 -I $S/y.py` and `D=…/scripts/desk; sleep 3; $D shot` count as that one call."""
    if "<<" in cmd:
        return False
    parts = [p.strip() for p in re.split(r"&&|\|\||[;|\n]", cmd) if p.strip()]
    dirs = {m.group(1): m.group(2).rstrip("/") for m in map(SCRIPTS_VAR.match, parts) if m}
    for var, path in dirs.items():
        parts = [re.sub(r"\$\{?" + var + r"\b\}?", lambda _: path, p) for p in parts if not SCRIPTS_VAR.match(p)]
    rest = [p for p in parts if not READ.match(p)]
    return not rest or (len(rest) == 1 and SKILL_SCRIPT.match(rest[0]) is not None)


def script_body(cmd):
    """Body of an inline heredoc script (python/node/bun/bash), if any. A heredoc holding plain JSON is data, not a script."""
    m = re.search(r"(python3?|node|bun|bash|sh|tsx|deno)[^\n]*<<-?\s*'?\"?(\w+)'?\"?\n(.*?)\n\2\b", cmd, flags=re.S)
    if not m or m.group(3).count("\n") < 4:
        return None
    try:
        json.loads(m.group(3))
        return None
    except ValueError:
        return m.group(1), m.group(3)


def lines_key(body):
    return frozenset(l.strip() for l in body.splitlines() if len(l.strip()) > 6)


class Session:
    def __init__(self, harness, path, project):
        self.harness, self.path, self.project = harness, path, project
        self.id = os.path.basename(path).rsplit(".", 1)[0][-36:]
        self.first = self.last = ""
        self.skills = defaultdict(int)
        self.messages = []  # (ts, prev_assistant_tail, text)
        self.commands = []  # (ts, cmd)
        self.scripts = []  # (ts, kind, label, body)

    def seen(self, ts):
        if ts:
            self.first = min(self.first or ts, ts)
            self.last = max(self.last, ts)


def parse_claude(path, known):
    s = Session("claude", path, os.path.basename(os.path.dirname(path)))
    last_asst = ""
    for line in open(path, errors="ignore"):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("isSidechain"):
            continue
        ts = d.get("timestamp", "")
        s.seen(ts)
        if d.get("cwd"):
            s.project = d["cwd"]
        msg = d.get("message") or {}
        if d.get("type") == "assistant":
            for b in msg.get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and b.get("text", "").strip():
                    last_asst = b["text"].strip()
                if b.get("type") != "tool_use":
                    continue
                inp = b.get("input") or {}
                name = b.get("name", "")
                if name == "Bash" and inp.get("command"):
                    s.commands.append((ts, inp["command"]))
                    body = script_body(inp["command"])
                    if body:
                        s.scripts.append((ts, body[0], "heredoc", body[1]))
                elif name == "Skill" and inp.get("skill"):
                    s.skills[inp["skill"].split(":")[-1]] += 1
                elif name == "Write" and SCRIPT_EXT.search(inp.get("file_path", "")):
                    fp = inp["file_path"]
                    if SCRATCH.match(fp):
                        s.scripts.append((ts, fp.rsplit(".", 1)[-1], fp, inp.get("content", "")))
        elif d.get("type") == "user" and not d.get("isMeta"):
            t = text_of(msg.get("content"))
            if not t:
                continue
            m = re.search(r"<command-name>/?([\w:-]+)</command-name>", t)
            if m:
                name = m.group(1).split(":")[-1]
                if name in known:
                    s.skills[name] += 1
                continue
            t = strip_reminders(t)
            if t and not NOISE.match(t):
                s.messages.append((ts, last_asst[-300:], t))
    return s


def parse_codex(path, known):
    s = Session("codex", path, "?")
    last_asst = ""
    for line in open(path, errors="ignore"):
        try:
            d = json.loads(line)
        except Exception:
            continue
        ts = d.get("timestamp", "")
        s.seen(ts)
        p = d.get("payload") or {}
        if d.get("type") == "session_meta":
            s.project = p.get("cwd", "?")
        if d.get("type") != "response_item":
            continue
        kind = p.get("type")
        if kind == "message":
            t = text_of(p.get("content"))
            if not t:
                continue
            if p.get("role") == "assistant":
                last_asst = t.strip()
            elif p.get("role") == "user":
                t = strip_reminders(t)
                if not t or NOISE.match(t):
                    continue
                for name in re.findall(r"[$/]([a-z0-9-]+)", t):
                    if name in known:
                        s.skills[name] += 1
                s.messages.append((ts, last_asst[-300:], t))
        elif kind in ("custom_tool_call", "function_call"):
            raw = p.get("input") or p.get("arguments") or ""
            cmds = []
            for m in re.finditer(r'cmd\s*:\s*"((?:[^"\\]|\\.)*)"', raw):
                try:
                    cmds.append(json.loads('"' + m.group(1) + '"'))
                except Exception:
                    cmds.append(m.group(1))
            if not cmds and raw.startswith("{"):
                try:
                    a = json.loads(raw)
                    c = a.get("cmd") or a.get("command")
                    if c:
                        cmds.append(" ".join(c) if isinstance(c, list) else c)
                except Exception:
                    pass
            for c in cmds:
                s.commands.append((ts, c))
                body = script_body(c)
                if body:
                    s.scripts.append((ts, body[0], "heredoc", body[1]))
    return s


def known_skills():
    names = set()
    for d in ("~/.agents/skills", "~/.claude/skills", "~/.codex/skills"):
        for p in glob.glob(os.path.expanduser(d) + "/*/SKILL.md"):
            names.add(os.path.basename(os.path.dirname(p)))
    return names


def load(lookback_start):
    known = known_skills()
    cutoff = lookback_start.timestamp()
    files = [("claude", f) for f in glob.glob(HOME + "/.claude/projects/*/*.jsonl")]
    files += [("codex", f) for f in glob.glob(HOME + "/.codex/sessions/**/*.jsonl", recursive=True)]
    out = []
    for harness, f in files:
        try:
            if os.path.getmtime(f) < cutoff:
                continue
        except OSError:
            continue
        s = (parse_claude if harness == "claude" else parse_codex)(f, known)
        if s.last >= iso(lookback_start) and SELF not in s.skills:
            out.append(s)
    return out


def repeats(sessions, since):
    """Command shapes and script clusters seen in >=2 runs (session, day), at least once since `since`."""
    cmd_hits = defaultdict(lambda: {"sessions": set(), "recent": False, "example": "", "projects": set()})
    for s in sessions:
        for ts, c in s.commands:
            k = shape(c)
            if len(c) < 60 or len(k) < 40 or nothing_to_script(c):
                continue
            h = cmd_hits[k]
            h["sessions"].add((s.id, ts[:10]))
            h["projects"].add(s.project)
            h["recent"] |= ts >= since
            if len(c) > len(h["example"]):
                h["example"] = c
    cmds = [(k, v) for k, v in cmd_hits.items() if len(v["sessions"]) >= 2 and v["recent"]]
    cmds.sort(key=lambda kv: -len(kv[1]["sessions"]))

    clusters = []  # {key, sessions, recent, example, label, projects}
    for s in sessions:
        for ts, kind, label, body in s.scripts:
            key = lines_key(body)
            if len(key) < 4:
                continue
            for c in clusters:
                if len(key & c["key"]) / len(key | c["key"]) >= 0.4:
                    break
            else:
                c = {"key": key, "sessions": set(), "recent": False, "example": body, "labels": set(), "projects": set()}
                clusters.append(c)
            c["sessions"].add((s.id, ts[:10]))
            c["projects"].add(s.project)
            c["labels"].add(f"{kind}:{label}")
            c["recent"] |= ts >= since
    scripts = [c for c in clusters if len(c["sessions"]) >= 2 and c["recent"]]
    scripts.sort(key=lambda c: -len(c["sessions"]))
    return cmds[:25], scripts[:15]


def write(sessions, since, lookback_start, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    recent = sorted((s for s in sessions if s.last >= since), key=lambda s: s.first)
    cmds, scripts = repeats(sessions, since)
    skills = defaultdict(int)
    for s in recent:
        for k, v in s.skills.items():
            skills[k] += v
    path = os.path.join(out_dir, "digest.md")
    with open(path, "w") as o:
        o.write(f"# Session digest\n\nReview window: since {since}. Repeat lookback: since {iso(lookback_start)}.\n")
        o.write(f"Sessions in window: {len(recent)} ({sum(s.harness == 'claude' for s in recent)} claude, "
                f"{sum(s.harness == 'codex' for s in recent)} codex). Sessions in lookback: {len(sessions)}.\n\n")
        o.write("## Skills used in window\n\n")
        for k, v in sorted(skills.items(), key=lambda kv: -kv[1]) or []:
            o.write(f"- {k}: {v}\n")
        if not skills:
            o.write("- none\n")
        o.write("\n## Commands run by hand in 2+ runs (a run is a session on one day)\n\n")
        for k, v in cmds:
            o.write(f"### {len(v['sessions'])} runs: `{k[:120]}`\n\nprojects: {', '.join(sorted(v['projects']))[:300]}\n\n```\n{v['example'][:800]}\n```\n\n")
        if not cmds:
            o.write("none\n\n")
        o.write("## Scripts written by hand in 2+ runs\n\n")
        for c in scripts:
            o.write(f"### {len(c['sessions'])} runs ({', '.join(sorted(c['labels']))[:200]})\n\n"
                    f"projects: {', '.join(sorted(c['projects']))[:300]}\n\n```\n{c['example'][:2500]}\n```\n\n")
        if not scripts:
            o.write("none\n\n")
        listed = [(s, [m for m in s.messages if m[0] >= since]) for s in recent]
        listed = [(s, msgs) for s, msgs in listed if msgs or s.skills]
        o.write("## Sessions in window\n\n")
        o.write(f"{len(recent) - len(listed)} sessions with no messages and no skills left out "
                "(headless reviewers, title prompts); their commands still count above.\n")
        for s, msgs in listed:
            o.write(f"\n### {s.harness} {s.project} [{s.id[:8]}] {s.first[:16]} → {s.last[:16]}\n")
            o.write(f"file: {s.path}\nskills: {dict(s.skills) or 'none'}\n")
            for ts, prev, t in msgs[:40]:
                o.write(f"\n- {ts[11:16]}")
                if prev:
                    o.write(f" (after: {prev.replace(chr(10), ' ')[-200:]!r})")
                o.write(f"\n  > {t[:1500].replace(chr(10), chr(10) + '  > ')}\n")
    return path, len(recent), len(cmds), len(scripts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since")
    ap.add_argument("--lookback-days", type=int, default=14)
    ap.add_argument("--out")
    ap.add_argument("--mark", action="store_true")
    ap.add_argument("--at")
    a = ap.parse_args()

    if a.mark:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        st = read_state()
        st["last_review"] = a.at or iso(now())
        json.dump(st, open(STATE, "w"), indent=2)
        print(f"marked {st['last_review']}")
        return

    since = a.since or read_state().get("last_review") or iso(now() - timedelta(days=1))
    lookback_start = min(now() - timedelta(days=a.lookback_days), datetime.fromisoformat(since.replace("Z", "+00:00")))
    out = a.out or os.path.join(HOME, ".cache/tstack/improve-skills", now().strftime("%Y-%m-%d-%H%M"))
    path, n, nc, ns = write(load(lookback_start), since, lookback_start, out)
    print(json.dumps({"digest": path, "since": since, "started": iso(now()), "sessions": n,
                      "repeated_commands": nc, "repeated_scripts": ns}))


if __name__ == "__main__":
    sys.exit(main())
