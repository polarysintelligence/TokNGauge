// @ts-check
const fs = require('fs');
const os = require('os');
const path = require('path');

module.exports = async () => {
  const dir = process.env.TNG_E2E_HOME;
  if (dir && path.dirname(dir) === os.tmpdir() && path.basename(dir).startsWith('tokngauge-e2e-')) {
    fs.rmSync(dir, { recursive: true, force: true });
  }
};
