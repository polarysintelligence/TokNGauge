// ── TokNGauge — "Analysis" and "Sessions" views ──────────────────
// Optional: plugs into app.js through window.tngApp.
(function () {
  'use strict';

  const app = window.tngApp, i18n = window.tngI18n;
  if (!app || !i18n || !i18n.extend) return;
  const { esc, t, fmtCostShort, fmtTokens, provIcon } = app;

  i18n.extend('es', {
    'tab.analysis': '🔎 Análisis',
    'tab.sessions': '🧾 Sesiones',
    'ins.error': 'No se han podido cargar los datos.',
    'ins.retry': 'Reintentar',
    'ins.updating': 'Actualizando…',
    'ins.updated': 'Datos actualizados',
    'ins.empty': 'No hay uso registrado en este periodo.',
    'ins.apiNote': 'Importes equivalentes a precio de API. No son una factura ni lo que cobra tu suscripción.',
    'ins.period': 'Periodo',
    'ins.period.today': 'Hoy',
    'ins.period.7d': '7 días',
    'ins.period.30d': '30 días',
    'ins.period.month': 'Este mes',
    'ins.period.all': 'Todo',
    'ins.period.custom': 'Elegir fechas',
    'ins.forecast': 'Previsión del mes',
    'ins.forecast.spent': 'Gastado este mes',
    'ins.forecast.day': 'Día {day} de {days}',
    'ins.forecast.average': 'Media diaria',
    'ins.forecast.averageSub': 'gasto del mes ÷ días transcurridos',
    'ins.forecast.end': 'Previsión a fin de mes',
    'ins.forecast.endSub': 'media diaria × días del mes',
    'ins.forecast.unreliable': 'Poco fiable: hacen falta al menos {days} días del mes para una previsión razonable.',
    'ins.budget.label': 'Presupuesto usado',
    'ins.budget.none': 'Sin presupuesto mensual. Puedes ponerlo en Ajustes.',
    'ins.budget.on_track': 'En rumbo: al ritmo actual no pasarás de {budget}.',
    'ins.budget.will_exceed': 'Al ritmo actual pasarás de {budget} el {date}.',
    'ins.budget.exceeded': 'Presupuesto superado: pasaste de {budget} el {date}.',
    'ins.budget.scope': 'El presupuesto y la suscripción cuentan todo tu uso, sin los filtros.',
    'ins.subscription': 'Lo usado este mes costaría {cost} a precio de API: {n} veces tu cuota de {fee}. A este ritmo, {end} veces a fin de mes.',
    'ins.compare': 'Comparación',
    'ins.compare.ranges': '{a} frente a {b}',
    'ins.compare.partial': 'El día de hoy aún no ha terminado.',
    'ins.compare.uneven': 'Los tramos no duran lo mismo: {a} días frente a {b}.',
    'ins.metric.cost': 'Coste',
    'ins.metric.tokens': 'Tokens',
    'ins.metric.sessions': 'Sesiones',
    'ins.metric.costPerSession': 'Coste por sesión',
    'ins.compare.before': 'Antes: {value}',
    'ins.compare.noBase': 'sin datos previos',
    'ins.compare.same': 'igual',
    'ins.compare.new': 'nuevo',
    'ins.compare.gone': 'sin uso ahora',
    'ins.movers.models': 'Modelos que más cambian',
    'ins.movers.projects': 'Proyectos que más cambian',
    'ins.movers.none': 'Sin cambios.',
    'ins.up': 'sube',
    'ins.down': 'baja',
    'ins.branches': 'Coste por rama',
    'ins.branches.project': 'Proyecto',
    'ins.branches.none': 'Sin rama',
    'ins.branches.noneHelp': 'Uso cuyo registro no indica rama de git o la da como HEAD (ninguna rama activa).',
    'ins.branches.others': 'Otras {n} ramas',
    'ins.branches.empty': 'Los registros de este proyecto no indican ninguna rama.',
    'ins.subagents': 'Sesión principal y subagentes',
    'ins.subagents.main': 'Principal',
    'ins.subagents.sub': 'Subagentes',
    'ins.subagents.sessions': '{n} sesiones con subagentes',
    'ins.subagents.empty': 'No consta uso de subagentes. No todas las herramientas lo registran.',
    'ins.cache': 'Eficiencia de la caché',
    'ins.cache.help': 'Leído de caché ÷ (entrada nueva + leído + escrito). Solo uso medido, no estimado.',
    'ins.cache.hit': 'Desde caché',
    'ins.cache.writeCost': 'Coste escritura',
    'ins.cache.low_hit_rate': 'Menos del {rate} del contexto sale de caché (con {tokens} tokens o más).',
    'ins.cache.written_more_than_read': 'Se escribe más caché de la que se lee (con {tokens} tokens escritos o más).',
    'ins.cache.empty': 'No hay uso medido en este periodo.',
    'ins.sessions': 'Sesiones',
    'ins.sessions.count': '{n} sesiones · {cost}',
    'ins.sessions.last': 'Última actividad',
    'ins.sessions.models': 'Modelos',
    'ins.sessions.detail': 'Ver detalle de la sesión {id}',
    'ins.sessions.expensive': 'Cara para su proyecto',
    'ins.sessions.expensiveTip': '{times} veces la media del proyecto ({avg} por sesión)',
    'ins.sessions.rule': '“Cara para su proyecto”: más de {factor} veces la media por sesión del proyecto, desde {cost} y con al menos {n} sesiones en el proyecto.',
    'ins.sessions.sortBy': 'Ordenar por {col}',
    'ins.sessions.estimated': 'Estimado por número de caracteres, no medido',
    'ins.from': 'Desde',
    'ins.to': 'Hasta',
    'ins.badRange': 'La fecha inicial no puede ser posterior a la final.',
    'ins.pages': 'Páginas de sesiones',
    'ins.page': 'Página {n} de {total}',
    'ins.prev': 'Anterior',
    'ins.next': 'Siguiente',
    'ins.detail.id': 'Identificador',
    'ins.detail.whole': 'Sesión completa, aunque el periodo elegido solo cubra una parte.',
    'ins.detail.start': 'Inicio',
    'ins.detail.days': 'Por día',
    'ins.detail.branches': 'Ramas',
    'ins.detail.subagents': 'Subagentes',
    'ins.day': 'Día',
    'ins.export': 'Exportar',
    'ins.export.what': 'Contenido',
    'ins.export.daily': 'Por día',
    'ins.export.models': 'Por modelo',
    'ins.export.projects': 'Por proyecto',
    'ins.export.sessions': 'Sesiones',
    'ins.export.rows': 'Todos los registros',
    'ins.export.get': 'Descargar {format}',
    'ins.export.help': 'Usa el periodo y los filtros de esta pantalla. Importes en USD a precio de API. Incluye nombres de proyectos y ramas, pero no conversaciones ni rutas.',
  });
  i18n.extend('en', {
    'tab.analysis': '🔎 Analysis',
    'tab.sessions': '🧾 Sessions',
    'ins.error': 'The data could not be loaded.',
    'ins.retry': 'Try again',
    'ins.updating': 'Updating…',
    'ins.updated': 'Data updated',
    'ins.empty': 'No usage recorded in this period.',
    'ins.apiNote': 'Amounts are the equivalent at API prices. They are not an invoice nor what your subscription charges.',
    'ins.period': 'Period',
    'ins.period.today': 'Today',
    'ins.period.7d': '7 days',
    'ins.period.30d': '30 days',
    'ins.period.month': 'This month',
    'ins.period.all': 'All',
    'ins.period.custom': 'Pick dates',
    'ins.forecast': 'Month forecast',
    'ins.forecast.spent': 'Spent this month',
    'ins.forecast.day': 'Day {day} of {days}',
    'ins.forecast.average': 'Daily average',
    'ins.forecast.averageSub': 'spent this month ÷ days elapsed',
    'ins.forecast.end': 'Forecast for month end',
    'ins.forecast.endSub': 'daily average × days in the month',
    'ins.forecast.unreliable': 'Not reliable yet: a reasonable forecast needs at least {days} days of the month.',
    'ins.budget.label': 'Budget used',
    'ins.budget.none': 'No monthly budget. You can set one in Settings.',
    'ins.budget.on_track': 'On track: at this rate you will stay within {budget}.',
    'ins.budget.will_exceed': 'At this rate you will pass {budget} on {date}.',
    'ins.budget.exceeded': 'Over budget: you passed {budget} on {date}.',
    'ins.budget.scope': 'Budget and subscription count all your usage, ignoring the filters.',
    'ins.subscription': 'This month’s usage would cost {cost} at API prices: {n} times your {fee} fee. At this rate, {end} times by month end.',
    'ins.compare': 'Comparison',
    'ins.compare.ranges': '{a} against {b}',
    'ins.compare.partial': 'Today is not over yet.',
    'ins.compare.uneven': 'The ranges differ in length: {a} days against {b}.',
    'ins.metric.cost': 'Cost',
    'ins.metric.tokens': 'Tokens',
    'ins.metric.sessions': 'Sessions',
    'ins.metric.costPerSession': 'Cost per session',
    'ins.compare.before': 'Before: {value}',
    'ins.compare.noBase': 'no earlier data',
    'ins.compare.same': 'same',
    'ins.compare.new': 'new',
    'ins.compare.gone': 'not used now',
    'ins.movers.models': 'Models that changed most',
    'ins.movers.projects': 'Projects that changed most',
    'ins.movers.none': 'No changes.',
    'ins.up': 'up',
    'ins.down': 'down',
    'ins.branches': 'Cost by branch',
    'ins.branches.project': 'Project',
    'ins.branches.none': 'No branch',
    'ins.branches.noneHelp': 'Usage whose log names no git branch, or gives it as HEAD (no active branch).',
    'ins.branches.others': '{n} other branches',
    'ins.branches.empty': 'The logs of this project name no branch.',
    'ins.subagents': 'Main session and subagents',
    'ins.subagents.main': 'Main',
    'ins.subagents.sub': 'Subagents',
    'ins.subagents.sessions': '{n} sessions with subagents',
    'ins.subagents.empty': 'No subagent usage on record. Not every tool logs it.',
    'ins.cache': 'Cache efficiency',
    'ins.cache.help': 'Read from cache ÷ (new input + read + written). Measured usage only, not estimates.',
    'ins.cache.hit': 'From cache',
    'ins.cache.writeCost': 'Write cost',
    'ins.cache.low_hit_rate': 'Less than {rate} of the context comes from cache (with {tokens} tokens or more).',
    'ins.cache.written_more_than_read': 'More cache is written than read (with {tokens} tokens written or more).',
    'ins.cache.empty': 'No measured usage in this period.',
    'ins.sessions': 'Sessions',
    'ins.sessions.count': '{n} sessions · {cost}',
    'ins.sessions.last': 'Last activity',
    'ins.sessions.models': 'Models',
    'ins.sessions.detail': 'Show details of session {id}',
    'ins.sessions.expensive': 'Expensive for its project',
    'ins.sessions.expensiveTip': '{times} times the project average ({avg} per session)',
    'ins.sessions.rule': '“Expensive for its project”: over {factor} times the project’s average session, from {cost} and with at least {n} sessions in the project.',
    'ins.sessions.sortBy': 'Sort by {col}',
    'ins.sessions.estimated': 'Estimated from character counts, not measured',
    'ins.from': 'From',
    'ins.to': 'To',
    'ins.badRange': 'The first date cannot be later than the last.',
    'ins.pages': 'Session pages',
    'ins.page': 'Page {n} of {total}',
    'ins.prev': 'Previous',
    'ins.next': 'Next',
    'ins.detail.id': 'Identifier',
    'ins.detail.whole': 'The whole session, even if the chosen period covers only part of it.',
    'ins.detail.start': 'Started',
    'ins.detail.days': 'By day',
    'ins.detail.branches': 'Branches',
    'ins.detail.subagents': 'Subagents',
    'ins.day': 'Day',
    'ins.export': 'Export',
    'ins.export.what': 'Contents',
    'ins.export.daily': 'By day',
    'ins.export.models': 'By model',
    'ins.export.projects': 'By project',
    'ins.export.sessions': 'Sessions',
    'ins.export.rows': 'Every record',
    'ins.export.get': 'Download {format}',
    'ins.export.help': 'Uses the period and filters of this screen. Amounts in USD at API prices. Includes project and branch names, but no conversations or paths.',
  });

  // ── Helpers ──────────────────────────────────────────────────────
  const num = (v) => { const n = Number(v); return Number.isFinite(n) ? n : 0; };
  // Translations may hold values that come from the logs: escape the result.
  const tx = (key, params) => esc(t(key, params));
  const lang = () => app.getState().config.language || 'es';
  const url = (path, params) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v != null && v !== '') qs.set(k, String(v));
    return `${path}?${qs}`;
  };
  const percent = (ratio, digits = 0) => new Intl.NumberFormat(lang(), {
    style: 'percent', maximumFractionDigits: digits,
  }).format(num(ratio));
  const plain = (n, digits = 1) => new Intl.NumberFormat(lang(), { maximumFractionDigits: digits }).format(num(n));
  // "2026-03-01" is a calendar day: build it in local time, never as UTC.
  const parseDay = (day) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day || '');
    return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null;
  };
  const fmtDay = (day, year) => {
    const d = parseDay(day);
    return d ? d.toLocaleDateString(lang(), { day: 'numeric', month: 'short', ...(year ? { year: 'numeric' } : {}) }) : '—';
  };
  const fmtRange = (r) => r.from === r.to ? fmtDay(r.from) : `${fmtDay(r.from)} – ${fmtDay(r.to)}`;
  const fmtTime = (ts) => {
    const d = new Date(ts || NaN);
    return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString(lang(), {
      day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit',
    });
  };
  const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const option = (value, label, current) => `<option value="${esc(value)}"${value === current ? ' selected' : ''}>${esc(label)}</option>`;
  const title = (key) => `<h4 class="cost-section-title">${tx(key)}</h4>`;
  const note = (html, warn) => `<p class="cost-note ${warn ? 'cost-note-warn' : 'cost-note-api'}">${html}</p>`;
  const empty = (key) => `<p class="ins-empty">${tx(key)}</p>`;
  const card = (label, value, sub, cls = '') => `<div class="cost-card ${cls}"><div class="cost-card-label">${label}</div><div class="cost-card-value">${value}</div><div class="cost-card-sub">${sub}</div></div>`;
  const barRow = (label, width, value, share, cls = '') => `<div class="cost-bar-row ins-bar-row">
      <span class="cost-bar-label" title="${esc(label)}">${esc(label)}</span>
      <div class="cost-bar-track"><div class="cost-bar-fill ${cls}" data-width="${num(width)}"></div></div>
      <span class="cost-bar-value">${value}</span><span class="cost-bar-sessions">${share}</span></div>`;

  function periodButtons(ids, current) {
    return `<div class="cost-source-filter" role="group" aria-label="${tx('ins.period')}">${ids.map(id =>
      `<button type="button" class="cost-source-btn${id === current ? ' active' : ''}" data-act="period" data-value="${id}" data-focus="period-${id}" aria-pressed="${id === current}">${tx('ins.period.' + id)}</button>`).join('')}</div>`;
  }

  /**
   * A view that refreshes itself in place, so keyboard focus and scroll survive.
   * `load` returns the data for the current state and `draw` turns it into HTML.
   */
  function makeView({ id, load, draw, onAction }) {
    let seq = 0;
    const content = async () => {
      try {
        return draw(await load());
      } catch (e) {
        console.warn('[tokngauge]', e);
        return `<div class="ins-error" role="alert"><p>${tx('ins.error')}</p><button type="button" class="tng-btn-secondary" data-act="retry" data-focus="retry">${tx('ins.retry')}</button></div>`;
      }
    };
    const refresh = async (root) => {
      const mine = ++seq;
      const main = root.querySelector('.ins-content'), status = root.querySelector('.ins-status');
      main.setAttribute('aria-busy', 'true');
      status.textContent = t('ins.updating');
      const html = await content();
      if (mine !== seq || !root.isConnected) return;
      const active = document.activeElement;
      const focus = active && main.contains(active) ? active.dataset.focus : null;
      swap(main, html, active && active.closest('.ins-dates') && main.contains(active) ? active.closest('.ins-toolbar') : null);
      setWidths(main);
      main.removeAttribute('aria-busy');
      status.textContent = t('ins.updated');
      if (focus && !main.contains(active)) {
        const all = Array.from(main.querySelectorAll('[data-focus]'));
        const same = all.find(el => el.dataset.focus === focus && !el.disabled);
        // The button may be gone or disabled (last page): stay close to it.
        const next = same || (focus.startsWith('page-') && all.find(el => el.dataset.focus.startsWith('page-') && !el.disabled));
        if (next) next.focus({ preventScroll: true });
      }
    };
    app.registerView({
      id,
      labelKey: 'tab.' + id,
      render: async () => {
        seq++;
        return `<div class="ins-root" data-ins="${id}"><div class="ins-status" role="status"></div><div class="ins-content">${await content()}</div></div>`;
      },
      attach: (body) => {
        // Listen on our own element: it goes away with the view.
        const root = body.querySelector(`.ins-root[data-ins="${id}"]`);
        if (!root) return;
        const handle = (e) => {
          const el = e.target.closest('[data-act]');
          if (!el || !root.contains(el)) return;
          const isField = el.matches('select, input');
          if ((e.type === 'change') !== isField) return;
          if (el.dataset.act === 'retry') { refresh(root); return; }
          if (onAction(el.dataset.act, el, root) !== false) refresh(root);
        };
        root.addEventListener('click', handle);
        root.addEventListener('change', handle);
      },
    });
  }

  // Replacing a date field while someone types in it would lose their place,
  // so the toolbar in use (`keep`) stays and only what surrounds it changes.
  function swap(main, html, keep) {
    const fresh = document.createElement('template');
    fresh.innerHTML = html;
    const twin = keep && fresh.content.querySelector('.ins-dates');
    if (!twin) { main.replaceChildren(fresh.content); return; }
    Array.from(main.children).forEach(el => { if (el !== keep) el.remove(); });
    const nodes = Array.from(fresh.content.children), at = nodes.indexOf(twin.closest('.ins-toolbar'));
    keep.before(...nodes.slice(0, at));
    keep.after(...nodes.slice(at + 1));
  }

  function setWidths(root) {
    // The CSP blocks style attributes in markup, not the CSSOM.
    root.querySelectorAll('[data-width]').forEach(el => {
      el.style.width = Math.max(0, Math.min(100, num(el.dataset.width))) + '%';
    });
  }

  // ── Analysis ─────────────────────────────────────────────────────
  const analysis = { period: '30d', branchProject: null };

  makeView({
    id: 'analysis',
    load: () => {
      const { source, project } = app.getState();
      return app.fetchJson(url('/api/insights/analysis', {
        source, project, period: analysis.period, branchProject: project ? null : analysis.branchProject,
      }));
    },
    draw: (d) => note(tx('ins.apiNote')) + drawForecast(d)
      + `<div class="ins-toolbar">${periodButtons(['today', '7d', '30d', 'month'], analysis.period)}</div>`
      + drawComparison(d.comparison, d.today) + drawBranches(d.branches) + drawSubagents(d.subagents) + drawCache(d.cache),
    onAction: (act, el) => {
      if (act === 'period') analysis.period = el.dataset.value;
      else if (act === 'branch-project') analysis.branchProject = el.value;
      else return false;
      return true;
    },
  });

  function drawForecast(d) {
    const f = d.forecast, b = d.budget, s = d.subscription;
    let html = title('ins.forecast') + '<div class="cost-summary">'
      + card(tx('ins.forecast.spent'), esc(fmtCostShort(f.spentUSD)), tx('ins.forecast.day', { day: num(f.elapsedDays), days: num(f.daysInMonth) }), 'cost-card-today')
      + card(tx('ins.forecast.average'), esc(fmtCostShort(f.dailyAverageUSD)), tx('ins.forecast.averageSub'))
      + card(tx('ins.forecast.end'), (f.reliable ? '' : '≈ ') + esc(fmtCostShort(f.forecastUSD)), tx('ins.forecast.endSub'), 'cost-card-total')
      + '</div>';
    if (!f.reliable) html += note(tx('ins.forecast.unreliable', { days: num(f.minReliableDays) }), true);
    if (b.status === 'none') {
      html += note(tx('ins.budget.none'));
    } else {
      const bad = b.status !== 'on_track';
      const text = tx('ins.budget.' + b.status, { budget: fmtCostShort(b.budgetUSD), date: fmtDay(b.date) });
      html += `<div class="cost-note ins-budget${bad ? ' cost-note-warn' : ''}" data-status="${esc(b.status)}">
        <div class="ins-budget-head"><span>${tx('ins.budget.label')}</span><strong>${esc(percent(b.usedRatio))}</strong></div>
        <div class="cost-bar-track"><div class="cost-bar-fill ins-budget-fill" data-width="${Math.min(100, num(b.usedRatio) * 100)}"></div></div>
        <p>${text}</p></div>`;
    }
    if (s) {
      html += note(tx('ins.subscription', {
        cost: fmtCostShort(s.spentUSD), n: plain(s.multiple), fee: fmtCostShort(s.monthlyUSD), end: plain(s.forecastMultiple),
      }));
    }
    const { source, project } = app.getState();
    if ((source !== 'all' || project) && (s || b.status !== 'none')) html += note(tx('ins.budget.scope'));
    return html;
  }

  // Direction is told by sign, arrow and text, never by colour alone.
  function change(c, format) {
    if (c.current == null || c.previous == null || (c.pct == null && num(c.previous) === 0 && num(c.current) !== 0)) {
      return `<span class="ins-flat">${tx('ins.compare.noBase')}</span>`;
    }
    const delta = num(c.delta);
    if (!delta) return `<span class="ins-flat">${tx('ins.compare.same')}</span>`;
    const up = delta > 0;
    const pct = c.pct == null ? '' : ` (${up ? '+' : '−'}${percent(Math.abs(c.pct), Math.abs(c.pct) < 0.1 ? 1 : 0)})`;
    return `<span class="${up ? 'ins-up' : 'ins-down'}"><span aria-hidden="true">${up ? '▲' : '▼'}</span><span class="ins-sr">${tx(up ? 'ins.up' : 'ins.down')}</span> ${esc(format(Math.abs(delta)))}${esc(pct)}</span>`;
  }

  function drawComparison(c, today) {
    const metric = (key, format) => card(tx('ins.metric.' + key),
      c[key].current == null ? '—' : esc(format(c[key].current)),
      `${change(c[key], format)}<br>${tx('ins.compare.before', { value: c[key].previous == null ? '—' : format(c[key].previous) })}`);
    const count = (n) => plain(n, 0);
    let html = title('ins.compare') + `<p class="ins-help">${tx('ins.compare.ranges', { a: fmtRange(c.current), b: fmtRange(c.previous) })}. `
      + (c.current.to === today ? tx('ins.compare.partial') : '')
      + (c.current.days !== c.previous.days ? ' ' + tx('ins.compare.uneven', { a: c.current.days, b: c.previous.days }) : '') + '</p>'
      + '<div class="cost-summary ins-metrics">' + metric('cost', fmtCostShort) + metric('tokens', fmtTokens)
      + metric('sessions', count) + metric('costPerSession', fmtCostShort) + '</div>';
    if (!num(c.sessions.current) && !num(c.sessions.previous)) return html + empty('ins.empty');
    html += '<div class="ins-columns">';
    for (const kind of ['models', 'projects']) {
      const items = [...c[kind].up, ...c[kind].down];
      html += `<div><h5 class="ins-subtitle">${tx('ins.movers.' + kind)}</h5>`;
      if (!items.length) html += empty('ins.movers.none');
      else html += '<ul class="ins-movers">' + items.map(i => {
        const tag = !num(i.previous) ? 'ins.compare.new' : !num(i.current) ? 'ins.compare.gone' : null;
        const up = num(i.delta) > 0;
        return `<li><span class="ins-name" title="${esc(i.name)}">${esc(i.name)}</span>`
          + (tag ? `<span class="ins-tag">${tx(tag)}</span>` : '')
          + `<span class="${up ? 'ins-up' : 'ins-down'}"><span aria-hidden="true">${up ? '▲' : '▼'}</span><span class="ins-sr">${tx(up ? 'ins.up' : 'ins.down')}</span> ${esc(fmtCostShort(Math.abs(num(i.delta))))}</span></li>`;
      }).join('') + '</ul>';
      html += '</div>';
    }
    return html + '</div>';
  }

  function drawBranches(b) {
    let html = title('ins.branches');
    if (!b.projects.length) return html + empty('ins.empty');
    if (app.getState().project) {
      html += `<p class="ins-help">${tx('ins.branches.project')}: <strong>${esc(b.project)}</strong></p>`;
    } else {
      // A project picked in another period may have no usage in this one.
      const names = b.projects.includes(b.project) ? b.projects : [b.project, ...b.projects];
      html += `<label class="ins-field">${tx('ins.branches.project')} <select data-act="branch-project" data-focus="branch-project">${names.map(p => option(p, p, b.project)).join('')}</select></label>`;
    }
    if (!b.total.sessions) return html + empty('ins.empty');
    if (!b.branches.length) html += empty('ins.branches.empty');
    const max = Math.max(...[...b.branches, b.others, b.noBranch].filter(Boolean).map(x => num(x.cost)), 0);
    const bar = (label, x, cls) => barRow(label, max ? num(x.cost) / max * 100 : 0, esc(fmtCostShort(x.cost)), esc(percent(x.share)), cls);
    html += '<div class="cost-bars">' + b.branches.map(x => bar(x.branch, x, 'cost-bar-fill-project')).join('');
    if (b.others) html += bar(t('ins.branches.others', { n: num(b.others.count) }), b.others, 'ins-fill-muted');
    html += '</div>';
    if (b.noBranch) {
      html += `<div class="ins-apart">${bar(t('ins.branches.none'), b.noBranch, 'ins-fill-muted')}<p class="ins-help">${tx('ins.branches.noneHelp')}</p></div>`;
    }
    return html;
  }

  function drawSubagents(s) {
    let html = title('ins.subagents');
    if (!s.subagents.sessions) return html + empty('ins.subagents.empty');
    html += '<div class="cost-bars">'
      + barRow(t('ins.subagents.main'), num(s.main.share) * 100, esc(fmtCostShort(s.main.cost)), esc(percent(s.main.share)))
      + barRow(t('ins.subagents.sub'), num(s.subagents.share) * 100, esc(fmtCostShort(s.subagents.cost)), esc(percent(s.subagents.share)), 'cost-bar-fill-project')
      + '</div>';
    return html + `<p class="ins-help">${tx('ins.subagents.sessions', { n: num(s.subagents.sessions) })} · ${esc(fmtTokens(s.subagents.tokens))} tokens</p>`;
  }

  function drawCache(c) {
    let html = title('ins.cache');
    if (!c.models.length) return html + empty('ins.cache.empty');
    const th = c.thresholds;
    const text = {
      low_hit_rate: () => t('ins.cache.low_hit_rate', { rate: percent(th.lowHitRate), tokens: fmtTokens(th.lowHitMinTokens) }),
      written_more_than_read: () => t('ins.cache.written_more_than_read', { tokens: fmtTokens(th.unusedMinWriteTokens) }),
    };
    html += `<p class="ins-help">${tx('ins.cache.help')}</p><div class="cost-table-wrap"><table class="cost-table"><thead><tr>
      <th scope="col">${tx('table.model')}</th><th scope="col">${tx('ins.cache.hit')}</th><th scope="col">${tx('table.input')}</th><th scope="col">${tx('table.cacheR')}</th><th scope="col">${tx('table.cacheW')}</th><th scope="col">${tx('ins.cache.writeCost')}</th></tr></thead><tbody>`;
    for (const m of c.models) {
      const notices = m.notices.filter(n => text[n]).map(n => `<div class="ins-notice">⚠ ${esc(text[n]())}</div>`).join('');
      html += `<tr><td>${provIcon(m.source)}<code>${esc(m.model)}</code>${notices}</td><td><strong>${esc(percent(m.hitRate, 1))}</strong></td><td>${esc(fmtTokens(m.inputTokens))}</td><td>${esc(fmtTokens(m.cacheReadTokens))}</td><td>${esc(fmtTokens(m.cacheWriteTokens))}</td><td>${esc(fmtCostShort(m.writeCostUSD))}</td></tr>`;
    }
    return html + '</tbody></table></div>';
  }

  // ── Sessions ─────────────────────────────────────────────────────
  const list = { period: '30d', from: '', to: '', sort: 'date', order: 'desc', page: 1, section: 'sessions', filters: '' };

  function range() {
    const today = new Date();
    const back = (days) => isoDay(new Date(today.getFullYear(), today.getMonth(), today.getDate() - days + 1));
    if (list.period === 'custom') return { from: list.from, to: list.to };
    if (list.period === 'all') return { from: '', to: '' };
    if (list.period === 'month') return { from: isoDay(new Date(today.getFullYear(), today.getMonth(), 1)), to: isoDay(today) };
    return { from: back(list.period === '7d' ? 7 : 30), to: isoDay(today) };
  }
  const badRange = () => { const r = range(); return !!(r.from && r.to && r.from > r.to); };

  makeView({
    id: 'sessions',
    load: async () => {
      const { source, project } = app.getState();
      const filters = JSON.stringify([source, project]);
      if (filters !== list.filters) { list.filters = filters; list.page = 1; }
      if (badRange()) return null;
      const data = await app.fetchJson(url('/api/insights/sessions', {
        source, project, ...range(), sort: list.sort, order: list.order, page: list.page,
      }));
      list.page = num(data.page) || 1;
      return data;
    },
    draw: (d) => {
      let html = note(tx('ins.apiNote')) + `<div class="ins-toolbar">${periodButtons(['7d', '30d', 'month', 'all', 'custom'], list.period)}`;
      if (list.period === 'custom') {
        const field = (name) => `<label class="ins-field">${tx('ins.' + name)} <input type="date" value="${esc(list[name])}" data-act="date" data-name="${name}" data-focus="date-${name}"></label>`;
        html += `<div class="ins-dates">${field('from')}${field('to')}</div>`;
      }
      html += '</div>';
      if (!d) return html + `<p class="cost-note cost-note-warn" role="alert">${tx('ins.badRange')}</p>`;
      return html + drawSessions(d) + drawExport();
    },
    onAction: (act, el, root) => {
      if (act === 'detail') { toggleDetail(el, root); return false; }
      if (act === 'section') { list.section = el.value; updateExportLinks(root); return false; }
      if (act === 'page') { list.page = num(el.dataset.value) || 1; return true; }
      if (act === 'period') {
        // Start "custom" from the range that was on screen.
        if (el.dataset.value === 'custom' && list.period !== 'custom') Object.assign(list, range());
        list.period = el.dataset.value;
      } else if (act === 'date') {
        list[el.dataset.name] = el.value;
      } else if (act === 'sort') {
        const same = list.sort === el.dataset.value;
        list.order = same && list.order === 'desc' ? 'asc' : 'desc';
        list.sort = el.dataset.value;
      } else return false;
      list.page = 1;
      return true;
    },
  });

  function drawSessions(d) {
    let html = title('ins.sessions');
    if (!d.total) return html + empty('ins.empty');
    const sortable = (key, label) => {
      const on = list.sort === key;
      const dir = list.order === 'desc' ? 'descending' : 'ascending';
      return `<th scope="col" aria-sort="${on ? dir : 'none'}"><button type="button" class="ins-sort" data-act="sort" data-value="${key}" data-focus="sort-${key}" title="${tx('ins.sessions.sortBy', { col: label })}">${esc(label)}<span aria-hidden="true">${on ? (list.order === 'desc' ? ' ▼' : ' ▲') : ' ↕'}</span></button></th>`;
    };
    html += `<p class="ins-help">${tx('ins.sessions.count', { n: plain(d.total, 0), cost: fmtCostShort(d.totalCostUSD) })}</p>
      <div class="cost-table-wrap"><table class="cost-table ins-sessions"><thead><tr>${sortable('date', t('ins.sessions.last'))}<th scope="col">${tx('table.project')}</th>${sortable('cost', t('table.cost'))}<th scope="col" class="ins-wide">${tx('ins.sessions.models')}</th>${sortable('tokens', t('ins.metric.tokens'))}</tr></thead><tbody>`;
    d.sessions.forEach((s, i) => {
      const x = s.expensive;
      const flag = x ? `<span class="ins-tag ins-tag-warn" title="${tx('ins.sessions.expensiveTip', { times: plain(x.times), avg: fmtCostShort(x.projectAverage) })}">${tx('ins.sessions.expensive')}</span>` : '';
      const cost = s.measured ? esc(fmtCostShort(s.cost)) : `<span title="${tx('ins.sessions.estimated')}">≈ ${esc(fmtCostShort(s.cost))}</span>`;
      const more = s.models.length > 1 ? ` <span class="ins-flat">+${s.models.length - 1}</span>` : '';
      html += `<tr><td><button type="button" class="ins-expand" data-act="detail" data-id="${esc(s.id)}" data-source="${esc(s.source)}" data-focus="row-${i}" aria-expanded="false" aria-controls="ins-detail-${i}" aria-label="${tx('ins.sessions.detail', { id: s.id })}, ${esc(fmtTime(s.lastActivity))}"><span class="ins-caret" aria-hidden="true">▶</span>${esc(fmtTime(s.lastActivity))}</button></td>
        <td>${provIcon(s.source)}<span class="ins-name" title="${esc(s.project)}">${esc(s.project)}</span></td>
        <td>${cost}${flag}</td><td class="ins-wide" title="${esc(s.models.join(', '))}"><code>${esc(s.models[0])}</code>${more}</td><td>${esc(fmtTokens(s.tokens))}</td></tr>
        <tr class="ins-detail-row" id="ins-detail-${i}" hidden><td colspan="5"></td></tr>`;
    });
    html += '</tbody></table></div>';
    if (d.pages > 1) {
      const go = (key, page, off) => `<button type="button" class="tng-btn-secondary ins-btn" data-act="page" data-value="${page}" data-focus="page-${key}"${off ? ' disabled' : ''}>${tx('ins.' + key)}</button>`;
      html += `<nav class="ins-pages" aria-label="${tx('ins.pages')}">${go('prev', d.page - 1, d.page <= 1)}<span>${tx('ins.page', { n: num(d.page), total: num(d.pages) })}</span>${go('next', d.page + 1, d.page >= d.pages)}</nav>`;
    }
    const rule = d.expensiveRule;
    return html + `<p class="ins-help">${tx('ins.sessions.rule', { factor: plain(rule.factor), n: num(rule.minSessions), cost: fmtCostShort(rule.minCostUSD) })}</p>`;
  }

  async function toggleDetail(button, root) {
    const row = root.querySelector('#' + button.getAttribute('aria-controls'));
    const open = button.getAttribute('aria-expanded') !== 'true';
    button.setAttribute('aria-expanded', String(open));
    row.hidden = !open;
    const cell = row.cells[0];
    if (!open || cell.dataset.loaded) return;
    cell.textContent = t('ins.updating');
    try {
      cell.innerHTML = drawDetail(await app.fetchJson(url('/api/insights/session', {
        id: button.dataset.id, source: button.dataset.source,
      })));
      setWidths(cell);
      cell.dataset.loaded = '1';
    } catch (e) {
      console.warn('[tokngauge]', e);
      cell.textContent = t('ins.error');
    }
  }

  function drawDetail(d) {
    const fact = (key, value) => `<div><dt>${tx(key)}</dt><dd>${value}</dd></div>`;
    const sub = d.subagents.subagents;
    let html = `<div class="ins-detail"><p class="ins-help">${tx('ins.detail.whole')}</p><dl class="ins-facts">`
      + fact('ins.metric.cost', `${d.measured ? '' : '≈ '}${esc(fmtCostShort(d.cost))}`)
      + fact('ins.metric.tokens', esc(fmtTokens(d.tokens)))
      + fact('ins.detail.start', esc(fmtTime(d.start)))
      + fact('ins.sessions.last', esc(fmtTime(d.lastActivity)))
      + fact('ins.detail.subagents', sub.sessions ? `${esc(fmtCostShort(sub.cost))} (${esc(percent(sub.share))})` : '—')
      + (d.branches.length ? fact('ins.detail.branches', d.branches.map(b => `<code>${esc(b)}</code>`).join(' ')) : '')
      + fact('ins.detail.id', `<code>${esc(d.id)}</code>`) + '</dl>';
    if (d.expensive) {
      html += note(`<strong>${tx('ins.sessions.expensive')}</strong>: ${tx('ins.sessions.expensiveTip', { times: plain(d.expensive.times), avg: fmtCostShort(d.expensive.projectAverage) })}.`, true);
    }
    html += `<div class="cost-table-wrap"><table class="cost-table"><thead><tr><th scope="col">${tx('table.model')}</th><th scope="col">${tx('table.input')}</th><th scope="col">${tx('table.output')}</th><th scope="col">${tx('table.cacheR')}</th><th scope="col">${tx('table.cacheW')}</th><th scope="col">${tx('table.cost')}</th></tr></thead><tbody>`
      + d.models.map(m => `<tr><td><code>${esc(m.model)}</code></td><td>${esc(fmtTokens(m.inputTokens))}</td><td>${esc(fmtTokens(m.outputTokens))}</td><td>${esc(fmtTokens(m.cacheReadTokens))}</td><td>${esc(fmtTokens(m.cacheWriteTokens))}</td><td>${esc(fmtCostShort(m.cost))}</td></tr>`).join('')
      + '</tbody></table></div>';
    if (d.days.length > 1) {
      const max = Math.max(...d.days.map(x => num(x.cost)));
      html += `<h5 class="ins-subtitle">${tx('ins.detail.days')}</h5><div class="cost-bars">`
        + d.days.map(x => barRow(fmtDay(x.day), max ? num(x.cost) / max * 100 : 0, esc(fmtCostShort(x.cost)), esc(fmtTokens(x.tokens)))).join('') + '</div>';
    }
    return html + '</div>';
  }

  // ── Export ───────────────────────────────────────────────────────
  const SECTIONS = ['sessions', 'daily', 'models', 'projects', 'rows'];
  const exportUrl = (format) => {
    const { source, project } = app.getState();
    return url('/api/export', { format, section: list.section, source, project, ...range() });
  };
  const updateExportLinks = (root) => root.querySelectorAll('[data-export]').forEach(a => {
    a.setAttribute('href', exportUrl(a.dataset.export));
  });
  function drawExport() {
    const link = (format) => `<a class="tng-btn-secondary ins-btn" href="${esc(exportUrl(format))}" data-export="${format}" data-focus="export-${format}" download>${tx('ins.export.get', { format: format.toUpperCase() })}</a>`;
    return title('ins.export') + `<div class="ins-toolbar"><label class="ins-field">${tx('ins.export.what')} <select data-act="section" data-focus="section">${SECTIONS.map(s => option(s, t('ins.export.' + s), list.section)).join('')}</select></label>${link('csv')}${link('json')}</div><p class="ins-help">${tx('ins.export.help')}</p>`;
  }
})();
