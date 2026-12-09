import { defineConfig, devices } from '@playwright/test'

if (process.env.BUGNOVA_E2E !== '1' || !process.env.BUGNOVA_API_TARGET) {
  throw new Error('Set BUGNOVA_E2E=1 and BUGNOVA_API_TARGET to an isolated Django test database server.')
}

const port = Number(process.env.BUGNOVA_E2E_PORT || 4173)
const baseURL = `http://127.0.0.1:${port}`
export default defineConfig({
  testDir: './tests',
  timeout: 75000,
  workers: 1,
  reporter: 'list',
  use: {
    baseURL,
    trace: 'off',
    screenshot: 'off',
    ...devices['Desktop Chrome'],
    channel: process.env.BUGNOVA_BROWSER_CHANNEL || 'chrome',
  },
  webServer: {
    command: `node ./node_modules/vite/bin/vite.js --host 127.0.0.1 --port ${port} --strictPort`,
    url: baseURL,
    reuseExistingServer: false,
    timeout: 90000,
    stdout: 'ignore',
    stderr: 'pipe',
  },
})
