/**
 * WPFleet Overview Dashboard Controller
 * Fetches and renders overview metric cards: Total EC2 Instances, Online SSM Agents,
 * Total ALBs, Total RDS Databases, and Recent Discovery Jobs.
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

  /**
   * Format relative timestamp (e.g. "5 mins ago")
   */
  function formatRelativeTime(isoString) {
    if (!isoString) return 'Never';
    try {
      const date = new Date(isoString);
      const now = new Date();
      const diffSecs = Math.floor((now - date) / 1000);

      if (diffSecs < 60) return `${Math.max(0, diffSecs)}s ago`;
      if (diffSecs < 3600) return `${Math.floor(diffSecs / 60)}m ago`;
      if (diffSecs < 86400) return `${Math.floor(diffSecs / 3600)}h ago`;
      return date.toLocaleDateString();
    } catch (e) {
      return isoString;
    }
  }

  /**
   * Render the HTML skeleton for the Dashboard page
   */
  function renderDashboardPage() {
    return `
      <div class="content-inner">
        <!-- Dashboard Top Header -->
        <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 1.25rem; flex-wrap: wrap; gap: 0.75rem;">
          <div>
            <h2 style="font-size: 1.35rem; font-weight: 700; color: var(--text-primary);">Fleet Operations Dashboard</h2>
            <div style="font-size: 13px; color: var(--text-secondary);">
              Operational health, AWS discovery status, and WordPress infrastructure inventory.
            </div>
          </div>
          <div style="display: flex; gap: 0.5rem;">
            <a href="#/setup" class="btn btn-outline">⚙️ Workspace Settings</a>
            <a href="#/instances" class="btn btn-primary">
              🖥️ Manage EC2 Fleet
            </a>
          </div>
        </div>

        <!-- Metric Stat Cards Grid -->
        <div class="stats-grid" id="dashboard-stats-grid">
          <!-- Card 1: Total EC2 Instances -->
          <div class="stat-card" id="card-ec2-instances">
            <div class="stat-header">
              <span>Total EC2 Instances</span>
              <div class="stat-icon">🖥️</div>
            </div>
            <div class="stat-value" id="dashboard-stat-ec2-val">—</div>
            <div class="stat-footer" id="dashboard-stat-ec2-sub">Loading fleet...</div>
          </div>

          <!-- Card 2: Online SSM Agents -->
          <div class="stat-card" id="card-online-ssm">
            <div class="stat-header">
              <span>Online SSM Agents</span>
              <span class="badge badge-neutral" id="dashboard-stat-ssm-badge"><span class="badge-dot"></span>—</span>
            </div>
            <div class="stat-value" id="dashboard-stat-ssm-val">—</div>
            <div class="stat-footer" id="dashboard-stat-ssm-sub">SSM Connectivity</div>
          </div>

          <!-- Card 3: Total ALBs -->
          <div class="stat-card" id="card-total-albs">
            <div class="stat-header">
              <span>Total ALBs</span>
              <div class="stat-icon">⚖️</div>
            </div>
            <div class="stat-value" id="dashboard-stat-albs-val">—</div>
            <div class="stat-footer" id="dashboard-stat-albs-sub">Application Load Balancers</div>
          </div>

          <!-- Card 4: Total RDS Databases -->
          <div class="stat-card" id="card-total-rds">
            <div class="stat-header">
              <span>Total RDS Databases</span>
              <div class="stat-icon">🗄️</div>
            </div>
            <div class="stat-value" id="dashboard-stat-rds-val">—</div>
            <div class="stat-footer" id="dashboard-stat-rds-sub">MySQL Aurora / RDS</div>
          </div>
        </div>

        <!-- Main Dashboard Content Grid -->
        <div style="display: grid; grid-template-columns: 2fr 1fr; gap: 1.25rem; margin-top: 1.25rem;">
          <!-- Left Column: Quick Actions & Recent Discovery -->
          <div style="display: flex; flex-direction: column; gap: 1.25rem;">
            <!-- Recent Discovery Jobs Card -->
            <div class="card" id="card-recent-discovery-jobs">
              <div class="card-header">
                <div class="card-title">
                  <span>Recent Discovery Jobs</span>
                </div>
                <a href="#/jobs" class="btn btn-outline btn-sm">View Job Queue →</a>
              </div>
              <div class="card-body" style="padding: 0;" id="dashboard-discovery-jobs-container">
                <div style="padding: 1.5rem; text-align: center; color: var(--text-secondary); font-size: 13px;">
                  Loading recent discovery runs...
                </div>
              </div>
            </div>

            <!-- Quick Actions & Navigation Card -->
            <div class="card">
              <div class="card-header">
                <div class="card-title">Quick Actions & Fleet Navigation</div>
                <span class="badge badge-info">WPFleet Operations</span>
              </div>
              <div class="card-body" style="display: flex; flex-direction: column; gap: 0.75rem;">
                <p style="font-size: 13px; color: var(--text-secondary); margin: 0;">
                  Manage discovered EC2 hosts, run read-only AWS inventory synchronization, or adjust workspace credentials.
                </p>
                <div style="display: flex; gap: 0.5rem; flex-wrap: wrap; margin-top: 0.25rem;">
                  <a href="#/instances" class="btn btn-primary btn-sm">🖥️ View EC2 Instances</a>
                  <a href="#/setup" class="btn btn-secondary btn-sm">⚙️ Workspace Settings</a>
                  <a href="#/sites" class="btn btn-secondary btn-sm">🌐 WordPress Sites</a>
                  <a href="#/topology" class="btn btn-secondary btn-sm">🗺️ Traffic Topology</a>
                  <a href="#/audit" class="btn btn-secondary btn-sm">🛡️ Audit Log</a>
                </div>
              </div>
            </div>
          </div>

          <!-- Right Column: System & Environment Status -->
          <div style="display: flex; flex-direction: column; gap: 1.25rem;">
            <div class="card">
              <div class="card-header">
                <div class="card-title">Environment Health</div>
                <span class="badge badge-success"><span class="badge-dot"></span>Healthy</span>
              </div>
              <div class="card-body" style="display: flex; flex-direction: column; gap: 0.65rem; font-size: 12.5px;">
                <div style="display: flex; justify-content: space-between; align-items: center;">
                  <span class="text-secondary">Backend API:</span>
                  <span class="font-mono" style="color: var(--status-success-dot); font-weight: 600;">FastAPI 0.1.0</span>
                </div>
                <div style="display: flex; justify-content: space-between; align-items: center;">
                  <span class="text-secondary">Database:</span>
                  <span class="font-mono">SQLite (WAL Mode)</span>
                </div>
                <div style="display: flex; justify-content: space-between; align-items: center;">
                  <span class="text-secondary">Audit Trail:</span>
                  <span class="badge badge-success" style="font-size: 11px;">Append-Only</span>
                </div>
                <div style="display: flex; justify-content: space-between; align-items: center;">
                  <span class="text-secondary">AWS Credentials:</span>
                  <span class="font-mono" id="dashboard-aws-region-label">us-west-2</span>
                </div>
                <div style="display: flex; justify-content: space-between; align-items: center;">
                  <span class="text-secondary">Last Discovery:</span>
                  <span class="font-mono text-muted" id="dashboard-last-discovery-time">Never</span>
                </div>
              </div>
            </div>

            <!-- AWS Discovery Quick Trigger Card -->
            <div class="card" style="border-left: 3px solid var(--primary-500);">
              <div class="card-header">
                <div class="card-title" style="font-size: 13px;">Infrastructure Discovery</div>
              </div>
              <div class="card-body" style="font-size: 12.5px; color: var(--text-secondary);">
                <p style="margin: 0 0 0.75rem 0;">
                  Discover EC2 instances, SSM agent status, ALBs, and RDS databases in the configured AWS region.
                </p>
                <a href="#/instances" class="btn btn-primary btn-sm" style="width: 100%; justify-content: center;">
                  <span>Open Discovery Console →</span>
                </a>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  /**
   * Initialize Dashboard Data and async metrics loading
   */
  async function initDashboardPage() {
    // 1. Fetch EC2 Fleet Stats & Instances
    try {
      const instances = await window.api.get('/api/instances');
      const instancesList = Array.isArray(instances) ? instances : [];

      const total = instancesList.length;
      const onlineSSM = instancesList.filter(
        (i) => (i.ssm_status || '').toLowerCase() === 'online'
      ).length;
      const sharedCount = instancesList.filter(
        (i) => (i.placement_type || '').toLowerCase() === 'shared'
      ).length;
      const dedicatedCount = instancesList.filter(
        (i) => (i.placement_type || '').toLowerCase() === 'dedicated'
      ).length;

      const ec2Val = document.getElementById('dashboard-stat-ec2-val');
      const ec2Sub = document.getElementById('dashboard-stat-ec2-sub');
      const ssmVal = document.getElementById('dashboard-stat-ssm-val');
      const ssmBadge = document.getElementById('dashboard-stat-ssm-badge');
      const ssmSub = document.getElementById('dashboard-stat-ssm-sub');

      if (ec2Val) ec2Val.textContent = total;
      if (ec2Sub) {
        ec2Sub.textContent =
          total > 0
            ? `${dedicatedCount} Dedicated · ${sharedCount} Shared`
            : 'No hosts discovered';
      }
      if (ssmVal) {
        ssmVal.textContent = total > 0 ? `${Math.round((onlineSSM / total) * 100)}%` : '0%';
      }
      if (ssmBadge) {
        if (total === 0) {
          ssmBadge.className = 'badge badge-neutral';
          ssmBadge.innerHTML = '<span class="badge-dot"></span>0 Hosts';
        } else if (onlineSSM === total) {
          ssmBadge.className = 'badge badge-success';
          ssmBadge.innerHTML = '<span class="badge-dot"></span>Online';
        } else {
          ssmBadge.className = 'badge badge-warning';
          ssmBadge.innerHTML = `<span class="badge-dot"></span>${onlineSSM}/${total}`;
        }
      }
      if (ssmSub) {
        ssmSub.textContent = `${onlineSSM} of ${total} instances online`;
      }
    } catch (err) {
      console.warn('Error loading EC2 stats on dashboard:', err);
      const ec2Val = document.getElementById('dashboard-stat-ec2-val');
      if (ec2Val) ec2Val.textContent = '0';
    }

    // 2. Fetch Discovery Jobs & Infrastructure Status (ALBs, RDS, Recent Jobs)
    try {
      const jobs = await window.api.get('/api/discovery/infrastructure/jobs?limit=5');
      const jobsList = Array.isArray(jobs) ? jobs : [];

      renderRecentJobs(jobsList);

      // Estimate ALB and RDS counts from recent discovery steps or workspace status
      let albCount = 0;
      let rdsCount = 0;

      if (jobsList.length > 0) {
        const latestJob = jobsList[0];
        const lastDiscTime = document.getElementById('dashboard-last-discovery-time');
        if (lastDiscTime && latestJob.created_at) {
          lastDiscTime.textContent = formatRelativeTime(latestJob.created_at);
        }

        // Parse step output summaries if present
        if (latestJob.steps) {
          latestJob.steps.forEach((s) => {
            if (s.step_name === 'enumerate_albs' && s.log_output) {
              const match = s.log_output.match(/Discovered (\d+) ALB/);
              if (match) albCount = parseInt(match[1], 10);
            }
            if (s.step_name === 'enumerate_rds' && s.log_output) {
              const match = s.log_output.match(/Discovered (\d+) RDS/);
              if (match) rdsCount = parseInt(match[1], 10);
            }
          });
        }
      }

      const albVal = document.getElementById('dashboard-stat-albs-val');
      const albSub = document.getElementById('dashboard-stat-albs-sub');
      const rdsVal = document.getElementById('dashboard-stat-rds-val');
      const rdsSub = document.getElementById('dashboard-stat-rds-sub');

      if (albVal) albVal.textContent = albCount;
      if (albSub) albSub.textContent = albCount > 0 ? `${albCount} Discovered ALBs` : 'Application Load Balancers';
      if (rdsVal) rdsVal.textContent = rdsCount;
      if (rdsSub) rdsSub.textContent = rdsCount > 0 ? `${rdsCount} Discovered Databases` : 'MySQL Aurora / RDS';
    } catch (err) {
      console.warn('Error loading discovery jobs on dashboard:', err);
      renderRecentJobs([]);
      const albVal = document.getElementById('dashboard-stat-albs-val');
      const rdsVal = document.getElementById('dashboard-stat-rds-val');
      if (albVal) albVal.textContent = '0';
      if (rdsVal) rdsVal.textContent = '0';
    }
  }

  /**
   * Render Recent Discovery Jobs list
   */
  function renderRecentJobs(jobs) {
    const container = document.getElementById('dashboard-discovery-jobs-container');
    if (!container) return;

    if (!jobs || jobs.length === 0) {
      container.innerHTML = `
        <div style="padding: 1.5rem; text-align: center; color: var(--text-secondary); font-size: 13px;">
          No discovery jobs have run yet.
          <div style="margin-top: 0.5rem;">
            <a href="#/instances" class="btn btn-secondary btn-sm">Run First Discovery →</a>
          </div>
        </div>
      `;
      return;
    }

    let html = `
      <table class="data-table" style="font-size: 12.5px;">
        <thead>
          <tr>
            <th>Job ID</th>
            <th>Target</th>
            <th>Initiated By</th>
            <th>Status</th>
            <th>Executed</th>
          </tr>
        </thead>
        <tbody>
    `;

    jobs.forEach((job) => {
      const status = (job.status || 'unknown').toLowerCase();
      html += `
        <tr>
          <td class="font-mono">#${job.id}</td>
          <td>${escapeHtml(job.target_type || 'infrastructure')}</td>
          <td><span class="badge badge-neutral">${escapeHtml(job.initiated_by || 'system')}</span></td>
          <td>${Components.renderStatusBadge(status)}</td>
          <td class="text-muted">${formatRelativeTime(job.created_at || job.started_at)}</td>
        </tr>
      `;
    });

    html += `
        </tbody>
      </table>
    `;

    container.innerHTML = html;
  }

  // Export to global window
  window.renderDashboardPage = renderDashboardPage;
  window.initDashboardPage = initDashboardPage;
})(window);
