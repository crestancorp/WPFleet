/**
 * WPFleet API Client & In-Memory Auth Store
 * Handles JWT storage in memory (not localStorage) and automatic Authorization headers.
 */

(function (window) {
  'use strict';

  // In-memory token and user store
  let _jwtToken = null;
  let _currentUser = null;
  const _authListeners = [];

  /**
   * Notify auth state change subscribers
   */
  function notifyAuthListeners() {
    _authListeners.forEach((fn) => {
      try {
        fn({
          isAuthenticated: Boolean(_jwtToken),
          user: _currentUser,
        });
      } catch (err) {
        console.error('Auth listener error:', err);
      }
    });
  }

  const api = {
    /**
     * Get stored JWT token
     */
    getToken() {
      return _jwtToken;
    },

    /**
     * Get stored user object
     */
    getUser() {
      return _currentUser;
    },

    /**
     * Set in-memory auth state
     */
    setAuth(token, user = null) {
      _jwtToken = token;
      _currentUser = user;
      notifyAuthListeners();
    },

    /**
     * Clear auth state (log out)
     */
    clearAuth() {
      _jwtToken = null;
      _currentUser = null;
      notifyAuthListeners();
    },

    /**
     * Check if user is authenticated
     */
    isAuthenticated() {
      return Boolean(_jwtToken);
    },

    /**
     * Register a callback for auth state changes
     */
    onAuthChange(callback) {
      if (typeof callback === 'function') {
        _authListeners.push(callback);
      }
    },

    /**
     * Core request wrapper
     */
    async request(endpoint, options = {}) {
      const {
        method = 'GET',
        body = null,
        headers = {},
        skipAuth = false,
        ...customConfig
      } = options;

      const requestHeaders = {
        'Accept': 'application/json',
        ...headers,
      };

      // Attach in-memory JWT token if available
      if (!skipAuth && _jwtToken) {
        requestHeaders['Authorization'] = `Bearer ${_jwtToken}`;
      }

      let requestBody = body;
      if (body && typeof body === 'object' && !(body instanceof FormData) && !(body instanceof Blob)) {
        requestHeaders['Content-Type'] = 'application/json';
        requestBody = JSON.stringify(body);
      }

      const config = {
        method,
        headers: requestHeaders,
        body: requestBody,
        ...customConfig,
      };

      let response;
      try {
        response = await fetch(endpoint, config);
      } catch (networkError) {
        const error = new Error(networkError.message || 'Network connection failed');
        error.status = 0;
        error.data = null;
        throw error;
      }

      // Handle 401 Unauthorized
      if (response.status === 401) {
        api.clearAuth();
        if (window.location.hash !== '#/login') {
          if (typeof window.showToast === 'function') {
            window.showToast('Session expired or unauthorized. Please sign in.', 'error');
          }
          window.location.hash = '#/login';
        }
      }

      // Parse response body
      let data = null;
      const contentType = response.headers.get('content-type');
      if (contentType && contentType.includes('application/json')) {
        try {
          data = await response.json();
        } catch (e) {
          data = null;
        }
      } else {
        data = await response.text();
      }

      if (!response.ok) {
        const message = (data && (data.detail || data.message || data.error)) || response.statusText || 'Request failed';
        const error = new Error(typeof message === 'string' ? message : JSON.stringify(message));
        error.status = response.status;
        error.statusText = response.statusText;
        error.data = data;
        throw error;
      }

      return data;
    },

    /**
     * HTTP GET wrapper
     */
    get(endpoint, options = {}) {
      return api.request(endpoint, { ...options, method: 'GET' });
    },

    /**
     * HTTP POST wrapper
     */
    post(endpoint, body = null, options = {}) {
      return api.request(endpoint, { ...options, method: 'POST', body });
    },

    /**
     * HTTP PUT wrapper
     */
    put(endpoint, body = null, options = {}) {
      return api.request(endpoint, { ...options, method: 'PUT', body });
    },

    /**
     * HTTP DELETE wrapper
     */
    delete(endpoint, options = {}) {
      return api.request(endpoint, { ...options, method: 'DELETE' });
    },

    /**
     * HTTP PATCH wrapper
     */
    patch(endpoint, body = null, options = {}) {
      return api.request(endpoint, { ...options, method: 'PATCH', body });
    },
  };

  window.api = api;
})(window);
