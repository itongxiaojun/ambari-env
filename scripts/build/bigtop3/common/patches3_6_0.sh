#!/bin/bash
# 3.6.0 线补丁清单：Bigtop 3.6.0 的打包修复统一提交到 fork（itongxiaojun/bigtop）的
# bigtop-3.6.0 分支，本文件默认留空，仅在必须由本仓库携带补丁时再添加。
#
# 已知需要在 fork 上处理的问题（3.6.0 基线）：
#   1. bigtop-select 缺少 debian/control，ubuntu 下 `bigtop-select-deb` 会失败，
#      构建时请用立即 `--exclude` 或改用 rpm（详见 analysis/new-version-3.1.0-3.6.0.md）。
#   2. distro-select 在 Python 3 下的 dict_keys 序列化问题（上游 BIGTOP-4540 已修，3.6.0 需要 backport）。

patch_files=(
)
