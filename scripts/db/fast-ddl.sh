#!/usr/bin/env bash
# =============================================================
# Temporarily speed up MySQL schema creation (Keycloak's first start).
#
# On Docker Desktop for Windows every disk flush is slow, so Keycloak's
# first start (hundreds of ALTER TABLE statements) can take over 20 minutes.
# "on" relaxes two durability settings at runtime; "off" restores the safe
# defaults. Nothing is written to configuration files, and a MySQL restart
# also restores the defaults automatically.
#
#   docker compose exec mysql bash /opt/blueportal/db/fast-ddl.sh on
#   docker compose up -d keycloak        # wait until "healthy"
#   docker compose exec mysql bash /opt/blueportal/db/fast-ddl.sh off
#
# While "on", a crash of the computer (not of MySQL) could lose up to one
# second of committed transactions. Only use it during first-time setup.
# =============================================================
. /opt/blueportal/db/lib.sh

case "${1:-}" in
  on)
    mysql_root -e "SET GLOBAL innodb_flush_log_at_trx_commit=2; SET GLOBAL sync_binlog=0;"
    log "Fast schema creation ON (temporary). Run 'fast-ddl.sh off' when Keycloak is healthy." ;;
  off)
    mysql_root -e "SET GLOBAL innodb_flush_log_at_trx_commit=1; SET GLOBAL sync_binlog=1;"
    log "Safe defaults restored." ;;
  status) ;;
  *) fail "Usage: fast-ddl.sh on|off|status" ;;
esac
mysql_root -N -e "SELECT CONCAT('innodb_flush_log_at_trx_commit=', @@innodb_flush_log_at_trx_commit, '  sync_binlog=', @@sync_binlog)" \
  | sed 's/^/    /'
