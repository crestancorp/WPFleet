#!/usr/bin/env bash
# WPFleet Runtime Model Discovery Script
# Version: 1.0.0
# Description: Detects whether EC2 instance uses hardened (PHP-FPM per site) or legacy model.
# PRD §9.2 / §10: Safe, read-only script.
set -euo pipefail

CHECK_FPM="${CHECK_FPM:-true}"

echo "=== WPFLEET RUNTIME MODEL DISCOVERY ==="
echo "CHECK_FPM: $CHECK_FPM"

FPM_POOLS=0
if [ "$CHECK_FPM" = "true" ]; then
    if [ -d /etc/php ]; then
        FPM_POOLS=$(find /etc/php -path "*/fpm/pool.d/*.conf" 2>/dev/null | wc -l || echo 0)
    fi
fi

APACHE_MPM="unknown"
if command -v apache2ctl >/dev/null 2>&1; then
    APACHE_MPM=$(apache2ctl -M 2>/dev/null | grep mpm || echo "unknown")
elif command -v httpd >/dev/null 2>&1; then
    APACHE_MPM=$(httpd -M 2>/dev/null | grep mpm || echo "unknown")
fi

echo "FPM_POOL_COUNT: $FPM_POOLS"
echo "APACHE_MPM: $APACHE_MPM"
echo "=== DISCOVERY COMPLETE ==="
