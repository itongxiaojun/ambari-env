<!--
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with this
work for additional information regarding copyright ownership. The ASF
licenses this file to you under the Apache License, Version 2.0.
-->

# Ansible Roles

These roles are orchestrated by the playbooks in the parent directory. Their
inputs come from the deployment bundle's
`artifacts/inventory/group_vars/all.yml`; run the Python configuration
validation before invoking a playbook directly. Direct invocation bypasses
lifecycle locking and checkpoints, so a later `resume` cannot recognize that
playbook as completed.

## common

Checks controller-to-host connectivity, configures the Ambari package
repository, installs platform prerequisites, sets timezone and resource
limits, configures service users, prepares Kerberos paths, and configures time
synchronization on Red Hat-family hosts. It also contains the separately
guarded destructive cluster-reset operation.

The role does not change firewall, general DNS, SELinux, or THP policy.

## database

Installs and configures the selected PostgreSQL or MySQL database on the
Ambari Server host. It creates the databases and users needed by the selected
services. Package installation and local database setup are skipped when
`database_options.external_hostname` is configured.

## krb5-client and mit-kdc

`krb5-client` installs and configures the Kerberos client when
`security: mit-kdc` is selected. `mit-kdc` installs a KDC on the Ambari Server
host only when no external KDC hostname is configured. KDC secrets are passed
through private process environments and terminal prompts rather than command
arguments.

## ambari-agent and ambari-server

`ambari-agent` installs, configures, enables, and starts agents on every
cluster host. `ambari-server` installs the server and JDBC driver, performs
initial setup, and starts the service on the Ambari Server host.

## ambari-config

Waits for the Ambari API, configures administrator credentials, registers the
BIGTOP repository version, waits for agents, and optionally installs the
BIGTOP management pack.

## ambari-blueprint

Loads blueprint payloads from `deployment_artifacts_dir`, uploads the
blueprint, creates the cluster when it is absent, and optionally waits for the
Ambari request to reach a terminal state. When a partial cluster already
exists, the role requires exactly one active request and resumes monitoring
that request instead of issuing a duplicate cluster POST.

## post-install

Reserved for post-installation tasks. It currently performs no changes.
