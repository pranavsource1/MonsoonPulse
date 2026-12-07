import { defineConfig, devices } from '@playwright/test';
import { resolve } from 'node:path';

const root = resolve(import.meta.dirname, '..');
const windows = process.platform === 'win32';
const backend = 'http://127.0.0.1:8766';
const preview = 'http://127.0.0.1:4173';

export default defineConfig({
  testDir: './browser',
  timeout: 45_000,
  workers: 1,
  reporter: 'list',
  use: { baseURL: preview, channel: 'chrome', colorScheme: 'light', screenshot: 'only-on-failure' },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 1000 } } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
  webServer: [
    {
      command: (windows ? '.\\.venv\\Scripts\\python.exe' : './.venv/bin/python') +
        ' -m monsoon serve --port 8766',
      cwd: root,
      url: backend + '/api/v1/health',
      env: { MONSOON_LLM_PROVIDER: 'template', MONSOON_API_RATE_LIMIT: '1500', MONSOON_API_SCHEDULE: 'false' },
      timeout: 105_000,
    },
    {
      command: (windows ? 'npm.cmd' : 'npm') + ' run preview -- --host 127.0.0.1 --port 4173 --strictPort',
      url: preview,
      env: { MONSOON_API_PROXY_TARGET: backend },
      timeout: 40_000,
    },
  ],
});
