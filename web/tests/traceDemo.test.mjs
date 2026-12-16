import assert from 'node:assert/strict'
import test from 'node:test'
import { applyDemoEvent, decisionDemo, demoEvents, scenarios } from '../prototype/customer/traceDemo.js'

function demoTurn(scene) {
  const turn = { steps:[], status:'running', text:'' }
  for (const event of demoEvents(scene)) {
    assert.equal(turn.status, 'running')
    applyDemoEvent(turn, event)
    if (event.type === 'start') {
      assert.equal(turn.steps.at(-1).state,'running')
      assert.equal(turn.steps.at(-1).detail,undefined)
    }
    if (event.type === 'preview') assert.ok(scene.answer.startsWith(turn.text))
  }
  assert.equal(turn.text,scene.answer)
  return turn
}

test('trace examples finish each step before folding and keep tools specific to the scene', () => {
  assert.deepEqual(demoTurn(scenarios.delivery).steps.map(s=>s.tool).filter(Boolean),['query_order','query_logistics'])
  assert.equal(demoTurn(scenarios.guide).steps.some(s=>s.tool),false)
  assert.deepEqual(demoTurn(scenarios.retry).steps.filter(s=>s.tool==='query_logistics').map(s=>s.state),['failed','done'])
})

test('the refund demo pauses and only simulates submission after confirmation', () => {
  const pending = demoTurn(scenarios.refund)
  assert.equal(pending.status,'waiting')
  assert.equal(pending.steps.some(s=>s.tool==='submit_refund'),false)
  assert.equal(demoTurn(decisionDemo(false)).steps.some(s=>s.tool==='submit_refund'),false)
  assert.equal(demoTurn(decisionDemo(true)).steps.at(-1).tool,'submit_refund')
})
