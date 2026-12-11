# Ambari 3.1.0 / Bigtop 3.6.0 开发与回归实验

在专用 x86_64 Linux Docker 主机上运行 `scripts/lab/workflow.sh`。构建主机需要 Docker、Git、curl、至少 25 GiB 可用磁盘，以及源码与依赖仓库的访问权限。集群体检另需 jq。建议为每次独立部署分配不同的集群名、部署 ID、UI 端口和运行目录。

## 从源码到安装

```bash
export WORK_ROOT=/opt/ambari-lab/build
scripts/lab/workflow.sh prepare
scripts/lab/workflow.sh sources
BIGTOP_COMPONENTS='bigtop-utils bigtop-select zookeeper hadoop tez hive hbase' \
  BIGTOP_BUILD_WITHDEPS=true scripts/lab/workflow.sh build
```

`sources` 用于首次初始化。已有源码请用 Git 自行切换分支或更新。编译日志在 `$WORK_ROOT/logs`，Ambari 和 Bigtop RPM 默认分别在 `out310` 和 `out360rpm`。组件列表应与部署配置里的服务和依赖匹配。[编译与依赖说明](build-and-release.md)

准备一个独立镜像构建目录，把所选服务需要的完整 Bigtop RPM 集合放进该目录的 `packages/`，包括依赖包。将版本匹配的 RPM 按同一批次暂存，再构建运行时镜像。

```bash
export LAB_IMAGE=ambari-community-bigtop360:lab
export LAB_IMAGE_CONTEXT=/opt/ambari-lab/image
scripts/lab/workflow.sh runtime
```

从 [3.6.0 配置示例](../scripts/test/bigtop360-image/community360-deployment.yml) 复制一份配置到独立目录。将 `provider.image` 改为构建得到的镜像引用，`repository.directory` 改为 `AMBARI_OUT` 的绝对路径（默认 `$WORK_ROOT/out310`）。设置集群名、服务、节点数及可用端口。通过环境变量注入 `AMBARI_DEPLOY_PASSWORD` 和体检使用的 `AMBARI_PASS`。若使用 Jenkins，可通过凭据绑定注入。

```bash
export LAB_CONFIG=/opt/ambari-lab/config/deployment.yml
export LAB_RUN_DIR=/opt/ambari-lab/runs/regression-01
export LAB_DEPLOYMENT_ID=regression-01
export LAB_CLUSTER=community360_cluster
scripts/lab/workflow.sh install
scripts/lab/workflow.sh test > "$LAB_RUN_DIR/health.json"
```

体检退出码为 0（通过）、1（告警）或 2（失败）。Jenkins 可以执行同样的命令并归档 JSON、编译日志和部署日志。部署日志位于运行目录下的 `.ambari-deploy`。

## 修复与复测

1. 保存失败日志、源码提交号和涉及的 RPM 或镜像版本。
2. 在源码目录修复后运行 `FORCE=1 scripts/lab/workflow.sh build ambari,metrics`。Bigtop 组件修复时指定 `BIGTOP_COMPONENTS`，使用新建的 `BIGTOP_OUT` 目录，避免旧 RPM 被宿主机构建脚本复用，并重新构建运行时镜像。使用新镜像标签和新的配置副本。
3. 使用新的部署 ID、集群名、端口和运行目录安装并复测，保留故障现场供比对。

Terraform 目录服务可单独执行 `scripts/lab/workflow.sh security init` 和 `scripts/lab/workflow.sh security plan`。当前配置针对已有的安全实验集群，适用范围和清理方式见 [Terraform 说明](../terraform/README.md)。3.6.0 Docker 集群由部署工具管理，清理时按部署 ID 使用部署工具的 `destroy` 命令。[部署记录与清理示例](../analysis/2026-12-07-bigtop360-community-image.md)
