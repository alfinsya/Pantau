import { defineConfig } from '@playwright/test'
export default defineConfig({
 testDir:'./tests',testMatch:['m08_draft.spec.ts'],workers:1,reporter:'list',timeout:60000,expect:{timeout:15000},
 use:{baseURL:'http://127.0.0.1:5174',channel:'chrome',headless:true,trace:'off',screenshot:'off'},
 webServer:[
  {command:'..\\backend\\.venv\\Scripts\\python.exe ..\\backend\\tests\\browser_server_m08.py',url:'http://127.0.0.1:8001/health/ready',reuseExistingServer:false,timeout:60000},
  {command:'npx vite --mode m08test --host 127.0.0.1 --port 5174 --strictPort',url:'http://127.0.0.1:5174',reuseExistingServer:false,timeout:60000},
  {command:'..\\backend\\.venv\\Scripts\\python.exe ..\\backend\\tests\\browser_worker.py',url:'http://127.0.0.1:8002',reuseExistingServer:false,timeout:60000},
 ]
})
