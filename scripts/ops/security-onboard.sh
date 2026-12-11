#!/usr/bin/env bash
set -euo pipefail

controller=ambari-community330-ranger24-c8ff793a-controller-1
network=ambari-community330-ranger24-c8ff793a-net

case "${1:-}" in
  preflight)
    docker network inspect "$network" --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}'
    docker exec "$controller" ambari-server setup-ldap --help > /dev/null
    docker exec "$controller" ambari-server sync-ldap --help > /dev/null
    for role in controller worker2 worker3; do
      docker exec "ambari-community330-ranger24-c8ff793a-$role-1" sh -ec '
        hostname -f
        command -v kinit
        command -v ldapsearch || true
      '
    done
    ;;
  init-ldap-lab)
    : "${LDAP_FQDN:?OpenLDAP DNS name}"
    : "${LDAP_STATE_DIR:?New absolute working directory}"
    : "${LDAP_DOMAIN:?LDAP directory domain}"
    umask 077
    mkdir "$LDAP_STATE_DIR"
    mkdir "$LDAP_STATE_DIR/tls"
    openssl req -x509 -newkey rsa:3072 -nodes -days 30 \
      -subj '/CN=Ambari Security Lab CA' -keyout "$LDAP_STATE_DIR/ca.key" \
      -out "$LDAP_STATE_DIR/tls/ca.crt"
    openssl req -new -newkey rsa:3072 -nodes -subj "/CN=$LDAP_FQDN" \
      -keyout "$LDAP_STATE_DIR/tls/ldap.key" -out "$LDAP_STATE_DIR/ldap.csr"
    printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\n' "$LDAP_FQDN" > "$LDAP_STATE_DIR/ldap.ext"
    openssl x509 -req -days 30 -in "$LDAP_STATE_DIR/ldap.csr" \
      -CA "$LDAP_STATE_DIR/tls/ca.crt" -CAkey "$LDAP_STATE_DIR/ca.key" \
      -CAcreateserial -extfile "$LDAP_STATE_DIR/ldap.ext" -out "$LDAP_STATE_DIR/tls/ldap.crt"
    printf 'LDAP_DOMAIN=%s\nLDAP_ADMIN_PASSWORD=%s\nLDAP_CONFIG_PASSWORD=%s\n' \
      "$LDAP_DOMAIN" "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > "$LDAP_STATE_DIR/ldap.env"
    ;;
  start-ldap)
    : "${LDAP_ENV_FILE:?Path to a protected Docker env file}"
    : "${LDAP_FQDN:?OpenLDAP DNS name}"
    : "${LDAP_STATE_DIR:?Absolute path containing data and TLS material}"
    : "${LDAP_IMAGE:?Pinned OpenLDAP image}"
    test -r "$LDAP_STATE_DIR/tls/ldap.crt"
    test -r "$LDAP_STATE_DIR/tls/ldap.key"
    test -r "$LDAP_STATE_DIR/tls/ca.crt"
    mkdir -p "$LDAP_STATE_DIR/db" "$LDAP_STATE_DIR/config"
    if docker container inspect security-openldap >/dev/null 2>&1; then
      echo 'security-openldap already exists; inspect its configuration before changing it.' >&2
      exit 1
    fi
    docker run -d --name security-openldap --hostname "$LDAP_FQDN" \
      --network "$network" --network-alias "$LDAP_FQDN" \
      --restart unless-stopped --env-file "$LDAP_ENV_FILE" \
      -e LDAP_TLS=true -e LDAP_TLS_ENFORCE=true \
      -e LDAP_TLS_VERIFY_CLIENT=never \
      -e LDAP_TLS_CRT_FILENAME=ldap.crt -e LDAP_TLS_KEY_FILENAME=ldap.key \
      -e LDAP_TLS_CA_CRT_FILENAME=ca.crt \
      --mount "type=bind,src=$LDAP_STATE_DIR/db,dst=/var/lib/ldap" \
      --mount "type=bind,src=$LDAP_STATE_DIR/config,dst=/etc/ldap/slapd.d" \
      --mount "type=bind,src=$LDAP_STATE_DIR/tls,dst=/container/service/slapd/assets/certs,readonly" \
      "$LDAP_IMAGE" --copy-service
    ;;
  start-freeipa)
    : "${IPA_ENV_FILE:?Path to a protected FreeIPA Compose env file}"
    : "${IPA_COMPOSE_FILE:?Path to the repository FreeIPA Compose manifest}"
    if [[ -n $(ss -H -lnt '( sport = :80 or sport = :443 or sport = :389 or sport = :636 or sport = :88 )') ]]; then
      echo 'Host-network FreeIPA ports are occupied; use a dedicated host for this Compose manifest.' >&2
      exit 1
    fi
    docker compose --env-file "$IPA_ENV_FILE" -f "$IPA_COMPOSE_FILE" config --quiet
    docker compose --env-file "$IPA_ENV_FILE" -f "$IPA_COMPOSE_FILE" up -d
    docker compose --env-file "$IPA_ENV_FILE" -f "$IPA_COMPOSE_FILE" ps
    ;;
  start-freeipa-lab)
    : "${IPA_FQDN:?FreeIPA DNS name}"
    : "${IPA_IMAGE:?Pinned FreeIPA image}"
    : "${IPA_STATE_DIR:?New absolute working directory}"
    : "${IPA_REALM:?FreeIPA realm}"
    : "${IPA_DOMAIN:?FreeIPA domain}"
    docker image inspect "$IPA_IMAGE" >/dev/null
    # systemd needs a writable cgroup hierarchy inside the container.
    # Limit the writable mount to a slice dedicated to this lab.
    cgroup_slice=ambarisecurity.slice
    cgroup_path="/sys/fs/cgroup/$cgroup_slice"
    sudo -n systemctl start "$cgroup_slice"
    test -d "$cgroup_path"
    umask 077
    mkdir "$IPA_STATE_DIR"
    printf '%s\n' --unattended "--realm=$IPA_REALM" "--domain=$IPA_DOMAIN" \
      --no-ntp --skip-mem-check "--admin-password=$(openssl rand -hex 24)" \
      "--ds-password=$(openssl rand -hex 24)" > "$IPA_STATE_DIR/ipa-server-install-options"
    docker run -d --name security-freeipa --hostname "$IPA_FQDN" \
      --network "$network" --network-alias "$IPA_FQDN" --read-only \
      --cgroup-parent "$cgroup_slice" --cgroupns host \
      --mount "type=bind,src=$cgroup_path,dst=$cgroup_path" \
      -e IPA_SERVER_IP=no-update \
      --mount "type=bind,src=$IPA_STATE_DIR,dst=/data" "$IPA_IMAGE"
    ;;
  check-ldap)
    : "${LDAP_FQDN:?OpenLDAP DNS name}"
    for role in controller worker2 worker3; do
      docker exec "ambari-community330-ranger24-c8ff793a-$role-1" getent hosts "$LDAP_FQDN"
    done
    : "${LDAP_CA_FILE:?CA file available to the host}"
    ldap_address=$(docker inspect --format '{{with index .NetworkSettings.Networks "ambari-community330-ranger24-c8ff793a-net"}}{{.IPAddress}}{{end}}' security-openldap)
    openssl s_client -brief -connect "$ldap_address:636" -servername "$LDAP_FQDN" \
      -verify_hostname "$LDAP_FQDN" -verify_return_error -CAfile "$LDAP_CA_FILE" </dev/null
    ;;
  setup-ldap)
    docker exec -it "$controller" ambari-server setup-ldap
    ;;
  sync-ldap)
    : "${LDAP_USERS_FILE:?User list already staged in the controller}"
    : "${LDAP_GROUPS_FILE:?Group list already staged in the controller}"
    docker exec -it "$controller" ambari-server sync-ldap \
      --users "$LDAP_USERS_FILE" --groups "$LDAP_GROUPS_FILE"
    ;;
  check-kerberos)
    : "${TEST_PRINCIPAL:?Test user principal}"
    : "${SERVICE_PRINCIPAL:?Service principal from the stack descriptor}"
    cache_dir=$(mktemp -d)
    trap 'rm -f -- "$cache_dir/ccache"; rmdir -- "$cache_dir"' EXIT
    export KRB5CCNAME="FILE:$cache_dir/ccache"
    kinit "$TEST_PRINCIPAL"
    kvno "$SERVICE_PRINCIPAL"
    klist
    ;;
  *)
    echo "Usage: $0 {preflight|init-ldap-lab|start-ldap|start-freeipa|start-freeipa-lab|check-ldap|setup-ldap|sync-ldap|check-kerberos}" >&2
    exit 2
    ;;
esac
