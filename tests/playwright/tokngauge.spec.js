// @ts-check
const { test, expect } = require('@playwright/test');
const { XSS_PROJECT, QUOTED_PROJECT } = require('./fixtures');

const DEFAULTS = {
  language: 'es', currency: 'USD', charsPerToken: 4, inputMultiplier: 5,
  enabledProviders: ['copilot-cli', 'copilot-vscode', 'cursor', 'claude', 'codex', 'gemini'],
  fxRates: { USD: 1, EUR: 0.92, GBP: 0.79 },
  monthlyBudgetUSD: 0, subscriptionMonthlyUSD: 0,
};

/** A complete /api/cost answer; `summary` and `extra` override parts of it. */
function costResponse(summary = {}, extra = {}) {
  return {
    summary: {
      totalCostUSD: 2, todayCostUSD: 2, totalInputTokens: 1000, totalOutputTokens: 2000,
      totalTokens: 3000, totalTurns: 3, totalToolCalls: 4, sessionCount: 1, todaySessionCount: 1,
      byProvider: { claude: 1 }, ...summary,
    },
    timeSeries: { '2026-01-02': { cost: 2, sessions: 1, byProvider: { claude: 2 } } },
    byProject: { demo: { cost: 2, sessions: 1, turns: 3 } },
    byProvider: { claude: { cost: 2, sessions: 1, turns: 3 } },
    byModel: { 'claude-opus-4': { cost: 2, inputTokens: 1000, outputTokens: 2000 } },
    sessions: [{ source: 'claude', project: 'demo', startTime: '2026-01-02T10:00:00Z', turns: 3, toolCalls: 4, estimatedCostUSD: 2 }],
    ...extra,
  };
}
const mockCost = (page, body) => page.route('**/api/cost?*', route => route.fulfill({ json: body }));

const cards = (page) => page.locator('.cost-card').first();

async function openSettings(page) {
  await page.locator('#tng-settings-btn').click();
  await expect(page.locator('#tng-settings-modal')).toBeVisible();
}
async function saveSettings(page) {
  await page.locator('#tng-save-settings').click();
  await expect(page.locator('#tng-settings-modal')).toHaveCount(0); // closes once saved
}

/** @type {string[]} */
let problems = [];
test.beforeEach(async ({ page, request }) => {
  expect((await request.post('/api/config', { data: DEFAULTS })).ok()).toBeTruthy();
  problems = [];
  page.on('pageerror', e => problems.push(String(e)));
  page.on('console', m => {
    if (/Content.Security.Policy/i.test(m.text())) problems.push(m.text());
  });
});
test.afterEach(() => {
  expect(problems).toEqual([]); // no script errors, nothing blocked by the CSP
});

test('home page loads with title and logo', async ({ page }) => {
  await page.goto('/');
  await expect(page).toHaveTitle(/TokNGauge/);
  await expect(page.locator('.tng-logo')).toBeVisible();
  await expect(page.locator('h1.tng-title')).toContainText('TokNGauge');
  await expect(page.locator('.tng-footer a')).toHaveAttribute('href', 'https://github.com/polarysintelligence/TokNGauge');
});

test('source dropdown lists the providers and filters', async ({ page }) => {
  await page.goto('/');
  await page.locator('#tng-source-dd-btn').click();
  const options = page.locator('.tng-source-dd-option');
  await expect(options.first()).toBeVisible();
  expect(await options.count()).toBeGreaterThanOrEqual(7); // "All" + the providers
  const filtered = page.waitForRequest(/\/api\/cost\?.*source=claude/);
  await page.locator('.tng-source-dd-option[data-source="claude"]').click();
  await filtered;
  await expect(page.locator('.tng-source-dd-label')).toHaveText('Claude');
});

test('summary cards show the invented sessions, cache included', async ({ page }) => {
  await page.goto('/');
  await expect(cards(page)).toBeVisible();
  await expect(page.locator('.cost-card-today .cost-card-sub')).toContainText('3 sesiones');
  await expect(page.locator('.cost-note-api')).toHaveText('Coste equivalente a precio de API, no es tu factura.');
  const row = page.locator('.cost-table-models tbody tr', { hasText: 'claude-opus-4' });
  await expect(row.locator('td').nth(3)).toHaveText('112.0K'); // two sessions × 56K
});

test('every tab renders', async ({ page }) => {
  await page.goto('/');
  for (const view of ['daily', 'monthly', 'yearly', 'projects', 'today']) {
    await page.locator(`.cost-tab[data-view="${view}"]`).click();
    await expect(page.locator(`.cost-tab[data-view="${view}"]`)).toHaveClass(/active/);
    await expect(cards(page)).toBeVisible();
  }
});

test('bars get their width despite the CSP', async ({ page }) => {
  await page.goto('/');
  await page.locator('.cost-tab[data-view="projects"]').click();
  const bar = page.locator('.cost-bar-fill').first();
  await expect(bar).toBeVisible();
  const [w, track] = await bar.evaluate(el => [el.clientWidth, el.parentElement.clientWidth]);
  expect(w).toBe(track); // the most expensive project fills the track
});

test('theme button toggles and is remembered', async ({ page }) => {
  await page.goto('/');
  const html = page.locator('html');
  await expect(html).toHaveAttribute('data-ui-theme', 'dark');
  await page.locator('#tng-theme-btn').click();
  await expect(html).toHaveAttribute('data-ui-theme', 'light');
  await page.reload();
  await expect(html).toHaveAttribute('data-ui-theme', 'light');
});

test('opening settings shows language + formula controls', async ({ page }) => {
  await page.goto('/');
  await openSettings(page);
  await expect(page.locator('select#tng-lang')).toBeVisible();
  await expect(page.locator('input#tng-cpt')).toBeVisible();
  await expect(page.locator('input#tng-im')).toBeVisible();
});

test('changing language to English updates UI strings', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.cost-tab[data-view="today"]')).toContainText('Hoy');
  await openSettings(page);
  await page.locator('select#tng-lang').selectOption('en');
  await saveSettings(page);
  await expect(page.locator('.cost-tab[data-view="today"]')).toContainText('Today');
  await expect(page.locator('.cost-note-api')).toHaveText('Equivalent cost at API prices, not your bill.');
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  await expect(page.locator('#tng-settings-btn')).toHaveAttribute('title', 'Settings');
  await page.reload();
  await expect(page.locator('.cost-tab[data-view="today"]')).toContainText('Today');
});

test('changing currency converts with the manual rate', async ({ page }) => {
  await mockCost(page, costResponse());
  await page.goto('/');
  await expect(page.locator('.cost-card-today .cost-card-value')).toHaveText('$2.0000');
  await openSettings(page);
  await expect(page.locator('.cost-settings')).toContainText('Son manuales');
  await page.locator('#tng-currency').selectOption('EUR');
  await page.locator('#tng-fx-EUR').fill('0.5');
  await saveSettings(page);
  await expect(page.locator('.cost-card-today .cost-card-value')).toHaveText('€1.0000');
  await expect(page.locator('#cost-badge')).toContainText('€1.00');
});

test('changing formula persists via API roundtrip', async ({ page, request }) => {
  await page.goto('/');
  await openSettings(page);
  await page.locator('input#tng-cpt').fill('6');
  await page.locator('input#tng-im').fill('3');
  await saveSettings(page);

  const cfg = await (await request.get('/api/config')).json();
  expect(cfg.charsPerToken).toBe(6);
  expect(cfg.inputMultiplier).toBe(3);
});

test('toggling a provider persists in config', async ({ page, request }) => {
  await page.goto('/');
  await openSettings(page);
  await page.locator('.cost-provider-item input[value="copilot-cli"]').uncheck();
  await saveSettings(page);

  const cfg = await (await request.get('/api/config')).json();
  expect(cfg.enabledProviders).toHaveLength(DEFAULTS.enabledProviders.length - 1);
  expect(cfg.enabledProviders).not.toContain('copilot-cli');
});

test('a failed save keeps the settings open and says so', async ({ page }) => {
  await page.goto('/');
  await openSettings(page);
  await page.route('**/api/config', route => route.fulfill({ status: 403, json: { detail: 'no' } }));
  await page.locator('#tng-save-settings').click();
  await expect(page.locator('#tng-save-status')).toContainText('No se ha podido guardar');
  await expect(page.locator('#tng-settings-modal')).toBeVisible();
});

test('price table filters and only sends edited values', async ({ page }) => {
  await page.goto('/');
  await openSettings(page);
  const rows = page.locator('.cost-pricing-table tbody tr');
  await expect(rows.first()).toBeVisible();
  const total = await rows.count();
  await page.locator('#tng-pricing-filter').fill('claude-opus-4');
  expect(await rows.locator('visible=true').count()).toBeLessThan(total);
  await expect(page.locator('.tng-price-input[data-model="claude-opus-4"][data-field="cacheWriteLong"]')).toHaveCount(1);

  await page.locator('.tng-price-input[data-model="claude-opus-4"][data-field="input"]').fill('99');
  const sent = page.waitForRequest(r => r.url().endsWith('/api/pricing') && r.method() === 'POST');
  await saveSettings(page);
  expect((await sent).postDataJSON()).toEqual({ models: { 'claude-opus-4': { input: 99 } }, premium: {} });

  await openSettings(page);
  await expect(page.locator('.tng-price-input[data-model="claude-opus-4"][data-field="input"]')).toHaveValue('99');
  page.on('dialog', d => d.accept());
  await page.locator('#tng-pricing-reset').click();
  await expect(page.locator('#tng-pricing-status')).toContainText('restablecidos');
  await expect(page.locator('.tng-price-input[data-model="claude-opus-4"][data-field="input"]')).not.toHaveValue('99');
});

test('a new model is stored only once its prices are filled in', async ({ page, request }) => {
  const stored = async () => (await (await request.get('/api/pricing')).json()).overrides.models;
  await page.goto('/');
  await openSettings(page);
  await page.locator('#tng-pricing-newmodel').fill('My-Model');
  await page.locator('#tng-pricing-add').click();
  const cell = (f) => page.locator(`.tng-price-input[data-model="my-model"][data-field="${f}"]`);
  await expect(cell('input')).toBeFocused();
  expect(await stored()).toEqual({});

  await cell('input').fill('2');
  await page.locator('#tng-save-settings').click();
  await expect(page.locator('#tng-save-status')).toContainText('my-model');
  expect(await stored()).toEqual({});

  await cell('output').fill('8');
  await saveSettings(page);
  expect((await stored())['my-model']).toMatchObject({ input: 2, output: 8 });
  await request.delete('/api/pricing', { headers: { 'Content-Type': 'application/json' } });
});

test('the saved summary can be deleted from settings', async ({ page, request }) => {
  await page.goto('/');
  await expect(page.locator('.cost-card').first()).toBeVisible();
  await page.locator('#tng-settings-btn').click();
  await page.locator('#tng-cache-clear').click();
  await expect(page.locator('#tng-cache-status')).toContainText('✓');
  expect((await (await request.get('/api/cache')).json()).files).toBe(0);
});

test('budget and subscription are saved in USD', async ({ page, request }) => {
  await page.goto('/');
  await openSettings(page);
  await expect(page.locator('label[for="tng-budget"]')).toContainText('USD');
  await page.locator('#tng-budget').fill('120');
  await page.locator('#tng-subscription').fill('20.5');
  await saveSettings(page);
  expect(await (await request.get('/api/config')).json()).toMatchObject({ monthlyBudgetUSD: 120, subscriptionMonthlyUSD: 20.5 });
});

test('analysis and sessions views render and export', async ({ page, request }) => {
  const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto('/');
  for (const [id, view] of [['analysis', 'insights/analysis'], ['sessions', 'insights/sessions']]) {
    const loaded = page.waitForResponse(r => r.url().includes(view) && r.ok());
    await page.locator('.cost-tab').nth(id === 'analysis' ? 5 : 6).click();
    await loaded;
    await expect(page.locator(`.ins-root[data-ins="${id}"] .ins-content`)).not.toBeEmpty();
    await expect(page.locator('.ins-error')).toHaveCount(0);
  }
  await page.locator('.ins-expand').first().click();
  await expect(page.locator('.ins-expand').first()).toHaveAttribute('aria-expanded', 'true');
  const csv = await request.get('/api/export?format=csv&section=sessions');
  expect(csv.ok()).toBeTruthy();
  expect(await csv.text()).toContain('api_equivalent_cost_usd');
  expect(errors).toEqual([]);
});

test('no sideways scrolling on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 700 });
  await page.goto('/');
  await expect(page.locator('.cost-card').first()).toBeVisible();
  const extra = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(extra).toBeLessThanOrEqual(0);
});

test('an optional view can register its own tab', async ({ page }) => {
  await mockCost(page, costResponse());
  await page.route('**/static/insights.js', r => r.fulfill({ contentType: 'text/javascript', body: `
    tngI18n.extend('es', { 'tab.probe': 'Prueba' });
    tngApp.registerView({
      id: 'probe', labelKey: 'tab.probe',
      render: async () => '<p id="probe" data-width="50">' + tngApp.esc(JSON.stringify(tngApp.getState())) + '</p>',
      attach: (body) => { body.querySelector('#probe').dataset.attached = 'yes'; },
    });` }));
  await page.goto('/');
  await expect(page.locator('.cost-tab')).toHaveCount(6);
  await page.locator('.cost-tab', { hasText: 'Prueba' }).click();
  await expect(page.locator('#probe')).toHaveAttribute('data-attached', 'yes');
  await page.evaluate(() => /** @type {any} */ (window).tngApp.setProject('demo'));
  await expect(page.locator('#probe')).toContainText('"project":"demo"');
});

test('the dashboard works without the optional files', async ({ page }) => {
  await page.route('**/static/insights.*', r => r.fulfill({ status: 404, body: '' }));
  await page.goto('/');
  await expect(cards(page)).toBeVisible();
});

// ── Escaping ───────────────────────────────────────────────────────

/** Nothing from the data became markup, and nothing ran. */
async function expectInert(page) {
  await expect(page.locator('img[src="x"], [onerror], [onmouseover], [onload]')).toHaveCount(0);
  expect(await page.evaluate(() => /** @type {any} */ (window).__xss)).toBeUndefined();
}

test('hostile names from real log files are shown as text', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.cost-table-models')).toBeVisible();
  await expectInert(page);

  await page.locator('.cost-tab[data-view="projects"]').click();
  await expect(page.locator('.cost-project-link').first()).toBeVisible();
  const names = await page.locator('.cost-project-link').evaluateAll(els => els.map(e => /** @type {HTMLElement} */ (e).dataset.project));
  expect(names).toEqual(expect.arrayContaining([XSS_PROJECT, QUOTED_PROJECT]));
  await expectInert(page);

  // The name survives the round trip as a filter.
  await page.locator('.cost-project-link').nth(names.indexOf(QUOTED_PROJECT)).click();
  await expect(page.locator('.cost-project-filter strong')).toHaveText(QUOTED_PROJECT);
  await expect(page.locator('.cost-card-total .cost-card-sub')).toContainText('1 sesiones');
  await expectInert(page);
});

test('hostile values in every API field are shown as text', async ({ page }) => {
  const evil = `"'><img src=x onerror=window.__xss=1>`;
  await mockCost(page, costResponse(
    { byProvider: { [evil]: evil }, unpricedModels: [evil], unpricedTokens: evil, totalTurns: evil, estimatedCostUSD: 1 },
    {
      timeSeries: { [evil]: { cost: 2, sessions: evil, byProvider: { [evil]: 1, claude: 1 } } },
      byProject: { [evil]: { cost: 2, sessions: evil } },
      byProvider: { [evil]: { cost: 2, sessions: evil, turns: evil }, constructor: { cost: 1, sessions: 1, turns: 1 } },
      byModel: { [evil]: { cost: 2, inputTokens: evil, outputTokens: evil, priced: false, copilotCredits: 1 } },
      sessions: [{ source: evil, project: evil, startTime: evil, turns: evil, toolCalls: evil, estimatedCostUSD: evil }],
    },
  ));
  await page.route('**/api/providers', r => r.fulfill({ json: [{ id: evil, displayName: evil, available: true }] }));
  await page.route('**/api/pricing', r => r.fulfill({ json: {
    path: evil, exists: true, defaults: {}, overrides: { models: {}, premium: {} },
    effective: { models: { [evil]: { input: evil } }, premium: { [evil]: evil } },
  } }));
  await page.goto('/');
  for (const view of ['today', 'daily', 'monthly', 'yearly', 'projects']) {
    await page.locator(`.cost-tab[data-view="${view}"]`).click();
    await expect(cards(page)).toBeVisible();
    await expectInert(page);
  }
  await openSettings(page);
  await expect(page.locator('.cost-pricing-table tbody code')).toHaveText(evil);
  await expectInert(page);
});

// ── New fields ─────────────────────────────────────────────────────

test('warns about unpriced models and estimated cost, shows Copilot credits', async ({ page }) => {
  await mockCost(page, costResponse(
    {
      unpricedModels: ['mystery-1'], unpricedTokens: 12000, estimatedCostUSD: 1.5,
      totalCacheReadTokens: 2_000_000, totalCacheWriteTokens: 3000,
    },
    { byModel: {
      'mystery-1': { cost: 1, inputTokens: 1, outputTokens: 1, priced: false, copilotCredits: 0 },
      'claude-opus-4': { cost: 1, inputTokens: 1, outputTokens: 1, priced: true, copilotCredits: 100 },
    } },
  ));
  await page.goto('/');
  await expect(page.locator('#tng-unpriced')).toContainText('mystery-1');
  await expect(page.locator('#tng-unpriced')).toContainText('12.0K');
  await expect(page.locator('#tng-estimated')).toContainText('$1.50');
  await expect(page.locator('.cost-card-cache')).toHaveText('Caché: 2.0M leídos · 3.0K escritos');
  await expect(page.locator('.cost-unpriced-tag')).toHaveCount(1);
  await expect(page.locator('.cost-table-models thead')).toContainText('Créditos IA');
  await expect(page.locator('.cost-table-models tbody tr').nth(1).locator('td').last()).toHaveText('100.0');
});

test('works when the backend does not send the new fields', async ({ page }) => {
  await mockCost(page, costResponse());
  await page.goto('/');
  await expect(cards(page)).toBeVisible();
  await expect(page.locator('#tng-unpriced, #tng-estimated, .cost-unpriced-tag, .cost-card-cache')).toHaveCount(0);
  await expect(page.locator('.cost-table-models thead')).not.toContainText('Créditos IA');
  await expect(page.locator('#cost-panel-body')).not.toContainText(/undefined|NaN/);
});

// ── Security, from a real browser ──────────────────────────────────

test('another site cannot write to the API', async ({ page, request }) => {
  // A page on a foreign origin, served by the test itself.
  await page.route('http://evil.example/', r => r.fulfill({ contentType: 'text/html', body: '<p>evil</p>' }));
  await page.goto('http://evil.example/');
  const target = test.info().project.use.baseURL + '/api/config';
  await page.evaluate(url => fetch(url, { method: 'POST', mode: 'no-cors', body: '{"language":"en"}' }).catch(() => {}), target);
  expect((await (await request.get('/api/config')).json()).language).toBe('es');
});

test('icons are served (svg + png + manifest)', async ({ request }) => {
  for (const file of ['icons/icon.svg', 'icons/icon-256.png', 'icons/icon.ico', 'manifest.webmanifest']) {
    expect((await request.get(`/static/${file}`)).status()).toBe(200);
  }
});
