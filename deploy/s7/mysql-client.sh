#!/bin/sh
set -eu
export MYSQL_PWD="$(cat /run/secrets/mysql_password)"
command=$1
shift
case "$command" in
    mysql|mysqldump) exec "$command" --protocol=TCP -h 127.0.0.1 --user="$MYSQL_USER" "$@" "$MYSQL_DATABASE" ;;
    *) exit 2 ;;
esac
