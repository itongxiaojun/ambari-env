# NEBULA 1.0.0.3 Nexus publication evidence

Published plugin: <http://192.168.100.103:8081/repository/raw/ambari-env/nebula/1.0.0.3/>

The 2026-12-24 publication uploaded 8 files with Nexus raw component API and
verified each by anonymous GET and SHA-256. Existing NEBULA 1.0.0.1 flat-path
assets and the `ambari-env/nebula/3.8.0/` software mirror were left unchanged.

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `nebula-1.0.0.3.tar.gz` | 49,854 | `32bf1f1746e4486ee3d48c8209039111db23e053a9e8c4090106c3740e57fead` |
| `nebula.bundle.tar.gz` | 50,191 | `c0b68ce55b4b2bc50d4b81fb31614b87b7dc3ec63359ab773563ff4bf6ad8a24` |
| `README.md` | 12,925 | `79bc213d1793143409676b90059a6462851c82a9f371c4fc2b08545296933f8a` |
| `LICENSE` | 42,618 | `6fcb884c684c264416e1b6557af31c9d4c9ec9ce52f4d5339b88bb2f3055fbbd` |
| `NOTICE` | 336 | `158c540e71bacdc55f98a4d1d1e9af4d99efedb548a687a67644eda191ab87f5` |
| `nebula-acceptance.md` | 20,654 | `de24c73d37ce5d4d48bed4bd7cc1807c9702153dca088f380e092d17644877c3` |
| `nebula-redoop92-autostart.md` | 6,347 | `624b3e916e678f8927cb25d5bbd72f2e7a0c7fd7268cfd63c4833cb5fc2ec40a` |
| `SHA256SUMS` | 580 | `ca4e2884758380004fcb15a88526bcaed4b4d2a411ae26be6a555dc36b3dd3c5` |

- `nexus-upload.log` records Nexus authentication (HTTP 200), target preflight
  (no existing assets), upload responses (HTTP 204), anonymous GETs (HTTP 200),
  byte sizes and SHA-256 comparisons, plus `sha256sum -c` of the downloaded
  `SHA256SUMS` manifest (all 7 entries OK).
- `SHA256SUMS` is the exact uploaded plugin manifest.
- `scripts/nebula_nexus_upload.sh` is the helper that performed the upload; it
  reads credentials only from the protected netrc. No credential was printed
  or written into any uploaded file.
- The pack does not have a separate `INSTALL.md`; installation and lifecycle
  instructions are in the mpack `README.md`. Acceptance records are the two
  Markdown files above.
