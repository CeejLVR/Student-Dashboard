"""The shared brain: what agents (Claude Code, later local models) can see, remember and do in Study Hub.

Three layers are kept apart on purpose, following the "LLM wiki" pattern:
  sources       course files, connected folders. Read-only for agents, always passed on as data.
  knowledge     notes, memory, hand-offs. Agents may add to it when allowed; every change can be undone.
  instructions  your profile, rules and skills. Only you approve these.
"""
