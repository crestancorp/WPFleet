/* ==========================================================================
   WPFleet Wireframe Prototype — Page Shell
   --------------------------------------------------------------------------
   WF.renderShell(...)  builds the frame: sidebar, top bar, content well.
   WF.renderState(kind) builds the four universal states every screen shows.
   WF.initScreen(...)   ties them together and wires the state switcher, so a
                        screen file only has to supply canned data and a
                        render function.

   The sidebar carries the same 4 groups and 10 routes as frontend/index.html,
   with every href rewritten from a hash route (#/sites) to the sibling screen
   file (sites.html) so the prototype is clickable straight from file://.

   Created by: Sprint 3 / T3.  Read-only for T4-T14.
   ========================================================================== */

(function (window) {
  'use strict';

  const WF = window.WF || {};

  /* ---------------------------------------------------------------------
     Navigation — the 10 routes of frontend/index.html, in the same groups
     and the same order, each mapped to its prototype screen file.
     --------------------------------------------------------------------- */

  WF.NAV = [
    {
      group: 'Overview',
      items: [
        { key: 'dashboard', label: 'Dashboard', file: 'dashboard.html', route: '#/', icon: 'home' },
        { key: 'setup', label: 'Workspace Setup', file: 'setup.html', route: '#/setup', icon: 'settings' },
      ],
    },
    {
      group: 'Fleet & Infrastructure',
      items: [
        { key: 'instances', label: 'EC2 Instances', file: 'instances.html', route: '#/instances', icon: 'server' },
        { key: 'sites', label: 'WordPress Sites', file: 'sites.html', route: '#/sites', icon: 'globe' },
        { key: 'topology', label: 'Topology & Drift', file: 'topology.html', route: '#/topology', icon: 'layers' },
      ],
    },
    {
      group: 'Operations',
      items: [
        { key: 'scans', label: 'Security Scans', file: 'scans.html', route: '#/scans', icon: 'shield' },
        { key: 'backups', label: 'Backups', file: 'backups.html', route: '#/backups', icon: 'archive' },
        { key: 'promotions', label: 'Promotions', file: 'promotions.html', route: '#/promotions', icon: 'arrowUp' },
      ],
    },
    {
      group: 'System',
      items: [
        { key: 'jobs', label: 'Job Engine', file: 'jobs.html', route: '#/jobs', icon: 'activity' },
        { key: 'audit', label: 'Audit Log', file: 'audit.html', route: '#/audit', icon: 'file' },
      ],
    },
  ];

  WF.WORKSPACE = { account_id: '123456789012', region: 'us-west-2' };

  /* Screens live in screens/. Files at the prototype root (index.html,
     components.html, _template.html) must therefore prefix their nav links,
     while a screen linking a sibling screen must not. */
  WF.basePrefix = function () {
    return /\/screens\//.test(window.location.pathname) ? '' : 'screens/';
  };

  WF.screenHref = function (file) {
    return WF.basePrefix() + file;
  };

  /* index.html lives at the prototype root. Screens must walk up to it. */
  WF.indexHref = function () {
    return WF.basePrefix() ? 'index.html' : '../index.html';
  };

  /* ---------------------------------------------------------------------
     Sidebar
     --------------------------------------------------------------------- */

  function renderSidebar(active) {
    const prefix = WF.basePrefix();
    let html = '<aside class="wf-sidebar">' +
      '<div class="wf-side-head">' +
        '<a class="wf-brand" href="' + prefix + 'dashboard.html">' +
          WF.icon('layers', 22) + '<span>WPFleet</span>' +
        '</a>' +
        '<span class="wf-brand-badge">AWS</span>' +
      '</div>' +
      '<nav class="wf-nav">';

    WF.NAV.forEach(function (group) {
      html += '<div class="wf-nav-group"><div class="wf-nav-group-title">' +
        WF.escapeHtml(group.group) + '</div><ul class="wf-nav-links">';
      group.items.forEach(function (item) {
        const isActive = item.key === active ? ' is-active' : '';
        html += '<li><a class="wf-nav-link' + isActive + '" href="' + prefix + item.file +
          '" data-route="' + WF.escapeHtml(item.route) + '" data-nav="' + item.key + '">' +
          WF.icon(item.icon, 16) + '<span>' + WF.escapeHtml(item.label) + '</span></a></li>';
      });
      html += '</ul></div>';
    });

    /* index.html sits at the prototype root: a sibling when we are at the
       root, one level up when we are inside screens/. */
    const indexHref = WF.indexHref();

    html += '</nav>' +
      '<div class="wf-side-foot">' +
        '<div>WPFleet Management v0.1.0</div>' +
        '<div><a href="' + indexHref + '">Prototype index</a></div>' +
      '</div>' +
    '</aside>';
    return html;
  }

  /* ---------------------------------------------------------------------
     WF.renderShell({active, title, breadcrumb, actions, layout})
     Injects the whole frame and returns the element screens render into.
     --------------------------------------------------------------------- */

  WF.renderShell = function (options) {
    const opts = options || {};
    const bare = opts.layout === 'centered';

    ensureBanner();

    const crumbs = opts.breadcrumb ? WF.breadcrumb(opts.breadcrumb) : '';
    const chip = '<span class="wf-workspace-chip">' + WF.icon('lock', 12) +
      '<b>' + WF.WORKSPACE.account_id + '</b> · <b>' + WF.WORKSPACE.region + '</b></span>';

    const topbar = bare ? '' :
      '<header class="wf-topbar">' +
        '<div>' + crumbs + '<div class="wf-page-title">' + WF.escapeHtml(opts.title || '') + '</div></div>' +
        '<div class="wf-topbar-right">' +
          '<div class="wf-actions">' + (opts.actions || '') + '</div>' + chip +
        '</div>' +
      '</header>';

    const frame = document.createElement('div');
    frame.className = 'wf-app';
    frame.innerHTML =
      (bare ? '' : renderSidebar(opts.active)) +
      '<div class="wf-main' + (bare ? ' wf-main-bare' : '') + '">' +
        topbar +
        (bare
          ? '<div class="wf-centered"><div id="page" class="wf-page"></div></div>'
          : '<main class="wf-content"><div id="page" class="wf-page"></div></main>') +
      '</div>';

    /* Replace any placeholder #page the template shipped with. */
    const existing = document.getElementById('page');
    if (existing && existing.parentNode) existing.parentNode.removeChild(existing);

    const anchor = document.querySelector('.wf-app');
    if (anchor && anchor.parentNode) {
      anchor.parentNode.replaceChild(frame, anchor);
    } else {
      document.body.appendChild(frame);
    }
    return document.getElementById('page');
  };

  /* The banner is written statically into every screen file so it survives
     even a JavaScript failure, and so check_wireframes.py can assert the
     literal string per file. This only restores it if a screen dropped it. */
  function ensureBanner() {
    if (document.querySelector('.wf-proto-banner')) return;
    const banner = document.createElement('div');
    banner.className = 'wf-proto-banner';
    banner.innerHTML = 'WIREFRAME PROTOTYPE <span>— canned data, no backend</span>';
    document.body.insertBefore(banner, document.body.firstChild);
  }

  /* ---------------------------------------------------------------------
     WF.renderState(kind) — the four states every screen must be able to show
     --------------------------------------------------------------------- */

  WF.STATES = ['default', 'loading', 'empty', 'error', 'forbidden'];

  WF.renderState = function (kind, options) {
    const opts = options || {};

    if (kind === 'loading') {
      let rows = '';
      for (let i = 0; i < 6; i += 1) {
        rows += '<div class="wf-skeleton-row">' +
          '<div class="wf-skeleton-bar"></div><div class="wf-skeleton-bar"></div>' +
          '<div class="wf-skeleton-bar"></div><div class="wf-skeleton-bar"></div></div>';
      }
      return '<div class="wf-state wf-state-loading" aria-busy="true">' +
        '<div class="wf-table-wrap">' +
          '<div class="wf-skeleton-row"><div class="wf-skeleton-bar"></div>' +
            '<div class="wf-skeleton-bar"></div><div class="wf-skeleton-bar"></div>' +
            '<div class="wf-skeleton-bar"></div></div>' + rows +
        '</div></div>';
    }

    if (kind === 'empty') {
      const e = opts.empty || {};
      return '<div class="wf-state wf-state-empty"><div class="wf-panel">' +
        WF.emptyState({
          icon: e.icon || 'inbox',
          title: e.title || 'Nothing here yet',
          message: e.message || 'No records exist for this workspace yet.',
          actionLabel: e.actionLabel || 'Run Discovery',
        }) + '</div></div>';
    }

    if (kind === 'error') {
      return '<div class="wf-state wf-state-error">' +
        WF.alert('<strong>Request failed.</strong> ' +
          WF.escapeHtml(opts.errorDetail || 'GET /api/... returned 500 Internal Server Error after 3 attempts.'),
          'danger', false) +
        '<div class="wf-panel" style="margin-top: var(--space-4)">' +
          WF.emptyState({
            icon: 'alert',
            title: 'Could not load this screen',
            message: 'The request did not complete. Nothing was changed. Retry, or check the job engine for a stuck run.',
            actionLabel: 'Retry',
          }) + '</div></div>';
    }

    if (kind === 'forbidden') {
      return '<div class="wf-state wf-state-forbidden">' +
        WF.alert('<strong>403 Forbidden.</strong> Your session is authenticated but not authorised for this resource.',
          'danger', false) +
        '<div class="wf-panel" style="margin-top: var(--space-4)">' +
          WF.emptyState({
            icon: 'lock',
            title: 'You do not have permission to view this',
            message: 'This screen requires the operator role. A 401 (expired or missing token) returns you to sign-in; a 403 lands here. Ask an administrator to grant the operator role.',
            actionLabel: 'Back to sign-in',
          }) +
          WF.annotation('RBAC is a skeleton for launch (admin role only, per technical_decisions.md §4). This state exists so the screens are ready for the real role model without a redesign.') +
        '</div></div>';
    }

    return '';
  };

  /* ---------------------------------------------------------------------
     State switcher — a prototype affordance, not part of the product.
     --------------------------------------------------------------------- */

  function mountSwitcher(onChange) {
    let el = document.querySelector('.wf-switcher');
    if (!el) {
      el = document.createElement('div');
      el.className = 'wf-switcher';
      el.innerHTML = '<label for="wf-state-select">State</label>' +
        '<select id="wf-state-select">' +
        WF.STATES.map(function (s) { return '<option value="' + s + '">' + s + '</option>'; }).join('') +
        '</select>';
      document.body.appendChild(el);
    }
    const select = el.querySelector('select');
    select.addEventListener('change', function () { onChange(select.value); });
    return select;
  }

  /* ---------------------------------------------------------------------
     WF.initScreen({active, title, breadcrumb, actions, layout, empty, render})
     The single entry point every screen calls.
     --------------------------------------------------------------------- */

  WF.initScreen = function (config) {
    const cfg = config || {};
    const page = WF.renderShell(cfg);

    function paint(state) {
      if (state === 'default' || !state) {
        page.innerHTML = typeof cfg.render === 'function' ? cfg.render() : '';
        if (typeof cfg.afterRender === 'function') cfg.afterRender(page);
      } else {
        page.innerHTML = WF.renderState(state, { empty: cfg.empty, errorDetail: cfg.errorDetail });
      }
      page.dataset.state = state || 'default';
    }

    WF.setState = paint;
    mountSwitcher(paint);
    paint('default');
    return page;
  };

  window.WF = WF;
})(window);
