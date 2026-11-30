import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  testMatch: ["v2.spec.ts"],
  workers: 1,
  reporter: "list",
  timeout: 150000,
  expect: { timeout: 20000 },
  use: {
    actionTimeout: 20000,
    baseURL: "http://127.0.0.1:5174",
    channel: "chrome",
    headless: true,
    trace: "off",
    screenshot: "off",
  },
  webServer: [
    {
      command:
        "..\\backend\\.venv\\Scripts\\python.exe ..\\backend\\tests\\browser_server_v2.py",
      url: "http://127.0.0.1:8001/health/ready",
      reuseExistingServer: false,
      timeout: 150000,
    },
    {
      command:
        "npx vite --mode m08test --host 127.0.0.1 --port 5174 --strictPort",
      url: "http://127.0.0.1:5174",
      reuseExistingServer: false,
      timeout: 60000,
    },
    {
      command:
        "..\\backend\\.venv\\Scripts\\python.exe ..\\backend\\tests\\browser_worker.py",
      env: { PANTAU_BROWSER_V2: "1" },
      url: "http://127.0.0.1:8002",
      reuseExistingServer: false,
      timeout: 150000,
    },
  ],
});
