#!/usr/bin/env python3
"""Client for Paper Desktop's MCP server (streamable HTTP, SSE replies).

Paper isn't a registered MCP server in these sessions, so this does the
handshake (initialize -> mcp-session-id -> notifications/initialized), keeps
the session id across calls and re-handshakes when Paper restarts.

  paper.py up                                   exit 0 if Paper answers
  paper.py tools                                tool names and one-line descriptions
  paper.py call <tool> ['<json args>']          text results (JSON pretty-printed)
  paper.py shot <fileId> <nodeId> <out.png> [--scale N]

From Python:
  sys.path.insert(0, os.path.expanduser("~/.agents/skills/paper/scripts"))
  from paper import call   # call(tool, args) -> list of results, raises PaperError
"""
import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

URL = os.environ.get("PAPER_MCP_URL", "http://127.0.0.1:29979/mcp")
SID_FILE = os.path.join(os.path.expanduser("~/.cache/paper-mcp"), "session")
DOWN = "Paper is down: ask Thalles to open Paper Desktop (it is forwarded to this box at " + URL + ")"


class PaperError(RuntimeError):
    pass


def _post(payload, sid=None, timeout=300):
    req = urllib.request.Request(URL, data=json.dumps(payload).encode(), method="POST")
    req.add_header("content-type", "application/json")
    req.add_header("accept", "application/json, text/event-stream")
    if sid:
        req.add_header("mcp-session-id", sid)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.headers.get("mcp-session-id"), r.read().decode()
    except urllib.error.HTTPError:
        raise
    except OSError as e:
        raise PaperError(f"{DOWN} [{e}]") from e


def _messages(body):
    msgs = [json.loads(line[5:].strip()) for line in body.splitlines() if line.startswith("data:")]
    if msgs:
        return msgs
    return [json.loads(body)] if body.strip() else []


def _handshake():
    sid, _ = _post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-03-26", "capabilities": {},
        "clientInfo": {"name": "tstack-paper", "version": "1"}}}, timeout=10)
    if not sid:
        raise PaperError("Paper answered initialize without an mcp-session-id header")
    _post({"jsonrpc": "2.0", "method": "notifications/initialized"}, sid, timeout=10)
    os.makedirs(os.path.dirname(SID_FILE), exist_ok=True)
    with open(SID_FILE, "w") as f:
        f.write(sid)
    return sid


def _session():
    try:
        with open(SID_FILE) as f:
            sid = f.read().strip()
        if sid:
            return sid
    except FileNotFoundError:
        pass
    return _handshake()


def _rpc(method, params, retry=True):
    sid = _session()
    try:
        _, body = _post({"jsonrpc": "2.0", "id": 2, "method": method, "params": params}, sid)
    except urllib.error.HTTPError as e:
        if retry and e.code in (400, 404):
            os.remove(SID_FILE)
            return _rpc(method, params, retry=False)
        raise PaperError(f"{method}: HTTP {e.code} {e.read().decode()[:500]}") from e
    msgs = [m for m in _messages(body) if "id" in m]
    if not msgs:
        raise PaperError(f"{method}: empty reply")
    m = msgs[-1]
    if "error" in m:
        if retry and "session" in json.dumps(m["error"]).lower():
            os.remove(SID_FILE)
            return _rpc(method, params, retry=False)
        raise PaperError(f"{method}: {m['error']}")
    return m["result"]


def call_raw(tool, args=None):
    res = _rpc("tools/call", {"name": tool, "arguments": args or {}})
    if res.get("isError"):
        texts = " ".join(c.get("text", "") for c in res.get("content", []))
        raise PaperError(f"{tool}: {texts[:2000]}")
    return res.get("content", [])


def call(tool, args=None):
    out = []
    for c in call_raw(tool, args):
        if c.get("type") == "text":
            try:
                out.append(json.loads(c["text"]))
            except json.JSONDecodeError:
                out.append(c["text"])
        else:
            out.append(c)
    return out


def up():
    try:
        _handshake()
    except (PaperError, urllib.error.HTTPError) as e:
        print(e if isinstance(e, PaperError) else DOWN, file=sys.stderr)
        return 1
    print("up")
    return 0


def tools():
    for t in _rpc("tools/list", {}).get("tools", []):
        print(f"{t['name']}: {(t.get('description') or '').splitlines()[0] if t.get('description') else ''}")


def shot(file_id, node_id, out, scale):
    images = [c for c in call_raw("get_screenshot", {"fileId": file_id, "nodeId": node_id, "scale": scale})
              if c.get("type") == "image"]
    if not images:
        raise PaperError(f"get_screenshot returned no image for {node_id}")
    with open(out, "wb") as f:
        f.write(base64.b64decode(images[0]["data"]))
    print(out)


def main():
    p = argparse.ArgumentParser(description="Paper Desktop MCP client")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("up")
    sub.add_parser("tools")
    c = sub.add_parser("call")
    c.add_argument("tool")
    c.add_argument("args", nargs="?", default="{}")
    s = sub.add_parser("shot")
    s.add_argument("file_id")
    s.add_argument("node_id")
    s.add_argument("out")
    s.add_argument("--scale", type=float, default=1)
    a = p.parse_args()
    try:
        if a.cmd == "up":
            return up()
        if a.cmd == "tools":
            tools()
        elif a.cmd == "call":
            for r in call(a.tool, json.loads(a.args)):
                print(r if isinstance(r, str) else json.dumps(r, ensure_ascii=False, indent=1))
        elif a.cmd == "shot":
            shot(a.file_id, a.node_id, a.out, a.scale)
    except PaperError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
