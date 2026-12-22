import type { Register } from 'claude-code'
import { DIRECTIVE, route } from './models'

export const register: Register = on => {
  on('agent.spawn', ($, e, next) => {
    // A resumed agent keeps its model; its prompt is a message, not a brief.
    if (e.resume) return next(e)

    const routed = route(e.prompt)
    if (!routed) return next(e)
    if ('deny' in routed) return routed
    if (e.fork)
      return { deny: 'model-router: a fork keeps its parent model. Remove the @model line.' }

    return next({ ...e, model: routed.model, prompt: routed.prompt })
  }).catch(($, e, next) =>
    next.called || e.resume || !DIRECTIVE.test(e.prompt)
      ? next(e)
      : { deny: 'model-router: the hook failed, so the @model line was not applied.' },
  )
}
