# OpenBao UI In HAProxy Portal — Addendum (2026-12-19)

This addendum supplements [openbao-acceptance.md](openbao-acceptance.md). After
the original acceptance record was written, the HAProxy portal was refreshed
to publish the OpenBao built-in UI.

- HAProxy `REFRESH_PROXY_CONFIG`: request **1264** / task **3363** `COMPLETED`,
  outcome `APPLIED`, `reloaded=true`, `proxy_links=34`, execution
  `742789b5-10cc-483f-8aba-8ecb118bb56f`, config SHA-256
  `1fd41cb6c423382d27aadf9eb7700af681450308f3aa179f8eb9e0e76efcec24`,
  proxy manifest SHA-256
  `7e4d5ae014fab3f2c87df7208d000ca3aebd36c6e2f8ab689f8be3a70f2c526d`.
- HAProxy `HAPROXY_SERVICE_CHECK`: request **1265** / task **3364** `COMPLETED`,
  outcome `APPLIED`, `portal_checked=true`, `proxy_links=34`, listeners
  `[18080, 18100–18133]`.
- Portal link: **OpenBao UI** → <http://192.168.100.103:18115/ui/> (service
  `OPENBAO`, component `OPENBAO_SERVER`, backend
  `node1.ambari-cluster.local:8200`). The link is present in both
  `/etc/ambari-haproxy/proxy-manifest.json` and `/etc/ambari-haproxy/portal.json`
  and absent from `skipped`.
- Verification: host `GET /ui/` returned HTTP 200, 1,081,845 bytes,
  `text/html; charset=utf-8`, title `OpenBao`; host `GET /v1/sys/health`
  returned HTTP 200 with `initialized=true`, `sealed=false`, `standby=false`,
  `version=2.7.4`; node1 direct `http://192.168.48.3:18115/ui/` returned 200;
  portal `http://192.168.100.103:18080/` returned 200 with 34 links. Browser
  click-through/login was not executed.
- Port mode shift: inserting `OPENBAO` before `OPENSEARCH` moved the 18 later
  group links from `18115–18132` to `18116–18133` and assigned OpenBao UI
  `18115`. The exact link-by-link mapping is in
  [openbao-haproxy-evidence.json](openbao-haproxy-evidence.json).
- Host publication: added `/etc/nginx/conf.d/ambari-haproxy-18128-18133.conf`
  and reloaded nginx (`nginx -t` successful) so all newly assigned portal ports
  are reachable at `192.168.100.103`. Existing host mappings 18100–18127 were
  retained and now forward to the shifted services. Independent backend
  statuses observed during verification: 18128/status 200, 18129/ui 503,
  18130/vmui 503, 18131/targets 200, 18132/ui2 503, 18133/commands 200.
