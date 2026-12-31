// What an agent on OMP tells the factory about its turn (ADR-061). OMP loads it, and it runs as the agent's user.
import { appendFileSync, existsSync } from 'node:fs'

const folder = process.env.FACTORY_ROOM
const CHANGES_NOTHING = ['read', 'grep', 'glob', 'todo', 'wait']
const nothing = () => ({ calls: 0, out: 0, new: 0, reread: 0 })

export default function (pi: any) {
  if (!folder) return
  let text = '', fault = '', stopped = false, talked = false, over = false, used = nothing()
  const tell = (line: object) => appendFileSync(`${folder}/signals`, `${JSON.stringify(line)}\n`)

  pi.on('agent_start', () => tell({ kind: 'begun' }))
  pi.on('input', (event: any) => {
    if (event.source !== 'interactive') return
    talked = true
    tell({ kind: 'told', text: event.text })
  })
  pi.on('message_end', ({ message }: any) => {
    if (message.role !== 'assistant') return
    const use = message.usage ?? {}
    used.calls += 1
    used.out += use.output ?? 0
    used.new += (use.input ?? 0) + (use.cacheWrite ?? 0)
    used.reread += use.cacheRead ?? 0
    text = message.content.filter((part: any) => part.type === 'text').map((part: any) => part.text).join('\n')
    stopped = message.stopReason === 'aborted'
    fault = message.errorMessage ?? (message.stopReason === 'error' ? 'it was cut off' : '')
  })
  pi.on('agent_end', (event: any, ctx: any) => {
    // It goes on by itself after a fault, and when something that it left running has ended.
    if (event.willContinue || (!stopped && ctx.getAsyncJobSnapshot()?.running.length)) return
    if (!talked && !stopped) over = true
    tell({ kind: 'ended', text, fault: stopped ? '' : fault, stopped, used })
    used = nothing()
  })
  pi.on('tool_call', (event: any) => {
    // The program checks what was committed now. After a talk only the program knows whether the turn is over.
    if ((over || existsSync(`${folder}/over`)) && !CHANGES_NOTHING.includes(event.toolName))
      return { block: true, reason: 'Your turn is over, and your work is being checked. You can read and answer, but not run or ' +
        'change anything now. Say what you would change; the owner can pass it on through the orchestrator of the project.' }
  })
}
