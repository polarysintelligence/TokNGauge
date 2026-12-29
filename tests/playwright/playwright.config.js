// @ts-check
const { defineConfig } = require('@playwright/test');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { createSandbox } = require('./fixtures');

const repoRoot = path.resolve(__dirname, '..', '..');
const port = process.env.TNG_E2E_PORT || '8766';
const baseURL = `http://127.0.0.1:${port}`;

// Workers load this file again and inherit the variable: one sandbox per run.
if (!process.env.TNG_E2E_HOME) process.env.TNG_E2E_HOME = createSandbox();
const home = process.env.TNG_E2E_HOME;

const venvPython = path.join(repoRoot, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
const python = process.env.TNG_E2E_PYTHON || (fs.existsSync(venvPython) ? venvPython : 'python3');

module.exports = defineConfig({
  testDir: '.',
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  // Outside the repo, so a run leaves nothing behind in it.
  outputDir: path.join(os.tmpdir(), 'tokngauge-e2e-results'),
  globalTeardown: require.resolve('./teardown.js'),
  use: {
    baseURL,
    trace: 'retain-on-failure',
    // Optional: a browser that is already installed.
    launchOptions: { executablePath: process.env.TNG_E2E_CHROMIUM || undefined },
  },
  webServer: {
    command: `"${python}" "${path.join(repoRoot, 'server.py')}"`,
    cwd: repoRoot,
    env: {
      // Every place a provider looks for logs, so none of them is real.
      HOME: home,
      USERPROFILE: home,
      APPDATA: home,
      XDG_CONFIG_HOME: path.join(home, '.config'),
      CLAUDE_CONFIG_DIRS: '',
      CLAUDE_CONFIG_DIR: path.join(home, '.claude'),
      CODEX_HOME: path.join(home, '.codex'),
      COPILOT_HOME: path.join(home, '.copilot'),
      GEMINI_HOME: path.join(home, '.gemini'),
      CURSOR_HOME: path.join(home, '.cursor'),
      TOKNGAUGE_HOST: '127.0.0.1',
      TOKNGAUGE_ALLOWED_HOSTS: '',
      TOKNGAUGE_RELOAD: '0',
      TOKNGAUGE_PORT: port,
      TOKNGAUGE_CACHE_DIR: path.join(home, 'cache'),
      TOKNGAUGE_CONFIG: path.join(home, 'config.json'),
      TOKNGAUGE_PRICING: path.join(home, 'pricing.json'),
      PYTHONDONTWRITEBYTECODE: '1',
    },
    url: `${baseURL}/api/providers`,
    reuseExistingServer: false,
    timeout: 60_000,
  },
  projects: [
    { name: 'chromium', use: { browserName: 'chromium' } },
  ],
});
