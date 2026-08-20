#!/bin/bash
set -e

PHP_VERSION="8.3"
WEBROOT="/var/www/html"

SITES=(
  "arches.net:arches"
  "galleryqi.ucsd.edu:galleryqi"
  "hoyonegro.ucsd.edu:hoyonegro"
  "ideas.ucsd.edu:ideas"
  "imagination.ucsd.edu:imagination"
  "ndtech.ucsd.edu:ndtech"
  "www.vexdata.org:vexdata"
)

sudo a2enmod rewrite proxy proxy_fcgi setenvif

for ITEM in "${SITES[@]}"; do
  DOMAIN="${ITEM%%:*}"
  SITE_USER="${ITEM##*:}"

  DEST="$WEBROOT/$DOMAIN"
  CONF="/etc/apache2/sites-available/$DOMAIN.conf"
  POOL_CONF="/etc/php/$PHP_VERSION/fpm/pool.d/$SITE_USER.conf"
  SOCKET="/run/php/php$PHP_VERSION-fpm-$SITE_USER.sock"

  echo "----------------------------------------"
  echo "Processing $DOMAIN with user $SITE_USER"

  if [ ! -d "$DEST" ]; then
    echo "Skipping. Site directory not found: $DEST"
    continue
  fi

  if id "$SITE_USER" >/dev/null 2>&1; then
    echo "User $SITE_USER already exists"
  else
    sudo adduser --system --group --home "$DEST" "$SITE_USER"
  fi

  echo "Setting ownership and permissions..."
  sudo chown -R "$SITE_USER:$SITE_USER" "$DEST"
  sudo find "$DEST" -type d -exec chmod 750 {} \;
  sudo find "$DEST" -type f -exec chmod 640 {} \;

  echo "Adding www-data to $SITE_USER group..."
  sudo usermod -aG "$SITE_USER" www-data

  echo "Creating PHP-FPM pool..."
  sudo tee "$POOL_CONF" > /dev/null <<EOF
[$SITE_USER]
user = $SITE_USER
group = $SITE_USER

listen = $SOCKET
listen.owner = www-data
listen.group = www-data
listen.mode = 0660

pm = ondemand
pm.max_children = 5
pm.process_idle_timeout = 10s
pm.max_requests = 500

php_admin_value[open_basedir] = $DEST:/tmp
php_admin_value[upload_tmp_dir] = /tmp
php_admin_value[session.save_path] = /tmp
EOF

  echo "Updating Apache vhost..."
  sudo tee "$CONF" > /dev/null <<EOF
<VirtualHost *:80>
    ServerName $DOMAIN
    ServerAdmin webmaster@localhost
    DocumentRoot $DEST

    <Directory $DEST>
        Options FollowSymLinks
        AllowOverride All
        Require all granted
    </Directory>

    <FilesMatch \.php$>
        SetHandler "proxy:unix:$SOCKET|fcgi://localhost/"
    </FilesMatch>

    ErrorLog \${APACHE_LOG_DIR}/${DOMAIN}_error.log
    CustomLog \${APACHE_LOG_DIR}/${DOMAIN}_access.log combined
</VirtualHost>
EOF

  echo "Securing uploads directory..."
  sudo find "$DEST" -type d -name "uploads" | while read -r UPLOAD_DIR; do
    sudo tee "$UPLOAD_DIR/.htaccess" > /dev/null <<'EOF'
<FilesMatch "\.(php|php[0-9]?|phtml|phar|cgi|pl|py|sh|bash|exe)$">
    Require all denied
</FilesMatch>

Options -ExecCGI

RemoveHandler .php .php3 .php4 .php5 .php7 .php8 .phtml .phar .cgi .pl .py .sh .bash .exe
RemoveType .php .php3 .php4 .php5 .php7 .php8 .phtml .phar .cgi .pl .py .sh .bash .exe
EOF

    sudo chown "$SITE_USER:$SITE_USER" "$UPLOAD_DIR/.htaccess"
    sudo chmod 640 "$UPLOAD_DIR/.htaccess"
  done

  sudo a2ensite "$DOMAIN.conf"

done

echo "Testing PHP-FPM..."
sudo php-fpm$PHP_VERSION -t

echo "Restarting PHP-FPM..."
sudo systemctl restart php$PHP_VERSION-fpm

echo "Testing Apache config..."
sudo apache2ctl configtest

echo "Restarting Apache..."
sudo systemctl restart apache2

echo "Done. Existing sites converted to separate PHP-FPM users."
