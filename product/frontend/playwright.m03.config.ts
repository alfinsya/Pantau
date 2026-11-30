import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests', testMatch: ['m02.spec.ts','m03.spec.ts'], workers: 1, reporter: 'list', timeout: 60_000,
  expect: { timeout: 15_000 },
  use: { baseURL: 'http://127.0.0.1:5174', channel: 'chrome', headless: true, trace: 'off', screenshot: 'off' },
  webServer: [
    { command: '..\\backend\\.venv\\Scripts\\python.exe ..\\backend\\tests\\browser_server.py', url: 'http://127.0.0.1:8001/health/ready', reuseExistingServer: false, timeout: 60_000 },
    { command: 'npx vite --mode test --host 127.0.0.1 --port 5174 --strictPort', url: 'http://127.0.0.1:5174', reuseExistingServer: false, timeout: 60_000 },
    { command: '..\\backend\\.venv\\Scripts\\python.exe ..\\backend\\tests\\browser_worker.py', url: 'http://127.0.0.1:8002', reuseExistingServer: false, timeout: 60_000 },
  ],
})
