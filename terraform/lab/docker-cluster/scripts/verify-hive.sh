#!/usr/bin/env bash
# Run from the client network using the same JDBC URL as Hive users.
set -euo pipefail

: "${HIVE_JDBC_URL:?Set HIVE_JDBC_URL to the target HiveServer2 JDBC URL}"
command -v beeline >/dev/null
database="ambari_smoke_$(date +%s)_${RANDOM}_${RANDOM}"
beeline_args=(-u "$HIVE_JDBC_URL" --silent=true --showHeader=false --outputformat=tsv2 "$@")

beeline "${beeline_args[@]}" -e "CREATE DATABASE ${database}"
cleanup() {
  beeline "${beeline_args[@]}" -e "DROP DATABASE ${database} CASCADE"
}
trap cleanup EXIT

result=$(beeline "${beeline_args[@]}" -e "
  CREATE TABLE ${database}.probe (value STRING);
  INSERT INTO TABLE ${database}.probe VALUES ('ambari-hive-smoke-ok');
  SELECT value FROM ${database}.probe;
")
if ! grep -Fxq 'ambari-hive-smoke-ok' <<<"$result"; then
  printf 'Hive smoke test failed: expected row was not returned\n' >&2
  exit 1
fi
cleanup
trap - EXIT
printf 'Hive smoke test passed\n'
