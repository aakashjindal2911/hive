'use strict';

/* Hive interface. Everything here goes through the same JSON API that other tools can use.
   Text from the server is escaped with esc(); the only HTML inserted as-is is `piece.html`,
   which the server renders from Markdown with raw HTML switched off. */

(() => {
  const view = document.getElementById('view');
  const rail = document.getElementById('rail');
  const railFoot = document.getElementById('rail-foot');
  const dialog = document.getElementById('dialog');
  const toasts = document.getElementById('toasts');
  const menuButton = document.querySelector('[data-action="menu"]');

  const app = {
    status: null,     // GET /api/status
    team: null,       // GET /api/agents
    route: null,
    campaign: null,   // the campaign on screen
    tab: 'chief',
    focusTab: null,
    draft: { brief: '', channels: null },
    epoch: 0,         // goes up on every navigation, so late replies for an old page are dropped
    timer: null,
    clock: null,
    lostContact: false,
  };

  const STAGES = { planning: 'Planning', writing: 'Writing', reviewing: 'In review', revising: 'Revising', done: 'Ready' };

  const ICONS = {
    chief: '<path d="M9 4.5h6v3H9z"/><path d="M9 6H6.8a1.3 1.3 0 0 0-1.3 1.3v11.4A1.3 1.3 0 0 0 6.8 20h10.4a1.3 1.3 0 0 0 1.3-1.3V7.3A1.3 1.3 0 0 0 17.2 6H15"/><path d="M9 12h6M9 15.5h4"/>',
    content: '<path d="M5 19l.9-3.7L16.4 4.8a1.4 1.4 0 0 1 2 0l.8.8a1.4 1.4 0 0 1 0 2L8.7 18.1z"/><path d="M14.5 6.7l2.8 2.8"/>',
    social: '<path d="M5.3 5.5h13.4A1.3 1.3 0 0 1 20 6.8v8.4a1.3 1.3 0 0 1-1.3 1.3H12L7.5 20v-3.5H5.3A1.3 1.3 0 0 1 4 15.2V6.8a1.3 1.3 0 0 1 1.3-1.3z"/>',
    email: '<rect x="3.5" y="5.5" width="17" height="13" rx="1.3"/><path d="M4 7l8 6 8-6"/>',
    seo: '<circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5"/>',
    guardian: '<path d="M12 3.5l7 2.6v5.4c0 4.2-2.9 7.5-7 9-4.1-1.5-7-4.8-7-9V6.1z"/><path d="M9 11.9l2.2 2.2 3.8-4.3"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    back: '<path d="M14.5 6l-6 6 6 6"/>',
  };

  const EXAMPLES = [
    { name: 'Software launch', brief: 'We are launching Relay, a shared inbox that lets support teams of 5 to 20 people answer customer email together without stepping on each other. It is for support leads at small software companies. Goal: free-trial sign-ups in the first month.' },
    { name: 'Local service', brief: 'We run a home cleaning service and are adding a monthly plan with the same cleaner every visit and flexible scheduling. It is for working couples who live in apartments. Goal: get people to book a discounted first visit.' },
    { name: 'Online course', brief: 'We are opening enrolment for a six-week online course that teaches spreadsheet skills to small-business owners with no finance background. Enrolment closes in three weeks. Goal: fill the first class.' },
  ];

  const PROFILE_GROUPS = [
    {
      title: 'Your company',
      fields: [
        { key: 'company', label: 'Company name', half: true },
        { key: 'website', label: 'Website', half: true },
        { key: 'offer', label: 'What you sell', help: 'Your products or services, in a sentence or two.', long: true },
        { key: 'audience', label: 'Who you sell to', help: 'Job titles, company types, or the kind of person who buys.', long: true },
      ],
    },
    {
      title: 'Voice and rules',
      fields: [
        { key: 'voice', label: 'How you sound', help: 'For example: plain and direct, no hype, British spelling.', long: true },
        { key: 'proof', label: 'Facts the team may use', help: 'Numbers, customers, certifications, awards. Agents are told not to invent any others.', long: true },
        { key: 'avoid', label: 'Never say', help: 'Words, claims or topics to stay away from.', long: true },
      ],
    },
  ];
  const PROFILE_FIELDS = PROFILE_GROUPS.flatMap((group) => group.fields);

  // small helpers -------------------------------------------------------------

  const esc = (value) => String(value ?? '').replace(/[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

  const inSentence = (title) => (/^[A-Z]{2,}/.test(title) ? title : title.charAt(0).toLowerCase() + title.slice(1));

  const icon = (name, size = 20) =>
    `<svg class="icon" viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true">${ICONS[name] || ''}</svg>`;

  const DOT = '13.4,6 10,11.5 4,11.5 0.6,6 4,0.5 10,0.5';
  const dot = (state) =>
    `<svg class="dot dot-${state}" viewBox="0 0 14 12" width="14" height="12" aria-hidden="true"><polygon class="dot-fill" points="${DOT}"/><polygon class="dot-edge" points="${DOT}"/></svg>`;

  function runtime(campaign) {
    const end = campaign.finished_at ? Date.parse(campaign.finished_at) : Date.now();
    return Math.max(0, end - Date.parse(campaign.created_at));
  }

  function fmtClock(ms) {
    const seconds = Math.floor(ms / 1000);
    return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
  }

  function fmtDuration(ms) {
    const seconds = Math.max(1, Math.round(ms / 1000));
    if (seconds < 60) return plural(seconds, 'second');
    return `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
  }

  function fmtDate(iso) {
    const date = new Date(iso);
    const time = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    if (date.toDateString() === new Date().toDateString()) return `Today, ${time}`;
    return `${date.toLocaleDateString([], { day: 'numeric', month: 'short' })}, ${time}`;
  }

  async function api(method, path, body) {
    const options = { method, headers: {} };
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    let response;
    try {
      response = await fetch(path, options);
    } catch {
      throw new Error('Hive is not responding. Check that the server is still running.');
    }
    if (response.status === 204) return null;
    const data = await response.json().catch(() => null);
    if (!response.ok) throw new Error((data && data.error) || `The request failed (HTTP ${response.status}).`);
    return data;
  }

  // Replace a region only when its HTML changed, so the page does not flicker while polling.
  const painted = new WeakMap();
  function paint(name, html) {
    const el = view.querySelector(`[data-region="${name}"]`);
    if (!el || painted.get(el) === html) return false;
    const focused = el.contains(document.activeElement) ? document.activeElement.id : '';
    el.innerHTML = html;
    painted.set(el, html);
    if (focused) document.getElementById(focused)?.focus();
    return true;
  }

  function toast(message, kind = '') {
    const el = document.createElement('div');
    el.className = `toast ${kind}`.trim();
    el.textContent = message;
    toasts.append(el);
    setTimeout(() => el.remove(), kind === 'error' ? 7000 : 3200);
  }

  function openDialog(html) {
    dialog.innerHTML = html;
    dialog.showModal();
  }

  function showFormError(form, message) {
    const el = form.querySelector('.form-error');
    el.textContent = message;
    el.hidden = false;
  }

  // frame -----------------------------------------------------------------------

  function paintRail() {
    const s = app.status;
    if (!s) return;
    let title;
    let more;
    let meter = '';
    if (s.demo) {
      title = 'Demo mode';
      more = 'Sample copy only. No AI model is called.';
    } else if (s.key === 'missing') {
      title = 'No API key';
      more = 'Add OPENROUTER_API_KEY to the .env file, then restart Hive.';
    } else if (s.key === 'invalid') {
      title = 'API key rejected';
      more = 'Check OPENROUTER_API_KEY in the .env file.';
    } else if (s.daily && Number.isFinite(s.daily.remaining) && Number.isFinite(s.daily.limit) && s.daily.limit > 0) {
      const share = Math.max(0, Math.min(100, Math.round((s.daily.remaining / s.daily.limit) * 100)));
      title = `${s.daily.remaining} of ${s.daily.limit} free requests left`;
      meter = `<span class="meter"><span style="width:${share}%"></span></span>`;
      more = 'OpenRouter resets the allowance daily.';
    } else if (s.key === 'ok') {
      title = 'Connected';
      more = 'AI models are ready.';
    } else {
      title = 'Not checked';
      more = 'OpenRouter could not be reached to confirm the API key.';
    }
    const service = `<p><strong>${title}</strong>${meter}<span class="more">${more}</span></p>`;
    const company = s.company
      ? `<p class="foot-company">Writing for<strong>${esc(s.company)}</strong></p>`
      : '<p class="foot-company"><a href="#/brand">Add your brand profile</a> so the team writes in your voice.</p>';
    railFoot.innerHTML = service + company;
  }

  async function refreshStatus() {
    try {
      app.status = await api('GET', '/api/status');
      paintRail();
      updateLaunchHint();
    } catch {
      // The rail keeps showing the last known state.
    }
  }

  function closeMenu() {
    rail.classList.remove('open');
    menuButton.setAttribute('aria-expanded', 'false');
  }

  function markNav(name) {
    const current = name === 'campaign' ? 'home' : name;
    rail.querySelectorAll('[data-nav]').forEach((link) => {
      if (link.dataset.nav === current) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
  }

  // routing ---------------------------------------------------------------------

  function parseRoute() {
    const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
    if (!parts.length) return { name: 'home' };
    if (parts[0] === 'brand' && parts.length === 1) return { name: 'brand' };
    if (parts[0] === 'integrations' && parts.length === 1) return { name: 'integrations' };
    if (parts[0] === 'c' && parts[1]) return { name: 'campaign', id: parts[1], tab: parts[2] || 'chief' };
    return { name: 'missing' };
  }

  function navigate() {
    const route = parseRoute();
    const sameCampaign = route.name === 'campaign' && app.route && app.route.name === 'campaign'
      && app.campaign && app.campaign.id === route.id;
    app.route = route;
    if (sameCampaign) {
      app.tab = route.tab;
      paintCampaign();
      revealPanel();
      return;
    }
    app.epoch += 1;
    clearTimeout(app.timer);
    clearInterval(app.clock);
    app.campaign = null;
    closeMenu();
    markNav(route.name);
    ({ home: showHome, brand: showBrand, integrations: showIntegrations, campaign: showCampaign, missing: showMissing })[route.name](route);
    window.scrollTo(0, 0);
  }

  function showMissing() {
    document.title = 'Hive';
    view.innerHTML = '<div class="page"><h1 class="page-title">That page does not exist</h1><p class="page-intro"><a href="#/">Go to your campaigns</a></p></div>';
  }

  function showProblem(title, message) {
    view.innerHTML = `<div class="page"><h1 class="page-title">${esc(title)}</h1><p class="page-intro">${esc(message)}</p><p class="page-intro"><a href="#/">Go to your campaigns</a></p></div>`;
  }

  // home ------------------------------------------------------------------------

  function homeHtml() {
    const specialists = app.team.specialists;
    const chosen = app.draft.channels || specialists.map((a) => a.key);
    const chips = specialists.map((a) => `
                  <label class="chip"><input type="checkbox" name="channels" value="${a.key}"${chosen.includes(a.key) ? ' checked' : ''}><span>${icon(a.key, 16)}${esc(a.deliverable)}</span></label>`).join('');
    const examples = EXAMPLES.map((example, index) =>
      `<button class="link" type="button" data-action="example" data-index="${index}">${esc(example.name)}</button>`).join(', ');
    return `
      <div class="page">
        <section class="launchpad">
          <h1>What are we launching?</h1>
          <form class="composer" data-form="launch" novalidate>
            <label class="sr-only" for="brief">Campaign brief</label>
            <textarea id="brief" name="brief" rows="5" maxlength="6000" placeholder="Describe the product or offer, who it is for, and what you want people to do.">${esc(app.draft.brief)}</textarea>
            <div class="composer-row">
              <fieldset class="chips">
                <legend>Pieces to produce</legend>
                <div class="chips-list">${chips}</div>
              </fieldset>
              <p class="form-error" role="alert" hidden></p>
            </div>
            <div class="composer-row launch">
              <span class="keys" id="launch-hint"></span>
              <button class="button primary large" type="submit">Launch campaign</button>
            </div>
          </form>
          <p class="examples">Start from an example: ${examples}</p>
        </section>
        <section class="block">
          <h2 class="block-title">Campaigns</h2>
          <div data-region="list"><p class="muted">Loading campaigns</p></div>
        </section>
        <section class="block">
          <h2 class="block-title">How a campaign runs</h2>
          <ol class="steps">
            <li><h3>The Chief of Staff plans</h3><p>It reads your brief and brand profile, sets the audience, message and call to action, and writes down every assumption it made.</p></li>
            <li><h3>Four specialists write</h3><p>Content, social, email and SEO each get the same strategy, so every piece is about the same product.</p></li>
            <li><h3>The Guardian reviews</h3><p>It checks every piece against the strategy and your brand rules. Pieces it flags are revised once.</p></li>
          </ol>
        </section>
      </div>`;
  }

  function updateLaunchHint() {
    const hint = document.getElementById('launch-hint');
    if (!hint) return;
    const count = view.querySelectorAll('input[name="channels"]:checked').length;
    const s = app.status;
    if (s && !s.demo && s.free_models_only && count) hint.textContent = `Uses at least ${count + 2} AI requests`;
    else hint.textContent = /Mac|iPhone|iPad/.test(navigator.platform) ? 'Cmd + Enter' : 'Ctrl + Enter';
  }

  function rowHtml(c) {
    const pieces = c.deliverables;
    const approved = pieces.filter((p) => p.approved).length;
    let state = 'done';
    let text = 'Ready for review';
    if (c.status === 'running') { state = 'working'; text = STAGES[c.stage] || 'Working'; }
    else if (c.status === 'failed') { state = 'failed'; text = 'Stopped'; }
    else if (approved === pieces.length) { state = 'approved'; text = 'All approved'; }
    else if (approved) text = `${approved} of ${pieces.length} approved`;
    return `
      <li><a href="#/c/${esc(c.id)}">
        <span class="row-main"><span class="row-title">${esc(c.title)}</span><span class="row-brief">${esc(c.brief)}</span></span>
        <span class="row-status">${dot(state)}${esc(text)}</span>
        <span class="row-date">${esc(fmtDate(c.created_at))}</span>
      </a></li>`;
  }

  async function loadList(epoch) {
    let data;
    try {
      data = await api('GET', '/api/campaigns');
    } catch (error) {
      if (epoch === app.epoch) paint('list', `<p class="empty">${esc(error.message)}</p>`);
      return;
    }
    if (epoch !== app.epoch) return;
    paint('list', data.campaigns.length
      ? `<ul class="rows">${data.campaigns.map(rowHtml).join('')}</ul>`
      : '<p class="empty">No campaigns yet. Write a brief above, and the team plans it, writes it and reviews it.</p>');
    if (data.campaigns.some((c) => c.status === 'running')) app.timer = setTimeout(() => loadList(epoch), 2500);
  }

  function showHome() {
    document.title = 'Hive';
    view.innerHTML = homeHtml();
    updateLaunchHint();
    if (app.draft.brief) {
      const brief = document.getElementById('brief');
      brief.focus();
      brief.setSelectionRange(brief.value.length, brief.value.length);
    }
    loadList(app.epoch);
    refreshStatus();
  }

  // campaign: who is doing what ---------------------------------------------------

  const isLive = (c) => c.status === 'running' || c.deliverables.some((p) => p.status === 'writing' || p.status === 'revising');

  function pieceState(p) {
    switch (p.status) {
      case 'queued': return { state: 'idle', fill: 0, text: 'Waiting for the plan' };
      case 'writing': return { state: 'working', fill: Math.min(0.9, 0.1 + p.words / 700), text: p.words ? `Writing, ${plural(p.words, 'word')} so far` : 'Starting' };
      case 'drafted': return { state: 'done', fill: 1, text: 'Drafted, waiting for review' };
      case 'revising': return { state: 'working', fill: 0.6, text: 'Revising' };
      case 'ready': return { state: 'done', fill: 1, text: p.approved ? 'Approved by you' : 'Ready' };
      default: return { state: 'failed', fill: 0, text: 'Not written' };
    }
  }

  function teamStates(c) {
    const running = c.status === 'running';
    const states = {};

    if (c.strategy) states.chief = { state: 'done', fill: 1, text: 'Plan ready' };
    else if (running) states.chief = { state: 'working', fill: 0.5, text: 'Planning the campaign' };
    else states.chief = { state: 'failed', fill: 0, text: 'Could not plan' };

    const pieces = Object.fromEntries(c.deliverables.map((p) => [p.agent, p]));
    for (const agent of app.team.specialists) {
      states[agent.key] = pieces[agent.key] ? pieceState(pieces[agent.key]) : { state: 'off', fill: 0, text: 'Not in this campaign' };
    }

    const reviewed = c.deliverables.some((p) => p.review);
    if (running && c.stage === 'reviewing') states.guardian = { state: 'working', fill: 0.5, text: 'Reviewing every piece' };
    else if (reviewed) states.guardian = { state: 'done', fill: 1, text: 'Review done' };
    else if (c.review_summary) states.guardian = { state: 'failed', fill: 0, text: 'Review skipped' };
    else if (running) states.guardian = { state: 'idle', fill: 0, text: 'Waiting for the drafts' };
    else states.guardian = { state: 'idle', fill: 0, text: 'Did not run' };

    if (c.status === 'complete') states.core = { state: 'done', fill: 1, text: 'Ready' };
    else if (c.status === 'failed') states.core = { state: 'failed', fill: 0, text: 'Stopped' };
    else {
      const settled = (c.strategy ? 1 : 0) + (reviewed || c.review_summary ? 1 : 0)
        + c.deliverables.filter((p) => p.status !== 'queued' && p.status !== 'writing').length;
      states.core = { state: 'working', fill: Math.max(0.08, 0.9 * settled / (c.deliverables.length + 2)), text: STAGES[c.stage] || 'Working' };
    }
    return states;
  }

  // the honeycomb: one cell per agent, the campaign in the middle
  const HEX = '44,0 22,38.1 -22,38.1 -44,0 -22,-38.1 22,-38.1';
  const SPOTS = { chief: [0, -82], content: [-71, -41], social: [71, -41], email: [-71, 41], seo: [71, 41], guardian: [0, 82] };

  function combSvg(c) {
    const inCampaign = new Set(['chief', 'guardian', ...c.deliverables.map((p) => p.agent)]);
    const body = (key) => `
        <polygon class="cell-bg" points="${HEX}"/>
        <g clip-path="url(#comb-clip)"><g class="cell-slosh"><rect class="cell-honey" x="-45" y="-39" width="90" height="92"/></g></g>
        <polygon class="cell-edge" points="${HEX}"/>
        ${key ? `<g class="cell-icon" transform="translate(-12 -12)">${ICONS[key]}</g>` : ''}`;
    const cells = Object.entries(SPOTS).map(([key, [x, y]]) => (inCampaign.has(key)
      ? `<a class="cell" data-cell="${key}" href="#/c/${esc(c.id)}/${key}" tabindex="-1" transform="translate(${x} ${y})">${body(key)}</a>`
      : `<g class="cell" data-cell="${key}" data-state="off" transform="translate(${x} ${y})">${body(key)}</g>`)).join('');
    return `
      <svg class="comb" viewBox="-120 -124 240 248" aria-hidden="true">
        <defs><clipPath id="comb-clip"><polygon points="${HEX}"/></clipPath></defs>
        ${cells}
        <g class="cell cell-core" data-cell="core">${body('')}
          <text class="comb-time" y="3">0:00</text>
          <text class="comb-stage" y="19"></text>
        </g>
      </svg>`;
  }

  function updateComb(states) {
    for (const [key, info] of Object.entries(states)) {
      const cell = view.querySelector(`[data-cell="${key}"]`);
      if (!cell) continue;
      cell.dataset.state = info.state;
      cell.style.setProperty('--fill', String(info.fill));
      cell.classList.toggle('is-current', key === app.tab);
    }
    const stage = view.querySelector('.comb-stage');
    if (stage) stage.textContent = states.core.text;
    tick();
  }

  function tick() {
    const time = view.querySelector('.comb-time');
    if (time && app.campaign) time.textContent = fmtClock(runtime(app.campaign));
  }

  // campaign: regions ---------------------------------------------------------------

  function campaignShell(c) {
    return `
      <div class="page">
        <header class="head" data-region="head"></header>
        <section class="team" aria-label="Team progress">
          ${combSvg(c)}
          <ol class="crew" data-region="crew"></ol>
        </section>
        <div class="tabs-bar"><nav class="tabs" role="tablist" aria-label="Campaign pieces" data-region="tabs"></nav></div>
        <div class="proof-region" data-region="proof"></div>
        <div data-region="doc"></div>
      </div>`;
  }

  function headHtml(c) {
    const pieces = c.deliverables;
    let state = 'working';
    let line;
    if (c.status === 'running') {
      const drafted = pieces.filter((p) => p.status !== 'queued' && p.status !== 'writing').length;
      line = {
        planning: 'The Chief of Staff is planning the campaign.',
        writing: `The specialists are writing. ${drafted} of ${plural(pieces.length, 'piece')} drafted.`,
        reviewing: 'The Brand Voice Guardian is reviewing every piece.',
        revising: 'Flagged pieces are being revised.',
      }[c.stage] || 'Working.';
    } else if (c.status === 'failed') {
      state = 'failed';
      line = `Stopped after ${fmtDuration(runtime(c))}.`;
    } else {
      const failed = pieces.filter((p) => p.status === 'failed').length;
      const approved = pieces.filter((p) => p.approved).length;
      state = approved === pieces.length ? 'approved' : 'done';
      line = `Finished in ${fmtDuration(runtime(c))}.`;
      if (failed) line += ` ${plural(failed, 'piece')} could not be written. Open ${failed === 1 ? 'it' : 'them'} to try again.`;
      else if (approved) line += ` You approved ${approved} of ${plural(pieces.length, 'piece')}.`;
    }
    const hasContent = pieces.some((p) => p.content);
    const actions = c.status === 'running' ? '' : `
        <div class="head-actions">
          ${hasContent ? `<a class="button" id="act-download" href="/api/campaigns/${esc(c.id)}/export.md" download>Download campaign</a>` : ''}
          <button class="button" id="act-rerun" type="button" data-action="rerun">Edit brief and run again</button>
          <button class="button quiet danger" id="act-delete" type="button" data-action="ask-delete">Delete</button>
        </div>`;
    const alert = c.status === 'failed'
      ? `<div class="alert" role="alert"><strong>This campaign stopped before it finished.</strong>${esc(c.error || 'No reason was recorded.')}</div>` : '';
    return `
      <a class="back" href="#/">${icon('back', 18)}Campaigns</a>
      <h1 class="title">${esc(c.title)}</h1>
      <div class="head-row">
        <p class="status-line">${dot(state)}<span>${esc(line)}</span></p>${actions}
      </div>
      ${alert}`;
  }

  function tabList(c) {
    return [
      { key: 'chief', label: 'Strategy' },
      ...c.deliverables.map((p) => ({ key: p.agent, label: p.channel })),
      { key: 'guardian', label: 'Review' },
    ];
  }

  function tabsHtml(c, tabs, states) {
    const pieces = Object.fromEntries(c.deliverables.map((p) => [p.agent, p]));
    return tabs.map(({ key, label }) => {
      const selected = key === app.tab;
      const state = pieces[key] && pieces[key].approved && states[key].state === 'done' ? 'approved' : states[key].state;
      return `<a class="tab" id="tab-${key}" role="tab" aria-selected="${selected}"${selected ? '' : ' tabindex="-1"'} href="#/c/${esc(c.id)}/${key}">${dot(state)}${esc(label)}</a>`;
    }).join('');
  }

  const currentPiece = () => app.campaign && app.campaign.deliverables.find((p) => p.agent === app.tab);

  function proofHtml() {
    const head = (title, meta, actions = '') => `
      <div class="proof">
        <div><h2>${esc(title)}</h2><p class="proof-meta">${meta.map((item) => `<span>${esc(item)}</span>`).join('')}</p></div>${actions}
      </div>`;
    if (app.tab === 'chief') return head('Strategy', [app.team.chief.name]);
    if (app.tab === 'guardian') return head('Brand review', [app.team.reviewer.name]);
    const p = currentPiece();
    const meta = [p.name];
    if (p.content) meta.push(`Draft ${p.revisions + 1}`, plural(p.words, 'word'));
    let actions = '';
    if (p.status === 'ready' && p.content) {
      actions = `
        <div class="proof-actions">
          <button class="button" id="act-copy" type="button" data-action="copy">Copy</button>
          <button class="button" id="act-changes" type="button" data-action="request-changes">Request changes</button>
          <button class="button ${p.approved ? 'is-approved' : 'primary'}" id="act-approve" type="button" data-action="approve" aria-pressed="${p.approved}">${p.approved ? `${icon('check', 16)}Approved` : 'Approve'}</button>
        </div>`;
    }
    let notes = '';
    const review = p.review;
    if (review && review.verdict === 'revise' && review.notes.length) {
      const outcome = p.status === 'revising' ? 'The revision is being written now.'
        : p.revisions > 0 ? 'These changes were made in a later draft.' : '';
      notes += `
        <div class="review-note">
          <strong>The Brand Voice Guardian asked for ${plural(review.notes.length, 'change')}</strong>
          <ul>${review.notes.map((note) => `<li>${esc(note)}</li>`).join('')}</ul>
          ${outcome ? `<p>${outcome}</p>` : ''}
        </div>`;
    }
    if (p.status === 'revising') {
      notes += `<p class="note">The ${esc(p.name)} is revising this piece. The current draft stays here until the new one is ready.</p>`;
    }
    if (p.error && p.status === 'ready') {
      notes += `<div class="alert" role="alert">${esc(p.error)}</div>`;
    }
    return head(p.title, meta, actions) + notes;
  }

  function strategyHtml(c) {
    const s = c.strategy;
    const brief = `<details class="part brief"><summary>Your brief</summary><p>${esc(c.brief)}</p></details>`;
    if (!s) {
      return `<div class="doc">${brief}</div><p class="waiting">${c.status === 'running'
        ? 'The Chief of Staff is reading the brief and setting the strategy.'
        : 'No strategy was written because the campaign stopped during planning.'}</p>`;
    }
    const part = (title, body, kind = '') => `<section class="part${kind}"><h2>${title}</h2>${body}</section>`;
    const lines = (items) => `<ul class="lines">${items.map((item) => `<li>${item}</li>`).join('')}</ul>`;
    const fact = (label, value, wide) => (value ? `<div${wide ? ' class="wide"' : ''}><dt>${label}</dt><dd>${esc(value)}</dd></div>` : '');
    const facts = fact('What we are marketing', s.summary, true) + fact('Audience', s.audience) + fact('Positioning', s.positioning)
      + fact('Call to action', s.call_to_action) + fact('Tone', s.tone);
    const messages = (s.key_messages || []).map((message) => esc(message));
    const assumptions = (s.assumptions || []).map((assumption) => esc(assumption));
    const assigned = c.deliverables.filter((p) => p.assignment).map((p) => `<b>${esc(p.name)}</b>${esc(p.assignment)}`);
    return `
      <div class="doc">
        ${brief}
        ${s.core_message ? part('Core message', `<p class="statement">${esc(s.core_message)}</p>`, ' lead') : ''}
        ${facts ? `<section class="part"><dl class="facts">${facts}</dl></section>` : ''}
        ${messages.length ? part('Key messages', lines(messages)) : ''}
        ${assumptions.length ? part('Assumptions to check', `<p class="part-intro">The Chief of Staff filled these gaps in the brief. If one is wrong, edit the brief and run the campaign again.</p>${lines(assumptions)}`, ' attention') : ''}
        ${assigned.length ? part('What each specialist was asked to do', lines(assigned)) : ''}
      </div>`;
  }

  function pieceHtml(c, p) {
    if (p.status === 'failed') {
      const canRetry = c.status !== 'running' && c.strategy;
      return `
        <div class="alert" role="alert">
          <strong>This piece was not written.</strong>${esc(p.error || 'The campaign stopped before the specialist could start.')}
          ${canRetry ? '<div><button class="button" id="act-rewrite" type="button" data-action="rewrite">Write it again</button></div>' : ''}
        </div>`;
    }
    if (!p.content) {
      return `<p class="waiting">${p.status === 'writing'
        ? `The ${esc(p.name)} is starting.`
        : `The ${esc(p.name)} starts as soon as the Chief of Staff finishes the plan.`}</p>`;
    }
    const foot = p.model ? `<p class="doc-foot">Written with the model ${esc(p.model)}</p>` : '';
    return `<article class="doc${p.status === 'writing' ? ' is-writing' : ''}" data-agent="${esc(p.agent)}">${p.html}</article>${foot}`;
  }

  // A piece arrives as one long document. Give each section its own panel, and in the
  // social pack each post its own block, so the parts are easy to tell apart.
  function structure(doc, piece) {
    const nodes = [...doc.children];
    const first = nodes[0];
    if (first && first.tagName === 'H1' && first.textContent.trim().toLowerCase() === piece.title.toLowerCase()) {
      nodes.shift().remove(); // the header above the piece already shows its title
    }
    const add = (parent, tag, name) => {
      const el = parent.appendChild(document.createElement(tag));
      el.className = name;
      return el;
    };
    let part = null;
    let post = null;
    for (const node of nodes) {
      if (!part || node.tagName === 'H2') {
        part = add(doc, 'section', 'part');
        post = null;
      }
      if (piece.agent === 'social' && node.tagName === 'H3') post = add(part, 'div', 'post');
      (post || part).append(node);
    }
    if (!part) add(doc, 'section', 'part');
  }

  function reviewHtml(c) {
    const reviewed = c.deliverables.some((p) => p.review);
    if (!reviewed && !c.review_summary) {
      if (c.status !== 'running') return '<p class="waiting">No review ran because the campaign stopped first.</p>';
      return `<p class="waiting">${c.stage === 'reviewing'
        ? 'The Brand Voice Guardian is reading every piece against the strategy and your brand rules.'
        : 'The review starts when every piece is drafted.'}</p>`;
    }
    const item = (p) => {
      let verdict = 'Approved as written';
      let state = 'done';
      let detail = '';
      if (!p.review) {
        verdict = p.status === 'failed' ? 'Not written' : 'Not reviewed';
        state = p.status === 'failed' ? 'failed' : 'idle';
      } else if (p.review.verdict === 'revise') {
        verdict = 'Sent back for changes';
        state = 'working';
        const outcome = p.status === 'revising' ? 'Being revised now.'
          : p.revisions > 0 ? 'Revised. The current draft includes these changes.'
          : 'The revision did not go through, so the first draft is shown.';
        detail = `<ul>${p.review.notes.map((note) => `<li>${esc(note)}</li>`).join('')}</ul><p>${outcome}</p>`;
      }
      return `<li><div class="verdict-head"><a href="#/c/${esc(c.id)}/${p.agent}">${esc(p.title)}</a><span>${dot(state)}${verdict}</span></div>${detail}</li>`;
    };
    return `
      <div class="doc">
        ${c.review_summary ? `<section class="part"><p class="summary">${esc(c.review_summary)}</p></section>` : ''}
        <section class="part"><h2>Verdict on each piece</h2><ul class="verdicts">${c.deliverables.map(item).join('')}</ul></section>
      </div>`;
  }

  function docHtml(c) {
    if (app.tab === 'chief') return strategyHtml(c);
    if (app.tab === 'guardian') return reviewHtml(c);
    return pieceHtml(c, currentPiece());
  }

  function crewHtml(c, states) {
    const row = (agent) => {
      const info = states[agent.key];
      const inner = `${icon(agent.key, 18)}<span class="crew-name">${esc(agent.name)}</span><span class="crew-status">${esc(info.text)}</span>`;
      if (info.state === 'off') return `<li><div class="crew-row" data-state="off">${inner}</div></li>`;
      return `<li><a href="#/c/${esc(c.id)}/${agent.key}" data-state="${info.state}">${inner}</a></li>`;
    };
    return [app.team.chief, ...app.team.specialists, app.team.reviewer].map(row).join('');
  }

  function paintCampaign() {
    const c = app.campaign;
    if (!c) return;
    const tabs = tabList(c);
    if (!tabs.some((tab) => tab.key === app.tab)) app.tab = 'chief';
    const states = teamStates(c);
    document.title = `${c.title} – Hive`;
    paint('head', headHtml(c));
    paint('tabs', tabsHtml(c, tabs, states));
    paint('proof', proofHtml());
    if (paint('doc', docHtml(c))) {
      const doc = view.querySelector('article.doc');
      if (doc) structure(doc, currentPiece());
    }
    paint('crew', crewHtml(c, states));
    updateComb(states);
    if (app.focusTab) {
      document.getElementById(app.focusTab)?.focus();
      app.focusTab = null;
    }
  }

  // After a tab change: keep the chosen tab in view, and start the new piece at its top
  // if the reader had scrolled down into the previous one.
  function revealPanel() {
    const bar = view.querySelector('.tabs-bar');
    const tabs = view.querySelector('.tabs');
    const tab = document.getElementById(`tab-${app.tab}`);
    if (!bar || !tab) return;
    if (tab.offsetLeft < tabs.scrollLeft || tab.offsetLeft + tab.offsetWidth > tabs.scrollLeft + tabs.clientWidth) {
      tabs.scrollLeft = Math.max(0, tab.offsetLeft - 16);
    }
    const top = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--bar'), 10) || 0;
    const proof = view.querySelector('[data-region="proof"]');
    if (bar.getBoundingClientRect().top <= top + 1) {
      window.scrollTo(0, window.scrollY + proof.getBoundingClientRect().top - bar.offsetHeight - top);
    }
  }

  function poll(epoch) {
    clearTimeout(app.timer);
    app.timer = setTimeout(async () => {
      if (epoch !== app.epoch || !app.campaign) return;
      try {
        const fresh = await api('GET', `/api/campaigns/${app.campaign.id}`);
        if (epoch !== app.epoch) return;
        app.lostContact = false;
        app.campaign = fresh;
        paintCampaign();
        if (isLive(fresh)) poll(epoch);
        else refreshStatus();
      } catch (error) {
        if (epoch !== app.epoch) return;
        if (!app.lostContact) toast(`${error.message} Trying again.`, 'error');
        app.lostContact = true;
        poll(epoch);
      }
    }, 1000);
  }

  async function showCampaign(route) {
    const epoch = app.epoch;
    app.tab = route.tab;
    document.title = 'Hive';
    view.innerHTML = '<div class="page"><p class="muted">Loading the campaign</p></div>';
    let campaign;
    try {
      campaign = await api('GET', `/api/campaigns/${encodeURIComponent(route.id)}`);
    } catch (error) {
      if (epoch === app.epoch) showProblem('This campaign is not here', error.message);
      return;
    }
    if (epoch !== app.epoch) return;
    app.campaign = campaign;
    view.innerHTML = campaignShell(campaign);
    paintCampaign();
    app.clock = setInterval(tick, 1000);
    if (isLive(campaign)) poll(epoch);
  }

  // brand profile ---------------------------------------------------------------------

  async function showBrand() {
    const epoch = app.epoch;
    document.title = 'Brand profile – Hive';
    view.innerHTML = '<div class="page"><p class="muted">Loading the brand profile</p></div>';
    let profile;
    try {
      profile = await api('GET', '/api/profile');
    } catch (error) {
      if (epoch === app.epoch) showProblem('The brand profile did not load', error.message);
      return;
    }
    if (epoch !== app.epoch) return;
    const field = (f) => `
              <div class="field${f.half ? ' half' : ''}">
                <label for="profile-${f.key}">${f.label}</label>
                ${f.help ? `<p class="help">${f.help}</p>` : ''}
                ${f.long
                  ? `<textarea id="profile-${f.key}" name="${f.key}" maxlength="2000">${esc(profile[f.key])}</textarea>`
                  : `<input id="profile-${f.key}" name="${f.key}" maxlength="2000" value="${esc(profile[f.key])}">`}
              </div>`;
    const groups = PROFILE_GROUPS.map((group) => `
          <section class="card">
            <h2 class="card-title">${group.title}</h2>
            <div class="fields">${group.fields.map(field).join('')}</div>
          </section>`).join('');
    view.innerHTML = `
      <div class="page">
        <h1 class="page-title">Brand profile</h1>
        <p class="page-intro">Every agent reads this before it writes. Fill it in once, and each campaign starts from your company, your audience and your voice.</p>
        <form class="form" data-form="profile" novalidate>
          ${groups}
          <p class="form-error" role="alert" hidden></p>
          <div class="form-actions"><button class="button primary large" type="submit">Save profile</button></div>
        </form>
      </div>`;
  }

  // integrations ----------------------------------------------------------------------

  function webhookHtml(hook) {
    const last = hook.last
      ? `<p class="result ${hook.last.ok ? 'ok' : 'bad'}">${hook.last.ok ? 'The last delivery arrived' : 'The last delivery failed'}: ${esc(hook.last.detail)}, ${esc(fmtDate(hook.last.at))}.</p>` : '';
    return `
      <form class="form" data-form="webhook" novalidate>
        <div class="field">
          <label for="hook-url">Address to notify</label>
          <p class="help">Leave it empty to switch notifications off.</p>
          <input id="hook-url" name="url" type="url" inputmode="url" maxlength="500" placeholder="https://example.com/hooks/hive" value="${esc(hook.url)}">
        </div>
        <p class="form-error" role="alert" hidden></p>
        <div class="form-actions">
          <button class="button primary" id="hook-save" type="submit">Save address</button>
          <button class="button" id="hook-test" type="button" data-action="test-webhook"${hook.url ? '' : ' disabled'}>Send a test</button>
        </div>
      </form>${last}`;
  }

  function modelsHtml(s) {
    if (s.demo) return '<p class="card-intro">Demo mode is on, so no AI model is called.</p>';
    const rows = s.models.map((m, index) => {
      const availability = m.available === true ? 'Available' : m.available === false ? 'Not offered by OpenRouter right now' : 'Not checked';
      return `<tr><td>${index + 1}</td><td><code>${esc(m.id)}</code></td><td>${availability}</td></tr>`;
    }).join('');
    return `
      <p class="card-intro">Hive asks these models in order and moves to the next one when a model is busy or rate-limited. Change the list with HIVE_MODELS in the .env file.</p>
      <div class="table-wrap"><table class="table"><thead><tr><th>Order</th><th>Model</th><th>Status</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  async function showIntegrations() {
    const epoch = app.epoch;
    document.title = 'Integrations – Hive';
    view.innerHTML = '<div class="page"><p class="muted">Loading integrations</p></div>';
    let hook;
    let status;
    try {
      [hook, status] = await Promise.all([api('GET', '/api/webhook'), api('GET', '/api/status')]);
    } catch (error) {
      if (epoch === app.epoch) showProblem('Integrations did not load', error.message);
      return;
    }
    if (epoch !== app.epoch) return;
    app.status = status;
    paintRail();
    const origin = esc(location.origin);
    const endpoints = [
      ['POST', '/api/campaigns', 'Start a campaign from a brief. Answers straight away with its id.'],
      ['GET', '/api/campaigns/{id}', 'Progress, strategy and every piece, as Markdown and as HTML.'],
      ['GET', '/api/campaigns/{id}/export.md', 'The whole campaign as one Markdown file.'],
      ['POST', '/api/campaigns/{id}/deliverables/{piece}/revise', 'Send feedback and get a new draft of one piece.'],
      ['PUT', '/api/campaigns/{id}/deliverables/{piece}/approval', 'Mark a piece as approved, or undo it.'],
      ['GET, PUT', '/api/profile', 'Read or update the brand profile.'],
    ].map(([method, path, what]) => `<div><dt><b>${method}</b><code>${path}</code></dt><dd>${what}</dd></div>`).join('');
    view.innerHTML = `
      <div class="page">
        <h1 class="page-title">Integrations</h1>
        <p class="page-intro">Hive writes and reviews campaigns. It does not post to social networks, send email or read analytics. These are the ways to pass finished work to the tools your team already uses.</p>
        <div class="stack">
          <section class="card">
            <h2 class="card-title">Tell another tool when a campaign finishes</h2>
            <p class="card-intro">Hive sends the finished campaign, with every piece, to a web address you choose. Automation tools and chat apps call this a webhook.</p>
            <div data-region="webhook"></div>
          </section>
          <section class="card">
            <h2 class="card-title">Start campaigns from another tool</h2>
            <p class="card-intro">This screen uses the same API that is open to your other systems. Send a brief, then read the campaign back when it is done.</p>
            <pre class="code">curl -X POST ${origin}/api/campaigns \\
  -H "Content-Type: application/json" \\
  -d '{"brief": "We are launching ...", "channels": ["content", "email"]}'</pre>
            <dl class="endpoints">${endpoints}</dl>
            <p class="note">The API has no login. Run Hive on your own computer or inside your company network, not on the open internet.</p>
          </section>
          <section class="card">
            <h2 class="card-title">AI models</h2>
            ${modelsHtml(status)}
          </section>
        </div>
      </div>`;
    paint('webhook', webhookHtml(hook));
  }

  // actions ---------------------------------------------------------------------------

  const actions = {
    menu() {
      const open = rail.classList.toggle('open');
      menuButton.setAttribute('aria-expanded', String(open));
    },

    'close-dialog'() {
      dialog.close();
    },

    example(el) {
      const brief = document.getElementById('brief');
      brief.value = EXAMPLES[Number(el.dataset.index)].brief;
      app.draft.brief = brief.value;
      brief.focus();
    },

    rerun() {
      app.draft = { brief: app.campaign.brief, channels: app.campaign.channels };
      location.hash = '#/';
    },

    'ask-delete'() {
      openDialog(`
        <form data-form="delete">
          <h2>Delete this campaign?</h2>
          <p>This removes the strategy and every piece from Hive. It cannot be undone.</p>
          <p class="form-error" role="alert" hidden></p>
          <div class="dialog-actions">
            <button class="button" type="button" data-action="close-dialog">Keep it</button>
            <button class="button danger primary" type="submit">Delete campaign</button>
          </div>
        </form>`);
    },

    async copy() {
      const p = currentPiece();
      if (!p) return;
      try {
        if (window.ClipboardItem && navigator.clipboard.write) {
          await navigator.clipboard.write([new ClipboardItem({
            'text/html': new Blob([p.html], { type: 'text/html' }),
            'text/plain': new Blob([p.content], { type: 'text/plain' }),
          })]);
        } else {
          await navigator.clipboard.writeText(p.content);
        }
        toast('Copied');
      } catch {
        toast('The browser blocked copying. Select the text and copy it by hand.', 'error');
      }
    },

    async approve() {
      const p = currentPiece();
      if (!p) return;
      try {
        app.campaign = await api('PUT', `/api/campaigns/${app.campaign.id}/deliverables/${p.agent}/approval`, { approved: !p.approved });
        paintCampaign();
      } catch (error) {
        toast(error.message, 'error');
      }
    },

    'request-changes'() {
      const p = currentPiece();
      if (!p) return;
      openDialog(`
        <form data-form="revise" data-agent="${esc(p.agent)}">
          <h2>Request changes</h2>
          <div>
            <label for="feedback">What should change in the ${esc(inSentence(p.title))}?</label>
            <textarea id="feedback" name="feedback" maxlength="2000" placeholder="For example: make it shorter and lead with the free trial."></textarea>
          </div>
          <p class="form-error" role="alert" hidden></p>
          <p class="muted">The ${esc(p.name)} rewrites the piece with your notes.${app.status.demo ? '' : ' This uses one AI request.'}</p>
          <div class="dialog-actions">
            <button class="button" type="button" data-action="close-dialog">Cancel</button>
            <button class="button primary" type="submit">Send to the ${esc(p.name)}</button>
          </div>
        </form>`);
      dialog.querySelector('textarea').focus();
    },

    async rewrite(el) {
      const p = currentPiece();
      if (!p) return;
      el.disabled = true;
      try {
        app.campaign = await api('POST', `/api/campaigns/${app.campaign.id}/deliverables/${p.agent}/revise`, { feedback: '' });
        paintCampaign();
        poll(app.epoch);
      } catch (error) {
        el.disabled = false;
        toast(error.message, 'error');
      }
    },

    async 'test-webhook'(el) {
      el.disabled = true;
      try {
        const hook = await api('POST', '/api/webhook/test');
        paint('webhook', webhookHtml(hook));
        toast(hook.last.ok ? 'Test delivered' : 'The test did not arrive', hook.last.ok ? '' : 'error');
      } catch (error) {
        el.disabled = false;
        toast(error.message, 'error');
      }
    },
  };

  const forms = {
    async launch(form) {
      const brief = form.elements.brief.value.trim();
      const channels = [...form.querySelectorAll('input[name="channels"]:checked')].map((input) => input.value);
      if (brief.length < 15) return showFormError(form, 'Describe what you are launching in at least a sentence.');
      if (!channels.length) return showFormError(form, 'Choose at least one piece to produce.');
      const button = form.querySelector('button[type="submit"]');
      button.disabled = true;
      button.textContent = 'Launching';
      try {
        const campaign = await api('POST', '/api/campaigns', { brief, channels });
        app.draft = { brief: '', channels: null };
        location.hash = `#/c/${campaign.id}`;
      } catch (error) {
        showFormError(form, error.message);
        button.disabled = false;
        button.textContent = 'Launch campaign';
      }
      return undefined;
    },

    async revise(form) {
      const feedback = form.elements.feedback.value.trim();
      if (!feedback) return showFormError(form, 'Say what should change.');
      const p = app.campaign.deliverables.find((piece) => piece.agent === form.dataset.agent);
      const button = form.querySelector('button[type="submit"]');
      button.disabled = true;
      try {
        app.campaign = await api('POST', `/api/campaigns/${app.campaign.id}/deliverables/${p.agent}/revise`, { feedback });
        dialog.close();
        paintCampaign();
        poll(app.epoch);
        toast(`Sent to the ${p.name}`);
      } catch (error) {
        button.disabled = false;
        showFormError(form, error.message);
      }
      return undefined;
    },

    async delete(form) {
      try {
        await api('DELETE', `/api/campaigns/${app.campaign.id}`);
        dialog.close();
        toast('Campaign deleted');
        location.hash = '#/';
      } catch (error) {
        showFormError(form, error.message);
      }
    },

    async profile(form) {
      const profile = Object.fromEntries(PROFILE_FIELDS.map((f) => [f.key, form.elements[f.key].value]));
      try {
        await api('PUT', '/api/profile', profile);
        form.querySelector('.form-error').hidden = true;
        toast('Brand profile saved');
        refreshStatus();
      } catch (error) {
        showFormError(form, error.message);
      }
    },

    async webhook(form) {
      try {
        const hook = await api('PUT', '/api/webhook', { url: form.elements.url.value.trim() });
        paint('webhook', webhookHtml(hook));
        toast(hook.url ? 'Address saved' : 'Notifications switched off');
      } catch (error) {
        showFormError(form, error.message);
      }
    },
  };

  // wiring ------------------------------------------------------------------------------

  document.addEventListener('click', (event) => {
    const el = event.target.closest('[data-action]');
    if (el && actions[el.dataset.action]) {
      event.preventDefault();
      actions[el.dataset.action](el);
    } else if (event.target.closest('.nav a')) {
      closeMenu();
    }
  });

  document.addEventListener('submit', (event) => {
    const handler = forms[event.target.dataset.form];
    if (handler) {
      event.preventDefault();
      handler(event.target);
    }
  });

  document.addEventListener('input', (event) => {
    if (event.target.id === 'brief') {
      app.draft.brief = event.target.value;
      event.target.form.querySelector('.form-error').hidden = true;
    }
  });

  document.addEventListener('change', (event) => {
    if (event.target.name === 'channels') {
      app.draft.channels = [...view.querySelectorAll('input[name="channels"]:checked')].map((input) => input.value);
      event.target.form.querySelector('.form-error').hidden = true;
      updateLaunchHint();
    }
  });

  document.addEventListener('keydown', (event) => {
    const target = event.target;
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && target.id === 'brief') {
      event.preventDefault();
      target.form.requestSubmit();
    } else if ((event.key === 'ArrowRight' || event.key === 'ArrowLeft') && target.classList && target.classList.contains('tab')) {
      const tabs = [...view.querySelectorAll('.tab')];
      const step = event.key === 'ArrowRight' ? 1 : tabs.length - 1;
      const next = tabs[(tabs.indexOf(target) + step) % tabs.length];
      event.preventDefault();
      app.focusTab = next.id;
      location.hash = next.getAttribute('href');
    }
  });

  dialog.addEventListener('click', (event) => {
    if (event.target === dialog) dialog.close();
  });

  async function start() {
    try {
      [app.status, app.team] = await Promise.all([api('GET', '/api/status'), api('GET', '/api/agents')]);
    } catch (error) {
      showProblem('Hive did not start', error.message);
      return;
    }
    paintRail();
    window.addEventListener('hashchange', navigate);
    navigate();
  }

  start();
})();
