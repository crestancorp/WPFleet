#!/bin/bash
set -e

DOMAIN="$1"
PHP_VERSION="8.3"

if [ -z "$DOMAIN" ]; then
  echo "Usage: sudo ./setup-wp-site.sh <domain-name>"
  exit 1
fi

# Example:
# meg.ucsd.edu -> meg
SITE_USER=$(echo "$DOMAIN" | cut -d "." -f 1)

SRC="/home/ubuntu/$DOMAIN"
DEST="/var/www/html/$DOMAIN"
CONF="/etc/apache2/sites-available/$DOMAIN.conf"
POOL_CONF="/etc/php/$PHP_VERSION/fpm/pool.d/$SITE_USER.conf"
SOCKET="/run/php/php$PHP_VERSION-fpm-$SITE_USER.sock"

if [ ! -d "$SRC" ]; then
  echo "Source folder not found: $SRC"
  exit 1
fi

echo "Creating Linux user: $SITE_USER"

if id "$SITE_USER" >/dev/null 2>&1; then
  echo "User $SITE_USER already exists"
else
  sudo adduser --system --group --home "$DEST" "$SITE_USER"
fi

echo "Copying site files from $SRC to $DEST..."

sudo mkdir -p "$DEST"
sudo rsync -a "$SRC/" "$DEST/"

echo "Setting ownership and permissions..."

sudo chown -R "$SITE_USER:$SITE_USER" "$DEST"

sudo find "$DEST" -type d -exec chmod 750 {} \;
sudo find "$DEST" -type f -exec chmod 640 {} \;

echo "Adding www-data to $SITE_USER group so Apache can read site files..."

sudo usermod -aG "$SITE_USER" www-data

echo "Creating PHP-FPM pool for $DOMAIN using user $SITE_USER..."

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

echo "Testing PHP-FPM configuration..."

sudo php-fpm$PHP_VERSION -t

echo "Restarting PHP-FPM..."

sudo systemctl restart php$PHP_VERSION-fpm

echo "Checking PHP-FPM socket..."

if [ ! -S "$SOCKET" ]; then
  echo "ERROR: PHP-FPM socket was not created: $SOCKET"
  echo "Check logs using:"
  echo "sudo journalctl -u php$PHP_VERSION-fpm -n 50 --no-pager"
  exit 1
fi

ls -l "$SOCKET"

echo "Creating Apache virtual host for $DOMAIN..."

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

echo "Disabling executable/script execution inside uploads directories..."

sudo find "$DEST" -type d -name "uploads" | while read -r UPLOAD_DIR; do
  sudo tee "$UPLOAD_DIR/.htaccess" > /dev/null <<'EOF'
# Disable script execution inside WordPress uploads directory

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

echo "Enabling Apache modules..."

sudo a2enmod rewrite proxy proxy_fcgi setenvif

echo "Enabling Apache site..."

sudo a2ensite "$DOMAIN.conf"

echo "Testing Apache configuration..."

sudo apache2ctl configtest

echo "Restarting Apache..."

sudo systemctl restart apache2

echo "Done. Site configured successfully."
echo "Domain: $DOMAIN"
echo "Site user: $SITE_USER"
echo "Site path: $DEST"
echo "PHP-FPM socket: $SOCKET"
