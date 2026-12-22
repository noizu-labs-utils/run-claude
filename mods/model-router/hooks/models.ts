/** Tier table from CLAUDE.md, "Cheap models". The one place a short name is added. */
export const ALIASES: Record<string, string> = {
  'glm:haiku': 'zai/glm-5.3-flash (sub, low)',
  'glm:sonnet': 'zai/glm-5.3-flash (sub, high)',
  'glm:opus': 'zai/glm-5.3-flash (sub, max)',
  'glm:fable': 'zai/glm-5.4 (sub, max)',
}

/** GLM only (Keith, 2026-11-26). The one place a provider is allowed. */
export const ALLOWED = [/^zai\/glm-/]

const HINT = `Use ${Object.keys(ALIASES).join(', ')}, or a full zai/glm- id.`

/** Only the first line counts, so task text further down never switches models. */
export const DIRECTIVE = /^@model(?:[ \t]+([^\r\n]*))?(?:\r?\n|$)/

export type Route =
  | { model: string; prompt: string }
  | { deny: string }
  | undefined

export const route = (prompt: string): Route => {
  const found = DIRECTIVE.exec(prompt)
  if (!found) return undefined

  const asked = (found[1] ?? '').trim()
  if (!asked) return { deny: `model-router: @model names no model. ${HINT}` }

  const model = Object.hasOwn(ALIASES, asked) ? ALIASES[asked]! : asked
  if (!ALLOWED.some(rule => rule.test(model)))
    return { deny: `model-router: "${asked}" is not allowed for subagents. ${HINT}` }

  const rest = prompt.slice(found[0].length)
  if (!rest.trim()) return { deny: 'model-router: no task after the @model line.' }

  return { model, prompt: rest }
}

/** The whole decision for one spawn; undefined means leave it alone. */
export const decide = (e: { prompt: string; fork?: boolean; resume?: unknown }): Route => {
  // A resumed agent keeps its model; its prompt is a message, not a brief.
  if (e.resume) return undefined
  const routed = route(e.prompt)
  if (routed && !('deny' in routed) && e.fork)
    return { deny: 'model-router: a fork keeps its parent model. Remove the @model line.' }
  return routed
}
