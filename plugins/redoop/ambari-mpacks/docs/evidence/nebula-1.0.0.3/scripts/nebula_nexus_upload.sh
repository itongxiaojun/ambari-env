#!/bin/bash
set -euo pipefail

STAGE=/home/fireflyer/work/nebula-nexus-1.0.0.3
NEXUS_URL=http://192.168.100.103:8081
NEXUS_AUTH_URL=http://127.0.0.1:8081
NETRC=$HOME/.config/nexus-streampark-upload.netrc
NEXUS_REPO=raw
PATH_PREFIX=ambari-env/nebula/1.0.0.3
FILES=(
  nebula-1.0.0.3.tar.gz
  nebula.bundle.tar.gz
  README.md
  LICENSE
  NOTICE
  nebula-acceptance.md
  nebula-redoop92-autostart.md
  SHA256SUMS
)

[ -f "$NETRC" ] || { echo "Missing protected Nexus netrc" >&2; exit 1; }

auth=$(curl -sS --netrc-file "$NETRC" --max-time 30 -o /dev/null -w '%{http_code}' \
  "$NEXUS_AUTH_URL/service/rest/v1/security/users")
if [ "$auth" != "200" ]; then
  echo "Nexus authentication failed with HTTP ${auth}" >&2
  exit 1
fi
echo "Nexus authentication: HTTP ${auth}"

echo "== Existing-asset preflight"
for name in "${FILES[@]}"; do
  code=$(curl -sS --max-time 30 -o /dev/null -w '%{http_code}' \
    "$NEXUS_URL/repository/${NEXUS_REPO}/${PATH_PREFIX}/${name}")
  if [ "$code" = "200" ]; then
    echo "Asset already exists, refusing to overwrite: ${PATH_PREFIX}/${name}" >&2
    exit 1
  fi
done
echo "preflight OK"

echo "== Upload plugin archive, metadata and documentation"
for name in "${FILES[@]}"; do
  [ -f "$STAGE/$name" ] || { echo "Missing staging file: $STAGE/$name" >&2; exit 1; }
  code=$(curl -sS --netrc-file "$NETRC" --max-time 600 -o /tmp/nebula-nexus-upload.out -w '%{http_code}' \
    -X POST "$NEXUS_AUTH_URL/service/rest/v1/components?repository=${NEXUS_REPO}" \
    -F "raw.directory=${PATH_PREFIX}" \
    -F "raw.asset1=@${STAGE}/${name}" \
    -F "raw.asset1.filename=${name}")
  echo "  ${PATH_PREFIX}/${name} -> HTTP ${code}"
  case "$code" in
    200|201|204) ;;
    *) echo "Upload failed for ${name}" >&2; head -c 400 /tmp/nebula-nexus-upload.out >&2 || true; echo >&2; exit 1 ;;
  esac
done

echo "== Anonymous download and SHA-256 verification"
for name in "${FILES[@]}"; do
  expected=$(sha256sum "$STAGE/$name" | awk '{print $1}')
  code=$(curl -sS --max-time 300 -o /tmp/nebula-nexus-verify.bin -w '%{http_code}' \
    "$NEXUS_URL/repository/${NEXUS_REPO}/${PATH_PREFIX}/${name}")
  [ "$code" = "200" ] || { echo "Anonymous GET failed: ${name} HTTP ${code}" >&2; exit 1; }
  observed=$(sha256sum /tmp/nebula-nexus-verify.bin | awk '{print $1}')
  if [ "$expected" != "$observed" ]; then
    echo "Digest mismatch: ${PATH_PREFIX}/${name}" >&2
    exit 1
  fi
  size=$(stat -c '%s' /tmp/nebula-nexus-verify.bin)
  echo "  ${PATH_PREFIX}/${name}: HTTP ${code}, ${size} bytes, SHA-256 ${observed}"
done

echo "== Verify uploaded SHA256SUMS manifest"
verify_dir=$(mktemp -d /tmp/nebula-nexus-check.XXXXXX)
for name in nebula-1.0.0.3.tar.gz nebula.bundle.tar.gz README.md LICENSE NOTICE nebula-acceptance.md nebula-redoop92-autostart.md SHA256SUMS; do
  curl -sS --max-time 300 -o "${verify_dir}/${name}" \
    "$NEXUS_URL/repository/${NEXUS_REPO}/${PATH_PREFIX}/${name}"
done
( cd "$verify_dir" && sha256sum -c SHA256SUMS )
rm -rf "$verify_dir"
rm -f /tmp/nebula-nexus-upload.out /tmp/nebula-nexus-verify.bin

echo "== Done"
echo "Plugin: ${NEXUS_URL}/repository/${NEXUS_REPO}/${PATH_PREFIX}/"
