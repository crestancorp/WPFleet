#!/usr/bin/env bash
# WPFleet WordPress Discovery Script
# Version: 1.0.0
# Description: Scans for WordPress installations and extracts site metadata.
# PRD §9.2 / §10: Safe, read-only, outputs structured data. Redacts credentials.
set -euo pipefail

SEARCH_PATH="${SEARCH_PATH:-/var/www/html}"
MAX_DEPTH="${MAX_DEPTH:-4}"

echo "=== WPFLEET WORDPRESS DISCOVERY ==="
echo "SEARCH_PATH: $SEARCH_PATH"
echo "MAX_DEPTH: $MAX_DEPTH"

if [ ! -d "$SEARCH_PATH" ]; then
    echo "[]"
    exit 0
fi

# Find all wp-config.php files up to MAX_DEPTH
WP_CONFIGS=$(find "$SEARCH_PATH" -maxdepth "$MAX_DEPTH" -name "wp-config.php" 2>/dev/null || true)

SITES_JSON="["
FIRST=1

for config in $WP_CONFIGS; do
    site_dir=$(dirname "$config")
    
    # Extract DB_NAME and DB_HOST (NEVER DB_PASSWORD or salts)
    db_name=$(grep -E "define\(\s*['\"]DB_NAME['\"]" "$config" 2>/dev/null | sed -E "s/.*define\(\s*['\"]DB_NAME['\"]\s*,\s*['\"]([^'\"]*)['\"].*/\1/" || echo "")
    db_host=$(grep -E "define\(\s*['\"]DB_HOST['\"]" "$config" 2>/dev/null | sed -E "s/.*define\(\s*['\"]DB_HOST['\"]\s*,\s*['\"]([^'\"]*)['\"].*/\1/" || echo "")
    
    # Extract WP version from wp-includes/version.php
    wp_version=""
    if [ -f "$site_dir/wp-includes/version.php" ]; then
        wp_version=$(grep "^\$wp_version\s*=" "$site_dir/wp-includes/version.php" 2>/dev/null | sed -E "s/.*['\"]([^'\"]*)['\"].*/\1/" || echo "")
    fi
    
    # Owner and group
    owner_group=$(stat -c '%U:%G' "$site_dir" 2>/dev/null || echo "unknown:unknown")
    
    # Approximate uploads size
    uploads_path="$site_dir/wp-content/uploads"
    uploads_size="0"
    if [ -d "$uploads_path" ]; then
        uploads_size=$(du -sm "$uploads_path" 2>/dev/null | cut -f1 || echo "0")
    fi
    
    if [ $FIRST -eq 0 ]; then
        SITES_JSON="$SITES_JSON,"
    fi
    FIRST=0
    
    SITES_JSON="$SITES_JSON{\"document_root\":\"$site_dir\",\"wp_version\":\"$wp_version\",\"db_name\":\"$db_name\",\"db_host\":\"$db_host\",\"owner_group\":\"$owner_group\",\"uploads_size_mb\":$uploads_size}"
done

SITES_JSON="$SITES_JSON]"
echo "SITES_PAYLOAD: $SITES_JSON"
echo "=== DISCOVERY COMPLETE ==="
