#!/bin/bash
set -euo pipefail

PLUGIN_BASE=/home/fireflyer/work/duckdb-nexus-1.0.0.2
PROGRAM_BASE=/home/fireflyer/work/duckdb-nexus-2.0.1
NEXUS_URL=http://192.168.100.103:8081
NEXUS_AUTH_URL=http://127.0.0.1:8081
NETRC=$HOME/.config/nexus-streampark-upload.netrc
NEXUS_REPO=raw
PLUGIN_PATH=ambari-env/duckdb/1.0.0.2
PROGRAM_PATH=ambari-env/duckdb/2.0.1
[ -f "${NETRC}" ] || { echo "Missing protected Nexus netrc" >&2; exit 1; }

PLUGIN_FILES=(
  duckdb-1.0.0.2.tar.gz
  duckdb.bundle.tar.gz
  README.md
  INSTALL.md
  LICENSE
  NOTICE
)
PROGRAM_FILES=(
  duckdb-cli-linux-amd64.tar.gz
  duckdb-cli-linux-amd64.tar.gz.sha256
  duckdb-cli-linux-amd64.tar.gz.sha512
  quack.duckdb_extension.gz
  quack.duckdb_extension.gz.sha256
  quack.duckdb_extension.gz.sha512
  httpfs.duckdb_extension.gz
  httpfs.duckdb_extension.gz.sha256
  httpfs.duckdb_extension.gz.sha512
  README.md
  LICENSE
  NOTICE
  SHA256SUMS
  SHA512SUMS
)

auth=$(curl -sS --netrc-file "$NETRC" --max-time 30 -o /dev/null -w '%{http_code}' \
  "$NEXUS_AUTH_URL/service/rest/v1/security/users")
if [ "$auth" != "200" ]; then
  echo "Nexus authentication failed with HTTP ${auth}" >&2
  exit 1
fi
echo "Nexus authentication: HTTP ${auth}"

echo "== Existing-asset preflight"
for item in "PLUGIN:${PLUGIN_PATH}:${PLUGIN_FILES[*]}" "PROGRAM:${PROGRAM_PATH}:${PROGRAM_FILES[*]}"; do
  kind=${item%%:*}
  rest=${item#*:}
  path=${rest%%:*}
  names=${rest#*:}
  for name in $names; do
    code=$(curl -sS --max-time 30 -o /dev/null -w '%{http_code}' \
      "$NEXUS_URL/repository/${NEXUS_REPO}/${path}/${name}")
    if [ "$code" = "200" ]; then
      echo "Asset already exists, refusing to overwrite: ${path}/${name}" >&2
      exit 1
    fi
  done
done
echo "preflight OK"

upload_one() {
  local base=$1 path=$2 name=$3
  [ -f "$base/$name" ] || { echo "Missing staging file: $base/$name" >&2; exit 1; }
  local code
  code=$(curl -sS --netrc-file "$NETRC" --max-time 600 -o /tmp/duckdb-nexus-upload.out -w '%{http_code}' \
    -X POST "$NEXUS_AUTH_URL/service/rest/v1/components?repository=${NEXUS_REPO}" \
    -F "raw.directory=${path}" \
    -F "raw.asset1=@${base}/${name}" \
    -F "raw.asset1.filename=${name}")
  echo "  ${path}/${name} -> HTTP ${code}"
  case "$code" in
    200|201|204) ;;
    *) echo "Upload failed for ${name}" >&2; head -c 400 /tmp/duckdb-nexus-upload.out >&2 || true; echo >&2; exit 1 ;;
  esac
}

echo "== Upload plugin metadata and package"
for name in "${PLUGIN_FILES[@]}"; do upload_one "$PLUGIN_BASE" "$PLUGIN_PATH" "$name"; done

echo "== Upload DuckDB program artifacts"
for name in "${PROGRAM_FILES[@]}"; do upload_one "$PROGRAM_BASE" "$PROGRAM_PATH" "$name"; done

verify_one() {
  local base=$1 path=$2 name=$3
  local expected code observed size
  expected=$(sha256sum "$base/$name" | awk '{print $1}')
  code=$(curl -sS --max-time 600 -o /tmp/duckdb-nexus-verify.bin -w '%{http_code}' \
    "$NEXUS_URL/repository/${NEXUS_REPO}/${path}/${name}")
  [ "$code" = "200" ] || { echo "Anonymous GET failed: ${name} HTTP ${code}" >&2; exit 1; }
  observed=$(sha256sum /tmp/duckdb-nexus-verify.bin | awk '{print $1}')
  if [ "$expected" != "$observed" ]; then
    echo "Digest mismatch: ${path}/${name}" >&2
    exit 1
  fi
  size=$(stat -c '%s' /tmp/duckdb-nexus-verify.bin)
  echo "  ${path}/${name}: HTTP ${code}, ${size} bytes, SHA-256 ${observed}"
}

echo "== Anonymous download and SHA-256 verification"
for name in "${PLUGIN_FILES[@]}"; do verify_one "$PLUGIN_BASE" "$PLUGIN_PATH" "$name"; done
for name in "${PROGRAM_FILES[@]}"; do verify_one "$PROGRAM_BASE" "$PROGRAM_PATH" "$name"; done

rm -f /tmp/duckdb-nexus-upload.out /tmp/duckdb-nexus-verify.bin
echo "== Done"
echo "Plugin:  ${NEXUS_URL}/repository/${NEXUS_REPO}/${PLUGIN_PATH}/"
echo "Program: ${NEXUS_URL}/repository/${NEXUS_REPO}/${PROGRAM_PATH}/"
