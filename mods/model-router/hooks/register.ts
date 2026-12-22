import type { Register } from 'claude-code'
import { decide, DIRECTIVE } from './models'

export const register: Register = on => {
  on('agent.spawn', ($, e, next) => {
    const routed = decide(e)
    if (!routed) return next(e)
    if ('deny' in routed) return routed

    return next({ ...e, model: routed.model, prompt: routed.prompt })
  }).catch(($, e, next) =>
    next.called || e.resume || !DIRECTIVE.test(e.prompt)
      ? next(e)
      : { deny: 'model-router: the hook failed, so the @model line was not applied.' },
  )
}
