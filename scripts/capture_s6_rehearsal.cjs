'use strict'

const { execFileSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const { captureS6Case } = require('./capture_s6_case.cjs')

const root = path.resolve(__dirname, '..')

/** Project only a fixed phase and stable error code, never browser or child-process payloads. */
function captureFailure(phase, error) {
  let code = 's6_capture_unexpected_error'
  if (/^s6_[a-z0-9_]{1,80}$/.test(error?.message ?? '')) code = error.message
  else if (error?.name === 'TimeoutError' || error?.code === 'ETIMEDOUT') code = 's6_capture_timeout'
  else if (Number.isInteger(error?.status) || error?.signal) code = 's6_capture_child_failed'
  else if (error?.code === 'ENOENT') code = 's6_capture_file_missing'
  else if (['EACCES', 'EPERM'].includes(error?.code)) code = 's6_capture_permission_denied'
  else if (error instanceof SyntaxError) code = 's6_capture_invalid_json'
  return { phase, code }
}

async function main(onPhase) {
  const [run, sampleId] = process.argv.slice(2)
  if (!/^([CTS])\d{2}$/.test(sampleId ?? '')) throw new Error('s6_rehearsal_sample_invalid')
  const { chromium } = require(process.env.S6_PLAYWRIGHT_MODULE)
  const freeze = JSON.parse(fs.readFileSync(path.join(run, 'freeze.json'), 'utf8'))
  const caseRoot = path.join(run, 'cases', sampleId)
  const caseData = JSON.parse(fs.readFileSync(path.join(caseRoot, 'case.json'), 'utf8'))
  if (caseData.sample_id !== sampleId) throw new Error('s6_rehearsal_sample_mismatch')
  const webUrl = 'http://127.0.0.1:5173/'
  const python = path.join(root, 'agent/.venv/bin/python')
  const faultHelper = (action, threadId) => JSON.parse(execFileSync(python,
    [path.join(root, 'scripts/s6_eval_faults.py'), action, run, sampleId, threadId],
    { encoding: 'utf8', timeout: 12_000, stdio: 'pipe' }))
  onPhase('browser_launch')
  const browser = await chromium.launch({
    executablePath: process.env.S6_CHROMIUM_EXECUTABLE,
    headless: true,
    args: ['--disable-background-networking', '--no-proxy-server'],
  })
  let completed = false
  try {
    onPhase('browser_context')
    const context = await browser.newContext({ serviceWorkers: 'block' })
    const page = await context.newPage()
    const c73 = process.env.S6_C73_STAGE_GATE === '1' && caseData.origin === 'live'
    onPhase('fixture_read')
    const fixtureProof = JSON.parse(fs.readFileSync(path.join(caseRoot, 'fixture.json'), 'utf8'))
    const evidenceMode = process.env.S6_EVIDENCE_MODE === 'formal'
      ? (caseData.origin === 'offline_fault' ? 'offline_fault' : 'live')
      : 'offline_rehearsal'
    const decorate = proof => Object.assign(proof, {
      manifest_sha256: freeze.manifest_sha256, evidence_mode: evidenceMode, fixture_proof: fixtureProof,
    })
    const readAuthority = async ({ events }) => {
      const ids = new Set(events.flatMap(event => (event.citations ?? []).map(item => item.doc_id)))
      const sources = {}
      for (const id of ids) {
        const response = await page.request.get(webUrl + 'api/faqs/' + encodeURIComponent(id), { timeout: 8_000 })
        if (response.status() === 200) sources[id] = await response.json()
      }
      return sources
    }
    const proof = decorate(await captureS6Case({
      page, webUrl, caseData, readAuthority, onPhase,
      fault: caseData.origin === 'offline_fault' ? {
        expirePreview: ({ threadId }) => faultHelper('expire', threadId),
        readEvidence: ({ threadId }) => faultHelper('evidence', threadId),
      } : undefined,
      snapshot: () => JSON.parse(execFileSync(python,
        [path.join(root, 'scripts/run_s6_eval_rehearsal.py'), 'snapshot', run, sampleId],
        { encoding: 'utf8', timeout: 12_000, stdio: 'pipe' })),
      verifyStage: c73 ? async ({ threadId, before, turns, turnIndex }) => {
        const ordinal = turnIndex + 1
        const authority = await readAuthority({ events: turns.flatMap(turn => turn.events) })
        const stage = decorate({ thread_id: threadId, fixture: caseData.fixture, before, turns, authority })
        fs.writeFileSync(path.join(caseRoot, `stage-${ordinal}.json`), JSON.stringify(stage), { flag: 'wx', mode: 0o600 })
        try {
          execFileSync(python, [path.join(root, 'scripts/run_s6_eval_c73.py'), 'stage', run, sampleId, String(ordinal)],
            { stdio: 'pipe', timeout: 15_000 })
          return true
        } catch (error) {
          // Preserve the browser prefix for post-stop log reconciliation.
          process.stderr.write(JSON.stringify(captureFailure('stage_gate', error)) + '\n')
          return false
        }
      } : undefined,
    }))
    onPhase('archive')
    fs.writeFileSync(path.join(caseRoot, 'browser.json'), JSON.stringify(proof), { flag: 'wx', mode: 0o600 })
    completed = true
  } finally {
    try {
      await browser.close()
    } catch (error) {
      // The browser may already be gone after a failing capture.
      if (completed) {
        onPhase('browser_cleanup')
        throw error
      }
    }
  }
}

if (require.main === module) {
  let phase = 'read_inputs'
  main(next => { phase = next }).catch(error => {
    process.stderr.write(JSON.stringify(captureFailure(phase, error)) + '\n')
    process.exitCode = 1
  })
}

module.exports = { captureFailure }
