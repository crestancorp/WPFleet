#!/usr/bin/env bash
# WPFleet System Discovery Script
# Version: 1.0.0
# Description: Gathers system metadata, OS info, webserver and PHP runtime details.
# PRD §9.2: Versioned, allow-listed read-only script.
set -euo pipefail

TARGET_DIR="${TARGET_DIR:-/var/www}"
SCAN_DEPTH="${SCAN_DEPTH:-2}"

echo "=== WPFLEET SYSTEM DISCOVERY ==="
echo "HOSTNAME: $(hostname -f 2>/dev/null || hostname)"
echo "KERNEL: $(uname -r)"
echo "OS_RELEASE: $(grep PRETTY_NAME /etc/os-release 2>/dev/null | cut -d= -f2 | tr -d '\"' || echo 'Unknown')"
echo "UPTIME: $(uptime -p 2>/dev/null || uptime)"

echo "=== MEMORY & DISK ==="
free -m 2>/dev/null || true
df -h "$TARGET_DIR" 2>/dev/null || df -h /

echo "=== WEBSERVER STATUS ==="
if command -v apache2 >/dev/null 2>&1; then
    apache2 -v 2>/dev/null || true
elif command -v httpd >/dev/null 2>&1; then
    httpd -v 2>/dev/null || true
elif command -v nginx >/dev/null 2>&1; then
    nginx -v 2>&1 || true
fi

echo "=== PHP RUNTIME ==="
if command -v php >/dev/null 2>&1; then
    php -v | head -n 1
    php -m 2>/dev/null || true
fi

echo "=== DISCOVERY COMPLETE ==="
