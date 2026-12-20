# DuckDB 1.0.0.2 acceptance evidence

This directory is the repository copy of the evidence used for
[duckdb-acceptance.md](../../duckdb-acceptance.md). The canonical working files
were captured on `fireflyer@192.168.100.103` under
`/home/fireflyer/work/duckdb-deploy/`.

- `logs/` contains the helper output for imports, installs, starts, stops,
  service checks, version checks, data writes/reads/cleanup, negative tests and
  the 1.0.0.1 port-race incident. It excludes the 1.4 MB
  `update-1002-plan.json`; the final plan and operation identities are in
  `final-state-summary.json` and the acceptance record.
- `final-state-summary.json` is the final Ambari/service/host/config summary
  captured after the restore to `threads=4`.
- `nexus-upload-main.log` records the Nexus authentication check, uploads and
  anonymous GET/hash verification for the 20 main plugin and program files.
- `scripts/` contains the exact helper scripts used for deployment, data
  testing, configuration drift/restore, UPDATE and Nexus publication. They read
  the Ambari credentials from `~/.config/ambari-mpack.env` and the Quack token
  from a mode-0600 file; no credential or token is embedded.

The raw `request-<id>.json` files and the full update plan remain in
`/home/fireflyer/work/duckdb-deploy/` on the target host. None of the copied
evidence contains the Ambari password, Quack token or Nexus credentials.

`nexus-upload-final.log` records the final two plugin documents
(`duckdb-acceptance.md` and plugin `SHA256SUMS`) upload and anonymous GET/hash
verification. `nexus-manifest-check.log` records a fresh anonymous download of
all 8 plugin files and 14 program files followed by `sha256sum -c` for both
manifests and `sha512sum -c` for the program manifest. The plugin
`SHA256SUMS` is also copied here as `nexus-plugin-SHA256SUMS` so the final
acceptance document hash can be checked without opening Nexus.
