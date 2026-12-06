#!/bin/bash
# 3.1.0 线补丁清单：Ambari 3.1.0 的发行能力已包含在 fork（itongxiaojun/ambari）中，
# 这里只保留"构建环境相关"的补丁（镜像替换、编译修复），默认不启用。
#
# 使用方式（在 build_3_1_0.sh 中）：
#   source /scripts/build/ambari3/common/patches3_1_0.sh
#   for p in "${patch_files[@]}"; do /scripts/util/apply_patch.sh "$PROJECT_PATH" "$p"; done
#
# 说明：BIGTOP/3.6.0 stack 由 fork 的 trunk 分支提供，放置于
#       ambari-server/src/main/resources/stacks/BIGTOP/3.6.0
#       需要追加组件时，优先在 fork 上提交并通过 AMBARI_GIT_REF 指定分支/标签，
#       不要把大补丁重新搬回本仓库（避免与 3.0.1 的 7MB 补丁集重复维护）。

patch_files=(
  # "/scripts/build/ambari3/common/patch3_1_0/patch0-MIRROR-REPLACE.diff"
)
