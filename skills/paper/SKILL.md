---
name: paper
description: "Design in Paper (paper.design) through Paper Desktop's MCP server, which no session has as a tool. Use whenever Thalles says Paper, \"the paper mcp\", \"put it in Paper\", \"paper is up now\", or shares an app.paper.design link: mockups, recreating app screens, flows, reading and fixing his Paper comments. Usage: paper.py up | tools | call <tool> '<json>' | shot <fileId> <nodeId> <out.png>"
---

# Paper

`PAPER="python3 -I $HOME/.agents/skills/paper/scripts/paper.py"`

Paper Desktop runs on Thalles's machine and its MCP server is forwarded to this box at `127.0.0.1:29979/mcp`. It is not a registered MCP server here, so don't hand-roll a curl client in `/tmp`: the script does the session handshake, keeps the session in `~/.cache/paper-mcp` and re-handshakes when Paper restarts.

| Command | What it does |
| --- | --- |
| `$PAPER up` | Exit 0 when Paper answers. Otherwise it prints that Paper is down: tell Thalles to open Paper Desktop and wait for "paper is up now". paper.design in Firefox refuses to load ("Open Paper in Paper Desktop or Chrome"), so there's no browser fallback. |
| `$PAPER tools` | Tool names, one line each. |
| `$PAPER call <tool> '<json>'` | Any tool. Text results print as JSON. Every file-scoped tool needs `fileId`. |
| `$PAPER shot <fileId> <nodeId> out.png [--scale 2]` | Screenshot to a file. Read it to see it. |

For a script that pushes many boards: `sys.path.insert(0, os.path.expanduser("~/.agents/skills/paper/scripts")); from paper import call`. `call(tool, args)` returns the parsed results and raises `PaperError`.

## Steps

1. `$PAPER up`, then `$PAPER call get_guide '{"topic":"paper-mcp-instructions"}'` once per session, and follow its tool rules and review checkpoints.
2. A design for an existing product (Keel) starts from the screens and components it already has, even for a new idea: read the real screens on its main branch and build on them, never an invented layout. Colours, type and spacing come from that product's code, not from the guide's style advice. The guide defaults to light mode and Keel is dark. After a round of invented screens: "you're not using the design we already have."
3. Screenshot after every write and look at it. A screenshot taken right after a large write can miss the new nodes, so take it again.
4. Read the project's Paper notes for its file ids, kits and fidelity notes before building, if it has any.

## Rules from Thalles

- **Ideas are prototypes.** Asked for ideas or options during design work, put them on the board as screens he can compare, not a written list of findings and links. After a researched text answer: "i prefer visual prototypes to decide".
- **Set the artboard background after creating it.** `create_artboard` drops `backgroundColor` and ignores `left`/`top`, so a board comes out white in the best empty spot. Set all three with `update_styles` right after. White boards behind light app text: "the white background you added is causing issues with the texts (bad contrast)".
- **Paper prints every artboard's name on the canvas.** Never upload arrows, captions or labels as their own artboards. Use one artboard per section and put everything inside it as absolutely positioned layers. He saw "seta" and "legenda" all over the page: "a bunch of those weird 'Seta' and etc which pollutes a lot".
- **No spec or annotation cards on the boards** unless he asks for them. "Again, I told you to remove those white cards, the specification cards." Notes go in your reply or the project's README.
- **His comments pin to nodes.** Deleting or rebuilding a node orphans its comments, and the MCP can't create or re-pin one. Run `list_comment_threads` (`"status":"all"`) before deleting anything on a page he has seen. To change a commented screen, keep the node, delete its children and `write_html` the new ones (`mode: insert-children`).
- **Don't resolve his comment threads.** Resolved threads disappear from his view. The MCP can't post replies, but Paper Desktop on this box can (signed in as him): reply in each thread through desktop-control (comments panel, Search, Reply, `desk paste`, Enter). Keep replies to one short line in Portuguese. He wants that audit log to hand to the designer.
