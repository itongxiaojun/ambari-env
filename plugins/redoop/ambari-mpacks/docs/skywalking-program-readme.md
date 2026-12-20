# Apache SkyWalking 11.1.0 程序产物

本目录保存 Apache SkyWalking **11.1.0** OAP 的官方二进制发行版，供 `skywalking`
Ambari 管理包安装时使用。

| 文件 | 说明 |
| --- | --- |
| `apache-skywalking-apm-11.1.0-bin.tar.gz` | Apache SkyWalking APM 11.1.0 二进制归档 |
| `apache-skywalking-apm-11.1.0-bin.tar.gz.sha512` | 官方 SHA-512 校验文件 |
| `README.md` | 本文件 |
| `SHA256SUMS` | 本目录文件的 SHA-256 |

- 官方来源：<https://downloads.apache.org/skywalking/11.1.0/apache-skywalking-apm-11.1.0-bin.tar.gz>
- 官方 SHA-512：`1ba4de809d9a4c6c0ed71cbf89e6773d4fce07c3829e3a5d7c83158839ea91be1d7d6cb9d4ad436907287870dd14c0d60ec8f48089dbba2560a336cfe20e2439`
- 归档 SHA-256：`c9c3593ee38bc6c1a0f576e4f064f6c9f62a1214a37e0e6584cad994e9ad2156`
- 许可证：Apache-2.0；归档内的 LICENSE/NOTICE 和第三方声明原样保留。

归档顶层目录为 `apache-skywalking-apm-bin`。管理包安装时会在解包前校验固定 SHA-512，
因此如果通过 Nexus 镜像下载，必须仍匹配同一摘要。
