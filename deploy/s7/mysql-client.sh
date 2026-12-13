#!/bin/sh
set -eu
export MYSQL_PWD="$(cat /run/secrets/mysql_password)"
command=$1
shift
# The shared infrastructure probe checks authenticated MySQL connectivity.
# Only this exact probe can omit the database. Dumps and application queries keep their schema.
if [ "$command" = mysql ] && [ "$#" -eq 4 ] && [ "$1" = --batch ] &&
   [ "$2" = --skip-column-names ] && [ "$3" = -e ] && [ "$4" = 'SELECT 1' ]; then
    exec mysql --protocol=TCP -h 127.0.0.1 --user="$MYSQL_USER" "$@"
fi
case "$command" in
    mysql|mysqldump) exec "$command" --protocol=TCP -h 127.0.0.1 --user="$MYSQL_USER" "$@" "$MYSQL_DATABASE" ;;
    *) exit 2 ;;
esac
