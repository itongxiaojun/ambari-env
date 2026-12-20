#!/bin/bash
set -euo pipefail
BASE=/home/fireflyer/work/duckdb-nexus-1.0.0.2
NEXUS_URL=http://192.168.100.103:8081
NEXUS_AUTH_URL=http://127.0.0.1:8081
NETRC=$HOME/.config/nexus-streampark-upload.netrc
NEXUS_REPO=raw
PATH_PREFIX=ambari-env/duckdb/1.0.0.2
FILES=(duckdb-acceptance.md SHA256SUMS)
[ -f "${NETRC}" ] || { echo "Missing protected Nexus netrc" >&2; exit 1; }
auth=$(curl -sS --netrc-file "$NETRC" --max-time 30 -o /dev/null -w '%{http_code}' "$NEXUS_AUTH_URL/service/rest/v1/security/users")
[ "$auth" = "200" ] || { echo "Nexus authentication failed with HTTP ${auth}" >&2; exit 1; }
echo "Nexus authentication: HTTP ${auth}"
echo "== Existing-asset preflight"
for name in "${FILES[@]}"; do
  code=$(curl -sS --max-time 30 -o /dev/null -w '%{http_code}' "$NEXUS_URL/repository/${NEXUS_REPO}/${PATH_PREFIX}/${name}")
  if [ "$code" = "200" ]; then echo "Asset already exists, refusing to overwrite: ${PATH_PREFIX}/${name}" >&2; exit 1; fi
done
echo "preflight OK"
echo "== Upload final plugin documentation"
for name in "${FILES[@]}"; do
  [ -f "$BASE/$name" ] || { echo "Missing staging file: $name" >&2; exit 1; }
  code=$(curl -sS --netrc-file "$NETRC" --max-time 300 -o /tmp/duckdb-nexus-upload.out -w '%{http_code}' \
    -X POST "$NEXUS_AUTH_URL/service/rest/v1/components?repository=${NEXUS_REPO}" \
    -F "raw.directory=${PATH_PREFIX}" -F "raw.asset1=@${BASE}/${name}" -F "raw.asset1.filename=${name}")
  echo "  ${PATH_PREFIX}/${name} -> HTTP ${code}"
  case "$code" in 200|201|204) ;; *) echo "Upload failed for ${name}" >&2; head -c 400 /tmp/duckdb-nexus-upload.out >&2 || true; echo >&2; exit 1 ;; esac
done
echo "== Anonymous download and SHA-256 verification"
for name in "${FILES[@]}"; do
  expected=$(sha256sum "$BASE/$name" | awk '{print $1}')
  code=$(curl -sS --max-time 300 -o /tmp/duckdb-nexus-verify.bin -w '%{http_code}' "$NEXUS_URL/repository/${NEXUS_REPO}/${PATH_PREFIX}/${name}")
  [ "$code" = "200" ] || { echo "Anonymous GET failed: ${name} HTTP ${code}" >&2; exit 1; }
  observed=$(sha256sum /tmp/duckdb-nexus-verify.bin | awk '{print $1}')
  [ "$expected" = "$observed" ] || { echo "Digest mismatch: ${PATH_PREFIX}/${name}" >&2; exit 1; }
  size=$(stat -c '%s' /tmp/duckdb-nexus-verify.bin)
  echo "  ${PATH_PREFIX}/${name}: HTTP ${code}, ${size} bytes, SHA-256 ${observed}"
done
rm -f /tmp/duckdb-nexus-upload.out /tmp/duckdb-nexus-verify.bin
echo "== Done"
echo "Plugin: ${NEXUS_URL}/repository/${NEXUS_REPO}/${PATH_PREFIX}/"
