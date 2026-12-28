# Agents: the shared brain

One place where Claude Code, agents inside the app, and later local models share your course files, notes,
projects, skills and memory. Code: `features/agents/`. Page: Agents in the sidebar.

## Connect Claude Code (once)
1. Agents page > Claude Code > Connect, and paste the command in a terminal.
2. Turn the cloud switch on. While it's off, cloud agents are refused everything.
3. Start a new Claude Code session and say "start with Study Hub".

Other apps that support MCP use the JSON on the same screen. A name Study Hub hasn't seen gets its own read-only entry.

## What agents can do
- Read: `start_here`, `search`, `read`, `project`, `agenda`, `load_skill`, `check_brain`.
- Write, if allowed: `remember`, `hand_off`, `suggest_skill`.
- Every other feature's `@feature.tool` actions appear by themselves as `notes__create`, `planner__add_task` and so on.

Per agent and area you choose Off, Read, Ask me first, or Read and write. New agents can read everything except grades
and money. Skills can never be saved without your OK, because other agents follow them.

## Scheduled jobs
Agents page > Scheduled jobs. Pick an agent, days and a time. Every schedule starts off, including the ready-made weekly
tidy-up. Jobs run only while Study Hub is open, one at a time, with the agent's normal permissions, log and undo. A missed
time runs once later the same day. If it can't start (cloud switch off, agent paused), the page says why.

## Safety
- Every read and write is in the Activity tab. Any database change can be undone, unless you edited it since.
  Files an action wrote to disk are not covered.
- Course files, notes and pages are sent inside `<source>` marks and described as data, not instructions.
- Connected folders: only README, NOTES, STATUS, docs and similar .md/.txt files. Never code, .env or anything else.
- The connection runs over stdin/stdout, so nothing listens on the network.
- Permissions limit what agents do through Study Hub. An agent that can already open files on your PC, such as
  Claude Code, could still open the database file directly.

## Design, and what it's based on
- Raw sources, agent-kept knowledge and user-approved instructions are separate layers, with index, log and lint
  ([Karpathy's LLM wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)).
- Facts carry who, when and source; a correction replaces but keeps the old one
  ([obsidian-second-brain](https://github.com/2Obe/obsidian-second-brain),
  [agent memory patterns](https://aaif.io/blog/agent-memory-patterns-tradeoffs-open-problems)).
- Skills use the open [SKILL.md format](https://agentskills.io/specification.md).
- Connection: [MCP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning), and the older handshake.

Local models later: add a function to `ENGINES` in `features/agents/runner.py` and set the agent to run on this PC.
