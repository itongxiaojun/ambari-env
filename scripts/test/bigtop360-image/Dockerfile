# Ambari Community 运行时镜像（Bigtop 3.6.0 版）
#
# 基础镜像：jialiangcai/ambari-community:3.1-amd64（Rocky Linux 8.9，内含自部署工具 + Bigtop 3.3.0 组件）
# 目的：把 bigtop360-rpm-builder 的 Bigtop 3.6.0 rpm 灌进 /opt/ambari/packages，
#       并把镜像 label stack-version 改成 3.6.0 —— 部署工具据此校验运行时契约并生成
#       bluepint 的 stack 版本。
#
# 构建（在构建主机 fireflyer-0003 上）：
#   mkdir -p /opt/ambari-community/img360/packages
#   # 按组件目录放 rpm（hadoop/hive/hbase/tez/zookeeper/bigtop-*）
#   cp /opt/ambari-community/img360/Dockerfile  # 本文件
#   cd /opt/ambari-community/img360 && docker build -t ambari-community-bigtop360:local .
#
# 注意：createrepo_c 0.17 不支持递归索引，所以组件 rpm 会被扁平化到 packages 根目录；
#       /opt/ambari/SHA256SUMS 必须重算，否则 ambari-image-verify 预检失败。

FROM jialiangcai/ambari-community:3.1-amd64

RUN set -eux; \
    rm -rf /opt/ambari/packages/hadoop \
           /opt/ambari/packages/hive \
           /opt/ambari/packages/hbase \
           /opt/ambari/packages/tez \
           /opt/ambari/packages/zookeeper \
           /opt/ambari/packages/bigtop-utils \
           /opt/ambari/packages/bigtop-select \
           /opt/ambari/packages/bigtop-groovy \
           /opt/ambari/packages/bigtop-jsvc \
           /opt/ambari/packages/repodata

COPY packages/ /opt/ambari/packages/

RUN set -eux; \
    find /opt/ambari/packages -mindepth 2 -name '*.rpm' -exec mv {} /opt/ambari/packages/ \; ; \
    find /opt/ambari/packages -mindepth 1 -maxdepth 1 -type d -empty -delete || true; \
    createrepo_c -q --database /opt/ambari/packages; \
    cd /opt/ambari; \
    find packages -type f -name '*.rpm' | sort | xargs sha256sum > SHA256SUMS; \
    sha256sum -c SHA256SUMS > /dev/null

# 修上游 preflight 的硬编码：doctor.py 的镜像契约校验没把 stack_version 传下去，
# 永远按 3.3.0 校验 label（部署路径 docker_cluster_manager.env_check 是传了的）。
RUN python3 - <<'PY'
p = "/opt/ambari-community/ambari_deploy/deployment/doctor.py"
s = open(p, encoding="utf-8").read()
old = "                            allow_legacy_runtime=self.config.repository.uses_local_packages,\n                        )"
new = "                            allow_legacy_runtime=self.config.repository.uses_local_packages,\n                            stack_version=self.config.stack_version,\n                        )"
assert s.count(old) == 1, s.count(old)
open(p, "w", encoding="utf-8").write(s.replace(old, new, 1))
print("patched doctor.py stack_version")
PY

LABEL org.apache.ambari-deploy.stack-version="3.6.0" \
      org.apache.ambari-deploy.plan-id="community-3.1.0-bigtop360-custom" \
      org.apache.ambari-deploy.build-run="community-3.1.0-bigtop360-custom" \
      org.opencontainers.image.version="3.1.0-bigtop360-amd64"
