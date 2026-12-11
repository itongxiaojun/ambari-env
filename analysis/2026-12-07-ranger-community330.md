# 在 community330_latest（Bigtop 3.3.0）上安装 Ranger

集群：`community330_latest` @ <http://192.168.100.103:28082/latest/>（Ambari 3.1.0 build #6 + Bigtop 3.3.0）
日期：2026-12-07

## 1. 结果

| 项 | 结果 |
| --- | --- |
| Ambari 服务 | RANGER **STARTED** |
| RANGER_ADMIN | worker1.bigtop.apache.org **STARTED**（端口 6080） |
| RANGER_USERSYNC | worker2.bigtop.apache.org **STARTED** |
| Ranger 版本 | 2.8.0（来自 Bigtop 3.6.0 构建产物） |
| 数据库 | PostgreSQL ranger @ controller 127.0.0.1:5432，schema 78 张表 |
| 审计 | 落 DB（xasecure.audit.destination.db=true，未部署 Solr） |
| 访问 | <http://192.168.100.103:26080/> ，admin / admin |
## 2. 为什么需要兼容包

社区镜像只带核心组件（hadoop/hive/hbase/tez/zookeeper），**没有 ranger 包**；本地也只有 Bigtop **3.6.0** 的 ranger 2.8.0 rpm（ranger_3_6_0-*），而 3.3.0 stack 的 RANGER 服务写死要 ranger_3_3_0-admin/usersync/tagsync。

做法：自建 3 个**兼容包** ranger_3_3_0-{admin,usersync,tagsync}，只 Requires: ranger_3_6_0-*，并建立 3.3.0 路径链接，内容全部复用 3.6.0 的 rpm：

```text
/usr/bigtop/3.3.0/usr/lib/ranger-admin    -> /usr/bigtop/3.6.0/usr/lib/ranger-admin
/usr/bigtop/3.3.0/usr/lib/ranger-usersync -> /usr/bigtop/3.6.0/usr/lib/ranger-usersync
/usr/bigtop/3.3.0/usr/lib/ranger-tagsync  -> /usr/bigtop/3.6.0/usr/lib/ranger-tagsync
```

之所以链接到 3.3.0 而不是 current：Ambari 的 distro-select 会按集群 stack 版本把 /usr/bigtop/current/ranger-* 指到 3.3.0 路径，只有 3.3.0 路径自身存在（是指向 3.6.0 的软链）才能解析成功。

源码：[scripts/test/ranger-3.3.0-compat/ranger_3_3_0.spec](../scripts/test/ranger-3.3.0-compat/ranger_3_3_0.spec)
## 3. 操作步骤（可复现）

### 3.1 编译兼容包并发布到开发仓库

```bash
docker run --rm -v /tmp/ranger-shim:/build -w /build ambari310-rpm-builder:el8 rpmbuild -bb --define "_topdir /build/top" /build/ranger_3_3_0.spec
cp /tmp/ranger-shim/top/RPMS/noarch/ranger_3_3_0-*.rpm /opt/ci-cache/artifacts/bigtop360/ranger_3_6_0-*.rpm /opt/ambari-community/rpms-latest/
docker run --rm --entrypoint /bin/bash -v /opt/ambari-community/rpms-latest:/repo jialiangcai/ambari-community:3.1-amd64 -lc "createrepo_c --update /repo"
```

### 3.2 把开发仓库加入集群的 repository version

关键：Ambari 只在集群 repository version 列的仓库里找包，开发仓库（ambari_auto_deploy）默认不在其中。

```json
PUT /api/v1/stacks/BIGTOP/versions/3.3.0/repository_versions/1
{"operating_systems":[{"OperatingSystems":{"ambari_managed_repositories":true,"os_type":"redhat8"},
  "repositories":[
    {"Repositories":{"base_url":"file:///opt/ambari/packages","repo_id":"BIGTOP-3.3.0","repo_name":"bigtop"}},
    {"Repositories":{"base_url":"file:///opt/ambari/development-packages","repo_id":"ambari-dev-3.3.0","repo_name":"ambari-dev"}}]}]}
```

### 3.3 建 PostgreSQL 库（controller 容器内）

```sql
CREATE USER rangeradmin WITH PASSWORD rangeradmin;
CREATE DATABASE ranger OWNER rangeradmin;
ALTER USER postgres WITH PASSWORD postgres;   -- Ranger setup 以超级用户建 schema
```

### 3.4 在 Ambari 里加服务

Ambari 的 advisor 对"尚未安装的服务"返回空配置，所以配置由 stack XML 默认值 + 覆盖项手工生成后 PUT。

```bash
POST /api/v1/clusters/community330_latest/services/RANGER
POST /api/v1/clusters/.../services/RANGER/components/RANGER_ADMIN
POST /api/v1/clusters/.../services/RANGER/components/RANGER_USERSYNC
POST /api/v1/clusters/.../hosts/worker1.bigtop.apache.org/host_components/RANGER_ADMIN
POST /api/v1/clusters/.../hosts/worker2.bigtop.apache.org/host_components/RANGER_USERSYNC
PUT  /api/v1/clusters/.../services/RANGER  {"ServiceInfo":{"state":"INSTALLED"}}
PUT  /api/v1/clusters/.../services/RANGER  {"ServiceInfo":{"state":"STARTED"}}
```

关键配置覆盖：

| 配置类型 | 属性 | 值 |
| --- | --- | --- |
| admin-properties | DB_FLAVOR / db_host / db_name / db_user / db_password | POSTGRES / 127.0.0.1 / ranger / rangeradmin / rangeradmin |
| admin-properties | SQL_CONNECTOR_JAR | /usr/share/java/postgresql-jdbc.jar |
| admin-properties | db_root_user / db_root_password | postgres / postgres |
| ranger-admin-site | ranger.jpa.jdbc.driver / url | org.postgresql.Driver / jdbc:postgresql://127.0.0.1:5432/ranger |
| ranger-admin-site | xasecure.audit.destination.db / solr | true / false |
| ranger-env | xasecure.audit.destination.db / solr | true / false |
| ranger-env | admin_password 等 5 个口令 | 需 >=8 位且含字母+数字 |
| ranger-ugsync-site | ranger.usersync.keystore.password | 非空 |
## 4. 排障记录（按遇到顺序）

| # | 现象 | 根因 | 处理 |
| --- | --- | --- | --- |
| 1 | No package found for ranger_3_3_0-admin | Ambari 只在集群 repository version 里的仓库找包 | 把开发仓库加入 repository version |
| 2 | 同上（第二次） | controller 节点 dnf metadata 缓存过期 | dnf clean metadata |
| 3 | Password validation failed | Ranger 要求口令 >=8 位、含字母和数字 | 5 个口令统一改为 Ranger12345 |
| 4 | parent directory /usr/bigtop/current/ranger-admin 不存在 | 兼容包建的是 current 链接，distro-select 会改指 3.3.0 | 改为建 3.3.0 版本路径链接（v2 兼容包） |
| 5 | password authentication failed for user postgres | postgres 超级用户无密码 | ALTER USER postgres WITH PASSWORD |
| 6 | DB connection verification failed: ClassNotFoundException | ranger.jpa.jdbc.driver 仍是 MySQL 驱动 | ranger-admin-site 改 postgres 驱动/URL |
| 7 | Service process for user ranger was not discovered | rpm 未创建 ews/logs，启动脚本写 catalina.out 失败 | 建 ews/logs、var/log/ranger 并 chown ranger |
| 8 | 同上 | ranger-admin-services.sh 权限 0554（other 无执行位） | chmod 755 所有 *.sh |
| 9 | Blank password ... Ranger Usersync keystore | ugsync keystore 口令为空 | 设 ranger.usersync.keystore.password |

## 5. 验证

```text
GET  /api/v1/clusters/community330_latest/services/RANGER   -> state STARTED
RANGER_ADMIN    worker1.bigtop.apache.org  STARTED
RANGER_USERSYNC worker2.bigtop.apache.org  STARTED
http://192.168.100.103:26080/                              -> 302（登录页 Ranger - Sign In）
curl -u admin:admin .../service/xusers/users               -> 200, totalCount=3
psql ranger: information_schema.tables                     -> 78
```

端口转发：集群容器没有发布 6080，用一个 socket 转发容器暴露到宿主 26080（--restart unless-stopped）：

```bash
docker run -d --name ranger-ui-proxy --network ambari-community330-latest-85d4dadb-net -p 26080:26080 --restart unless-stopped --entrypoint python3 jialiangcai/ambari-community:3.1-amd64 -c "$(cat /tmp/ranger_fwd.py)"
```
## 6. 已知问题与后续

- **管理员口令仍是 admin/admin**：配置里写的 Ranger12345 未生效（setup 用的是更早的配置版本），需要时可在 Ranger UI 或后台改。
- 只装了 Admin + Usersync，**未装 Tagsync**，也**未启用 HDFS/Hive/HBase/YARN 插件**（ranger-*-plugin-enabled=No）。要启用需改 ranger-env 里对应插件开关并重启服务。
- 兼容包属于"借用 3.6.0 产物"的临时方案；长期应在 Bigtop 3.3.0 构建里加 ranger 组件，产出原生 ranger_3_3_0-*。
- 节点重启后 Ambari 会把 RANGER 置为 STARTED；ranger-ui-proxy 容器会自动拉起（unless-stopped）。
- 兼容包 rpm 目前只在 /opt/ambari-community/rpms-latest，宿主重建集群前需要保留该目录。
