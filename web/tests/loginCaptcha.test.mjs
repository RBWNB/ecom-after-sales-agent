import assert from 'node:assert/strict'
import test from 'node:test'

import { ticketFromResponse } from '../src/loginCaptcha.js'

const TICKET = '123e4567-e89b-12d3-a456-426614174000'

test('accepts the one-time ticket returned by captcha check', () => {
  assert.equal(ticketFromResponse({ code: 200, data: { token: TICKET } }), TICKET)
})

test('rejects missing, malformed, and non-success responses', () => {
  assert.equal(ticketFromResponse(null), null)
  assert.equal(ticketFromResponse({ code: 4001, data: {} }), null)
  assert.equal(ticketFromResponse({ code: 200, data: { token: 'not-a-ticket' } }), null)
  assert.equal(ticketFromResponse({ code: 200, data: { token: 123 } }), null)
})
