/* ==========================================================================
   WPFleet Wireframe Prototype — Component Library
   --------------------------------------------------------------------------
   12 components, each a function on the global `WF` object returning an HTML
   string. Deliberately mirrors the `Components.*` style already used in
   frontend/js/components.js so this code transfers into the app cheaply in
   Sprints 4-8.

   No dependencies. No build step. Works from file://.

   Created by: Sprint 3 / T2.  Read-only for T4-T14.
   Styling lives entirely in assets/components.css — never inline a colour.
   ========================================================================== */

(function (window) {
  'use strict';

  const WF = window.WF || {};

  /* ---------------------------------------------------------------------
     Helpers
     --------------------------------------------------------------------- */

  function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }
  WF.escapeHtml = escapeHtml;

  function humanize(value) {
    return String(value === null || value === undefined ? '' : value).replace(/_/g, ' ');
  }
  WF.humanize = humanize;

  /* Inline SVG icon set. Inline only — the prototype loads no external asset. */
  const ICON_PATHS = {
    check: '<polyline points="20 6 9 17 4 12"></polyline>',
    x: '<line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line>',
    dash: '<line x1="5" y1="12" x2="19" y2="12"></line>',
    server: '<rect x="2" y="2" width="20" height="8" rx="2"></rect><rect x="2" y="14" width="20" height="8" rx="2"></rect><line x1="6" y1="6" x2="6.01" y2="6"></line><line x1="6" y1="18" x2="6.01" y2="18"></line>',
    globe: '<circle cx="12" cy="12" r="10"></circle><line x1="2" y1="12" x2="22" y2="12"></line><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"></path>',
    shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path>',
    database: '<ellipse cx="12" cy="5" rx="9" ry="3"></ellipse><path d="M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5"></path><path d="M3 12c0 1.7 4 3 9 3s9-1.3 9-3"></path>',
    activity: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"></polyline>',
    alert: '<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line>',
    search: '<circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line>',
    clock: '<circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline>',
    file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline>',
    archive: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line>',
    arrowUp: '<line x1="12" y1="19" x2="12" y2="5"></line><polyline points="5 12 12 5 19 12"></polyline>',
    layers: '<polygon points="12 2 2 7 12 12 22 7 12 2"></polygon><polyline points="2 17 12 22 22 17"></polyline><polyline points="2 12 12 17 22 12"></polyline>',
    home: '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path><polyline points="9 22 9 12 15 12 15 22"></polyline>',
    settings: '<circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"></path>',
    lock: '<rect x="3" y="11" width="18" height="11" rx="2"></rect><path d="M7 11V7a5 5 0 0 1 10 0v4"></path>',
    inbox: '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"></polyline><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"></path>',
  };

  WF.icon = function (name, size) {
    const path = ICON_PATHS[name];
    if (!path) return '';
    const px = size || 16;
    return '<svg class="wf-icon" viewBox="0 0 24 24" width="' + px + '" height="' + px +
      '" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
      'stroke-linejoin="round" aria-hidden="true">' + path + '</svg>';
  };

  /* ---------------------------------------------------------------------
     Status vocabulary
     Every value below is an exact string the backend emits. The 17
     promotion states are PRD §9.8 / backend/app/jobs/state_machine.py.
     --------------------------------------------------------------------- */

  const STATUS_TONE = {
    /* --- the 17 canonical promotion states, in PRD order --- */
    draft: 'warning',
    awaiting_scan: 'warning',
    awaiting_approval: 'warning',
    approved: 'success',
    queued: 'info',
    running: 'info',
    target_ready: 'info',
    awaiting_dns_submission: 'warning',
    awaiting_external_dns: 'warning',
    observing_dns: 'info',
    post_cutover_validation: 'info',
    failed: 'danger',
    rollback_required: 'danger',
    rolling_back: 'warning',
    rolled_back: 'neutral',
    completed: 'success',
    cancelled: 'danger',

    /* --- job / step statuses --- */
    pending: 'warning',
    skipped: 'neutral',

    /* --- inventory & connectivity statuses --- */
    online: 'success',
    offline: 'danger',
    absent: 'neutral',
    stale: 'neutral',
    proposed: 'warning',
    confirmed: 'success',
    unknown: 'neutral',

    /* --- assorted values the screens use --- */
    healthy: 'success',
    unhealthy: 'danger',
    active: 'success',
    inactive: 'neutral',
    passed: 'success',
    expired: 'danger',
    hardened: 'success',
    legacy: 'warning',
    verified: 'success',
    missing: 'danger',
    'aws-managed': 'success',
    external: 'warning',
    dev: 'info',
    prod: 'success',
  };

  /* The 17 promotion states, exported so screens and the gallery can
     enumerate them without re-typing the list. */
  WF.PROMOTION_STATES = [
    'draft', 'awaiting_scan', 'awaiting_approval', 'approved', 'queued',
    'running', 'target_ready', 'awaiting_dns_submission', 'awaiting_external_dns',
    'observing_dns', 'post_cutover_validation', 'failed', 'rollback_required',
    'rolling_back', 'rolled_back', 'completed', 'cancelled',
  ];

  /* The 17 execution steps that run INSIDE the `running` state
     (implementation_plan.md §7.3). */
  WF.PROMOTION_STEPS = [
    'lock_source', 'verify_scan', 'validate_target', 'backup_target_files',
    'backup_target_db', 'package_source', 'export_source_db', 'stage_files',
    'import_database', 'transform_config', 'configure_runtime', 'validate_staged',
    'activate', 'reload_services', 'post_activation_check', 'dns_check',
    'post_cutover_validation',
  ];

  /* The 9 drift types and their fixed severities (implementation_plan.md §4.3). */
  WF.DRIFT_TYPES = {
    prod_on_dev_alb: 'critical',
    prod_on_dev_ec2: 'critical',
    prod_on_dev_rds: 'critical',
    dev_on_prod: 'warning',
    no_alb_rule: 'warning',
    unhealthy_target: 'warning',
    cert_missing: 'warning',
    dns_mismatch: 'warning',
    stale_evidence: 'info',
  };

  /* ---------------------------------------------------------------------
     1. statusBadge
     --------------------------------------------------------------------- */

  WF.statusBadge = function (status, label) {
    if (status === null || status === undefined || status === '') {
      return '<span class="wf-badge wf-badge-neutral"><span class="wf-dot"></span>N/A</span>';
    }
    const raw = String(status).toLowerCase().trim();
    const tone = STATUS_TONE[raw] || 'neutral';
    const text = label || humanize(status);
    const pulse = (raw === 'running' || raw === 'rolling_back' || raw === 'observing_dns')
      ? ' wf-dot-pulse' : '';
    return '<span class="wf-badge wf-badge-' + tone + '" data-status="' + escapeHtml(raw) + '">' +
      '<span class="wf-dot' + pulse + '"></span>' + escapeHtml(text) + '</span>';
  };

  /* ---------------------------------------------------------------------
     2. severityChip
     --------------------------------------------------------------------- */

  const SEVERITIES = ['critical', 'warning', 'info', 'resolved'];
  WF.SEVERITIES = SEVERITIES;

  WF.severityChip = function (severity) {
    const raw = String(severity || 'info').toLowerCase().trim();
    const known = SEVERITIES.indexOf(raw) !== -1 ? raw : 'info';
    return '<span class="wf-chip wf-sev-' + known + '" data-severity="' + escapeHtml(known) + '">' +
      '<span class="wf-dot"></span>' + escapeHtml(known) + '</span>';
  };

  /* ---------------------------------------------------------------------
     3. confidenceBadge
     --------------------------------------------------------------------- */

  const CONFIDENCE_TITLES = {
    high: 'All layers resolved and consistent',
    medium: 'Some layers inferred',
    low: 'Gaps or contradictions in the evidence',
  };
  WF.CONFIDENCE_LEVELS = ['high', 'medium', 'low'];

  WF.confidenceBadge = function (level) {
    const raw = String(level || 'low').toLowerCase().trim();
    const known = CONFIDENCE_TITLES[raw] ? raw : 'low';
    return '<span class="wf-conf wf-conf-' + known + '" data-confidence="' + escapeHtml(known) +
      '" title="' + escapeHtml(CONFIDENCE_TITLES[known]) + '">' +
      '<span class="wf-conf-bars"><i></i><i></i><i></i></span>' + escapeHtml(known) + '</span>';
  };

  /* ---------------------------------------------------------------------
     4. table
     --------------------------------------------------------------------- */

  let uid = 0;
  function nextId(prefix) {
    uid += 1;
    return prefix + '-' + uid;
  }
  WF.nextId = nextId;

  WF.table = function (options) {
    const opts = options || {};
    const columns = opts.columns || [];
    const rows = opts.rows || [];
    const emptyMessage = opts.emptyMessage || 'No records found.';
    const id = opts.id || nextId('wf-table');
    const rowHref = opts.rowHref || null;   /* function(row) -> url, makes rows clickable */

    if (rows.length === 0) {
      return '<div class="wf-table-wrap">' + WF.emptyState({
        icon: 'inbox',
        title: emptyMessage,
        message: 'Nothing matches the current filters.',
      }) + '</div>';
    }

    let head = '<thead><tr>';
    columns.forEach(function (col) {
      const width = col.width ? ' style="width:' + escapeHtml(col.width) + '"' : '';
      head += '<th' + width + '>' + escapeHtml(col.label || col.key) + '</th>';
    });
    head += '</tr></thead>';

    let body = '<tbody>';
    rows.forEach(function (row, i) {
      const href = rowHref ? rowHref(row) : null;
      const clickAttrs = href
        ? ' class="wf-row-link" tabindex="0" data-href="' + escapeHtml(href) +
          '" onclick="window.location.href=this.dataset.href"'
        : '';
      body += '<tr data-row="' + i + '"' + clickAttrs + '>';
      columns.forEach(function (col) {
        const value = row[col.key];
        let cell;
        if (typeof col.render === 'function') {
          cell = col.render(value, row, i);
        } else if (value === undefined || value === null || value === '') {
          cell = '<span class="wf-muted">—</span>';
        } else {
          cell = escapeHtml(value);
        }
        body += '<td>' + cell + '</td>';
      });
      body += '</tr>';
    });
    body += '</tbody>';

    return '<div class="wf-table-wrap"><table class="wf-table" id="' + escapeHtml(id) + '">' +
      head + body + '</table></div>';
  };

  /* ---------------------------------------------------------------------
     5. card  (dashboard stat tile)
     --------------------------------------------------------------------- */

  WF.card = function (options) {
    const opts = options || {};
    const tone = opts.tone ? ' wf-stat-' + escapeHtml(opts.tone) : '';
    return '<div class="wf-stat' + tone + '">' +
      '<div class="wf-stat-head">' +
        '<span class="wf-stat-title">' + escapeHtml(opts.title || '') + '</span>' +
        (opts.badge ? WF.statusBadge(opts.badge.status, opts.badge.label)
                    : (opts.icon ? '<span class="wf-stat-icon">' + WF.icon(opts.icon, 18) + '</span>' : '')) +
      '</div>' +
      '<div class="wf-stat-value">' + escapeHtml(opts.value === undefined ? '' : opts.value) + '</div>' +
      (opts.subtitle ? '<div class="wf-stat-sub">' + escapeHtml(opts.subtitle) + '</div>' : '') +
      '</div>';
  };

  /* ---------------------------------------------------------------------
     6. alert
     --------------------------------------------------------------------- */

  const ALERT_ICONS = { info: 'alert', success: 'check', warning: 'alert', danger: 'alert' };

  WF.alert = function (message, type, dismissible) {
    const kind = ['info', 'success', 'warning', 'danger'].indexOf(String(type)) !== -1 ? type : 'info';
    const canDismiss = dismissible !== false;
    return '<div class="wf-alert wf-alert-' + kind + '" role="status">' +
      '<span class="wf-alert-icon">' + WF.icon(ALERT_ICONS[kind], 16) + '</span>' +
      '<div class="wf-alert-body">' + message + '</div>' +
      (canDismiss
        ? '<button type="button" class="wf-alert-close" aria-label="Dismiss" ' +
          'onclick="this.parentElement.remove()">' + WF.icon('x', 14) + '</button>'
        : '') +
      '</div>';
  };

  /* ---------------------------------------------------------------------
     7. stepTimeline
     Step: {name, label, status, detail?}
     pending grey circle · running blue pulsing dot · completed green check
     · failed red X · skipped grey dash
     --------------------------------------------------------------------- */

  const STEP_MARKERS = {
    completed: function () { return WF.icon('check', 12); },
    failed: function () { return WF.icon('x', 12); },
    skipped: function () { return WF.icon('dash', 12); },
    running: function () { return '<span class="wf-step-pulse"></span>'; },
    pending: function () { return ''; },
  };

  WF.stepTimeline = function (steps) {
    const list = steps || [];
    if (list.length === 0) {
      return WF.emptyState({ icon: 'activity', title: 'No steps yet', message: 'This job has not been planned.' });
    }
    let html = '<ol class="wf-timeline">';
    list.forEach(function (step, i) {
      const status = String(step.status || 'pending').toLowerCase();
      const marker = (STEP_MARKERS[status] || STEP_MARKERS.pending)();
      html += '<li class="wf-step wf-step-' + escapeHtml(status) + '" data-step="' +
          escapeHtml(step.name || '') + '">' +
        '<span class="wf-step-marker">' + marker + '</span>' +
        '<div class="wf-step-body">' +
          '<div class="wf-step-head">' +
            '<span class="wf-step-index">' + (i + 1) + '</span>' +
            '<span class="wf-step-label">' + escapeHtml(step.label || humanize(step.name)) + '</span>' +
            '<code class="wf-step-name">' + escapeHtml(step.name || '') + '</code>' +
            WF.statusBadge(status) +
          '</div>' +
          (step.detail ? '<div class="wf-step-detail">' + escapeHtml(step.detail) + '</div>' : '') +
        '</div>' +
      '</li>';
    });
    html += '</ol>';
    return html;
  };

  /* ---------------------------------------------------------------------
     8. emptyState
     --------------------------------------------------------------------- */

  WF.emptyState = function (options) {
    const opts = options || {};
    return '<div class="wf-empty">' +
      '<div class="wf-empty-icon">' + WF.icon(opts.icon || 'search', 28) + '</div>' +
      '<div class="wf-empty-title">' + escapeHtml(opts.title || 'No data available') + '</div>' +
      '<div class="wf-empty-msg">' + escapeHtml(opts.message || 'There is nothing to display here yet.') + '</div>' +
      (opts.actionLabel
        ? '<button type="button" class="wf-btn wf-btn-primary">' + escapeHtml(opts.actionLabel) + '</button>'
        : '') +
      '</div>';
  };

  /* ---------------------------------------------------------------------
     9. modal  (+ openModal / closeModal)
     --------------------------------------------------------------------- */

  WF.modal = function (options) {
    const opts = options || {};
    const id = opts.id || nextId('wf-modal');
    const danger = opts.danger === true;
    const confirmLabel = opts.confirmLabel || 'Confirm';
    const cancelLabel = opts.cancelLabel || 'Cancel';
    return '<div class="wf-modal-backdrop" id="' + escapeHtml(id) + '" hidden ' +
        'onclick="if(event.target===this)WF.closeModal(\'' + escapeHtml(id) + '\')">' +
      '<div class="wf-modal" role="dialog" aria-modal="true" aria-label="' + escapeHtml(opts.title || 'Dialog') + '">' +
        '<div class="wf-modal-head">' +
          '<h3 class="wf-modal-title">' + escapeHtml(opts.title || '') + '</h3>' +
          '<button type="button" class="wf-modal-x" aria-label="Close" ' +
            'onclick="WF.closeModal(\'' + escapeHtml(id) + '\')">' + WF.icon('x', 16) + '</button>' +
        '</div>' +
        '<div class="wf-modal-body">' + (opts.body || '') + '</div>' +
        '<div class="wf-modal-foot">' +
          '<button type="button" class="wf-btn wf-btn-secondary" ' +
            'onclick="WF.closeModal(\'' + escapeHtml(id) + '\')">' + escapeHtml(cancelLabel) + '</button>' +
          '<button type="button" class="wf-btn ' + (danger ? 'wf-btn-danger' : 'wf-btn-primary') + '" ' +
            'data-confirm-for="' + escapeHtml(id) + '" ' +
            (opts.confirmDisabled ? 'disabled ' : '') +
            'onclick="WF.closeModal(\'' + escapeHtml(id) + '\')">' + escapeHtml(confirmLabel) + '</button>' +
        '</div>' +
      '</div>' +
    '</div>';
  };

  WF.openModal = function (id) {
    const el = document.getElementById(id);
    if (el) el.hidden = false;
  };

  WF.closeModal = function (id) {
    const el = document.getElementById(id);
    if (el) el.hidden = true;
  };

  /* Escape closes the topmost open modal. */
  window.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    const open = document.querySelectorAll('.wf-modal-backdrop:not([hidden])');
    if (open.length) open[open.length - 1].hidden = true;
  });

  /* ---------------------------------------------------------------------
     10. filterBar
     Filter: {id, label, type:'select'|'text', options?, value?}
     --------------------------------------------------------------------- */

  WF.filterBar = function (filters) {
    const list = filters || [];
    let html = '<div class="wf-filters">';
    list.forEach(function (f) {
      html += '<div class="wf-filter">' +
        '<label class="wf-filter-label" for="' + escapeHtml(f.id) + '">' + escapeHtml(f.label) + '</label>';
      if (f.type === 'select') {
        html += '<select class="wf-input" id="' + escapeHtml(f.id) + '">';
        (f.options || []).forEach(function (opt) {
          const value = (opt && opt.value !== undefined) ? opt.value : opt;
          const label = (opt && opt.label !== undefined) ? opt.label : humanize(opt);
          const selected = (f.value !== undefined && String(f.value) === String(value)) ? ' selected' : '';
          html += '<option value="' + escapeHtml(value) + '"' + selected + '>' + escapeHtml(label) + '</option>';
        });
        html += '</select>';
      } else {
        html += '<input class="wf-input" type="text" id="' + escapeHtml(f.id) + '" ' +
          'placeholder="' + escapeHtml(f.placeholder || '') + '" ' +
          'value="' + escapeHtml(f.value || '') + '" />';
      }
      html += '</div>';
    });
    html += '</div>';
    return html;
  };

  /* ---------------------------------------------------------------------
     11. annotation  (wireframe note — must be unmistakable as a mockup note)
     --------------------------------------------------------------------- */

  WF.annotation = function (text) {
    return '<aside class="wf-anno" role="note">' +
      '<span class="wf-anno-tag">WIREFRAME NOTE</span>' +
      '<span class="wf-anno-text">' + text + '</span>' +
      '</aside>';
  };

  /* ---------------------------------------------------------------------
     12. breadcrumb
     --------------------------------------------------------------------- */

  WF.breadcrumb = function (items) {
    const list = items || [];
    let html = '<nav class="wf-crumbs" aria-label="Breadcrumb">';
    list.forEach(function (item, i) {
      if (i > 0) html += '<span class="wf-crumb-sep" aria-hidden="true">/</span>';
      if (item.href && i < list.length - 1) {
        html += '<a class="wf-crumb" href="' + escapeHtml(item.href) + '">' + escapeHtml(item.label) + '</a>';
      } else {
        html += '<span class="wf-crumb wf-crumb-current" aria-current="page">' + escapeHtml(item.label) + '</span>';
      }
    });
    html += '</nav>';
    return html;
  };

  window.WF = WF;
})(window);
