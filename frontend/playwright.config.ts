import os from 'node:os'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
import { defineConfig, devices } from '@playwright/test'

// Browser tests run against the real server (built UI in backend/static) on a fresh,
// throwaway database, so they never touch anyone's data.
const PORT = Number(process.env.E2E_PORT || 8123)
const dataDir = process.env.E2E_DATA_DIR || path.join(os.tmpdir(), `aj-e2e-${Date.now()}`)

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1, // specs share one server; each resets the demo workspace first
  timeout: 60_000,
  expect: { timeout: 15_000 },
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } }],
  webServer: {
    command: `${process.env.PYTHON || 'python'} -m uvicorn app.main:app --host 127.0.0.1 --port ${PORT}`,
    cwd: path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'backend'),
    url: `http://127.0.0.1:${PORT}/api/health`,
    timeout: 120_000,
    reuseExistingServer: false,
    env: {
      AGENTJERRY_DATA_DIR: dataDir,
      AGENTJERRY_STEP_PACING_MS: '0',
      AGENTJERRY_SCHEDULER: '0',
      AGENTJERRY_RATE_LIMIT_PER_MIN: '0',
      AGENTJERRY_PUBLIC_URL: `http://127.0.0.1:${PORT}`,
    },
  },
})
