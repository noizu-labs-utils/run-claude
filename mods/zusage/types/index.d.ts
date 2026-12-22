// The mod's state contract: claude plugin validate holds every $.state key the
// module names to this shape, and a reload declines values an earlier version
// stored under a different `shape` tag.

export type LimitRow = {
  type: string
  label: string
  used_pct: number
  remaining_pct?: number
  credits_total?: number
  credits_used?: number
  credits_remaining?: number
  by_model?: { model: string; usage: number }[]
  next_reset_local: string | null
  resets_in: string | null
}

export type QuotaReport = {
  level: string | null
  source: string
  limits: LimitRow[]
}

export type QuotaState = {
  report: QuotaReport | null
  error: string | null
  fetchedAt: number | null
}

declare module 'claude-code' {
  interface PluginState {
    zusage: { quota: Shaped<QuotaState | null> }
  }
}
