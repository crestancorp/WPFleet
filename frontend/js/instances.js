/**
 * WPFleet EC2 & SSM Instances Page Controller
 * Manages host inventory rendering, filtering, discovery job orchestration, and classification confirmation modal.
 */

(function (window) {
  'use strict';

  // Module state
  let _instancesData = [];
  let _activeDiscoveryJobId = null;
  let _discoveryPollInterval = null;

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

  /**
   * Render SSM Status badge: Online (green), Offline (red), Unknown (gray)
   */
  function renderSSMBadge(ssmStatus) {
    const raw = String(ssmStatus || '').trim().toLowerCase();
    if (raw === 'online') {
      return '<span class="badge badge-success" id="ssm-badge-online"><span class="badge-dot"></span>Online</span>';
    } else if (raw === 'offline') {
      return '<span class="badge badge-danger" id="ssm-badge-offline"><span class="badge-dot"></span>Offline</span>';
    } else {
      return '<span class="badge badge-neutral" id="ssm-badge-unknown"><span class="badge-dot"></span>Unknown</span>';
    }
  }

  /**
   * Render Intended Role badge
   */
  function renderRoleBadge(role) {
    const raw = String(role || '').trim().toLowerCase();
    if (raw === 'prod') {
      return '<span class="badge badge-info" style="font-weight: 600;">prod</span>';
    } else if (raw === 'dev') {
      return '<span class="badge badge-warning" style="font-weight: 600;">dev</span>';
    } else {
      return '<span class="badge badge-neutral">unknown</span>';
    }
  }

  /**
   * Render State badge
   */
  function renderStateBadge(state) {
    const raw = String(state || '').trim().toLowerCase();
    if (raw === 'running') {
      return '<span class="badge badge-success"><span class="badge-dot"></span>running</span>';
    } else if (raw === 'stopped') {
      return '<span class="badge badge-danger"><span class="badge-dot"></span>stopped</span>';
    } else if (raw === 'terminated' || raw === 'absent' || raw === 'stale') {
      return `<span class="badge badge-neutral"><span class="badge-dot"></span>${escapeHtml(raw)}</span>`;
    } else {
      return `<span class="badge badge-warning"><span class="badge-dot"></span>${escapeHtml(state || 'pending')}</span>`;
    }
  }

  /**
   * Render Inventory State badge ('present' vs 'absent')
   */
  function renderInventoryStateBadge(inventoryState) {
    const raw = String(inventoryState || 'present').trim().toLowerCase();
    if (raw === 'present') {
      return '<span class="badge badge-success"><span class="badge-dot"></span>present</span>';
    } else if (raw === 'absent' || raw === 'stale') {
      return '<span class="badge badge-neutral"><span class="badge-dot"></span>absent</span>';
    }
    return `<span class="badge badge-neutral"><span class="badge-dot"></span>${escapeHtml(inventoryState)}</span>`;
  }

  /**
   * Render Confirmation status badge
   */
  function renderConfirmedBadge(isConfirmed) {
    if (isConfirmed) {
      return '<span class="badge badge-success"><span class="badge-dot"></span>Confirmed</span>';
    }
    return '<span class="badge badge-warning"><span class="badge-dot"></span>Proposed</span>';
  }

  /**
   * Fetch and display instances data
   */
  async function loadInstancesData() {
    const tableContainer = document.getElementById('instances-table-container');
    const alertBox = document.getElementById('instances-alert-container');

    try {
      const data = await window.api.get('/api/instances');
      _instancesData = Array.isArray(data) ? data : [];
      updateFleetStats(_instancesData);
      renderInstancesTable();
    } catch (err) {
      console.error('Error fetching instances:', err);
      if (alertBox) {
        alertBox.innerHTML = Components.renderAlert(
          `Failed to load EC2 instances: ${err.message}`,
          'danger'
        );
      }
      if (tableContainer) {
        tableContainer.innerHTML = Components.renderEmptyState({
          icon: '⚠️',
          title: 'Unable to load instances',
          description: err.message || 'Check network connection or API server status.',
        });
      }
    }
  }

  /**
   * Update Fleet Summary metric cards
   */
  function updateFleetStats(instances) {
    const total = instances.length;
    const onlineSSM = instances.filter(
      (i) => (i.ssm_status || '').toLowerCase() === 'online'
    ).length;
    const prodCount = instances.filter(
      (i) => (i.intended_role || '').toLowerCase() === 'prod'
    ).length;
    const confirmedCount = instances.filter((i) => i.operator_confirmed).length;
    const unconfirmedCount = total - confirmedCount;

    const totalElem = document.getElementById('stat-total-instances');
    const totalSubtext = document.getElementById('stat-total-subtext');
    const ssmElem = document.getElementById('stat-online-ssm');
    const ssmBadge = document.getElementById('stat-ssm-badge');
    const prodElem = document.getElementById('stat-prod-instances');
    const confirmedElem = document.getElementById('stat-confirmed-instances');
    const confirmedSubtext = document.getElementById('stat-confirmed-subtext');
    const countBadge = document.getElementById('instances-count-badge');

    if (totalElem) totalElem.textContent = total;
    if (totalSubtext) totalSubtext.textContent = `${total} Discovered EC2 Hosts`;
    if (ssmElem) ssmElem.textContent = onlineSSM;
    if (ssmBadge) {
      if (total === 0) {
        ssmBadge.className = 'badge badge-neutral';
        ssmBadge.innerHTML = '<span class="badge-dot"></span>No Hosts';
      } else if (onlineSSM === total) {
        ssmBadge.className = 'badge badge-success';
        ssmBadge.innerHTML = '<span class="badge-dot"></span>100% Online';
      } else {
        const pct = Math.round((onlineSSM / total) * 100);
        ssmBadge.className = 'badge badge-warning';
        ssmBadge.innerHTML = `<span class="badge-dot"></span>${pct}% Online`;
      }
    }
    if (prodElem) prodElem.textContent = prodCount;
    if (confirmedElem) confirmedElem.textContent = confirmedCount;
    if (confirmedSubtext) {
      confirmedSubtext.textContent =
        unconfirmedCount > 0
          ? `${unconfirmedCount} Pending Confirmation`
          : 'All Classifications Confirmed';
    }
    if (countBadge) countBadge.textContent = `(${total})`;
  }

  /**
   * Filter and render the instances data table
   */
  function renderInstancesTable() {
    const tableContainer = document.getElementById('instances-table-container');
    if (!tableContainer) return;

    const searchQuery = (
      document.getElementById('filter-search')?.value || ''
    ).toLowerCase().trim();
    const filterRole = (
      document.getElementById('filter-role')?.value || ''
    ).toLowerCase().trim();
    const filterPlacement = (
      document.getElementById('filter-placement')?.value || ''
    ).toLowerCase().trim();
    const filterState = (
      document.getElementById('filter-state')?.value || ''
    ).toLowerCase().trim();
    const filterSSM = (
      document.getElementById('filter-ssm')?.value || ''
    ).toLowerCase().trim();

    // Apply active filters
    const filtered = _instancesData.filter((item) => {
      if (searchQuery) {
        const idMatch = (item.instance_id || '').toLowerCase().includes(searchQuery);
        const hostMatch = (item.hostname || '').toLowerCase().includes(searchQuery);
        const privIpMatch = (item.private_ip || '').toLowerCase().includes(searchQuery);
        const pubIpMatch = (item.public_ip || '').toLowerCase().includes(searchQuery);
        if (!idMatch && !hostMatch && !privIpMatch && !pubIpMatch) return false;
      }
      if (filterRole && (item.intended_role || '').toLowerCase() !== filterRole) {
        return false;
      }
      if (
        filterPlacement &&
        (item.placement_type || '').toLowerCase() !== filterPlacement
      ) {
        return false;
      }
      if (filterState && (item.state || '').toLowerCase() !== filterState) {
        return false;
      }
      if (filterSSM && (item.ssm_status || '').toLowerCase() !== filterSSM) {
        return false;
      }
      return true;
    });

    if (filtered.length === 0) {
      tableContainer.innerHTML = Components.renderEmptyState({
        icon: '📋',
        title: _instancesData.length === 0 ? 'No EC2 Instances Discovered' : 'No Matching Instances',
        description:
          _instancesData.length === 0
            ? 'Click "Run Infrastructure Discovery" above to enumerate EC2 hosts and SSM agents from AWS.'
            : 'Try adjusting or clearing your search filters.',
      });
      return;
    }

    // Build Table HTML
    let tableHtml = `
      <div class="table-container">
        <table class="data-table" id="instances-data-table">
          <thead>
            <tr>
              <th style="min-width: 170px;">Instance ID</th>
              <th style="min-width: 160px;">Hostname</th>
              <th style="min-width: 120px;">Private IP</th>
              <th style="min-width: 100px;">State</th>
              <th style="min-width: 110px;">SSM Status</th>
              <th style="min-width: 110px;">Intended Role</th>
              <th style="min-width: 110px;">Placement Type</th>
              <th style="min-width: 110px;">Confirmed</th>
              <th style="min-width: 120px; text-align: right;">Actions</th>
            </tr>
          </thead>
          <tbody>
    `;

    filtered.forEach((inst) => {
      const isStale = (inst.state || '').toLowerCase() === 'terminated' || (inst.inventory_state || '').toLowerCase() === 'absent';
      tableHtml += `
        <tr data-instance-id="${escapeHtml(inst.instance_id)}" data-db-id="${inst.id}" class="${isStale ? 'row-stale' : ''}">
          <td class="font-mono" style="font-weight: 600;">
            <span style="color: var(--primary-600);">${escapeHtml(inst.instance_id)}</span>
            ${inst.instance_type ? `<div class="text-muted" style="font-size: 11px;">${escapeHtml(inst.instance_type)}</div>` : ''}
          </td>
          <td>
            <div style="font-weight: 500;">${inst.hostname ? escapeHtml(inst.hostname) : '<span class="text-muted">—</span>'}</div>
            ${inst.vpc_id ? `<div class="font-mono text-muted" style="font-size: 11px;">${escapeHtml(inst.vpc_id)}</div>` : ''}
          </td>
          <td class="font-mono" style="font-size: 12.5px;">
            ${inst.private_ip ? escapeHtml(inst.private_ip) : '<span class="text-muted">—</span>'}
          </td>
          <td>${renderStateBadge(inst.state)}</td>
          <td>${renderSSMBadge(inst.ssm_status)}</td>
          <td>${renderRoleBadge(inst.intended_role)}</td>
          <td style="text-transform: capitalize;">
            <span class="badge badge-neutral">${escapeHtml(inst.placement_type || 'shared')}</span>
          </td>
          <td>${renderConfirmedBadge(inst.operator_confirmed)}</td>
          <td style="text-align: right;">
            <button
              type="button"
              class="btn btn-secondary btn-sm btn-confirm-modal-trigger"
              data-instance-id="${escapeHtml(inst.instance_id)}"
              data-hostname="${escapeHtml(inst.hostname || '')}"
              data-private-ip="${escapeHtml(inst.private_ip || '')}"
              data-role="${escapeHtml(inst.intended_role || 'unknown')}"
              data-placement="${escapeHtml(inst.placement_type || 'shared')}"
              data-confirmed="${inst.operator_confirmed ? 'true' : 'false'}"
            >
              Confirm / Edit
            </button>
          </td>
        </tr>
      `;
    });

    tableHtml += `
          </tbody>
        </table>
      </div>
    `;

    tableContainer.innerHTML = tableHtml;

    // Attach click listeners to Confirm/Edit buttons
    tableContainer.querySelectorAll('.btn-confirm-modal-trigger').forEach((btn) => {
      btn.onclick = () => {
        const instanceId = btn.getAttribute('data-instance-id');
        const hostname = btn.getAttribute('data-hostname');
        const privateIp = btn.getAttribute('data-private-ip');
        const role = btn.getAttribute('data-role');
        const placement = btn.getAttribute('data-placement');
        const confirmed = btn.getAttribute('data-confirmed') === 'true';

        openConfirmModal({
          instance_id: instanceId,
          hostname: hostname,
          private_ip: privateIp,
          intended_role: role,
          placement_type: placement,
          operator_confirmed: confirmed,
        });
      };
    });
  }

  /**
   * Open the "Confirm Classification" modal dialog
   */
  function openConfirmModal(instance) {
    const isProd = (instance.intended_role || '').toLowerCase() === 'prod';
    const isDev = (instance.intended_role || '').toLowerCase() === 'dev';
    const isUnknownRole = !isProd && !isDev;

    const isShared = (instance.placement_type || '').toLowerCase() === 'shared';
    const isDedicated = (instance.placement_type || '').toLowerCase() === 'dedicated';

    const modalBodyHtml = `
      <form id="confirm-classification-form" onsubmit="return false;">
        <div style="margin-bottom: 1rem; padding: 0.75rem 1rem; background: var(--bg-surface-alt); border-radius: var(--radius-md); border: 1px solid var(--border-subtle);">
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 0.5rem; font-size: 12.5px;">
            <div>
              <span class="text-secondary">Instance ID:</span>
              <strong class="font-mono" style="margin-left: 0.25rem;">${escapeHtml(instance.instance_id)}</strong>
            </div>
            <div>
              <span class="text-secondary">Private IP:</span>
              <span class="font-mono" style="margin-left: 0.25rem;">${escapeHtml(instance.private_ip || 'N/A')}</span>
            </div>
            <div style="grid-column: span 2;">
              <span class="text-secondary">Hostname:</span>
              <span style="margin-left: 0.25rem; font-weight: 500;">${escapeHtml(instance.hostname || 'N/A')}</span>
            </div>
          </div>
        </div>

        <div style="margin-bottom: 1.25rem;">
          <label class="form-label" style="font-weight: 600; margin-bottom: 0.5rem;">
            Intended Environment Role <span class="required">*</span>
          </label>
          <div style="display: flex; flex-direction: column; gap: 0.5rem;">
            <label style="display: flex; align-items: center; gap: 0.5rem; cursor: pointer; font-size: 13px; padding: 0.4rem 0.6rem; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface);">
              <input type="radio" name="modal_intended_role" value="prod" ${isProd ? 'checked' : ''} id="modal-role-prod" />
              <span><strong>Production (prod)</strong> — Live traffic and customer workloads</span>
            </label>
            <label style="display: flex; align-items: center; gap: 0.5rem; cursor: pointer; font-size: 13px; padding: 0.4rem 0.6rem; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface);">
              <input type="radio" name="modal_intended_role" value="dev" ${isDev ? 'checked' : ''} id="modal-role-dev" />
              <span><strong>Development (dev)</strong> — Staging, testing, and dev workloads</span>
            </label>
            <label style="display: flex; align-items: center; gap: 0.5rem; cursor: pointer; font-size: 13px; padding: 0.4rem 0.6rem; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface);">
              <input type="radio" name="modal_intended_role" value="unknown" ${isUnknownRole ? 'checked' : ''} id="modal-role-unknown" />
              <span><strong>Unknown</strong> — Unassigned / needs investigation</span>
            </label>
          </div>
        </div>

        <div style="margin-bottom: 1.25rem;">
          <label class="form-label" style="font-weight: 600; margin-bottom: 0.5rem;">
            Placement Architecture <span class="required">*</span>
          </label>
          <div style="display: flex; flex-direction: column; gap: 0.5rem;">
            <label style="display: flex; align-items: center; gap: 0.5rem; cursor: pointer; font-size: 13px; padding: 0.4rem 0.6rem; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface);">
              <input type="radio" name="modal_placement_type" value="shared" ${isShared || !isDedicated ? 'checked' : ''} id="modal-placement-shared" />
              <span><strong>Shared Host</strong> — Multi-tenant WordPress instances sharing host resources</span>
            </label>
            <label style="display: flex; align-items: center; gap: 0.5rem; cursor: pointer; font-size: 13px; padding: 0.4rem 0.6rem; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-surface);">
              <input type="radio" name="modal_placement_type" value="dedicated" ${isDedicated ? 'checked' : ''} id="modal-placement-dedicated" />
              <span><strong>Dedicated Host</strong> — Single-tenant dedicated WordPress instance</span>
            </label>
          </div>
        </div>

        <div class="alert alert-info" style="font-size: 12px; margin-bottom: 0;">
          <span>ℹ️ Confirming records an immutable audit log entry and preserves classification during future discovery runs.</span>
        </div>
      </form>
    `;

    Components.showModal({
      title: `Confirm Classification — ${instance.instance_id}`,
      content: modalBodyHtml,
      confirmText: 'Save & Confirm Classification',
      cancelText: 'Cancel',
      onConfirm: async () => {
        const selectedRoleRadio = document.querySelector(
          'input[name="modal_intended_role"]:checked'
        );
        const selectedPlacementRadio = document.querySelector(
          'input[name="modal_placement_type"]:checked'
        );

        const newRole = selectedRoleRadio ? selectedRoleRadio.value : 'prod';
        const newPlacement = selectedPlacementRadio
          ? selectedPlacementRadio.value
          : 'shared';

        const payload = {
          intended_role: newRole,
          placement_type: newPlacement,
          operator_confirmed: true,
        };

        try {
          const updated = await window.api.put(
            `/api/instances/${encodeURIComponent(instance.instance_id)}/confirm`,
            payload
          );

          window.showToast(
            `Instance ${instance.instance_id} confirmed as [${newRole.toUpperCase()} / ${newPlacement}].`,
            'success'
          );

          // Update local memory and UI
          const idx = _instancesData.findIndex(
            (i) => i.instance_id === instance.instance_id
          );
          if (idx !== -1 && updated) {
            _instancesData[idx] = updated;
          }
          updateFleetStats(_instancesData);
          renderInstancesTable();
          return true;
        } catch (err) {
          window.showToast(
            `Failed to confirm classification: ${err.message}`,
            'error'
          );
          return false;
        }
      },
    });
  }

  /**
   * Run Infrastructure Discovery workflow and poll until complete
   */
  async function triggerDiscovery() {
    const discoveryBtn = document.getElementById('btn-run-discovery');
    const btnIcon = document.getElementById('discovery-btn-icon');
    const btnText = document.getElementById('discovery-btn-text');
    const progressContainer = document.getElementById('discovery-progress-container');
    const stepsList = document.getElementById('discovery-steps-list');
    const statusBadge = document.getElementById('discovery-job-status-badge');
    const alertBox = document.getElementById('instances-alert-container');

    if (alertBox) alertBox.innerHTML = '';

    // Disable button & show spinner
    if (discoveryBtn) discoveryBtn.disabled = true;
    if (btnIcon) btnIcon.textContent = '⏳';
    if (btnText) btnText.textContent = 'Starting Discovery...';
    if (progressContainer) progressContainer.style.display = 'block';

    if (stepsList) {
      stepsList.innerHTML = `
        <div class="step-item running">
          <div class="step-number">1</div>
          <div style="flex: 1;">
            <div style="font-weight: 600;">Initializing Discovery Pipeline</div>
            <div class="text-muted" style="font-size: 11px;">Contacting AWS APIs...</div>
          </div>
          <div><span class="badge badge-warning"><span class="badge-dot"></span>Starting</span></div>
        </div>
      `;
    }

    try {
      const response = await window.api.post('/api/discovery/infrastructure', {
        initiated_by: 'operator',
      });

      const jobId = response && response.id;
      _activeDiscoveryJobId = jobId;

      if (btnText) btnText.textContent = 'Running Discovery...';

      // Start polling status
      pollDiscoveryProgress(jobId);
    } catch (err) {
      console.error('Error triggering discovery:', err);
      if (alertBox) {
        alertBox.innerHTML = Components.renderAlert(
          `Failed to start discovery: ${err.message}`,
          'danger'
        );
      }
      window.showToast(`Discovery error: ${err.message}`, 'error');
      resetDiscoveryButton();
    }
  }

  /**
   * Poll discovery job progress until terminal status
   */
  function pollDiscoveryProgress(jobId) {
    if (_discoveryPollInterval) {
      clearInterval(_discoveryPollInterval);
    }

    async function checkStatus() {
      try {
        const endpoint = jobId
          ? `/api/discovery/infrastructure/jobs/${jobId}`
          : '/api/discovery/infrastructure/status';

        const job = await window.api.get(endpoint);
        if (!job) return;

        updateProgressUI(job);

        const status = (job.status || '').toLowerCase();
        if (['completed', 'succeeded', 'failed', 'cancelled'].includes(status)) {
          // Terminal state reached
          clearInterval(_discoveryPollInterval);
          _discoveryPollInterval = null;
          resetDiscoveryButton();

          if (status === 'completed' || status === 'succeeded') {
            window.showToast('Infrastructure discovery completed successfully!', 'success');
          } else {
            window.showToast(
              `Discovery finished with issues: ${job.error_message || 'Partial failure'}`,
              'warning'
            );
          }

          // Reload instances data to reflect latest discovery
          await loadInstancesData();
        }
      } catch (pollErr) {
        console.warn('Discovery polling check failed:', pollErr);
      }
    }

    // Run check immediately, then poll every 1500ms
    checkStatus();
    _discoveryPollInterval = setInterval(checkStatus, 1500);
  }

  /**
   * Update the Discovery Job Step progress UI
   */
  function updateProgressUI(job) {
    const stepsList = document.getElementById('discovery-steps-list');
    const statusBadge = document.getElementById('discovery-job-status-badge');
    const progressTitle = document.getElementById('discovery-progress-title');

    const jobStatus = (job.status || 'running').toLowerCase();

    if (statusBadge) {
      statusBadge.innerHTML = Components.renderStatusBadge(jobStatus);
    }

    if (progressTitle) {
      if (['completed', 'succeeded'].includes(jobStatus)) {
        progressTitle.textContent = 'Infrastructure Discovery Complete';
      } else if (jobStatus === 'failed') {
        progressTitle.textContent = 'Infrastructure Discovery Completed with Warnings';
      } else if (jobStatus === 'pending') {
        // The trigger endpoint returns 202 and the job runner picks the job up
        // on its next poll, so a brief queued state is expected and normal.
        progressTitle.textContent = 'Infrastructure Discovery Queued...';
      } else {
        progressTitle.textContent = 'Infrastructure Discovery Pipeline Running...';
      }
    }

    if (!stepsList || !job.steps || job.steps.length === 0) return;

    let html = '';
    job.steps.forEach((step, idx) => {
      const stepStatus = (step.status || 'pending').toLowerCase();
      const friendlyNames = {
        enumerate_ec2: 'Enumerate EC2 Host Machines',
        check_ssm: 'Check SSM Agent Online Status',
        enumerate_albs: 'Enumerate Application Load Balancers & Target Groups',
        enumerate_rds: 'Enumerate RDS Database Instances',
        reconcile: 'Reconcile Infrastructure & Traffic Paths',
      };

      const displayName =
        friendlyNames[step.step_name] ||
        step.step_name.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());

      html += `
        <div class="step-item ${stepStatus}">
          <div class="step-number">${idx + 1}</div>
          <div style="flex: 1;">
            <div style="font-weight: 600; font-size: 13px;">${escapeHtml(displayName)}</div>
            ${step.log_output ? `<div class="font-mono text-muted" style="font-size: 11px; margin-top: 2px;">${escapeHtml(step.log_output)}</div>` : ''}
          </div>
          <div>${Components.renderStatusBadge(step.status)}</div>
        </div>
      `;
    });

    stepsList.innerHTML = html;
  }

  /**
   * Reset Discovery Button to default state
   */
  function resetDiscoveryButton() {
    const discoveryBtn = document.getElementById('btn-run-discovery');
    const btnIcon = document.getElementById('discovery-btn-icon');
    const btnText = document.getElementById('discovery-btn-text');

    if (discoveryBtn) discoveryBtn.disabled = false;
    if (btnIcon) btnIcon.textContent = '🔄';
    if (btnText) btnText.textContent = 'Run Infrastructure Discovery';
  }

  /**
   * Initialize the Instances Page Controller and event handlers
   */
  function initInstancesPage() {
    // Clear any previous interval
    if (_discoveryPollInterval) {
      clearInterval(_discoveryPollInterval);
      _discoveryPollInterval = null;
    }

    // Discovery button
    const discoveryBtn = document.getElementById('btn-run-discovery');
    if (discoveryBtn) {
      discoveryBtn.onclick = triggerDiscovery;
    }

    // Refresh button
    const refreshBtn = document.getElementById('btn-refresh-instances');
    if (refreshBtn) {
      refreshBtn.onclick = () => {
        window.showToast('Refreshing instance inventory...', 'info', 2000);
        loadInstancesData();
      };
    }

    // Filter controls
    const searchInput = document.getElementById('filter-search');
    const roleSelect = document.getElementById('filter-role');
    const placementSelect = document.getElementById('filter-placement');
    const stateSelect = document.getElementById('filter-state');
    const ssmSelect = document.getElementById('filter-ssm');
    const resetBtn = document.getElementById('btn-reset-filters');

    if (searchInput) searchInput.oninput = renderInstancesTable;
    if (roleSelect) roleSelect.onchange = renderInstancesTable;
    if (placementSelect) placementSelect.onchange = renderInstancesTable;
    if (stateSelect) stateSelect.onchange = renderInstancesTable;
    if (ssmSelect) ssmSelect.onchange = renderInstancesTable;

    if (resetBtn) {
      resetBtn.onclick = () => {
        if (searchInput) searchInput.value = '';
        if (roleSelect) roleSelect.value = '';
        if (placementSelect) placementSelect.value = '';
        if (stateSelect) stateSelect.value = '';
        if (ssmSelect) ssmSelect.value = '';
        renderInstancesTable();
      };
    }

    // Load initial instance data
    loadInstancesData();
  }

  // Export to global window
  window.initInstancesPage = initInstancesPage;
  window.loadInstancesData = loadInstancesData;
  window.renderInstancesTable = renderInstancesTable;
  window.openConfirmModal = openConfirmModal;
})(window);
