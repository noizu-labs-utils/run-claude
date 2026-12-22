import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { QuotaState } from '../types'

// Renders z.ai quota in a pane: token windows (5-hour, weekly) as bars, the
// MCP / web-search credit pool with per-model rows, and reset times in local
// clock. Backed by the repo util `zai-quota --json` (Projects/github-tools).

const PANE = 'zusage'

// `zai-quota` from ~/.local/bin or PATH; the shell expands $HOME.
const UTIL = ['/bin/sh', '-c', 'PATH="$HOME/.local/bin:$PATH" exec zai-quota --json']

// Change the tag when the stored fields change: it declines what an earlier
// version stored, which outlives a reload.
const quota = atom({ plugin: 'zusage', key: 'quota' } as const, null as QuotaState | null, {
  shape: 'quota-1',
})

async function fetchQuota($: EngineInterface): Promise<QuotaState> {
  const failed = (error: string): QuotaState => ({ report: null, error, fetchedAt: Date.now() })
  let ran
  try {
    ran = await $.process.run(UTIL, { timeoutMs: 20_000 })
  } catch {
    return failed('zai-quota did not run')
  }
  if (ran.exitCode === 127) return failed('zai-quota not found')
  if (ran.exitCode !== 0)
    return failed((ran.stderr || `exit ${ran.exitCode}`).trim().split('\n')[0] ?? 'util failed')
  if (ran.isStdoutTruncated) return failed('util output truncated')
  try {
    const report = JSON.parse(ran.stdout) as QuotaState['report']
    if (!report || !Array.isArray(report.limits)) throw new Error('no limits')
    return { report, error: null, fetchedAt: Date.now() }
  } catch {
    return failed('util printed non-JSON')
  }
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
