"""ambari-env 端到端测试工具链。

把 jialiangcai/ambari-community 那套「固定 RPM 集 → 打运行时镜像 → 摘要固定 →
拉起 N 个节点 → 蓝本建集群 → 留证据」的流程提炼成可复用、可断言的代码。

模块划分：

- ``model``      部署规格（DeploymentSpec）与服务目录，纯数据 + 校验
- ``runner``     命令执行抽象（真实 subprocess / 录制 / 干跑）
- ``state``      plan.json / state.json / events.jsonl 证据存储
- ``imagebuild`` 用本地 RPM 目录构建运行时镜像，并算出镜像指纹
- ``blueprint``  依据选中的服务与节点数生成 Ambari blueprint / cluster template
- ``checks``     组件功能冒烟检查（命令 + 判定规则）
- ``cluster``    阶段编排：preflight → image → network → nodes → ambari → blueprint → checks → report
- ``cli``        命令行入口

设计约束：只用标准库；所有外部命令经由 ``Runner``，因此编排逻辑可以离线单测。
"""

from __future__ import annotations

__version__ = "0.1.0"
