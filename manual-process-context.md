# QI WordPress Hosting & Migration Context

> **Project context for the QI Cleanup / QI WordPress management application**
>
> This file consolidates the hosting architecture, historical Dev→Prod process, hardened Apache/PHP-FPM model, backup/restore design, and the intended automation workflow discussed across the QI project.
>
> **Important:** Some commands below are preserved as historical runbook material. They are **not all safe for the new automated system**. Sections explicitly label:
>
> - **CONFIRMED** — directly observed or explicitly stated in the project.
> - **HISTORICAL** — old procedure that explains how sites were moved before automation/hardening.
> - **CURRENT TARGET** — architecture/process the new application should implement.
> - **INFERRED / VERIFY** — reasonable reconstruction from project discussions, but should be verified against the actual server before hard-coding.

---

# 1. What this project is

Qualcomm Institute (QI) hosts a large number of WordPress sites in AWS.

Historically, multiple WordPress sites were hosted on shared Ubuntu EC2 web servers running Apache and PHP. Sites were manually moved between Development and Production by administrators using SSH/SSM, `scp`, filesystem operations, MySQL dump/import commands, and WordPress configuration/domain changes.

The old environment had a major security weakness: multiple WordPress sites effectively executed under the same Linux/PHP identity. A compromised or malicious WordPress plugin could therefore modify files belonging to other sites on the same EC2 host.

The hardened design changes this model so that each site is isolated at the operating-system/PHP level:

- separate Linux user for a site;
- separate PHP-FPM pool for a site;
- separate Unix socket for that PHP-FPM pool;
- Apache VirtualHost for the domain;
- Apache forwards that site's PHP requests only to that site's PHP-FPM socket;
- site files are owned by the site's Linux identity rather than globally by `www-data`;
- file and directory permissions prevent one site's PHP process from traversing/modifying another site's files;
- administrators use SSM/controlled privileged operations instead of giving site owners host-level access;
- Dev and Prod remain separate environments.

The new QI application is intended to provide a UI/API for operational tasks such as:

- Dev → Prod promotion;
- Prod → Dev synchronization;
- site backup;
- restore by site and date;
- creation/configuration of a migrated site on a target EC2 host;
- database migration;
- domain replacement;
- filesystem permissions;
- Apache/PHP-FPM setup;
- health checks and audit logs.

---

# 2. High-level AWS infrastructure

## 2.1 Environments

There are separate **Development** and **Production** web environments.

### Development

**CONFIRMED**

Development domains should use a Dev-specific hostname, for example:

```text
thelab-dev.ucsd.edu
cfs10-dev.ucsd.edu
rrao-dev.ucsd.edu
```

The Development DNS/routing target discussed for the new architecture is:

```text
qi-dev-1299778415.us-west-2.elb.amazonaws.com
```

This is the Development Application Load Balancer (ALB).

### Production

**CONFIRMED**

Production domains use the public/production hostname, for example:

```text
thelab.ucsd.edu
cfs10.ucsd.edu
rrao.ucsd.edu
```

The Production DNS/routing target discussed for the new architecture is:

```text
qi-production-1705379230.us-west-2.elb.amazonaws.com
```

This is the Production Application Load Balancer (ALB).

### Conceptual request flow

```text
Production DNS
    |
    v
QI Production ALB
    |
    v
Production EC2
    |
    v
Apache VirtualHost
    |
    v
Per-site PHP-FPM Unix socket
    |
    v
Per-site PHP-FPM worker running as site Linux user
    |
    +----> WordPress files under /var/www/html/<prod-domain>
    |
    +----> MySQL/RDS
```

Development follows the same pattern but uses the Development ALB, Development EC2 host(s), Dev hostname, Dev WordPress files, and Dev database.

---

# 3. EC2 management model

## 3.1 SSM

**CONFIRMED / CURRENT TARGET**

Both Development and Production EC2 instances are intended to run with an EC2 IAM role that includes the AWS-managed Systems Manager core permissions, typically through:

```text
AmazonSSMManagedInstanceCore
```

The reason is to use AWS Systems Manager rather than requiring the management application to SSH directly into the hosts.

The intended future control flow is:

```text
QI Management UI
      |
      v
Application API
      |
      v
Python Lambda / orchestration layer
      |
      v
AWS Systems Manager Run Command
      |
      v
Shell script / Ansible logic on target EC2
```

The Lambda/application should invoke a controlled command on the EC2 instance.

The EC2 instance should not need long-lived IAM access keys stored in files or environment variables. AWS access from EC2 should use its instance profile/role.

---

# 4. Web server stack

**CONFIRMED**

The hardened Production server discussed in the project uses:

- Ubuntu
- Apache
- PHP 8.3
- PHP-FPM
- WordPress
- WP-CLI
- MySQL-compatible RDS
- per-site Linux identities

A representative site path is:

```text
/var/www/html/calit2.org
```

Other observed paths include:

```text
/var/www/html/geh.ucsd.edu
/var/www/html/meg.ucsd.edu
/var/www/html/cfs10.ucsd.edu
/var/www/html/calit2.org
/var/www/html/calit2.ucr.edu
```

---

# 5. Why the per-site PHP-FPM model exists

## Historical problem

The original/shared hosting model allowed multiple WordPress installations to execute using the same Linux/PHP identity.

This meant a malicious or compromised plugin in Site A could potentially write to Site B if the shared account had access to both filesystem trees.

That creates a large blast radius.

## Hardened model

The new model isolates PHP execution:

```text
Site A
/var/www/html/site-a
owner: sitea
PHP-FPM pool: sitea
socket: /run/php/php8.3-fpm-sitea.sock

Site B
/var/www/html/site-b
owner: siteb
PHP-FPM pool: siteb
socket: /run/php/php8.3-fpm-siteb.sock
```

A PHP process executing for `sitea` runs as Linux user `sitea`.

It should not have filesystem permission to modify the files belonging to `siteb`.

This is the core security boundary for co-hosting many WordPress sites on the same EC2 instance.

---

# 6. Linux user model

## 6.1 Exact command previously used

**CONFIRMED**

A site-specific system user was created using this pattern:

```bash
sudo adduser --system --group --home /var/www/html/meg.ucsd.edu meg
```

For the example above:

```text
Linux user: meg
Linux group: meg
Home:       /var/www/html/meg.ucsd.edu
```

The same model was used conceptually for other sites.

Examples discussed in the project include site identities such as:

```text
arches
c4h
calit2
cfs10
geh
meg
```

## 6.2 Important naming note

Do not assume the Linux user can always be generated simply by taking the first hostname label.

Store the Linux user explicitly in the application/site metadata.

For example:

```json
{
  "production_domain": "meg.ucsd.edu",
  "site_user": "meg"
}
```

This prevents migrations from accidentally using the wrong account when domains or naming conventions differ.

---

# 7. Filesystem ownership and permissions

## 7.1 Hardened permissions observed/discussed

A hardened site was generally moved toward:

```text
Directories: 750
Files:       640
```

Example:

```text
drwxr-x--- siteuser sitegroup directory
-rw-r----- siteuser sitegroup file
```

This differs from the old shared-hosting procedure that used:

```text
Directories: 755
Files:       644
Owner:       www-data
```

The old `755/644 + www-data` procedure appears later in this document only because it is part of the historical migration runbook.

## 7.2 Typical hardened commands

**CURRENT TARGET / derived from the configuration discussed**

```bash
sudo chown -R "$SITEUSER:$SITEGROUP" "$SITEPATH"

sudo find "$SITEPATH" -type d -exec chmod 750 {} \;
sudo find "$SITEPATH" -type f -exec chmod 640 {} \;
```

If the site's group is the same as its user:

```bash
SITEUSER=meg
SITEGROUP=meg
SITEPATH=/var/www/html/meg.ucsd.edu

sudo chown -R "$SITEUSER:$SITEGROUP" "$SITEPATH"
sudo find "$SITEPATH" -type d -exec chmod 750 {} \;
sudo find "$SITEPATH" -type f -exec chmod 640 {} \;
```

---

# 8. `webadmins` group

**CONFIRMED, but exact final permission policy should be verified**

A shared administrative group named:

```text
webadmins
```

was discussed/used so administrators such as the `ubuntu` account could access site files without reverting the PHP process to a shared `www-data` identity.

An observed ownership example was:

```text
drwxr-x--- 5 calit2 webadmins ... calit2.org
```

The intended principle is:

```text
owner = site-specific PHP/Linux user
group = controlled administrator group
```

For example:

```text
calit2:webadmins
```

rather than:

```text
www-data:www-data
```

### Important

`750` directories and `640` files give the group read/traverse access, not general write access.

If administrators require direct editing, the final implementation must deliberately choose one of:

- group-write permissions such as `770/660`;
- POSIX ACLs;
- privileged `sudo` operations;
- controlled deployment scripts.

The new application must **not assume** that membership in `webadmins` automatically gives write permission.

Store and enforce the chosen policy explicitly.

---

# 9. PHP-FPM per-site pool

## 9.1 Confirmed `calit2` pool values

The following was observed in the project for `calit2`:

```ini
[calit2]
user = calit2
group = calit2

listen = /run/php/php8.3-fpm-calit2.sock
listen.owner = www-data
```

The key security behavior is:

```ini
user = calit2
group = calit2
```

Therefore WordPress PHP code executes as `calit2`, not as a global PHP user shared by every website.

Apache needs permission to connect to the Unix socket.

The expected socket configuration typically includes:

```ini
listen.owner = www-data
listen.group = www-data
listen.mode = 0660
```

Only `listen.owner = www-data` was explicitly visible in the captured project output; verify the other socket directives on the server before treating them as canonical.

## 9.2 Canonical pool template for the application

**CURRENT TARGET / VERIFY tuning values**

Example:

```ini
[{{SITE_USER}}]

user = {{SITE_USER}}
group = {{SITE_GROUP}}

listen = /run/php/php8.3-fpm-{{SITE_USER}}.sock
listen.owner = www-data
listen.group = www-data
listen.mode = 0660

pm = dynamic
pm.max_children = 10
pm.start_servers = 2
pm.min_spare_servers = 1
pm.max_spare_servers = 3

chdir = /
```

Do not hard-code the `pm.*` values until the existing QI pools have been inspected. They are capacity-tuning settings, not part of the isolation requirement.

## 9.3 Pool file path

Expected PHP 8.3 pool path:

```text
/etc/php/8.3/fpm/pool.d/<site-user>.conf
```

Example:

```text
/etc/php/8.3/fpm/pool.d/calit2.conf
```

## 9.4 Socket

Example:

```text
/run/php/php8.3-fpm-calit2.sock
```

This socket is the connection between Apache and the `calit2` PHP-FPM pool.

---

# 10. Apache per-site VirtualHost

## 10.1 Confirmed `calit2.org` values

Project output showed Apache configuration containing:

```apache
ServerName calit2.org
DocumentRoot /var/www/html/calit2.org

<Directory /var/www/html/calit2.org>
    ...
</Directory>
```

The site-specific PHP handler must connect this VirtualHost to its corresponding PHP-FPM Unix socket.

## 10.2 Canonical Apache pattern

**CURRENT TARGET / reconstructed from the hardened design**

```apache
<VirtualHost *:80>
    ServerName {{DOMAIN}}

    DocumentRoot {{SITE_PATH}}

    <Directory {{SITE_PATH}}>
        Options FollowSymLinks
        AllowOverride All
        Require all granted
    </Directory>

    <FilesMatch \.php$>
        SetHandler "proxy:unix:/run/php/php8.3-fpm-{{SITE_USER}}.sock|fcgi://localhost/"
    </FilesMatch>

    ErrorLog ${APACHE_LOG_DIR}/{{SITE_USER}}-error.log
    CustomLog ${APACHE_LOG_DIR}/{{SITE_USER}}-access.log combined
</VirtualHost>
```

The essential mapping is:

```text
domain
  -> Apache VirtualHost
  -> site document root
  -> site-specific PHP-FPM socket
  -> site-specific Linux user
```

Example:

```text
calit2.org
  -> /var/www/html/calit2.org
  -> /run/php/php8.3-fpm-calit2.sock
  -> Linux user calit2
```

The exact SSL/TLS listener and certificate configuration may be handled at the ALB and should be verified before adding port `443` configuration to EC2 Apache.

---

# 11. Site runtime bootstrap script

The exact complete historical shell script used for all Apache/PHP-FPM provisioning was not preserved verbatim in the available project material.

The following script is therefore a **canonical reconstruction of the behavior we established**, using the exact known site-user pattern and PHP-FPM socket model.

The new project can use this as context for implementing an idempotent script, but it should compare generated configuration against the active server before replacing existing configs.

```bash
#!/usr/bin/env bash
set -euo pipefail

DOMAIN="${1:?domain required}"
SITEUSER="${2:?site user required}"

SITEGROUP="${SITEUSER}"
SITEPATH="/var/www/html/${DOMAIN}"

PHP_VERSION="8.3"
POOL_FILE="/etc/php/${PHP_VERSION}/fpm/pool.d/${SITEUSER}.conf"
PHP_SOCKET="/run/php/php${PHP_VERSION}-fpm-${SITEUSER}.sock"

APACHE_SITE="/etc/apache2/sites-available/${DOMAIN}.conf"

echo "[1/7] Validate site path"
if [ ! -d "$SITEPATH" ]; then
    echo "ERROR: site path does not exist: $SITEPATH"
    exit 1
fi

echo "[2/7] Create site user if missing"
if ! id "$SITEUSER" >/dev/null 2>&1; then
    sudo adduser \
        --system \
        --group \
        --home "$SITEPATH" \
        "$SITEUSER"
fi

echo "[3/7] Apply site ownership and permissions"
sudo chown -R "${SITEUSER}:${SITEGROUP}" "$SITEPATH"
sudo find "$SITEPATH" -type d -exec chmod 750 {} \;
sudo find "$SITEPATH" -type f -exec chmod 640 {} \;

echo "[4/7] Configure PHP-FPM pool"
sudo tee "$POOL_FILE" >/dev/null <<EOF
[${SITEUSER}]
user = ${SITEUSER}
group = ${SITEGROUP}

listen = ${PHP_SOCKET}
listen.owner = www-data
listen.group = www-data
listen.mode = 0660

pm = dynamic
pm.max_children = 10
pm.start_servers = 2
pm.min_spare_servers = 1
pm.max_spare_servers = 3

chdir = /
EOF

echo "[5/7] Configure Apache VirtualHost"
sudo tee "$APACHE_SITE" >/dev/null <<EOF
<VirtualHost *:80>
    ServerName ${DOMAIN}
    DocumentRoot ${SITEPATH}

    <Directory ${SITEPATH}>
        Options FollowSymLinks
        AllowOverride All
        Require all granted
    </Directory>

    <FilesMatch \.php$>
        SetHandler "proxy:unix:${PHP_SOCKET}|fcgi://localhost/"
    </FilesMatch>

    ErrorLog \${APACHE_LOG_DIR}/${SITEUSER}-error.log
    CustomLog \${APACHE_LOG_DIR}/${SITEUSER}-access.log combined
</VirtualHost>
EOF

echo "[6/7] Enable site and validate config"
sudo a2enmod proxy_fcgi setenvif
sudo a2ensite "${DOMAIN}.conf"

sudo php-fpm${PHP_VERSION} -t
sudo apache2ctl configtest

echo "[7/7] Reload services"
sudo systemctl reload "php${PHP_VERSION}-fpm"
sudo systemctl reload apache2

echo "Completed site runtime setup for ${DOMAIN}"
```

## 11.1 Why each part exists

### Create the system user

```bash
sudo adduser --system --group --home "$SITEPATH" "$SITEUSER"
```

Creates the Linux identity under which the site PHP code executes.

### Change ownership

```bash
sudo chown -R "${SITEUSER}:${SITEGROUP}" "$SITEPATH"
```

Prevents the site from depending on global `www-data` ownership.

### Harden directories

```bash
find ... -type d -exec chmod 750 ...
```

Owner gets `rwx`, group gets `r-x`, others get no access.

### Harden files

```bash
find ... -type f -exec chmod 640 ...
```

Owner gets read/write, group gets read, others get no access.

### Create an FPM pool

```ini
user = siteuser
group = siteuser
```

Makes the PHP workers execute with the filesystem privileges of that site only.

### Create an FPM socket

```text
/run/php/php8.3-fpm-siteuser.sock
```

Gives Apache a unique endpoint for that site's PHP execution.

### Map Apache to the socket

```apache
SetHandler "proxy:unix:/run/php/php8.3-fpm-siteuser.sock|fcgi://localhost/"
```

Ensures PHP requests for this VirtualHost go to the correct isolated PHP pool.

---

# 12. WordPress uploads hardening

The security reviews explicitly checked for PHP files in `wp-content/uploads` and for an Apache `.htaccess` rule preventing PHP execution there.

The hardened architecture should prevent executable PHP in:

```text
wp-content/uploads
```

A typical Apache `.htaccess` control is:

```apache
<FilesMatch "\.(php|php3|php4|php5|php7|php8|phtml|phar)$">
    Require all denied
</FilesMatch>
```

The exact rule should be tested with the site's Apache configuration/version before automated rollout.

The goal is:

```text
users may upload media
but uploaded content must not become executable server-side PHP
```

---

# 13. WP-CLI execution model

With site isolation enabled, WP-CLI operations should normally execute as the site's Linux user.

Example:

```bash
sudo -u "$SITEUSER" wp \
  --path="$SITEPATH" \
  plugin list
```

Example checksum verification used in the project:

```bash
sudo -u "$SITEUSER" wp \
  --path="/var/www/html/nanofab.ucsd.edu" \
  plugin verify-checksums elementor --strict
```

A commercial plugin such as Elementor Pro may not have public WordPress.org checksum data, so a checksum command can legitimately be skipped for that plugin.

Core verification:

```bash
sudo -u "$SITEUSER" wp \
  --path="$SITEPATH" \
  core verify-checksums
```

---

# 14. Replacing WordPress core files

During cleanup, a safe pattern is to replace WordPress core directories while preserving:

- `wp-content`;
- `wp-config.php`;
- site-specific uploads/content.

An observed historical cleanup operation for `calit2.org` included:

```bash
sudo rm -rf wp-admin wp-includes
```

followed by:

```bash
sudo wp core download --force --skip-content --allow-root
```

For the hardened environment, prefer running WP-CLI as the site user:

```bash
sudo -u "$SITEUSER" wp \
  --path="$SITEPATH" \
  core download \
  --force \
  --skip-content
```

Then verify:

```bash
sudo -u "$SITEUSER" wp \
  --path="$SITEPATH" \
  core verify-checksums
```

---

# 15. Database architecture

## 15.1 RDS

**CONFIRMED at a high level**

WordPress databases are hosted on AWS RDS/MySQL rather than inside each EC2 instance.

An endpoint used in the historical runbook was:

```text
proddb.qiaws.edu
```

The old procedure used the RDS administrative account to dump/create/import databases.

The new application should **not** store the RDS admin password in code or `context.md`.

Credentials should be referenced through a secure secret mechanism such as AWS Secrets Manager or another approved secret store.

## 15.2 Database-per-site model

The historical runbook contains separate database names per site, for example:

```text
cfs10
rraodev
ideas-dev
normsrepository
hoyonegro
qi
```

Exact mappings must be stored as site metadata rather than inferred from domain names.

Example application record:

```json
{
  "production_domain": "cfs10.ucsd.edu",
  "development_domain": "cfs10-dev.ucsd.edu",
  "production_db_name": "cfs10",
  "development_db_name": "cfs10dev"
}
```

Do not assume this naming pattern unless verified for that site.

---

# 16. Backup architecture

## 16.1 Existing backup concept

**CONFIRMED**

The QI servers had scripts that separately backed up:

1. WordPress website files;
2. WordPress databases.

Backups were uploaded to S3 so an individual site could be restored by date.

The project design calls for the management application to trigger these operations through SSM/Lambda rather than manually logging into the host.

## 16.2 Existing script names observed

The server history/audit showed:

```text
/home/ubuntu/WP/BACKUP_SCRIPTS/website_backup.sh
/home/ubuntu/WP/BACKUP_SCRIPTS/database_backup.sh
```

An observed cron entry for website backups was:

```cron
00 03 * * * /home/ubuntu/WP/BACKUP_SCRIPTS/website_backup.sh > /home/ubuntu/WP/BACKUP_SCRIPTS/website_bak.log 2> /home/ubuntu/WP/BACKUP_SCRIPTS/website_bak.log
```

An observed database cron entry was:

```cron
00 05 * * * /home/ubuntu/WP/BACKUP_SCRIPTS/database_backup.sh > /home/ubuntu/WP/BACKUP_SCRIPTS/database_bak.log 2> /home/ubuntu/WP/BACKUP_SCRIPTS/database_bak.log
```

These are evidence of the historical backup system. The new system may retain the scripts or replace them with parameterized versions.

## 16.3 Intended S3 backup structure

The project discussions describe storing:

```text
website archive/zip
database .sql dump
```

per site and date in S3.

The exact bucket/prefix was not preserved in current project context and must be discovered from the existing scripts before implementing the new application.

A recommended logical structure is:

```text
s3://<backup-bucket>/
  prod/
    <site-id>/
      2026-08-10/
        files.tar.gz
        database.sql.gz
        metadata.json
  dev/
    <site-id>/
      2026-08-10/
        files.tar.gz
        database.sql.gz
        metadata.json
```

This path is a proposed logical model, not a claim about the current bucket.

---

# 17. Historical manual Dev → Prod procedure

This section preserves the material supplied in the project so the new system understands the operations being automated.

It should **not** be treated as the final secure workflow.

## 17.1 Historical procedure — copy of supplied steps

> Credential material has been intentionally redacted. A context file should never contain a live database password.

```text
1. Login to AWS Console.
2. Locate the dev instance, and connect via SSM
3. cd WP
4. In this example moving cfs10.ucsd.edu
scp -i qi-prod2024.pem -r /var/www/html/meg.ucsd.edu ubuntu@10.160.34.170:/home/ubuntu/meg.ucsd.edu
scp -i qi-prod2024.pem -r /var/www/html/gehdev.ucsd.edu ubuntu@10.160.34.170:/home/ubuntu/gehdev.ucsd.edu
5. Open wp-config file using nano to change the site URL sudo nano /var/www/html/imagination.ucsd.edu/wp-config.php
6. Chnage the site URL from cfs10-dev.ucsd.edu to cfs10.ucsd.edu
7. Use Ctrl+O to save nano. And Ctrl+x to exit.
8. Run the following commands one by one to fix the permissions.
sudo find /var/www/html/dev.tomlevy.org -type d -exec sudo chmod 755 {} \;
sudo find /var/www/html/dev.tomlevy.org -type f -exec sudo chmod 644 {} \;
find /var/www/html/www.normsrepository.org -type d -name "wp-content" -exec sudo chown -R www-data:www-data {} +
sudo chown -R www-data:www-data /var/www/html/www.normsrepository.org/wp-content/uploads
sudo find /var/www/html/www.adc-nice.org -type d -exec sudo chmod 755 {} \;
sudo find /var/www/html/www.adc-nice.org -type f -exec sudo chmod 644 {} \;
sudo chown -R www-data:www-data /var/www/html/www.normsrepository.org/wp-content/uploads
The updated site from Dev should be up in prod now.

We are moving website from development server to production server. So we will login to both server via SSH terminal using putty. This document assumes you already have access to the server and can login.
We process to to send data from dev server to prod server so we will be running few commands on dev server and then on prod server

Commands on Dev server

1. Login to SSH terminal or dev server.
cd WP

3. In this example moving cfs10.ucsd.edu please change the site URL in all commands with the URL of the site that we are moving.
4. Run the command to send files from dev server to prod server
scp -i qi-production.pem -r /var/www/html/rrao-dev.ucsd.edu ubuntu@10.160.34.102:/home/ubuntu/rrao-dev.ucsd.edu

Commands on Prod server

5. Run ls on the server terminal to list files. You will see the new site is listed there. Make sure you are in home directory to check run pwd and output will be like this
/home/ubuntu/

6. Export the database from dev database, you can directly run this command here in prod server. In this example we are exporting database named cfs10. For dev databases it will be dev with spaces example. ‘rraodev’ We will also put the database names in excel sheet.

mysqldump -h proddb.qiaws.edu -u admin -p --column-statistics=0 --no-tablespaces --set-gtid-purged=OFF --databases ideas-dev> ideas-dev.sql

It will prompt for password, enter the admin password.

7. Do an ls to see if the sql file is created. If the datebase is already created in proddb. If not create the database first. Login to sql

mysql -h proddb.qiaws.edu-u admin -p

CREATE DATABASE normsrepository;
CREATE USER normsrepository IDENTIFIED BY '[REDACTED]';
GRANT ALL PRIVILEGES ON normsrepository.* TO normsrepository;
FLUSH PRIVILEGES;

or

Now we can import this database to prod server with following.

mysql -h proddb.qiaws.edu -u admin -p hoyonegro < hoyonegro.sql;

mysqldump -h proddb.qiaws.edu -u admin -p --column-statistics=0 --no-tablespaces --set-gtid-purged=OFF --databases qi > qi.sql
mysql -h proddb.qiaws.edu -u admin -p  normsrepository < gehdev.sql

8. Now we need to delete the website files from web root directory and move the new new ones that we got from dev server. Web root directory is the place where we keep all the production websites files. Run these two commands one by one

sudo rm -r /var/www/html/rrao.ucsd.edu

Note : Double check the above delete command as this is very dangerous on prod server.

sudo mv arches-dev.ucsd.edu /var/www/html/arches.net

9. Open wp-config file using nano to change the site URL

sudo nano /var/www/html/arches.net/wp-config.php

10. Chnage the site URLs from cfs10-dev.ucsd.edu to cfs10.ucsd.edu
11. Use Ctrl+O to save nano. And Ctrl+x to exit.

12. Run the following commands one by one to fix the permissions.

sudo find /var/www/html/meg.ucsd.edu -type d -exec sudo chmod 755 {} \;
sudo find /var/www/html/meg.ucsd.edu -type f -exec sudo chmod 644 {} \;
find /var/www/html/meg.ucsd.edu -type d -name "uploads" -exec sudo chown -R www-data:www-data {} +
sudo chown -R www-data:www-data /var/www/html/galleryqi.ucsd.edu/wp-content/uploads

The updated site from Dev should be up in prod now.
```

---

# 18. What the historical procedure was actually doing

Although the old runbook looks like a set of ad-hoc commands, it contains a predictable deployment workflow.

```text
1. Identify Dev site
2. Copy Dev files to Production host
3. Export Dev database
4. Create/prepare Production database
5. Import data
6. Remove old Production files
7. Move copied Dev files into Production document root
8. Change domain/configuration
9. Fix filesystem ownership/permissions
10. Serve site
```

The new management application should model these as explicit stages rather than executing one large opaque shell command.

---

# 19. Problems with the old procedure

The new application should **not** reproduce the following weaknesses.

## 19.1 SSH/SCP private key dependency

Historical:

```bash
scp -i qi-production.pem ...
```

Current target:

- application invokes SSM;
- EC2 uses its IAM role;
- site transfer should use a controlled mechanism such as source backup → S3 → target restore, or another approved server-side transfer method;
- the web application should not store SSH private keys.

## 19.2 Destructive delete before verified replacement

Historical:

```bash
sudo rm -r /var/www/html/rrao.ucsd.edu
```

This is unsafe for automation.

The new workflow must create a backup and prepare a staged replacement first.

Safer conceptual flow:

```text
current prod
   |
   +--> backup
   |
   +--> rename to rollback path
          |
          +--> activate staged release
```

For example:

```text
/var/www/html/site
/var/www/releases/site/<job-id>
/var/www/rollback/site/<timestamp>
```

Exact paths may differ, but rollback must be possible.

## 19.3 Shared `www-data` ownership

Historical:

```bash
chown -R www-data:www-data ...
```

This conflicts with the new per-site PHP isolation model.

Current target:

```text
site files owned by site-specific identity
PHP-FPM runs as that identity
```

## 19.4 `755/644` everywhere

Historical permissions expose files to every local account that can traverse the parent tree.

Current hardened policy discussed for QI uses approximately:

```text
directories 750
files 640
```

with carefully chosen site/admin groups.

## 19.5 Manual URL edits

Editing `wp-config.php` may be necessary for constants or credentials, but WordPress URLs can also exist inside the database.

A migration should use WP-CLI search/replace where appropriate.

Example:

```bash
sudo -u "$SITEUSER" wp \
  --path="$SITEPATH" \
  search-replace \
  'https://cfs10-dev.ucsd.edu' \
  'https://cfs10.ucsd.edu' \
  --all-tables-with-prefix \
  --skip-columns=guid
```

Run a dry run first:

```bash
sudo -u "$SITEUSER" wp \
  --path="$SITEPATH" \
  search-replace \
  'https://cfs10-dev.ucsd.edu' \
  'https://cfs10.ucsd.edu' \
  --all-tables-with-prefix \
  --skip-columns=guid \
  --dry-run
```

This is preferable to raw SQL replacement because WP-CLI correctly handles serialized WordPress data.

---

# 20. Current target: Dev → Prod promotion

The new application should treat Dev→Prod as a job with ordered stages and rollback information.

## Stage 0 — Resolve site metadata

Read a site record such as:

```json
{
  "site_id": "cfs10",
  "dev_domain": "cfs10-dev.ucsd.edu",
  "prod_domain": "cfs10.ucsd.edu",

  "dev_instance_id": "i-...",
  "prod_instance_id": "i-...",

  "dev_path": "/var/www/html/cfs10-dev.ucsd.edu",
  "prod_path": "/var/www/html/cfs10.ucsd.edu",

  "dev_db_name": "cfs10dev",
  "prod_db_name": "cfs10",

  "prod_site_user": "cfs10",
  "prod_php_pool": "cfs10",
  "prod_php_socket": "/run/php/php8.3-fpm-cfs10.sock"
}
```

These values should come from configuration/database, not string guessing.

## Stage 1 — Preflight

Check:

- source Dev directory exists;
- source WordPress installation is readable;
- target Production EC2 is online in SSM;
- source and target have disk space;
- DB endpoints are reachable;
- required credentials/secrets resolve;
- Apache is healthy;
- PHP-FPM is healthy;
- site is not already locked by another operation.

## Stage 2 — Back up current Production

Before changing anything:

```text
backup current Production files
backup current Production database
record backup IDs/S3 keys
```

The deployment job must not continue if Production backup fails.

## Stage 3 — Package the Dev site

Prefer creating an archive from the source site rather than recursive cross-host `scp`.

Conceptual:

```bash
tar -C /var/www/html -czf /tmp/<job>.tar.gz cfs10-dev.ucsd.edu
```

Then place the artifact in the approved S3 staging/backup location.

The source EC2 uploads using its IAM instance role.

## Stage 4 — Export Dev database

Use database credentials from a secret.

Conceptual:

```bash
mysqldump \
  -h "$DEV_DB_HOST" \
  -u "$DEV_DB_ADMIN_USER" \
  -p \
  --column-statistics=0 \
  --no-tablespaces \
  --set-gtid-purged=OFF \
  "$DEV_DB_NAME" \
  > "/tmp/${JOB_ID}.sql"
```

Avoid exposing the password in the command line.

## Stage 5 — Stage files on Production

Do not immediately overwrite the live document root.

Example:

```text
/var/www/releases/cfs10/<job-id>/
```

Extract there.

## Stage 6 — Prepare Production database

Depending on the chosen policy:

- replace existing Prod DB after backup;
- import into a staging DB and switch credentials;
- or drop/recreate only after verified backup.

The application must know which approach is currently approved.

## Stage 7 — Transform Dev configuration to Prod

Change:

```text
cfs10-dev.ucsd.edu
```

to:

```text
cfs10.ucsd.edu
```

Update:

- WordPress `home`;
- WordPress `siteurl`;
- serialized database content where appropriate;
- `wp-config.php` DB name/user/password/host if Dev and Prod credentials differ;
- environment-specific constants.

Use WP-CLI for database URL replacement.

## Stage 8 — Apply hardened runtime

Ensure:

- Prod Linux user exists;
- site ownership is correct;
- site permissions are correct;
- PHP-FPM pool exists;
- Apache VirtualHost points to the correct document root;
- Apache PHP handler points to the site's socket;
- uploads cannot execute PHP.

## Stage 9 — Validate before/after activation

Run:

```bash
php-fpm8.3 -t
apache2ctl configtest
```

Validate WordPress:

```bash
sudo -u "$SITEUSER" wp --path="$SITEPATH" core verify-checksums
sudo -u "$SITEUSER" wp --path="$SITEPATH" option get siteurl
sudo -u "$SITEUSER" wp --path="$SITEPATH" option get home
```

Check HTTP locally/from ALB as appropriate.

## Stage 10 — Activate

Switch staged files into the Production path atomically where possible.

## Stage 11 — Reload only what is required

```bash
sudo systemctl reload php8.3-fpm
sudo systemctl reload apache2
```

Prefer reload over unnecessary restart.

## Stage 12 — Post-deployment check

Check:

- expected HTTP response;
- home page;
- `/wp-admin/`;
- PHP-FPM socket;
- Apache error log;
- PHP-FPM log;
- database connectivity;
- static assets;
- uploads;
- no Dev domain remains unexpectedly;
- core checksums;
- optionally plugins/themes.

## Stage 13 — Audit

Store:

```text
who initiated
site
source environment
target environment
job ID
start/end time
backup references
script/commit version
command status
validation results
rollback reference
```

---

# 21. Current target: Prod → Dev

Prod→Dev is the reverse data-flow, but Production should be treated as the authoritative source and should not be modified merely because Dev is being refreshed.

Flow:

```text
1. Resolve site metadata
2. Back up current Dev
3. Export/copy Production files without modifying them
4. Export Production DB
5. Restore into Dev filesystem/database
6. replace prod domain with dev domain
7. apply Dev DB credentials/config
8. apply Dev per-site user/PHP-FPM/Apache config
9. verify
10. activate Dev
11. log operation
```

Example transformation:

```text
https://cfs10.ucsd.edu
        |
        v
https://cfs10-dev.ucsd.edu
```

Use WP-CLI serialized-safe replacement.

Prod credentials should never be copied into the Dev `wp-config.php`.

---

# 22. Restore workflow

The required restore operation is:

```text
restore <site> <environment> <date>
```

Example UI intent:

```text
Site:        calit2.org
Environment: Production
Restore date: 2026-06-25
```

The backend should:

```text
1. locate file backup for requested date
2. locate DB backup for requested date
3. validate both artifacts
4. create a backup of the current live state
5. restore to a staging path/database
6. apply environment-specific configuration
7. apply site user/FPM/Apache permissions
8. validate
9. activate
10. retain rollback pointer
11. write audit record
```

A restore should never simply unpack over the live directory without first preserving current state.

---

# 23. Management application architecture

The application discussed in this project is intended to replace ad-hoc admin login/manual deployment.

Conceptually:

```text
User
 |
 v
QI Management Web UI
 |
 v
Backend API
 |
 +--> Site inventory/configuration
 |
 +--> Operation/job record
 |
 +--> AWS Lambda/orchestrator
         |
         +--> SSM command on Dev EC2
         |
         +--> SSM command on Prod EC2
         |
         +--> S3 backup/staging
         |
         +--> Secrets Manager
         |
         +--> status/log collection
```

The UI should not itself execute shell commands.

The backend should submit an operation and follow its state.

---

# 24. Recommended site metadata model

The management system needs explicit metadata for every site.

```yaml
site_id: cfs10

development:
  domain: cfs10-dev.ucsd.edu
  instance_id: i-DEV
  document_root: /var/www/html/cfs10-dev.ucsd.edu
  linux_user: cfs10dev
  linux_group: cfs10dev
  php_version: "8.3"
  php_pool: cfs10dev
  php_socket: /run/php/php8.3-fpm-cfs10dev.sock
  db:
    host: <configured endpoint>
    name: cfs10dev
    username_secret: <secret reference>

production:
  domain: cfs10.ucsd.edu
  instance_id: i-PROD
  document_root: /var/www/html/cfs10.ucsd.edu
  linux_user: cfs10
  linux_group: cfs10
  php_version: "8.3"
  php_pool: cfs10
  php_socket: /run/php/php8.3-fpm-cfs10.sock
  db:
    host: proddb.qiaws.edu
    name: cfs10
    username_secret: <secret reference>

routing:
  dev_alb: qi-dev-1299778415.us-west-2.elb.amazonaws.com
  prod_alb: qi-production-1705379230.us-west-2.elb.amazonaws.com

backup:
  s3_prefix: <discover/configure>
```

This is a schema example. Values such as `cfs10dev` Linux user are illustrative unless verified.

---

# 25. Recommended operation/job model

```yaml
job_id: uuid
operation: promote_dev_to_prod
site_id: cfs10

requested_by: user-id
requested_at: timestamp

source:
  environment: dev
  domain: cfs10-dev.ucsd.edu

target:
  environment: prod
  domain: cfs10.ucsd.edu

status: running

steps:
  - name: preflight
    status: succeeded
  - name: backup_target
    status: succeeded
  - name: package_source
    status: succeeded
  - name: export_source_database
    status: succeeded
  - name: stage_target
    status: running
  - name: import_database
    status: pending
  - name: transform_domain
    status: pending
  - name: configure_runtime
    status: pending
  - name: validate
    status: pending
  - name: activate
    status: pending

rollback:
  files_backup: s3://...
  database_backup: s3://...

logs:
  ssm_command_ids: []
```

This allows the UI to show progress instead of returning only success/failure.

---

# 26. Safety rules for production automation

The new application must treat the following as hard requirements.

## 26.1 Never accept arbitrary filesystem paths from the browser

A UI request should send:

```text
site_id
operation
```

not:

```text
rm_path=/var/www/html/...
```

The backend resolves the allowed path from its site inventory.

## 26.2 Never construct unrestricted `rm -rf` from user input

Validate that the target path exactly equals the stored document root for the selected site.

## 26.3 Backup before destructive operations

No Production file/DB replacement should occur before a verified current Production backup exists.

## 26.4 One operation per site/environment

Use a lock so two promotions/restores cannot run simultaneously against the same site.

## 26.5 Use Secrets Manager/reference IDs

Never store DB passwords in:

- repository;
- `context.md`;
- Lambda environment variables if avoidable;
- UI;
- job logs;
- SSM command text.

## 26.6 Avoid SSH private keys in the application

Use SSM for host command execution.

## 26.7 Run WordPress commands as the site user

Prefer:

```bash
sudo -u "$SITEUSER" wp ...
```

over:

```bash
sudo wp --allow-root ...
```

unless a specific recovery operation genuinely requires root.

## 26.8 Validate configuration before reload

Always run:

```bash
sudo php-fpm8.3 -t
sudo apache2ctl configtest
```

before reloading services.

## 26.9 Never globally return a site to `www-data`

The hardened design depends on per-site Linux ownership and PHP execution identities.

---

# 27. Validation commands useful to the application

## Site user

```bash
id "$SITEUSER"
```

## Site permissions

```bash
namei -l "$SITEPATH"
find "$SITEPATH" -maxdepth 2 -printf '%M %u %g %p\n' | head
```

## PHP-FPM pool

```bash
sudo grep -n \
  "^\[.*\]\|^user\|^group\|^listen" \
  "/etc/php/8.3/fpm/pool.d/${SITEUSER}.conf"
```

A real example previously used:

```bash
sudo grep -n "^\[.*\]\|^user\|^group\|^listen" /etc/php/8.3/fpm/pool.d/*calit2*.conf
```

and it produced values including:

```text
1:[calit2]
2:user = calit2
3:group = calit2
5:listen = /run/php/php8.3-fpm-calit2.sock
6:listen.owner = www-data
```

## PHP-FPM config

```bash
sudo php-fpm8.3 -t
```

## Socket

```bash
sudo ls -l "/run/php/php8.3-fpm-${SITEUSER}.sock"
```

## Apache

```bash
sudo apache2ctl configtest
sudo apache2ctl -S
```

## WordPress

```bash
sudo -u "$SITEUSER" wp --path="$SITEPATH" core verify-checksums
sudo -u "$SITEUSER" wp --path="$SITEPATH" option get home
sudo -u "$SITEUSER" wp --path="$SITEPATH" option get siteurl
sudo -u "$SITEUSER" wp --path="$SITEPATH" plugin list
sudo -u "$SITEUSER" wp --path="$SITEPATH" theme list
```

---

# 28. Example: `calit2.org`

The project discussions give a useful concrete example.

## Filesystem

```text
/var/www/html/calit2.org
```

At one point ownership was shown as:

```text
calit2:webadmins
```

with restricted directory permissions.

## Apache

Known values:

```apache
ServerName calit2.org
DocumentRoot /var/www/html/calit2.org
```

## PHP-FPM

Known values:

```ini
[calit2]
user = calit2
group = calit2

listen = /run/php/php8.3-fpm-calit2.sock
listen.owner = www-data
```

Therefore the intended chain is:

```text
calit2.org
 -> Apache
 -> /var/www/html/calit2.org
 -> php8.3-fpm-calit2.sock
 -> PHP workers running as calit2
```

This is the pattern the management application should reproduce for newly migrated sites.

---

# 29. Example: `geh.ucsd.edu`

`geh.ucsd.edu` was important because it contained additional static/course content under the WordPress root.

An observed layout included:

```text
/var/www/html/geh.ucsd.edu/
    courses/
    index.php
    wp-admin/
    wp-content/
    wp-includes/
    ...
```

The site had ownership such as:

```text
geh:geh
```

with restrictive permissions.

This is an important application requirement:

> A migration cannot assume a WordPress site contains only standard WordPress directories.

The entire site document root must be preserved, including custom directories such as:

```text
courses/
```

unless explicitly excluded by configuration.

---

# 30. Production server evolution / IP warning

Historical commands reference Production hosts such as:

```text
10.160.34.102
10.160.34.170
```

Later project work was performed on a server identified as:

```text
ip-10-160-34-170
```

Do not use either IP as the application's permanent environment identifier.

The new system should store and invoke:

```text
EC2 instance ID
```

through SSM.

Private IP addresses may change as infrastructure is replaced.

The ALB/DNS layer should provide the stable frontend endpoint.

---

# 31. ALB and DNS behavior during site promotion

A normal Dev→Prod promotion changes the **content/application state**, not the environment routing.

For a site that is already configured:

```text
cfs10-dev.ucsd.edu
    -> Dev ALB
    -> Dev EC2

cfs10.ucsd.edu
    -> Prod ALB
    -> Prod EC2
```

Promoting Dev→Prod should normally:

```text
copy/restore Dev application content into the Prod site's existing slot
copy/transform Dev database into the Prod site's database
```

It should **not** repoint `cfs10.ucsd.edu` to the Dev ALB.

Likewise, Prod→Dev should not repoint the production domain.

This separation is fundamental to the architecture.

---

# 32. Automation scripts envisioned for the new project

The management layer can be decomposed into idempotent scripts/actions such as:

```text
site_preflight.sh
site_backup.sh
site_restore.sh
site_package.sh
site_database_export.sh
site_database_import.sh
site_configure_runtime.sh
site_validate.sh
site_promote_dev_to_prod.sh
site_sync_prod_to_dev.sh
```

The existing backup scripts are already known as:

```text
website_backup.sh
database_backup.sh
```

The new project may wrap them first, then refactor them later.

The orchestration logic should be in the application/Lambda; low-level host operations should remain small, parameterized, testable scripts.

---

# 33. SSM command execution design

The backend should invoke scripts with validated identifiers.

Conceptual request:

```json
{
  "site_id": "cfs10",
  "operation": "promote_dev_to_prod"
}
```

Backend:

```text
1. authenticate/authorize user
2. load cfs10 metadata
3. create job record
4. create Production backup
5. invoke SSM on source/target using stored EC2 instance IDs
6. collect CommandId
7. stream/poll status
8. update job steps
9. validate
10. complete or rollback
```

Do not accept arbitrary shell from the web UI.

---

# 34. Recommended SSM IAM boundaries

## Lambda/orchestrator

Should have only the permissions it needs, for example:

```text
ssm:SendCommand
ssm:GetCommandInvocation
ssm:ListCommandInvocations
```

scoped as tightly as practical to the QI managed instances/documents.

It may also need controlled access to:

```text
S3 backup/staging objects
Secrets Manager secrets
job/status storage
CloudWatch Logs
```

## EC2

EC2 has the SSM managed-instance role and only the additional S3/secret permissions required by the local scripts.

Avoid granting broad administrator permissions to EC2 simply because automation runs there.

---

# 35. Malware/security context that matters to migrations

The migration/restore application is not merely a convenience tool. It is part of the security architecture.

The project previously experienced compromise/cross-site infection risk associated with WordPress plugins and shared permissions.

Therefore a promotion should be able to include security gates such as:

```text
WordPress core checksum verification
plugin inventory
theme inventory
unexpected PHP in uploads check
world-writable file check
known malware scan
Apache/PHP-FPM permission validation
```

Do not blindly promote a known-compromised Dev site into Production.

---

# 36. Site inventory should replace the old Excel dependency

The historical process noted that database names would be kept in an Excel sheet.

The new application should make the site inventory authoritative.

At minimum store:

```text
site ID
business/display name

Dev domain
Prod domain

Dev EC2 instance ID
Prod EC2 instance ID

Dev document root
Prod document root

Dev Linux user/group
Prod Linux user/group

Dev PHP-FPM pool/socket
Prod PHP-FPM pool/socket

Dev database host
Dev database name
Dev DB secret reference

Prod database host
Prod database name
Prod DB secret reference

backup S3 prefix
enabled/disabled status

Apache site config name
expected PHP version
```

Optional:

```text
ALB target group/routing information
health-check URL
maintenance mode behavior
custom migration exclusions
custom post-deploy commands
site owner/contact
```

---

# 37. Important distinction: site URL vs filesystem path vs database name vs Linux user

These values are related but must never be treated as interchangeable.

Example:

```text
Prod domain:
  arches.net

Dev directory:
  arches-dev.ucsd.edu

Prod document root:
  /var/www/html/arches.net

Linux user:
  arches

Database:
  may have another explicit name
```

The historical command:

```bash
sudo mv arches-dev.ucsd.edu /var/www/html/arches.net
```

demonstrates why simply deriving all metadata from a domain string will fail.

---

# 38. Rollback design

Every Production deployment should produce a rollback package before activation.

A job should know:

```text
old file backup
old database backup
old wp-config/environment values
old active release
new release
```

Rollback should be a first-class operation:

```text
rollback(job_id)
```

not a manual emergency procedure.

The application should preserve the last known-good Production state until the new deployment passes health checks.

---

# 39. Suggested deployment state machine

```text
QUEUED
  |
  v
PREFLIGHT
  |
  v
BACKING_UP_TARGET
  |
  v
EXPORTING_SOURCE
  |
  v
STAGING_FILES
  |
  v
IMPORTING_DATABASE
  |
  v
TRANSFORMING_CONFIG
  |
  v
CONFIGURING_RUNTIME
  |
  v
VALIDATING
  |
  v
ACTIVATING
  |
  v
POST_CHECK
  |
  +----> SUCCEEDED

Any stage failure
  |
  +----> FAILED
            |
            +----> ROLLBACK_AVAILABLE / ROLLING_BACK
```

---

# 40. Known environment facts vs items still to verify

## Confirmed

- QI hosts many WordPress sites on AWS.
- Development and Production are separate environments.
- Dev ALB discussed:
  `qi-dev-1299778415.us-west-2.elb.amazonaws.com`
- Prod ALB discussed:
  `qi-production-1705379230.us-west-2.elb.amazonaws.com`
- Ubuntu EC2 hosts run Apache/PHP.
- Hardened environment uses PHP 8.3 FPM.
- per-site Linux identities are used.
- per-site PHP-FPM pools/sockets are used.
- Apache routes a site to its PHP-FPM socket.
- site-specific filesystem ownership is part of the security isolation.
- SSM is intended for EC2 management/automation.
- Lambda/Python is intended to invoke host automation.
- RDS/MySQL stores WordPress DBs.
- backups include website files and SQL databases.
- backups are stored in S3.
- backup/restore is required by individual site/date.
- Dev→Prod and Prod→Dev are required management actions.
- `webadmins` has been discussed/used for administrator access.
- historical shared `www-data` ownership is no longer the desired isolation model.
- WordPress uploads execution is a hardening concern.
- WP-CLI is used for checks and administration.

## Verify before hard-coding

- actual current Dev EC2 instance ID(s);
- actual current Prod EC2 instance ID(s);
- whether `10.160.34.170` is still the active Prod private IP;
- current Dev RDS endpoint;
- whether `proddb.qiaws.edu` remains the current Production RDS endpoint;
- exact DB name/user mapping for every site;
- exact S3 backup bucket and object naming convention;
- existing backup script arguments/behavior;
- exact `webadmins` write policy;
- exact PHP-FPM `pm.*` tuning values;
- exact Apache vhost template used on the new server;
- whether TLS terminates only at ALB or also on Apache;
- ALB target group configuration;
- WAF placement/current rules;
- health-check paths;
- whether all sites have a one-to-one Linux user mapping;
- exceptions such as multiple related domains sharing a Linux identity;
- exact restore retention policy.

---

# 41. Design rule for the new project's AI/Codex context

When implementing QI management code, follow these rules:

1. **Do not revert to shared `www-data` PHP execution.**
2. **Do not infer site metadata when it can be stored explicitly.**
3. **Do not embed database passwords or SSH keys.**
4. **Use SSM instead of application-managed SSH.**
5. **Treat Production replacement as transactional: backup → stage → validate → activate.**
6. **Use the site's Linux identity for WP-CLI/PHP operations.**
7. **Preserve custom directories inside a site's web root.**
8. **Use serialized-safe WordPress URL replacement.**
9. **Validate Apache and PHP-FPM configuration before reload.**
10. **Maintain audit history for every operation.**
11. **Make scripts idempotent.**
12. **Provide rollback for every Production-changing operation.**
13. **Do not expose arbitrary command/path execution through the UI/API.**
14. **Use instance IDs rather than hard-coded private IPs.**
15. **Keep Dev and Prod routing separate; promoting content does not mean switching ALBs.**

---

# 42. Short architecture summary for agents

Use this paragraph when an AI agent needs a condensed understanding of the project:

> QI operates many WordPress sites in separate AWS Development and Production environments behind separate ALBs. WordPress runs on Ubuntu EC2 with Apache and PHP 8.3-FPM and uses RDS/MySQL for databases. The hardened hosting model isolates sites by assigning each site its own Linux identity and PHP-FPM pool/Unix socket; Apache maps each domain/document root to that site's socket so compromised PHP in one site cannot freely modify another site's files. Dev→Prod and Prod→Dev currently represent a file + database migration plus environment/domain transformation, not a DNS/ALB swap. The historical process used manual SSH/SSM, SCP, mysqldump/import, destructive file replacement, URL edits, and `www-data` permissions. The new management application should replace that with audited Lambda→SSM orchestration, S3-backed site/date backups, explicit site metadata, backup-before-change, staged activation, per-site permissions/FPM configuration, WordPress-safe domain replacement, validation, and rollback.

---

# 43. Current end goal

The target user experience should eventually be as simple as:

```text
Select site: cfs10
Action: Promote Dev to Production
[Deploy]
```

while the backend safely performs:

```text
preflight
→ current Prod backup
→ Dev file export
→ Dev DB export
→ Production staging
→ DB import
→ Dev-domain → Prod-domain transformation
→ Prod credentials/config
→ per-site Linux ownership
→ PHP-FPM pool/socket validation
→ Apache validation
→ security/WordPress checks
→ activation
→ health check
→ audit
```

And similarly:

```text
Select site: cfs10
Action: Restore Production
Date: 2026-08-01
[Restore]
```

without exposing shell access, database admin credentials, SSH private keys, or unrestricted filesystem commands to the operator.

---

# 44. Source notes

This context was assembled from the QI project discussions and uploaded project material, including:

- historical Dev→Prod instructions supplied by the project owner;
- discussions of per-site Ubuntu users;
- discussions of Apache and PHP 8.3-FPM per-site sockets;
- the `calit2.org` Apache/PHP-FPM troubleshooting history;
- the `geh.ucsd.edu` custom `courses/` path permission issue;
- QI backup/restore architecture planning;
- SSM/Lambda automation planning;
- malware/security cleanup discussions;
- observed backup cron/script names;
- the project requirement to separate Dev and Production domains/ALBs.

Where exact historical configuration was unavailable, this document labels reconstructed material as **CURRENT TARGET**, **INFERRED**, or **VERIFY** rather than pretending it was copied verbatim.
