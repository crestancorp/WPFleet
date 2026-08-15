"""Realistic secret-bearing lines and secret literals for inverted redaction testing.

Closes C3 (finding from sprint1_feedback.md).
Includes all 7 rows from the feedback leak table and ~20 realistic fixtures covering:
- WordPress defines (DB_PASSWORD, salts, auth keys)
- HTTP Authorization headers (Bearer, Basic)
- Cookies (Set-Cookie, Cookie)
- URI-embedded credentials (mysql, postgres, redis, amqp, https, ftp)
- MySQL CLI forms (-p<value>, MYSQL_PWD=, --password=)
- AWS key material (AKIA, ASIA, secret_access_key, session_token)
- Generic connection strings & env variables (PGPASSWORD, REDIS_PASSWORD, etc.)
- Multi-line Private Keys (RSA, OpenSSH, EC)
"""
from typing import List, Tuple

# All 7 rows from sprint1_feedback.md C3 leak table
FEEDBACK_LEAK_ROWS: List[Tuple[str, List[str]]] = [
    (
        "define('DB_PASSWORD', 'Sup3rS3cret');",
        ["Sup3rS3cret"],
    ),
    (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.do_not_leak",
        ["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9", "do_not_leak"],
    ),
    (
        "Set-Cookie: wordpress_logged_in_abc=admin%7C1234%7Cdeadbeef; path=/",
        ["admin%7C1234%7Cdeadbeef"],
    ),
    (
        "mysql://wpuser:Sup3rS3cret@prod-db.xyz.rds.amazonaws.com:3306/wp",
        ["Sup3rS3cret"],
    ),
    (
        "mysql -uwp -pSup3rS3cret wordpress_db",
        ["Sup3rS3cret"],
    ),
    (
        "MYSQL_PWD=Sup3rS3cret mysqldump wordpress",
        ["Sup3rS3cret"],
    ),
    (
        "AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        ["wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"],
    ),
]

# ~25 realistic secret-bearing fixture lines with their secret literals
SECRET_FIXTURE_PAIRS: List[Tuple[str, List[str]]] = [
    # --- Feedback rows ---
    (
        "define('DB_PASSWORD', 'Sup3rS3cret');",
        ["Sup3rS3cret"],
    ),
    (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.do_not_leak",
        ["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9", "do_not_leak"],
    ),
    (
        "Set-Cookie: wordpress_logged_in_abc=admin%7C1234%7Cdeadbeef; path=/",
        ["admin%7C1234%7Cdeadbeef"],
    ),
    (
        "mysql://wpuser:Sup3rS3cret@prod-db.xyz.rds.amazonaws.com:3306/wp",
        ["Sup3rS3cret"],
    ),
    (
        "mysql -uwp -pSup3rS3cret wordpress_db",
        ["Sup3rS3cret"],
    ),
    (
        "MYSQL_PWD=Sup3rS3cret mysqldump wordpress",
        ["Sup3rS3cret"],
    ),
    (
        "AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        ["wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"],
    ),
    # --- Additional Cookie shapes ---
    (
        "Cookie: PHPSESSID=38fj2948fj2secretcookie; wpfleet_session=secret_session_token_xyz99",
        ["38fj2948fj2secretcookie", "secret_session_token_xyz99"],
    ),
    (
        "set-cookie: session_id=topsecretcookieval12345; Secure; HttpOnly",
        ["topsecretcookieval12345"],
    ),
    # --- Additional URI-embedded credentials ---
    (
        "postgres://dbadmin:P@ssw0rd_Postgres_99!@10.0.1.25:5432/app_db",
        ["P@ssw0rd_Postgres_99!"],
    ),
    (
        "redis://:RedisAuthP@ssw0rd_99@cache-node1.wpfleet.internal:6379/0",
        ["RedisAuthP@ssw0rd_99"],
    ),
    (
        "amqp://rabbituser:r@bb1tPass_Secret@mq.local:5672//",
        ["r@bb1tPass_Secret"],
    ),
    (
        "https://deployer:ghp_SuperSecretGitToken1234567890@github.com/org/repo.git",
        ["ghp_SuperSecretGitToken1234567890"],
    ),
    (
        "ftp://ftpuser:FtpSecretPassword_456@ftp.wpfleet.local:21/public_html",
        ["FtpSecretPassword_456"],
    ),
    (
        "mysqli://wp_app_user:MySqliPassSecret!@db.internal:3306/production",
        ["MySqliPassSecret!"],
    ),
    # --- Additional MySQL CLI forms ---
    (
        "mysqldump -u root -pDumpSecretP@ss987 wp_database > backup.sql",
        ["DumpSecretP@ss987"],
    ),
    (
        "mysql -u admin -p'QuotedSecretPass_555' production_wp",
        ["QuotedSecretPass_555"],
    ),
    (
        "wp db check --password='ComplexCliPassword_321'",
        ["ComplexCliPassword_321"],
    ),
    # --- Additional AWS key material ---
    (
        "export AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE",
        ["AKIAIOSFODNN7EXAMPLE"],
    ),
    (
        "export AWS_ACCESS_KEY_ID=ASIAIOSFODNN7EXAMPLL",
        ["ASIAIOSFODNN7EXAMPLL"],
    ),
    (
        "aws_secret_access_key = vZaLrXUtnFEMI/K7MDENG/bPxRfiCYNEWSECRETKEY",
        ["vZaLrXUtnFEMI/K7MDENG/bPxRfiCYNEWSECRETKEY"],
    ),
    (
        "AWS_SESSION_TOKEN=AQoDYXdzEJr1111111111111111111111111111111111111111111111111111111EXAMPLE",
        ["AQoDYXdzEJr1111111111111111111111111111111111111111111111111111111EXAMPLE"],
    ),
    # --- WordPress Salts and Keys ---
    (
        "define('AUTH_KEY', 'put-your-unique-phrase-here-auth-key-secret-12345');",
        ["put-your-unique-phrase-here-auth-key-secret-12345"],
    ),
    (
        "define('SECURE_AUTH_SALT', 'unique-salt-phrase-for-secure-auth-998877665544');",
        ["unique-salt-phrase-for-secure-auth-998877665544"],
    ),
    (
        "define('LOGGED_IN_KEY', 'logged_in_key_secret_hash_value_aabbccdd');",
        ["logged_in_key_secret_hash_value_aabbccdd"],
    ),
    # --- Basic Auth & Generic Passwords ---
    (
        "Authorization: Basic d3B1c2VyOlN1cDNyUzNjcmV0UGFzczEyMw==",
        ["d3B1c2VyOlN1cDNyUzNjcmV0UGFzczEyMw=="],
    ),
    (
        "export DB_PASSWORD='ExportedEnvSecretPass_789'",
        ["ExportedEnvSecretPass_789"],
    ),
    (
        'PGPASSWORD="MyPostgresEnvPass_4321" psql -h localhost -U postgres',
        ["MyPostgresEnvPass_4321"],
    ),
    (
        "REDIS_PASSWORD=CacheServerSuperSecret99 redis-cli ping",
        ["CacheServerSuperSecret99"],
    ),
    # --- Private Keys ---
    (
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA0Y1xRSASecretPrivateKeyMaterialHere12345\n-----END RSA PRIVATE KEY-----",
        ["RSASecretPrivateKeyMaterialHere12345"],
    ),
    (
        "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAOpenSSHSecretDataMaterialHere9999\n-----END OPENSSH PRIVATE KEY-----",
        ["OpenSSHSecretDataMaterialHere9999"],
    ),
]

# Separate lists
SECRET_LINES: List[str] = [pair[0] for pair in SECRET_FIXTURE_PAIRS]
SECRET_LITERALS: List[str] = [secret for pair in SECRET_FIXTURE_PAIRS for secret in pair[1]]

# Non-secret metadata lines and components that MUST be preserved intact
NON_SECRET_METADATA_LINES: List[str] = [
    "WordPress 6.4.2 discovered at /var/www/html/site1",
    "Database host: rds-wp.internal:3306",
    "Database name: wp_production",
    "Database user: wp_app_user",
    "Table prefix: wp_",
    "Plugins: woocommerce (8.5.1), contact-form-7 (5.8.7)",
    "DocumentRoot: /var/www/html/site1",
    "Apache vhost: /etc/apache2/sites-enabled/site1.conf",
    "HTTP 200 OK response from health check",
    "define('DB_USER', 'wp_db_user');",
    "define('DB_HOST', 'db.internal.wpfleet.local:3306');",
    "define('DB_NAME', 'production_db');",
    "define('DB_CHARSET', 'utf8mb4');",
    "define('DB_COLLATE', '');",
    "export DB_HOST=rds-primary.cluster-xyz.us-west-2.rds.amazonaws.com",
    "export DB_USER=wp_app_master",
    "export DB_NAME=wpfleet_main",
    "-----BEGIN PUBLIC KEY-----\nMIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA0Y1xPublicRSAKeyMaterial\n-----END PUBLIC KEY-----",
]
