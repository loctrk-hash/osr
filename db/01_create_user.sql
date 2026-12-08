-- Template: scripts/init_db.sh replaces __APP_DB_PASSWORD__ before applying.
-- Never commit a real password to this file.
--
-- osr_pyuser gets DML only. Schema changes are performed by the MySQL
-- administrator (or a future migration user), not by the application user.

CREATE USER IF NOT EXISTS 'osr_pyuser'@'localhost'
  IDENTIFIED BY '__APP_DB_PASSWORD__';
CREATE USER IF NOT EXISTS 'osr_pyuser'@'127.0.0.1'
  IDENTIFIED BY '__APP_DB_PASSWORD__';

-- Keep the password in sync when the script is re-run.
ALTER USER 'osr_pyuser'@'localhost'
  IDENTIFIED BY '__APP_DB_PASSWORD__';
ALTER USER 'osr_pyuser'@'127.0.0.1'
  IDENTIFIED BY '__APP_DB_PASSWORD__';

GRANT SELECT, INSERT, UPDATE, DELETE ON osr_DB.* TO 'osr_pyuser'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON osr_DB.* TO 'osr_pyuser'@'127.0.0.1';
