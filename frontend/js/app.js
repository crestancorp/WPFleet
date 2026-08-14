/**
 * WPFleet Core Application & Client-Side Hash Router
 * Handles routing, page rendering, polling lifecycle, and in-memory auth state.
 */

(function (window) {
  'use strict';

  // Active polling timers registry
  const _pollers = new Map();

  // App State
  const AppState = {
    currentRoute: '',
    workspace: null,
    theme: localStorage.getItem('wpfleet_theme') || 'light',
  };

  /**
   * Toast notification system
   */
  window.showToast = function (message, type = 'info', duration = 4000) {
    const container = document.getElementById('toast-container');
    if (!container) return;

    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    
    let icon = 'ℹ️';
    if (type === 'success') icon = '✅';
    if (type === 'error') icon = '❌';
    if (type === 'warning') icon = '⚠️';

    toast.innerHTML = `
      <div style="display: flex; align-items: center; gap: 0.5rem;">
        <span>${icon}</span>
        <span>${Components.escapeHtml(message)}</span>
      </div>
      <button type="button" class="modal-close" style="font-size: 14px;">✕</button>
    `;

    toast.querySelector('button').onclick = () => toast.remove();

    container.appendChild(toast);

    if (duration > 0) {
      setTimeout(() => {
        if (toast.parentElement) toast.remove();
      }, duration);
    }
  };

  /**
   * Polling Utilities
   */
  window.startPolling = function (id, fn, intervalMs = 5000) {
    window.stopPolling(id);
    // Execute immediately
    try {
      fn();
    } catch (e) {
      console.error(`Error in poller [${id}]:`, e);
    }
    const timer = setInterval(() => {
      try {
        fn();
      } catch (e) {
        console.error(`Error in poller [${id}]:`, e);
      }
    }, intervalMs);
    _pollers.set(id, timer);
  };

  window.stopPolling = function (id) {
    if (_pollers.has(id)) {
      clearInterval(_pollers.get(id));
      _pollers.delete(id);
    }
  };

  window.stopAllPolling = function () {
    _pollers.forEach((timer) => clearInterval(timer));
    _pollers.clear();
  };

  /**
   * Route Definition & Controllers
   */
  const routes = {
    '#/': {
      title: 'Dashboard Overview',
      breadcrumbs: ['WPFleet', 'Overview', 'Dashboard'],
      render: () => {
        if (typeof window.renderDashboardPage === 'function') {
          return window.renderDashboardPage();
        }
        return renderDashboardPage();
      },
      init: () => {
        if (typeof window.initDashboardPage === 'function') {
          window.initDashboardPage();
        }
      },
    },
    '#/dashboard': {
      title: 'Dashboard Overview',
      breadcrumbs: ['WPFleet', 'Overview', 'Dashboard'],
      render: () => {
        if (typeof window.renderDashboardPage === 'function') {
          return window.renderDashboardPage();
        }
        return renderDashboardPage();
      },
      init: () => {
        if (typeof window.initDashboardPage === 'function') {
          window.initDashboardPage();
        }
      },
    },
    '#/login': {
      title: 'Sign In',
      breadcrumbs: ['WPFleet', 'Auth', 'Login'],
      template: '/pages/login.html',
      init: initLoginPage,
      public: true,
    },
    '#/setup': {
      title: 'Workspace Setup',
      breadcrumbs: ['WPFleet', 'Configuration', 'Setup'],
      template: '/pages/setup.html',
      init: initSetupPage,
    },
    '#/instances': {
      title: 'EC2 & SSM Host Inventory',
      breadcrumbs: ['WPFleet', 'Fleet & Infrastructure', 'EC2 Instances'],
      template: '/pages/instances.html',
      init: () => {
        if (typeof window.initInstancesPage === 'function') {
          window.initInstancesPage();
        }
      },
    },
    '#/sites': {
      title: 'WordPress Sites Inventory',
      breadcrumbs: ['WPFleet', 'Fleet', 'WordPress Sites'],
      render: () => renderPlaceholderPage('WordPress Sites', 'Discovered WordPress installations, domain mappings, runtime models, and site status.'),
    },
    '#/topology': {
      title: 'Traffic Topology & Drift',
      breadcrumbs: ['WPFleet', 'Operations', 'Topology & Drift'],
      render: () => renderPlaceholderPage('Traffic Topology & Drift Detection', 'End-to-end traffic path mapping (DNS → ALB → EC2 → DocRoot → RDS) and environment drift analysis.'),
    },
    '#/scans': {
      title: 'Malware & Integrity Scans',
      breadcrumbs: ['WPFleet', 'Security', 'Scans'],
      render: () => renderPlaceholderPage('Malware & Integrity Scans', 'Checksum scans, suspicious PHP detection, plugin integrity verification, and file permissions.'),
    },
    '#/backups': {
      title: 'Backups & Snapshots',
      breadcrumbs: ['WPFleet', 'Operations', 'Backups'],
      render: () => renderPlaceholderPage('Backups & Snapshots', 'Standalone site and database snapshots stored securely in AWS S3.'),
    },
    '#/promotions': {
      title: 'Dev → Prod Promotions',
      breadcrumbs: ['WPFleet', 'Deployments', 'Promotions'],
      render: () => renderPlaceholderPage('Dev → Prod Promotions', 'Immutable promotion plans, dry-run simulations, and state machine orchestration.'),
    },
    '#/jobs': {
      title: 'Job Queue & History',
      breadcrumbs: ['WPFleet', 'System', 'Jobs'],
      render: () => renderPlaceholderPage('Job Queue & History', 'Execution history for discovery, promotion, backup, and scan tasks.'),
    },
    '#/audit': {
      title: 'Audit Trail',
      breadcrumbs: ['WPFleet', 'System', 'Audit Log'],
      render: () => renderPlaceholderPage('Audit Trail', 'Append-only audit log of all administrative and operational activities.'),
    },
  };

  /**
   * Router Navigation Engine
   */
  async function router() {
    window.stopAllPolling();

    let hash = window.location.hash || '#/';
    if (!routes[hash]) {
      // Fallback for unmapped routes
      hash = '#/';
    }

    AppState.currentRoute = hash;
    const route = routes[hash];

    // Update active nav links in sidebar
    document.querySelectorAll('.nav-link').forEach((link) => {
      if (link.getAttribute('href') === hash || (hash === '#/dashboard' && link.getAttribute('href') === '#/')) {
        link.classList.add('active');
      } else {
        link.classList.remove('active');
      }
    });

    // Update Topbar header titles & breadcrumbs
    const titleElem = document.getElementById('header-page-title');
    const breadcrumbsElem = document.getElementById('header-breadcrumbs');
    if (titleElem) titleElem.textContent = route.title;
    if (breadcrumbsElem && route.breadcrumbs) {
      breadcrumbsElem.innerHTML = route.breadcrumbs.map((b, i) => {
        return i === route.breadcrumbs.length - 1
          ? `<strong>${Components.escapeHtml(b)}</strong>`
          : `<span>${Components.escapeHtml(b)}</span> <span>/</span>`;
      }).join(' ');
    }

    const contentElem = document.getElementById('app-content');
    if (!contentElem) return;

    // Load template or call render function
    if (route.template) {
      try {
        const res = await fetch(route.template);
        if (!res.ok) throw new Error(`Failed to load page template: ${res.statusText}`);
        const html = await res.text();
        contentElem.innerHTML = html;
        if (typeof route.init === 'function') {
          route.init();
        }
      } catch (err) {
        contentElem.innerHTML = Components.renderAlert(`Error loading page: ${err.message}`, 'danger');
      }
    } else if (typeof route.render === 'function') {
      const html = await route.render();
      contentElem.innerHTML = html || '';
      if (typeof route.init === 'function') {
        route.init();
      }
    }
  }

  /**
   * Dashboard View
   */
  async function renderDashboardPage() {
    return `
      <div class="content-inner">
        <div style="display: flex; align-items: center; justify-content: space-between;">
          <div>
            <h2 style="font-size: 1.35rem; font-weight: 700; color: var(--text-primary);">Fleet Operations Dashboard</h2>
            <div style="font-size: 13px; color: var(--text-secondary);">
              Operational health, AWS discovery status, and WordPress fleet inventory.
            </div>
          </div>
          <div style="display: flex; gap: 0.5rem;">
            <a href="#/setup" class="btn btn-outline">⚙️ Workspace Settings</a>
            <button type="button" class="btn btn-primary" onclick="showToast('Discovery runner available in Sprint 1 Week 2', 'info')">
              🔄 Run AWS Discovery
            </button>
          </div>
        </div>

        <div class="stats-grid">
          ${Components.renderCard({
            title: 'Discovered EC2 Instances',
            value: '5',
            subtext: '3 Dedicated · 2 Shared Hosts',
            icon: '🖥️',
          })}
          ${Components.renderCard({
            title: 'SSM Agent Connectivity',
            value: '100%',
            subtext: '5 of 5 instances online',
            icon: '⚡',
            badge: { status: 'online', label: 'Online' },
          })}
          ${Components.renderCard({
            title: 'Managed WordPress Sites',
            value: '65',
            subtext: '0 Dev / Prod Drift Detected',
            icon: '🌐',
            badge: { status: 'healthy', label: 'Healthy' },
          })}
          ${Components.renderCard({
            title: 'Audit & Job Queue',
            value: 'Active',
            subtext: 'Append-only SQLite engine',
            icon: '🛡️',
          })}
        </div>

        <div style="display: grid; grid-template-columns: 2fr 1fr; gap: 1.25rem;">
          <div class="card">
            <div class="card-header">
              <div class="card-title">Quick Actions & Workflows</div>
              <span class="badge badge-info">Phase 1 Foundation</span>
            </div>
            <div class="card-body" style="display: flex; flex-direction: column; gap: 0.75rem;">
              <p style="font-size: 13px; color: var(--text-secondary);">
                Welcome to WPFleet. Use the sidebar navigation to configure AWS workspace credentials, review discovered EC2 instances, manage WordPress sites, run integrity scans, or trigger promotions.
              </p>
              <div style="display: flex; gap: 0.5rem; flex-wrap: wrap; margin-top: 0.5rem;">
                <a href="#/setup" class="btn btn-secondary btn-sm">Configure Workspace</a>
                <a href="#/instances" class="btn btn-secondary btn-sm">View Instances</a>
                <a href="#/sites" class="btn btn-secondary btn-sm">View WordPress Sites</a>
                <a href="#/jobs" class="btn btn-secondary btn-sm">View Job Engine</a>
              </div>
            </div>
          </div>

          <div class="card">
            <div class="card-header">
              <div class="card-title">System Status</div>
              <span class="badge badge-success"><span class="badge-dot"></span>Ready</span>
            </div>
            <div class="card-body" style="display: flex; flex-direction: column; gap: 0.6rem; font-size: 12.5px;">
              <div style="display: flex; justify-content: space-between;">
                <span class="text-secondary">Backend API:</span>
                <span class="font-mono" style="color: var(--status-success-dot);">FastAPI 0.1.0</span>
              </div>
              <div style="display: flex; justify-content: space-between;">
                <span class="text-secondary">Database:</span>
                <span class="font-mono">SQLite (WAL Mode)</span>
              </div>
              <div style="display: flex; justify-content: space-between;">
                <span class="text-secondary">Auth Session:</span>
                <span class="font-mono">In-Memory JWT</span>
              </div>
              <div style="display: flex; justify-content: space-between;">
                <span class="text-secondary">AWS Region:</span>
                <span class="font-mono">us-west-2</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  /**
   * Generic placeholder for routes under construction
   */
  function renderPlaceholderPage(title, description) {
    return `
      <div class="content-inner">
        <div style="margin-bottom: 1rem;">
          <h2 style="font-size: 1.35rem; font-weight: 700; color: var(--text-primary);">${Components.escapeHtml(title)}</h2>
          <div style="font-size: 13px; color: var(--text-secondary);">${Components.escapeHtml(description)}</div>
        </div>
        ${Components.renderEmptyState({
          icon: '🚀',
          title: `${title} Module`,
          description: description,
          actionHtml: '<a href="#/" class="btn btn-primary">Return to Dashboard</a>',
        })}
      </div>
    `;
  }

  /**
   * Login Page Controller
   */
  function initLoginPage() {
    const form = document.getElementById('login-form');
    const alertBox = document.getElementById('login-alert');
    const toggleMfa = document.getElementById('toggle-mfa-field');
    const mfaGroup = document.getElementById('mfa-group');
    const submitBtn = document.getElementById('login-submit-btn');
    const btnText = document.getElementById('login-btn-text');
    const btnSpinner = document.getElementById('login-btn-spinner');

    if (toggleMfa && mfaGroup) {
      toggleMfa.onchange = () => {
        mfaGroup.style.display = toggleMfa.checked ? 'block' : 'none';
      };
    }

    if (!form) return;

    form.onsubmit = async (e) => {
      e.preventDefault();
      alertBox.style.display = 'none';

      const username = document.getElementById('login-username').value.trim();
      const password = document.getElementById('login-password').value;
      const mfaCode = document.getElementById('login-mfa') ? document.getElementById('login-mfa').value.trim() : '';

      submitBtn.disabled = true;
      btnText.style.display = 'none';
      btnSpinner.style.display = 'inline-block';

      try {
        // Attempt login via Auth API
        const payload = { username, password };
        if (mfaCode) payload.mfa_code = mfaCode;

        const response = await api.post('/api/v1/auth/login', payload);

        // Check if MFA challenge was returned
        if (response && response.mfa_required) {
          if (mfaGroup) {
            mfaGroup.style.display = 'block';
            if (toggleMfa) toggleMfa.checked = true;
            document.getElementById('login-mfa').focus();
          }
          alertBox.innerHTML = Components.renderAlert('MFA verification code required. Please enter your 6-digit code.', 'warning');
          alertBox.style.display = 'block';
          return;
        }

        // Successfully received JWT token
        if (response && (response.access_token || response.token)) {
          const token = response.access_token || response.token;
          const user = response.user || { username, role: 'admin' };
          api.setAuth(token, user);

          window.showToast(`Welcome back, ${username}!`, 'success');
          window.location.hash = '#/';
        } else {
          // If no token in response body
          window.showToast('Login response received.', 'info');
          window.location.hash = '#/';
        }
      } catch (err) {
        alertBox.innerHTML = Components.renderAlert(err.message || 'Authentication failed. Please check credentials.', 'danger');
        alertBox.style.display = 'block';
      } finally {
        submitBtn.disabled = false;
        btnText.style.display = 'inline';
        btnSpinner.style.display = 'none';
      }
    };
  }

  /**
   * Workspace Setup Page Controller
   */
  function initSetupPage() {
    const form = document.getElementById('workspace-setup-form');
    const alertBox = document.getElementById('setup-alert-container');
    const testBtn = document.getElementById('btn-test-connectivity');
    const resultsContainer = document.getElementById('connectivity-results-container');
    const resultsBody = document.getElementById('connectivity-results-body');
    const statusBadge = document.getElementById('connectivity-status-badge');

    // Load existing workspace config if available
    (async function loadConfig() {
      try {
        const config = await api.get('/api/v1/workspace');
        if (config) {
          if (config.aws_account_id) document.getElementById('setup-aws-account-id').value = config.aws_account_id;
          if (config.aws_region) document.getElementById('setup-aws-region').value = config.aws_region;
          if (config.account_alias) document.getElementById('setup-account-alias').value = config.account_alias;
          if (config.dev_alb_arn) document.getElementById('setup-dev-alb-arn').value = config.dev_alb_arn;
          if (config.prod_alb_arn) document.getElementById('setup-prod-alb-arn').value = config.prod_alb_arn;
          if (config.backup_s3_bucket) document.getElementById('setup-backup-s3-bucket').value = config.backup_s3_bucket;
        }
      } catch (err) {
        // Workspace may not be initialized yet
      }
    })();

    // Handle form submit
    if (form) {
      form.onsubmit = async (e) => {
        e.preventDefault();
        const payload = {
          aws_account_id: document.getElementById('setup-aws-account-id').value.trim(),
          aws_region: document.getElementById('setup-aws-region').value,
          account_alias: document.getElementById('setup-account-alias').value.trim() || null,
          dev_alb_arn: document.getElementById('setup-dev-alb-arn').value.trim() || null,
          prod_alb_arn: document.getElementById('setup-prod-alb-arn').value.trim() || null,
          backup_s3_bucket: document.getElementById('setup-backup-s3-bucket').value.trim() || null,
        };

        try {
          await api.put('/api/v1/workspace', payload);
          window.showToast('Workspace configuration saved successfully.', 'success');
          updateWorkspaceInfo(payload);
        } catch (err) {
          if (alertBox) {
            alertBox.innerHTML = Components.renderAlert(`Failed to save configuration: ${err.message}`, 'danger');
          }
        }
      };
    }

    // Handle connectivity test button
    if (testBtn) {
      testBtn.onclick = async () => {
        testBtn.disabled = true;
        try {
          const res = await api.get('/api/v1/workspace/connectivity');
          resultsContainer.style.display = 'block';
          statusBadge.innerHTML = Components.renderStatusBadge(res.connected ? 'online' : 'failed');
          resultsBody.innerHTML = `
            <div style="display: flex; flex-direction: column; gap: 0.5rem; font-size: 13px;">
              <div><strong>Status:</strong> ${res.message || (res.connected ? 'Connected to AWS' : 'Connection failed')}</div>
              <div><strong>Account ID:</strong> <span class="font-mono">${res.account_id || 'N/A'}</span></div>
              <div><strong>Region:</strong> <span class="font-mono">${res.region || 'us-west-2'}</span></div>
            </div>
          `;
          window.showToast('AWS connectivity check complete.', 'info');
        } catch (err) {
          resultsContainer.style.display = 'block';
          statusBadge.innerHTML = Components.renderStatusBadge('failed');
          resultsBody.innerHTML = Components.renderAlert(`AWS check error: ${err.message}`, 'danger');
        } finally {
          testBtn.disabled = false;
        }
      };
    }
  }

  /**
   * Update workspace info in sidebar badge
   */
  function updateWorkspaceInfo(ws) {
    const badge = document.getElementById('workspace-info-badge');
    if (!badge) return;
    if (ws && ws.aws_region) {
      badge.textContent = `${ws.aws_region} · ${ws.aws_account_id ? ws.aws_account_id.slice(-4) : 'local'}`;
    }
  }

  /**
   * Update User Badge on Auth State Change
   */
  function updateUserState(auth) {
    const userBadgeElem = document.getElementById('header-user-badge');
    const authActionBtn = document.getElementById('btn-auth-action');

    if (auth.isAuthenticated) {
      const username = (auth.user && auth.user.username) || 'Operator';
      if (userBadgeElem) {
        userBadgeElem.innerHTML = `
          <div class="user-badge">
            <div class="user-avatar">${username.charAt(0).toUpperCase()}</div>
            <span>${Components.escapeHtml(username)}</span>
          </div>
        `;
      }
      if (authActionBtn) {
        authActionBtn.textContent = 'Sign Out';
        authActionBtn.onclick = () => {
          api.clearAuth();
          window.showToast('Signed out successfully.', 'info');
          window.location.hash = '#/login';
        };
      }
    } else {
      if (userBadgeElem) {
        userBadgeElem.innerHTML = `
          <span class="badge badge-neutral"><span class="badge-dot"></span>Guest</span>
        `;
      }
      if (authActionBtn) {
        authActionBtn.textContent = 'Sign In';
        authActionBtn.onclick = () => {
          window.location.hash = '#/login';
        };
      }
    }
  }

  /**
   * Theme Manager
   */
  function initTheme() {
    document.documentElement.setAttribute('data-theme', AppState.theme);
    const themeBtn = document.getElementById('theme-toggle-btn');
    if (themeBtn) {
      themeBtn.textContent = AppState.theme === 'dark' ? '☀️ Light' : '🌙 Dark';
      themeBtn.onclick = () => {
        AppState.theme = AppState.theme === 'dark' ? 'light' : 'dark';
        document.documentElement.setAttribute('data-theme', AppState.theme);
        localStorage.setItem('wpfleet_theme', AppState.theme);
        themeBtn.textContent = AppState.theme === 'dark' ? '☀️ Light' : '🌙 Dark';
      };
    }
  }

  /**
   * App Initialization
   */
  function init() {
    initTheme();
    api.onAuthChange(updateUserState);
    updateUserState({ isAuthenticated: api.isAuthenticated(), user: api.getUser() });

    // Handle Mobile sidebar toggle
    const toggleBtn = document.getElementById('sidebar-toggle-btn');
    const sidebar = document.getElementById('sidebar');
    if (toggleBtn && sidebar) {
      toggleBtn.onclick = () => {
        sidebar.classList.toggle('open');
      };
    }

    // Hash router listener
    window.addEventListener('hashchange', router);
    router();
  }

  window.AppState = AppState;
  document.addEventListener('DOMContentLoaded', init);
})(window);
