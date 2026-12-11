#!/usr/bin/env bash
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export WORK_ROOT="${WORK_ROOT:-$HOME/work/ambari-env-build}"
export AMBARI_OUT="${AMBARI_OUT:-$WORK_ROOT/out310}"

usage() {
  cat <<'HELP'
用法：scripts/lab/workflow.sh <阶段> [参数]

  prepare                 构建或复用编译镜像
  sources                 初始化 Ambari 和 Bigtop 源码目录（仅空目录）
  build [阶段列表]        编译 ambari,metrics,bigtop，可选子集
  runtime                 从暂存的 Bigtop RPM 构建部署镜像
  install                 用显式指定的 3.6.0 配置部署实验集群
  test                    对指定集群运行只读体检并输出 JSON
  security <Terraform 参数>
                          单独管理已有安全实验的目录服务
HELP
}

die() { printf '%s\n' "$*" >&2; exit 64; }

if (( $# == 0 )); then usage; exit 64; fi
stage=$1
shift
builder="$repo/scripts/build/host/build-all.sh"

case "$stage" in
  -h|--help) usage ;;
  prepare)
    (( $# == 0 )) || die 'prepare 不接受参数'
    exec bash "$builder" --only images
    ;;
  sources)
    (( $# == 0 )) || die 'sources 不接受参数'
    for source in "${AMBARI_SRC:-$WORK_ROOT/ambari}" "${BIGTOP_SRC:-$WORK_ROOT/bigtop}"; do
      if [[ -e "$source" || -L "$source" ]]; then
        die "源码路径已存在：${source}。请使用 Git 管理已有源码。"
      fi
    done
    exec bash "$builder" --only sources
    ;;
  build)
    (( $# <= 1 )) || die 'build 只接受一个逗号分隔的阶段列表'
    phases=${1-ambari,metrics,bigtop}
    [[ "$phases" =~ ^(ambari|metrics|bigtop)(,(ambari|metrics|bigtop))*$ ]] ||
      die '编译阶段只接受 ambari、metrics、bigtop'
    exec bash "$builder" --only "$phases"
    ;;
  runtime)
    (( $# == 0 )) || die 'runtime 不接受参数'
    : "${LAB_IMAGE:?请指定部署镜像标签}"
    : "${LAB_IMAGE_CONTEXT:?请指定包含 packages/ 的镜像构建目录}"
    [[ -d "$LAB_IMAGE_CONTEXT/packages" ]] || die '镜像构建目录缺少 packages/'
    exec docker build -f "$repo/scripts/test/bigtop360-image/Dockerfile" \
      -t "$LAB_IMAGE" "$LAB_IMAGE_CONTEXT"
    ;;
  install)
    (( $# == 0 )) || die 'install 不接受参数'
    : "${LAB_IMAGE:?请指定已预装 Bigtop 3.6.0 软件包的部署镜像}"
    : "${LAB_CONFIG:?请指定部署配置文件}"
    : "${LAB_RUN_DIR:?请指定独立的运行目录}"
    : "${LAB_DEPLOYMENT_ID:?请指定部署 ID}"
    [[ "$LAB_RUN_DIR" = /* && "$AMBARI_OUT" = /* ]] || die '运行目录和 RPM 目录必须使用绝对路径'
    [[ -n "${AMBARI_DEPLOY_PASSWORD:-}" ]] || die '请设置 AMBARI_DEPLOY_PASSWORD'
    [[ -f "$LAB_CONFIG" ]] || die "配置文件不存在：$LAB_CONFIG"
    for package in ambari-server ambari-agent; do
      compgen -G "$AMBARI_OUT/$package-*.rpm" >/dev/null || die "缺少 $package RPM：$AMBARI_OUT"
    done
    docker image inspect "$LAB_IMAGE" >/dev/null
    mkdir -p "$LAB_RUN_DIR"
    config_dir="$(cd "$(dirname "$LAB_CONFIG")" && pwd -P)"
    config_file="$config_dir/$(basename "$LAB_CONFIG")"
    exec docker run --rm \
      -v /var/run/docker.sock:/var/run/docker.sock \
      --mount "type=bind,source=$config_dir,target=$config_dir,readonly" \
      --mount "type=bind,source=$AMBARI_OUT,target=$AMBARI_OUT,readonly" \
      --mount "type=bind,source=$LAB_RUN_DIR,target=$LAB_RUN_DIR" \
      -w "$LAB_RUN_DIR" -e AMBARI_DEPLOY_PASSWORD \
      --entrypoint /opt/ambari-deploy/.venv/bin/python "$LAB_IMAGE" \
      -m ambari_deploy.cli up --config "$config_file" \
      --deployment-id "$LAB_DEPLOYMENT_ID" --state-dir "$LAB_RUN_DIR/.ambari-deploy"
    ;;
  test)
    (( $# == 0 )) || die 'test 不接受参数'
    : "${LAB_CLUSTER:?请指定要验收的 Ambari 集群名}"
    exec bash "$repo/scripts/ops/ambari-check.sh" --local --cluster "$LAB_CLUSTER" --json
    ;;
  security)
    (( $# > 0 )) || die '请传入 Terraform 子命令'
    exec terraform -chdir="$repo/terraform" "$@"
    ;;
  *) die "未知阶段：$stage（使用 --help 查看用法）" ;;
esac
