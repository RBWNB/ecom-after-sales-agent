'use strict'

const { execFileSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const { captureS6Case } = require('./capture_s6_case.cjs')

const root = path.resolve(__dirname, '..')

async function main() {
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
    { encoding: 'utf8', timeout: 12_000 }))
  const browser = await chromium.launch({
    executablePath: process.env.S6_CHROMIUM_EXECUTABLE,
    headless: true,
    args: ['--disable-background-networking', '--no-proxy-server'],
  })
  try {
    const context = await browser.newContext({ serviceWorkers: 'block' })
    const page = await context.newPage()
    const proof = await captureS6Case({
      page, webUrl, caseData,
      fault: caseData.origin === 'offline_fault' ? {
        expirePreview: ({ threadId }) => faultHelper('expire', threadId),
        readEvidence: ({ threadId }) => faultHelper('evidence', threadId),
      } : undefined,
      snapshot: () => JSON.parse(execFileSync(python,
        [path.join(root, 'scripts/run_s6_eval_rehearsal.py'), 'snapshot', run, sampleId],
        { encoding: 'utf8', timeout: 12_000 })),
      readAuthority: async ({ events }) => {
        const ids = new Set(events.flatMap(event => (event.citations ?? []).map(item => item.doc_id)))
        const sources = {}
        for (const id of ids) {
          const response = await page.request.get(webUrl + 'api/faqs/' + encodeURIComponent(id), { timeout: 8_000 })
          if (response.status() === 200) sources[id] = await response.json()
        }
        return sources
      },
    })
    proof.manifest_sha256 = freeze.manifest_sha256
    proof.evidence_mode = process.env.S6_EVIDENCE_MODE === 'formal'
      ? (caseData.origin === 'offline_fault' ? 'offline_fault' : 'live')
      : 'offline_rehearsal'
    proof.fixture_proof = JSON.parse(fs.readFileSync(path.join(caseRoot, 'fixture.json'), 'utf8'))
    fs.writeFileSync(path.join(caseRoot, 'browser.json'), JSON.stringify(proof), { flag: 'wx', mode: 0o600 })
  } finally {
    await browser.close()
  }
}

main().catch(error => {
  const code = /^s6_[a-z0-9_]+$/.test(error.message) ? error.message : error.name
  process.stderr.write(code + '\n')
  process.exitCode = 1
})
