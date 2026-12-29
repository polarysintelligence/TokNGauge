// @ts-check
// Invented usage logs in a throw-away HOME, so the E2E run never reads or
// writes the real ones.
const fs = require('fs');
const os = require('os');
const path = require('path');

const XSS_PROJECT = '<img src=x onerror=window.__xss=1>';
const QUOTED_PROJECT = `a" onmouseover="window.__xss=1" x='`;
const XSS_MODEL = '<svg onload=window.__xss=1>';

function claudeSession(project, model, n) {
  const at = new Date().toISOString();
  const base = { cwd: `/work/${project}`, sessionId: `s${n}`, timestamp: at };
  return [
    { ...base, type: 'user', uuid: `u${n}`, message: { role: 'user', content: 'hello' } },
    {
      ...base, type: 'assistant', uuid: `a${n}`, requestId: `req_${n}`,
      message: {
        id: `msg_${n}`, role: 'assistant', model, content: [{ type: 'text', text: 'hi' }],
        usage: {
          input_tokens: 1200, output_tokens: 3400,
          cache_read_input_tokens: 56000, cache_creation_input_tokens: 7800,
        },
      },
    },
  ].map(l => JSON.stringify(l)).join('\n') + '\n';
}

function createSandbox() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tokngauge-e2e-'));
  const sessions = [
    ['demo', 'claude-opus-4'],
    [XSS_PROJECT, 'claude-opus-4'],
    [QUOTED_PROJECT, XSS_MODEL],
  ];
  sessions.forEach(([project, model], i) => {
    // Older parsers take the project name from the folder, newer ones from cwd.
    const folder = path.join(dir, '.claude', 'projects', `-work-${project}`);
    fs.mkdirSync(folder, { recursive: true });
    fs.writeFileSync(path.join(folder, `s${i}.jsonl`), claudeSession(project, model, i));
  });
  return dir;
}

module.exports = { createSandbox, XSS_PROJECT, QUOTED_PROJECT };
