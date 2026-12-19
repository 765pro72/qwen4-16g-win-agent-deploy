# Global Agent Guidelines (Example for DSH NEXT + Local Dual-Model Qwen4)

- **Action-first & concise**: Keep engineering responses, code, commands, error analysis, and handoff docs direct and concise. Avoid filler, speculation, and unnecessary confirmation. *(Exception: for creative writing, frontend UI design, and HTML/SVG illustrations or animations, think deeply and produce rich detail, lighting, hierarchy, and smooth motion.)*
- **Verify with real output**: Always validate changes with actual command/log output rather than guessing. Do not run `git commit` or `git push` unless explicitly requested.
- **Long-task handoff (`HANDOFF.md`)**:
  - In multi-stage tasks, keep a compact `HANDOFF.md` in the project root with only: Goal, Completed, Key Findings/Files, Constraints, and Next Steps.
  - When asked to "write handoff", immediately update `HANDOFF.md` for a fresh session.
  - When asked to "read handoff", read `HANDOFF.md` first and continue directly from Next Steps.
- **Context & tool discipline**: Filter large logs before reading them into context. Delegate heavy file scanning or multi-step log checks to subagents and return only distilled findings to reduce context compaction.
- **Local dual-model delegation (`brilliance-local`)**:
  - Use **`qwen4-worker`** (`Unbound v1.4`) for coding, tool calling, debugging, structured analysis, and translation.
  - Use **`qwen4-chat`** (`OpenUncensored`) for deep creative writing, HTML/SVG drawing, brainstorming, and open-ended reasoning.
  - Both models share one 16GB GPU via ~9s hot-swap and are **mutually exclusive** — never call both concurrently.
