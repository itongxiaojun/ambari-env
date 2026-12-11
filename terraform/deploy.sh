#!/usr/bin/env bash
set -euo pipefail

: "${SSH_TARGET:?SSH target is required}"
: "${DIRECTORY:?Directory type is required}"
: "${DIRECTORY_IMAGE:?Container image is required}"

remote_args=$(printf '%q ' "$DIRECTORY" "$DIRECTORY_IMAGE" "${EXTERNAL_IPA:-}")
{
  cat <<'REMOTE'
set -euo pipefail
directory=$1
image=$2
external_ipa=$3
network=ambari-community330-ranger24-c8ff793a-net
state_root=/opt/ambari-community/run-ranger24
umask 077

# The installer follows this function declaration in the SSH input stream.
install_security() (
REMOTE
  cat ../scripts/ops/security-onboard.sh
  cat <<'REMOTE'
)
install_security preflight

ensure_running() {
  local name=$1 mount_path=$2 target_path=$3
  if ! docker container inspect "$name" >/dev/null 2>&1; then
    return 1
  fi
  local existing_image existing_mount
  existing_image=$(docker inspect --format '{{.Config.Image}}' "$name")
  existing_mount=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "'"$target_path"'"}}{{.Source}}{{end}}{{end}}' "$name")
  if [[ $existing_image != "$image" || $existing_mount != "$mount_path" ]]; then
    echo "$name exists with a different image or data path; migrate it explicitly." >&2
    exit 1
  fi
  local network_match running
  network_match=$(docker inspect --format '{{with index .NetworkSettings.Networks "'"$network"'"}}yes{{end}}' "$name")
  if [[ $network_match != yes ]]; then
    echo "$name exists outside the expected Docker network." >&2
    exit 1
  fi
  running=$(docker inspect --format '{{.State.Running}}' "$name")
  if [[ $running != true ]]; then
    if [[ $name == security-freeipa ]]; then
      sudo -n systemctl start ambarisecurity.slice || exit 1
    fi
    docker start "$name" >/dev/null || exit 1
  fi
}

preserve_failed_freeipa() {
  local name=security-freeipa properties existing_data archive
  if ! docker container inspect "$name" >/dev/null 2>&1; then
    return
  fi
  properties=$(docker inspect --format '{{.State.Status}}:{{.State.ExitCode}}:{{.HostConfig.CgroupParent}}:{{.Config.Image}}' "$name")
  existing_data=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}' "$name")
  if [[ $properties != "exited:255::$image" || $existing_data != "$IPA_STATE_DIR" ]]; then
    return
  fi
  archive="$name-legacy-$(date -u +%Y%m%dT%H%M%S)-$$"
  docker rename "$name" "$archive"
  if ! mv -T -- "$IPA_STATE_DIR" "$state_root/$archive"; then
    docker rename "$archive" "$name"
    return 1
  fi
  echo "Saved the failed container as $archive and its original data at $state_root/$archive."
}

repair_freeipa_memory_probe() {
  local options="$IPA_STATE_DIR/ipa-server-install-options"
  local log="$IPA_STATE_DIR/var/log/ipa-server-configure-first.log"
  if [[ -w $options && -r $log ]] &&
    [[ $(docker inspect --format '{{.State.Status}}:{{.State.ExitCode}}:{{.HostConfig.CgroupParent}}' security-freeipa 2>/dev/null) == exited:123:ambarisecurity.slice ]] &&
    grep -Fq 'Unable to determine the amount of available RAM' "$log" &&
    ! grep -Fxq -- '--skip-mem-check' "$options"; then
    printf '%s\n' --skip-mem-check >> "$options"
    echo 'Adjusted the failed FreeIPA installer options to bypass the container memory probe.'
  fi
}

require_running() {
  local name=$1 state
  state=$(docker inspect --format '{{.State.Status}} (exit {{.State.ExitCode}})' "$name")
  if [[ $state != running* ]]; then
    echo "$name: $state. Inspect Docker and service logs before retrying." >&2
    exit 1
  fi
}

check_ipa_agents() {
  local fqdn=$1 role container
  for role in controller worker2 worker3; do
    container="ambari-community330-ranger24-c8ff793a-$role-1"
    docker exec "$container" getent hosts "$fqdn"
    docker exec "$container" timeout 5 bash -c 'exec 3<>"/dev/tcp/$1/88"' _ "$fqdn"
  done
}

check_ipa_ticket() {
  docker exec -i security-freeipa bash -se -- "$IPA_FQDN" "$IPA_REALM" <<'KERBEROS'
umask 077
cache_dir=$(mktemp -d)
export KRB5CCNAME="FILE:$cache_dir/ccache"
trap 'rm -f -- "$cache_dir/ccache"; rmdir -- "$cache_dir"' EXIT
principal="host/$1@$2"
timeout 20 kinit -k -t /etc/krb5.keytab "$principal"
timeout 20 kvno "$principal"
klist
KERBEROS
}

case "$directory" in
  openldap)
    export LDAP_FQDN=ldap.security.lab.test LDAP_DOMAIN=security.lab.test
    export LDAP_STATE_DIR="$state_root/security-ldap-lab" LDAP_IMAGE="$image"
    export LDAP_ENV_FILE="$LDAP_STATE_DIR/ldap.env" LDAP_CA_FILE="$LDAP_STATE_DIR/tls/ca.crt"
    if [[ ! -d $LDAP_STATE_DIR ]]; then
      install_security init-ldap-lab
    fi
    if ! ensure_running security-openldap "$LDAP_STATE_DIR/db" /var/lib/ldap; then
      install_security start-ldap
    fi
    for ((attempt = 1; attempt <= 30; attempt++)); do
      if timeout 10 docker exec -e LDAPTLS_CACERT=/container/service/slapd/assets/certs/ca.crt \
        security-openldap ldapsearch -LLL -x -H "ldaps://$LDAP_FQDN:636" \
        -s base -b '' namingContexts >/dev/null 2>&1; then
        install_security check-ldap
        exit 0
      fi
      sleep 5
    done
    echo 'OpenLDAP did not answer the LDAPS base query. Check docker logs security-openldap.' >&2
    exit 1
    ;;
  freeipa)
    if [[ -n $external_ipa ]]; then
      check_ipa_agents "$external_ipa"
      exit 0
    fi
    export IPA_FQDN=ipa.security.lab.test IPA_REALM=SECURITY.LAB.TEST IPA_DOMAIN=security.lab.test
    export IPA_STATE_DIR="$state_root/security-freeipa-lab" IPA_IMAGE="$image"
    preserve_failed_freeipa
    repair_freeipa_memory_probe
    if ! ensure_running security-freeipa "$IPA_STATE_DIR" /data; then
      docker image inspect "$image" >/dev/null 2>&1 || docker pull "$image"
      install_security start-freeipa-lab
    fi
    for ((attempt = 1; attempt <= 180; attempt++)); do
      require_running security-freeipa
      if timeout 10 docker exec security-freeipa ipactl status >/dev/null 2>&1; then
        check_ipa_agents "$IPA_FQDN"
        check_ipa_ticket
        exit 0
      fi
      sleep 5
    done
    echo 'FreeIPA services did not become ready. Check docker logs security-freeipa.' >&2
    exit 1
    ;;
  *)
    echo "Unexpected directory: $directory" >&2
    exit 2
    ;;
esac
REMOTE
} | ssh -o BatchMode=yes -o ConnectTimeout=10 "$SSH_TARGET" "bash -s -- $remote_args"
