import { expect, test } from 'claude-code/testing'
import { decide } from './models'

const spawnWith = async ($: any, on: any, prompt: string) => {
  const seen: { model?: string; prompt: string }[] = []
  on('agent.spawn', (_: any, e: any) => {
    seen.push({ model: e.model, prompt: e.prompt })
    return { model: e.model ?? 'default', agentId: 'a1' }
  })
  const answer = await $.agent.spawn({ prompt, description: 't', subagentType: 'general-purpose' })
  return { seen, answer }
}

test('a full id with spaces, parentheses and [1m] arrives as written', async ($, on) => {
  const { seen } = await spawnWith($, on, '@model zai/glm-5.4 (sub, high)[1m]\nDo it.\nThen stop.')
  expect(seen).toEqual([{ model: 'zai/glm-5.4 (sub, high)[1m]', prompt: 'Do it.\nThen stop.' }])
})

test('a short name follows the CLAUDE.md tier table', async ($, on) => {
  const { seen } = await spawnWith($, on, '@model glm:sonnet\nDo it.')
  expect(seen[0]?.model).toBe('zai/glm-5.3-flash (sub, high)')
})

test('no directive changes nothing', async ($, on) => {
  const { seen } = await spawnWith($, on, 'Do it.')
  expect(seen).toEqual([{ model: undefined, prompt: 'Do it.' }])
})

test('a directive below line 1 is only text', async ($, on) => {
  const { seen } = await spawnWith($, on, 'Do it.\n@model glm:fable\n')
  expect(seen[0]?.model).toBeUndefined()
})

test('another provider is refused and nothing starts', async ($, on) => {
  const { seen, answer } = await spawnWith($, on, '@model groq/gpt-oss-120b\nDo it.')
  expect(seen).toEqual([])
  expect(answer.deny).toContain('glm:haiku')
})

test('an empty directive and an empty task are refused', async ($, on) => {
  const { seen, answer } = await spawnWith($, on, '@model\nDo it.')
  expect(answer.deny).toContain('names no model')
  const second = await $.agent.spawn({ prompt: '@model glm:haiku\n' } as any)
  expect(second.deny).toContain('no task')
  expect(seen).toEqual([])
})

test('a fork is refused with a directive and untouched without one', () => {
  expect((decide({ prompt: '@model glm:opus\nDo it.', fork: true }) as any).deny).toContain('fork')
  expect(decide({ prompt: 'Do it.', fork: true })).toBeUndefined()
})

test('a resumed agent is left alone, even with a directive', () => {
  expect(decide({ prompt: '@model glm:opus\nMore.', resume: { agentId: 'a1' } })).toBeUndefined()
})

test('a zai id that is not GLM is refused', () => {
  expect((decide({ prompt: '@model zai/other-1\nDo it.' }) as any).deny).toContain('not allowed')
})
