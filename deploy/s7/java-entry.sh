#!/bin/sh
set -eu
umask 077

if [ "${AFTER_SALES_AUTH_MODE:-}" != sa-token ] ||
   [ "${SPRING_PROFILES_ACTIVE:-}" != business-mysql ] ||
   [ "${FAQ_INDEX_SYNC_ENABLED:-}" != false ] ||
   [ "${MYSQL_USER:-}" != s7_app ]; then
    echo 'S7 requires the isolated Mock login configuration.' >&2
    exit 1
fi
case "${MYSQL_JDBC_URL:-}" in
    'jdbc:mysql://mysql:3306/after_sales_s7?'*) ;;
    *) echo 'S7 requires its dedicated MySQL service and schema.' >&2; exit 1 ;;
esac
AFTER_SALES_INTERNAL_TOKEN=$(cat /run/secrets/internal_token)
MYSQL_PASSWORD=$(cat /run/secrets/mysql_password)
unset AFTER_SALES_ADMIN_PASSWORD
if [ -f /run/secrets/admin_password ]; then
    AFTER_SALES_ADMIN_PASSWORD=$(cat /run/secrets/admin_password)
    export AFTER_SALES_ADMIN_PASSWORD
fi
export AFTER_SALES_INTERNAL_TOKEN MYSQL_PASSWORD
exec setpriv --reuid=10001 --regid=10001 --clear-groups java -jar /opt/s7/portal.jar
