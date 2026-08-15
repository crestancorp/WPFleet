/**
 * WPFleet UI Component Library
 * Reusable components for data tables, status badges, modals, step progress, and alerts.
 */

(function (window) {
  'use strict';

  /**
   * Escape HTML special characters
   */
  function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  const Components = {
    escapeHtml,

    /**
     * Render a color-coded status badge
     * Green: healthy, confirmed, online, succeeded, passed, active, true, hardened
     * Yellow: pending, proposed, warning, draft, running, queued, observing_dns, medium
     * Red: error, failed, offline, critical, unhealthy, cancelled, false, legacy, terminated
     * Gray: unknown, not_managed, stale, skipped, info, neutral
     */
    renderStatusBadge(status, customLabel = null) {
      if (status === null || status === undefined) {
        return '<span class="badge badge-neutral"><span class="badge-dot"></span>N/A</span>';
      }

      const raw = String(status).toLowerCase().trim();
      const label = customLabel || String(status).replace(/_/g, ' ');

      let badgeClass = 'badge-neutral';

      if (['online', 'confirmed', 'healthy', 'passed', 'completed', 'succeeded', 'active', 'approved', 'true', 'hardened', 'high', 'present'].includes(raw)) {
        badgeClass = 'badge-success';
      } else if (['pending', 'proposed', 'warning', 'draft', 'running', 'queued', 'rolling_back', 'target_ready', 'observing_dns', 'awaiting_approval', 'awaiting_scan', 'medium', 'mixed'].includes(raw)) {
        badgeClass = 'badge-warning';
      } else if (['offline', 'unhealthy', 'failed', 'error', 'critical', 'cancelled', 'false', 'legacy', 'terminated', 'rollback_required', 'low'].includes(raw)) {
        badgeClass = 'badge-danger';
      } else if (['info', 'not_managed', 'unknown', 'stale', 'skipped', 'none', 'absent'].includes(raw)) {
        badgeClass = 'badge-neutral';
      }

      return `<span class="badge ${badgeClass}"><span class="badge-dot"></span>${escapeHtml(label)}</span>`;
    },

    /**
     * Render drift finding badge
     */
    renderDriftBadge(driftType, severity = 'warning') {
      const typeLabel = String(driftType || '').replace(/_/g, ' ');
      const sevClass = String(severity).toLowerCase() === 'critical' ? 'badge-danger' : 'badge-warning';
      return `<span class="badge ${sevClass}"><span class="badge-dot"></span>${escapeHtml(typeLabel)}</span>`;
    },

    /**
     * Render reusable data table
     */
    renderTable(options = {}) {
      const {
        columns = [],
        data = [],
        emptyMessage = 'No records found.',
        tableClass = 'data-table',
        id = 'table-' + Math.random().toString(36).substr(2, 9),
      } = options;

      if (!data || data.length === 0) {
        return `
          <div class="table-container">
            <div class="empty-state">
              <div class="empty-state-icon">📋</div>
              <div class="empty-state-title">${escapeHtml(emptyMessage)}</div>
            </div>
          </div>
        `;
      }

      let headerHtml = '<thead><tr>';
      columns.forEach((col) => {
        const alignStyle = col.align ? `text-align: ${col.align};` : '';
        const widthStyle = col.width ? `width: ${col.width};` : '';
        headerHtml += `<th style="${alignStyle} ${widthStyle}">${escapeHtml(col.label || col.key)}</th>`;
      });
      headerHtml += '</tr></thead>';

      let bodyHtml = '<tbody>';
      data.forEach((row, rowIndex) => {
        bodyHtml += `<tr data-row-index="${rowIndex}">`;
        columns.forEach((col) => {
          const val = row[col.key];
          let cellContent = '';
          if (typeof col.render === 'function') {
            cellContent = col.render(val, row, rowIndex);
          } else {
            cellContent = val !== undefined && val !== null ? escapeHtml(val) : '<span class="text-muted">—</span>';
          }
          const alignStyle = col.align ? `text-align: ${col.align};` : '';
          bodyHtml += `<td style="${alignStyle}">${cellContent}</td>`;
        });
        bodyHtml += '</tr>';
      });
      bodyHtml += '</tbody>';

      return `
        <div class="table-container">
          <table id="${id}" class="${tableClass}">
            ${headerHtml}
            ${bodyHtml}
          </table>
        </div>
      `;
    },

    /**
     * Render a metric stat card
     */
    renderCard(options = {}) {
      const {
        title = '',
        value = '0',
        subtext = '',
        icon = '',
        badge = null,
      } = options;

      return `
        <div class="stat-card">
          <div class="stat-header">
            <span>${escapeHtml(title)}</span>
            ${badge ? Components.renderStatusBadge(badge.status, badge.label) : (icon ? `<div class="stat-icon">${icon}</div>` : '')}
          </div>
          <div class="stat-value">${escapeHtml(value)}</div>
          ${subtext ? `<div class="stat-footer">${escapeHtml(subtext)}</div>` : ''}
        </div>
      `;
    },

    /**
     * Render alert banner
     */
    renderAlert(message, type = 'info', dismissible = true) {
      return `
        <div class="alert alert-${escapeHtml(type)}">
          <div style="flex: 1;">${escapeHtml(message)}</div>
          ${dismissible ? '<button type="button" class="modal-close" onclick="this.parentElement.remove()">✕</button>' : ''}
        </div>
      `;
    },

    /**
     * Render job step progress indicator
     */
    renderJobProgress(steps = []) {
      if (!steps || steps.length === 0) return '';

      let html = '<div class="step-list">';
      steps.forEach((step, idx) => {
        const statusClass = (step.status || 'pending').toLowerCase();
        html += `
          <div class="step-item ${statusClass}">
            <div class="step-number">${idx + 1}</div>
            <div style="flex: 1;">
              <div style="font-weight: 600;">${escapeHtml(step.step_name || `Step ${idx + 1}`)}</div>
              ${step.output_summary ? `<div class="font-mono text-muted" style="font-size: 11px;">${escapeHtml(step.output_summary)}</div>` : ''}
              ${step.error_message ? `<div style="color: var(--status-danger-dot); font-size: 12px;">${escapeHtml(step.error_message)}</div>` : ''}
            </div>
            <div>${Components.renderStatusBadge(step.status)}</div>
          </div>
        `;
      });
      html += '</div>';
      return html;
    },

    /**
     * Render empty state card
     */
    renderEmptyState(options = {}) {
      const {
        icon = '🔍',
        title = 'No data available',
        description = 'There is nothing to display here yet.',
        actionHtml = '',
      } = options;

      return `
        <div class="card">
          <div class="card-body">
            <div class="empty-state">
              <div class="empty-state-icon">${icon}</div>
              <div class="empty-state-title">${escapeHtml(title)}</div>
              <div class="empty-state-text">${escapeHtml(description)}</div>
              ${actionHtml ? `<div style="margin-top: 1rem;">${actionHtml}</div>` : ''}
            </div>
          </div>
        </div>
      `;
    },

    /**
     * Show a global modal dialog
     */
    showModal(options = {}) {
      const {
        title = 'Modal Dialog',
        content = '',
        confirmText = 'Confirm',
        cancelText = 'Cancel',
        isDanger = false,
        onConfirm = null,
        onCancel = null,
      } = options;

      let modalContainer = document.getElementById('modal-container');
      if (!modalContainer) {
        modalContainer = document.createElement('div');
        modalContainer.id = 'modal-container';
        document.body.appendChild(modalContainer);
      }

      modalContainer.innerHTML = `
        <div class="modal-backdrop active" id="global-modal-backdrop">
          <div class="modal" role="dialog">
            <div class="modal-header">
              <div class="modal-title">${escapeHtml(title)}</div>
              <button type="button" class="modal-close" id="modal-btn-close">✕</button>
            </div>
            <div class="modal-body">
              ${typeof content === 'string' ? content : ''}
            </div>
            <div class="modal-footer">
              <button type="button" class="btn btn-secondary" id="modal-btn-cancel">${escapeHtml(cancelText)}</button>
              <button type="button" class="btn ${isDanger ? 'btn-danger' : 'btn-primary'}" id="modal-btn-confirm">${escapeHtml(confirmText)}</button>
            </div>
          </div>
        </div>
      `;

      function cleanup() {
        modalContainer.innerHTML = '';
        document.removeEventListener('keydown', handleKeyDown);
      }

      function handleKeyDown(e) {
        if (e.key === 'Escape') {
          cleanup();
          if (typeof onCancel === 'function') onCancel();
        }
      }

      document.addEventListener('keydown', handleKeyDown);

      document.getElementById('modal-btn-close').onclick = () => {
        cleanup();
        if (typeof onCancel === 'function') onCancel();
      };

      document.getElementById('modal-btn-cancel').onclick = () => {
        cleanup();
        if (typeof onCancel === 'function') onCancel();
      };

      document.getElementById('global-modal-backdrop').onclick = (e) => {
        if (e.target.id === 'global-modal-backdrop') {
          cleanup();
          if (typeof onCancel === 'function') onCancel();
        }
      };

      document.getElementById('modal-btn-confirm').onclick = async () => {
        if (typeof onConfirm === 'function') {
          const result = await onConfirm();
          if (result !== false) cleanup();
        } else {
          cleanup();
        }
      };
    },

    /**
     * Close any open modal
     */
    closeModal() {
      const modalContainer = document.getElementById('modal-container');
      if (modalContainer) modalContainer.innerHTML = '';
    },
  };

  window.Components = Components;
})(window);
