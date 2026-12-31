import { expect, test } from 'bun:test'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const folder = mkdtempSync(join(tmpdir(), 'signals-'))
process.env.FACTORY_ROOM = folder
const extension = (await import('../../src/factory/signals.ts')).default

/** OMP, as far as the extension sees it. */
function omp() {
  const handlers: Record<string, any> = {}
  writeFileSync(join(folder, 'signals'), '')
  rmSync(join(folder, 'over'), { force: true })
  extension({ on: (name: string, handler: any) => (handlers[name] = handler) })
  const running: string[] = []
  return {
    running,
    says: (text: string, more = {}) => handlers.message_end({ message: {
      role: 'assistant', content: [{ type: 'text', text }], stopReason: 'stop', usage: { input: 1, cacheWrite: 2, cacheRead: 3, output: 4 }, ...more } }),
    ends: (more = {}) => handlers.agent_end(more, { getAsyncJobSnapshot: () => ({ running }) }),
    typed: (text: string, source = 'interactive') => handlers.input({ text, source }),
    uses: (toolName: string) => handlers.tool_call({ toolName })?.block ?? false,
    told: () => readFileSync(join(folder, 'signals'), 'utf8').split('\n').filter(Boolean).map(line => JSON.parse(line)),
  }
}

test('a turn is told with its last words and what all of it used', () => {
  const pi = omp()
  pi.says('I look.')
  pi.says('READY')
  pi.ends()
  expect(pi.told()).toEqual([{ kind: 'ended', text: 'READY', fault: '', stopped: false, used: { calls: 2, out: 8, new: 6, reread: 6 } }])
})

test('a turn that goes on by itself has not ended', () => {
  const pi = omp()
  pi.says('', { stopReason: 'error', errorMessage: 'busy' })
  pi.ends({ willContinue: true })
  pi.running.push('npm test')
  pi.says('The tests run.')
  pi.ends()
  expect(pi.told()).toEqual([])
  pi.running.pop()
  pi.says('READY')
  pi.ends()
  expect(pi.told().map(line => [line.text, line.fault, line.used.calls])).toEqual([['READY', '', 3]])
})

test('a fault and an interruption are told apart', () => {
  const pi = omp()
  pi.says('half', { stopReason: 'aborted', errorMessage: 'aborted' })
  pi.ends()
  pi.says('', { stopReason: 'error' })
  pi.ends()
  expect(pi.told().map(line => [line.stopped, line.fault])).toEqual([[true, ''], [false, 'it was cut off']])
})

test('after its turn an agent reads and answers but changes nothing', () => {
  const pi = omp()
  expect(pi.uses('bash')).toBe(false)
  pi.says('READY')
  pi.ends()
  expect(['bash', 'write', 'edit', 'eval', 'read'].map(pi.uses)).toEqual([true, true, true, true, false])
})

test('while the owner talks with it the program says when the turn is over', () => {
  const pi = omp()
  pi.typed('from the program', 'extension')
  pi.typed('Why this way?')
  pi.says('Because.')
  pi.ends()
  expect(pi.told().map(line => [line.kind, line.text])).toEqual([['told', 'Why this way?'], ['ended', 'Because.']])
  expect(pi.uses('write')).toBe(false)
  writeFileSync(join(folder, 'over'), '')
  expect(pi.uses('write')).toBe(true)
})
