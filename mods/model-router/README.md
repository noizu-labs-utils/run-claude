# model-router

A Claude Code mod that runs a subagent on any allowed model, without a stub agent file per model.
Put the model on the first line of the subagent's prompt:

    @model zai/glm-5.4 (sub, high)
    <task>

Short names: `glm:haiku`, `glm:sonnet`, `glm:opus`, `glm:fable`. Short names and the provider
allowlist (currently `zai/glm-` only) live in `hooks/models.ts`.

- No `@model` first line: nothing changes.
- A model outside the allowlist is refused before the agent starts, and the error lists valid names.
- Forks and resumed agents keep the model they already have. A fork whose prompt starts with
  `@model` is refused; on a resumed agent the line is ignored.
- A misspelled `zai/glm-` id is not caught here; the gateway rejects it.

Install: link this folder to `~/.claude/skills/model-router`. Claude Code loads it in new sessions.
Test: `claude plugin test mods/model-router`.
