"""Read and drive the desktop through AT-SPI, the accessibility tree GNOME apps expose.

windows                 every app window, topmost first, with its screen origin
tree [WINDOW] [--text] [--all] [--limit N]
                        the window's controls as refs (e1, e2, ...) with screen coordinates
find TEXT [WINDOW]      controls whose name, value or description contains TEXT, offscreen ones too
do REF [ACTION]         runs the control's action (press, click, toggle, ...) without the mouse
focus REF               moves keyboard focus to the control
set REF TEXT            replaces an editable control's text
where REF               prints the control's screen center, "X Y"
rect [WINDOW]           prints the window's screen box, "X Y W H"

WINDOW is a ref from `windows` (w1), or part of an app name or window title. Default: the active window.
"""

import json
import os
import sys
import warnings

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib

# get_action_name is deprecated without a replacement in the Python bindings
warnings.filterwarnings("ignore", category=DeprecationWarning)
State = Atspi.StateType
refs_file = os.environ.get("AX_REFS", "/work/.claude-scratch/desk/refs.json")

# containers that only add depth: their children get listed instead
plain = {"filler", "panel", "section", "scroll pane", "internal frame", "viewport", "redundant object", "unknown", "layered pane", "glass pane", "root pane", "split pane"}
landmarks = {"heading", "dialog", "alert", "notification", "landmark", "page tab list", "menu bar", "tool bar", "status bar", "form"}
words = {"paragraph", "label", "static", "text", "caption", "description value", "block quote"}
preferred = ["press", "click", "activate", "jump", "toggle", "select", "doDefault"]


def apps():
    desktop = Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app is not None:
            yield app


def children(node):
    try:
        count = node.get_child_count()
    except Exception:
        return
    for i in range(count):
        try:
            child = node.get_child_at_index(i)
        except Exception:
            continue
        if child is not None:
            yield i, child


def has(node, state):
    return node.get_state_set().contains(state)


def shell_windows():
    """The compositor's own view of every window: real screen rects, bottom of the stack first."""
    shell = next((a for a in apps() if a.get_name() == "gnome-shell"), None)
    if shell is None:
        return []
    queue = [shell]
    while queue:
        node = queue.pop(0)
        if node.get_name() == "Window group":
            rects = []
            for _, w in children(node):
                if (w.get_name() or "").endswith("window"):
                    e = w.get_extents(Atspi.CoordType.SCREEN)
                    rects.append((e.x, e.y, e.width, e.height))
            return rects
        queue.extend(c for _, c in children(node))
    return []


def windows():
    """App windows with their screen origin, topmost first.

    On Wayland an app only knows its own coordinates, so each frame is matched to the compositor
    window of the same size (GTK4 surfaces carry an even shadow margin around the frame).
    """
    stack = shell_windows()
    frames = []
    for app in apps():
        if app.get_name() == "gnome-shell":
            continue
        for index, frame in children(app):
            if frame.get_role_name() not in ("frame", "window", "dialog", "alert", "file chooser"):
                continue
            e = frame.get_extents(Atspi.CoordType.WINDOW)
            if e.width <= 0 or e.height <= 0:
                continue
            frames.append({"app": app, "frame": frame, "index": index, "w": e.width, "h": e.height, "active": has(frame, State.ACTIVE)})

    claimed = set()
    for f in sorted(frames, key=lambda f: not f["active"]):
        fits = []
        for z, (x, y, w, h) in enumerate(stack):
            margin = w - f["w"]
            if margin == h - f["h"] and 0 <= margin <= 120 and margin % 2 == 0:
                fits.append((z, x + margin // 2, y + margin // 2))
        free = [c for c in fits if c[0] not in claimed] or fits
        if free:
            z, x, y = max(free)
            claimed.add(z)
            f.update(z=z, x=x, y=y)
        else:
            f.update(z=-1, x=None, y=None)

    shown = sorted((f for f in frames if f["z"] >= 0), key=lambda f: -f["z"])
    hidden = [f for f in frames if f["z"] < 0]
    for i, f in enumerate(shown + hidden, 1):
        f["ref"] = f"w{i}"
    return shown + hidden


def pick(wins, target):
    if not target:
        return next((w for w in wins if w["active"]), None) or (wins[0] if wins else None)
    for w in wins:
        if w["ref"] == target:
            return w
    needle = target.lower()
    for w in wins:
        if needle in (w["app"].get_name() or "").lower() or needle in (w["frame"].get_name() or "").lower():
            return w
    if needle in ("shell", "gnome-shell"):
        shell = next(a for a in apps() if a.get_name() == "gnome-shell")
        return {"app": shell, "frame": shell, "index": None, "x": 0, "y": 0, "w": 1920, "h": 1080, "active": False, "ref": "shell", "z": 0}
    return None


def no_match(target):
    """Why a named window isn't listed: a running app that started with accessibility off never joins the bus."""
    if not target:
        return "no windows"
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/comm") as f:
                comm = f.read().strip()
        except OSError:
            continue
        if target.lower() in comm.lower():
            return (f"{comm} is running but exposes no accessibility tree: it started while GNOME accessibility was off "
                    f"(desk start turns it on, so it will after {comm}'s next start). Use desk shot, without -w.")
    return f"no window matches {target!r}; run desk windows"


def window_line(w):
    where = f"@{w['x']},{w['y']} {w['w']}x{w['h']}" if w["x"] is not None else "minimized or hidden"
    flags = " active" if w["active"] else ""
    return f"{w['ref']} {w['app'].get_name()} {short(w['frame'].get_name())} {where}{flags}"


def short(text, limit=80):
    text = " ".join((text or "").split())
    return json.dumps(text[:limit] + ("…" if len(text) > limit else ""), ensure_ascii=False)


def actions(node):
    if node.get_action_iface() is None:
        return []
    return [Atspi.Action.get_action_name(node, i) for i in range(Atspi.Action.get_n_actions(node))]


def value(node):
    role = node.get_role_name()
    if role == "password text":
        return None
    if node.get_text_iface() is not None and (has(node, State.EDITABLE) or role in ("entry", "combo box", "spin button")):
        return Atspi.Text.get_text(node, 0, -1)
    if node.get_value_iface() is not None:
        return f"{Atspi.Value.get_current_value(node):g}"
    return None


def describe(node, role):
    name = node.get_name() or ""
    if not name and role in words and node.get_text_iface() is not None:
        name = Atspi.Text.get_text(node, 0, 200)
    out = f"{role} {short(name)}" if name.strip() else role
    v = value(node)
    if v:
        out += f" = {short(v, 60)}"
    states = node.get_state_set()
    for state, label in ((State.FOCUSED, "focused"), (State.CHECKED, "checked"), (State.SELECTED, "selected"), (State.PRESSED, "pressed")):
        if states.contains(state):
            out += f" {label}"
    if states.contains(State.EXPANDABLE):
        out += " expanded" if states.contains(State.EXPANDED) else " collapsed"
    if not states.contains(State.SENSITIVE) and not states.contains(State.ENABLED):
        out += " disabled"
    return out


def walk(win, include_text, onscreen_only, match=None, budget=6000):
    """Yields (depth, node, path, center, onscreen) for the controls worth listing."""
    seen = 0
    left, top, right, bottom = win["x"], win["y"], win["x"] + win["w"], win["y"] + win["h"]
    start = [] if win["index"] is None else [win["index"]]

    def visit(node, path, depth, above):
        nonlocal seen
        seen += 1
        if seen > budget:
            return
        # nodes die while we walk (a menu closes, a page navigates); skip them
        try:
            states = node.get_state_set()
            role = node.get_role_name()
            if not states.contains(State.SHOWING) and path:
                return
            e = node.get_extents(Atspi.CoordType.WINDOW)
            acts = actions(node)
        except GLib.Error:
            return
        cx, cy = left + e.x + e.width // 2, top + e.y + e.height // 2
        onscreen = e.width > 0 and e.height > 0 and left <= cx < right and top <= cy < bottom
        interactive = role not in plain and role not in ("frame", "application") and (
            acts or states.contains(State.FOCUSABLE) or states.contains(State.EDITABLE)
        )
        named = (node.get_name() or "").strip()
        listed = interactive or (role in landmarks and named) or (include_text and role in words)
        if match is not None:
            listed = listed and match(node)
        elif onscreen_only and not onscreen:
            listed = False
        # a link's image or a button's label repeats the name it sits under
        echo = named and named == above and not states.contains(State.EDITABLE)
        if listed and not echo and (named or role in words or interactive and value(node) is not None):
            yield depth, node, path, (cx, cy), onscreen
            depth += 1
            above = named
        for i, child in children(node):
            yield from visit(child, path + [i], depth, above)

    yield from visit(win["frame"], start, 0, None)


def save_refs(win, rows):
    pid = win["app"].get_process_id()
    data = {f"e{i}": {"pid": pid, "path": path, "role": node.get_role_name(), "name": node.get_name() or "", "origin": [win["x"], win["y"]]} for i, (node, path) in enumerate(rows, 1)}
    with open(refs_file, "w") as f:
        json.dump(data, f)


def resolve(ref):
    try:
        with open(refs_file) as f:
            entry = json.load(f)[ref]
    except (OSError, KeyError, ValueError):
        sys.exit(f"{ref} is not a ref from your last tree or find; run desk tree")
    app = next((a for a in apps() if a.get_process_id() == entry["pid"]), None)
    node = app
    for i in entry["path"]:
        node = node.get_child_at_index(i) if node is not None and i < node.get_child_count() else None
    if node is None or node.get_role_name() != entry["role"] or (node.get_name() or "") != entry["name"]:
        print(f"{ref} is gone (the window changed); run desk tree again", file=sys.stderr)
        sys.exit(4)
    # the window may have moved since the tree was taken
    win = next((w for w in windows() if w["app"].get_process_id() == entry["pid"] and w["x"] is not None), None)
    origin = (win["x"], win["y"]) if win else tuple(entry["origin"])
    return node, origin


def run_action(node, wanted):
    names = actions(node)
    if not names:
        sys.exit(f"{node.get_role_name()} {short(node.get_name())} has no actions; use desk click on it instead")
    name = wanted or next((p for p in preferred if p in names), names[0])
    if name not in names:
        sys.exit(f"no action {name!r}; it has {', '.join(names)}")
    Atspi.Action.do_action(node, names.index(name))
    return name


def act(command, node, label, args, ox, oy):
    if command == "do":
        print(f"{run_action(node, args[1] if len(args) > 1 else None)}: {label}")
    elif command == "focus":
        if node.get_component_iface() is None or not Atspi.Component.grab_focus(node):
            sys.exit(f"could not focus {label}; click it instead")
        print(f"focused {label}")
    elif command == "set":
        if len(args) < 2:
            sys.exit("usage: set REF TEXT")
        if node.get_editable_text_iface() is None or not Atspi.EditableText.set_text_contents(node, args[1]):
            sys.exit(f"{label} is not editable; focus it and use desk type")
        print(f"set {args[0]} {describe(node, node.get_role_name())}")
    else:
        e = node.get_extents(Atspi.CoordType.WINDOW)
        if e.width <= 0 or e.height <= 0:
            sys.exit(f"{label} has no on-screen box")
        print(ox + e.x + e.width // 2, oy + e.y + e.height // 2)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return
    command, args = argv[0], argv[1:]

    if command == "windows":
        for w in windows():
            print(window_line(w))
        return

    if command == "rect":
        win = pick(windows(), args[0] if args else None)
        if win is None and args:
            sys.exit(no_match(args[0]))
        if win is None or win["x"] is None:
            sys.exit(f"no visible window matches {args[0] if args else 'the active window'!r}; run desk windows")
        print(win["x"], win["y"], win["w"], win["h"])
        return

    if command in ("tree", "find"):
        flags = {a for a in args if a.startswith("--")}
        rest = [a for a in args if not a.startswith("--")]
        limit = 150
        if "--limit" in flags:
            i = args.index("--limit")
            limit = int(args[i + 1])
            rest.remove(args[i + 1])
        needle = None
        if command == "find":
            if not rest:
                sys.exit("usage: find TEXT [WINDOW]")
            needle = rest.pop(0).lower()
        win = pick(windows(), rest[0] if rest else None)
        if win is None:
            sys.exit(no_match(rest[0] if rest else None))
        if win["x"] is None:
            sys.exit(f"{window_line(win)}: bring it up first (desk raise)")

        match = None
        if needle is not None:

            def match(node):
                fields = [node.get_name(), node.get_description(), value(node)]
                if node.get_role_name() in words and node.get_text_iface() is not None:
                    fields.append(Atspi.Text.get_text(node, 0, 400))
                return any(needle in (f or "").lower() for f in fields)

        print(window_line(win))
        rows, lines = [], []
        for depth, node, path, (cx, cy), onscreen in walk(win, "--text" in flags or needle is not None, "--all" not in flags, match):
            rows.append((node, path))
            where = f"{cx},{cy}" if onscreen else "offscreen"
            lines.append(f"{'  ' * min(depth, 6)}e{len(rows)} {describe(node, node.get_role_name())} {where}")
        save_refs(win, rows)
        for line in lines[:limit]:
            print(line)
        if len(lines) > limit:
            print(f"… {len(lines) - limit} more; narrow it with desk find TEXT or raise --limit")
        if not lines:
            print("nothing found" if needle else "no controls exposed; this app may need launching with --force-renderer-accessibility (Chromium/Electron), use shots")
        return

    if command in ("do", "focus", "set", "where"):
        if not args:
            sys.exit(f"usage: {command} REF")
        node, (ox, oy) = resolve(args[0])
        label = f"{args[0]} {describe(node, node.get_role_name())}"
        try:
            act(command, node, label, args, ox, oy)
        except GLib.Error as error:
            sys.exit(f"the app refused {command} on {label} ({error.message or 'no reason given'}); look again, or click it")
        return

    sys.exit(f"unknown command {command!r}\n\n{__doc__.strip()}")


main(sys.argv[1:])
