import { defineConfig } from '@playwright/test'

const external = process.env.ARC_CABINET_TEST_ORIGIN
export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  workers: 2,
  retries: 0,
  timeout: 35000,
  expect: { timeout: 6000 },
  reporter: 'line',
  outputDir: process.env.ARC_CABINET_TEST_OUTPUT || 'test-results',
  use: {
    baseURL: external || 'http://127.0.0.1:4189',
    browserName: 'chromium',
    channel: process.env.ARC_CABINET_CHROME || undefined,
    viewport: { width: 390, height: 844 },
    locale: 'ru-RU',
    serviceWorkers: 'block',
    actionTimeout: 6500,
    screenshot: 'only-on-failure',
  },
  webServer: external
    ? undefined
    : {
        command: 'node tests/serve.mjs',
        url: 'http://127.0.0.1:4189/app/',
        reuseExistingServer: false,
      },
})
