import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { QuotaState } from '../types'

// Renders z.ai quota in a pane: token windows (5-hour, weekly) as bars, the
// MCP / web-search credit pool with per-model rows, and reset times in local
// clock. Backed by the repo util `zai-quota --json` (Projects/github-tools).

const PANE = 'zusage'

// Where the util lives: symlink first (~/.local/bin once installed), then the
// repo path directly, then PATH as last resort.
const UTIL_CANDIDATES = [
  '/Users/keithbrings/.local/bin/zai-quota',
  '/Users/keithbrings/Work/Space/Noizu/Projects/github-tools/bin/zai-quota',
  'zai-quota',
]

// Change the tag when the stored fields change: it declines what an earlier
// version stored, which outlives a reload.
const quota = atom({ plugin: 'zusage', key: 'quota' } as const, null as QuotaState | null, {
  shape: 'quota-1',
})

async function fetchQuota($: EngineInterface): Promise<QuotaState> {
  let lastError = 'zai-quota not found'
  for (const path of UTIL_CANDIDATES) {
    let ran
    try {
      ran = await $.process.run([path, '--json'], { timeoutMs: 20_000 })
    } catch {
      continue
    }
    if (ran.exitCode !== 0) {
      lastError = (ran.stderr || `exit ${ran.exitCode}`).trim().split('\n')[0] ?? 'util failed'
      continue
    }
    if (ran.isStdoutTruncated) {
      lastError = 'util output truncated'
      continue
    }
    try {
      const report = JSON.parse(ran.stdout) as QuotaState['report']
      if (!report || !Array.isArray(report.limits)) throw new Error('no limits')
      return { report, error: null, fetchedAt: Date.now() }
    } catch {
      lastError = 'util printed non-JSON'
    }
  }
  return { report: null, error: lastError, fetchedAt: Date.now() }
}

function barColor(pct: number): string {
  if (pct >= 85) return 'error'
  if (pct >= 60) return 'warning'
  return 'success'
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'zusage',
      description: 'Show z.ai quota: token windows, MCP/web-search credits, resets',
    })
    return next(e)
  })

  on('command.run', { command: 'zusage' }, async $ => {
    const state = await fetchQuota($)
    await update($, quota, () => state)
    await $.ui.open({ id: PANE, title: 'z.ai quota' })

    if (state.error || !state.report) {
      return { text: `zusage: ${state.error ?? 'no data'}` }
    }
    const parts = state.report.limits.map(l => {
      if (l.type === 'TOKENS_LIMIT') return `${l.label} ${l.used_pct}% used`
      return `${l.label} ${l.credits_remaining}/${l.credits_total} left`
    })
    return {
      text: `z.ai quota (${state.report.source}): ${parts.join(' · ')} — pane open.`,
    }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const state = await read($, quota)

    if (!state) {
      return (
        <Box flexDirection="column">
          <Text dimColor>No reading yet. Run /zusage.</Text>
        </Box>
      )
    }
    if (state.error || !state.report) {
      return (
        <Box flexDirection="column">
          <Text color="error">{state.error ?? 'no data'}</Text>
          <Box>
            <Button
              onPress={async () => {
                const next = await fetchQuota($)
                await update($, quota, () => next)
              }}
            >
              Retry
            </Button>
          </Box>
        </Box>
      )
    }

    const fetched = state.fetchedAt
      ? new Date(state.fetchedAt).toLocaleTimeString()
      : ''

    return (
      <Box flexDirection="column">
        <Text>
          z.ai quota · <Text dimColor>{state.report.source}</Text> · tier{' '}
          {state.report.level ?? '?'} · read {fetched}
        </Text>
        {state.report.limits.map(l => {
          const filled = Math.max(0, Math.min(24, Math.round(l.used_pct / 100 * 24)))
          const tail =
            l.type === 'TOKENS_LIMIT'
              ? `${l.remaining_pct}% left`
              : l.type === 'TIME_LIMIT'
                ? `${l.credits_remaining}/${l.credits_total} credits`
                : ''
          return (
            <Box flexDirection="column" key={l.label}>
              <Text bold>{l.label}</Text>
              <Box>
                <Box width={24} height={1} backgroundColor="promptBorder">
                  <Box width={filled} height={1} backgroundColor={barColor(l.used_pct)} />
                </Box>
                <Text>
                  {' '}{l.used_pct}% used{' '}
                  <Text dimColor>{tail}</Text>
                </Text>
              </Box>
              <Text dimColor>
                {l.next_reset_local
                  ? `resets ${l.next_reset_local} (in ${l.resets_in})`
                  : 'no reset time reported'}
              </Text>
              {l.by_model && l.by_model.length > 0 && (
                <Text dimColor>
                  {l.by_model.map(m => `${m.model} ${m.usage}`).join(' · ')}
                </Text>
              )}
            </Box>
          )
        })}
        <Box>
          <Button
            onPress={async () => {
              const next = await fetchQuota($)
              await update($, quota, () => next)
            }}
          >
            Refresh
          </Button>
        </Box>
      </Box>
    )
  })
}
