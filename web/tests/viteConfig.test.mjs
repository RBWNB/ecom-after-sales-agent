import assert from 'node:assert/strict'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { resolveConfig } from 'vite'

test('the S5 launcher flag skips dotenv while ordinary Vite development loads it', async t => {
  const root = await mkdtemp(join(tmpdir(), 's5-vite-'))
  t.after(() => rm(root, { recursive: true, force: true }))
  await writeFile(join(root, '.env'), 'VITE_S5_DOTENV_PROBE=synthetic-base\n')
  await writeFile(join(root, '.env.development.local'), 'VITE_S5_MODE_PROBE=synthetic-mode\n')
  const previous = process.env.S5_VITE_DISABLE_DOTENV
  t.after(() => {
    if (previous === undefined) delete process.env.S5_VITE_DISABLE_DOTENV
    else process.env.S5_VITE_DISABLE_DOTENV = previous
  })
  delete process.env.S5_VITE_DISABLE_DOTENV

  const options = { root, configFile: fileURLToPath(new URL('../vite.config.js', import.meta.url)) }
  const ordinary = await resolveConfig(options, 'serve')
  assert.equal(ordinary.env.VITE_S5_DOTENV_PROBE, 'synthetic-base')
  assert.equal(ordinary.env.VITE_S5_MODE_PROBE, 'synthetic-mode')

  process.env.S5_VITE_DISABLE_DOTENV = '1'
  const isolated = await resolveConfig(options, 'serve')
  assert.equal(isolated.env.VITE_S5_DOTENV_PROBE, undefined)
  assert.equal(isolated.env.VITE_S5_MODE_PROBE, undefined)
})
