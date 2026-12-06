"""生成 Ambari blueprint 与 cluster template。

规则（按服务目录的 servers/clients 与 multi 标记）：
- ``multi`` 组件铺到所有节点；
- 其余服务端组件只放第一台（单实例）；
- 客户端组件铺到所有节点。
"""

from __future__ import annotations

import json

from ambari_test.model import (
    SERVICE_CATALOG,
    DeploymentSpec,
    ordered_services,
)


def placement(spec: DeploymentSpec) -> dict[str, list[str]]:
    """返回 {host_group_name: [component, ...]}，顺序稳定。"""
    groups: dict[str, list[str]] = {f"host_group_{i}": [] for i in range(1, spec.nodes + 1)}
    for service_name in ordered_services(spec.cluster_services):
        definition = SERVICE_CATALOG[service_name]
        for component in definition.components:
            targets = (
                groups.keys()
                if component in definition.multi or component in definition.clients
                else [f"host_group_1"]
            )
            for group in targets:
                if component not in groups[group]:
                    groups[group].append(component)
    return groups


def build_blueprint(spec: DeploymentSpec) -> dict:
    groups = placement(spec)
    return {
        "Blueprints": {
            "blueprint_name": f"{spec.cluster_name}-bp",
            "stack_name": spec.stack_name,
            "stack_version": spec.stack_version,
        },
        "host_groups": [
            {
                "name": name,
                "components": [{"name": component} for component in components],
                "cardinality": "1",
            }
            for name, components in groups.items()
        ],
        "configurations": {},
    }


def build_cluster_template(spec: DeploymentSpec) -> dict:
    groups = placement(spec)
    return {
        "blueprint": f"{spec.cluster_name}-bp",
        "default_password": spec.ambari_password,
        "host_groups": [
            {
                "name": name,
                "hosts": [
                    {"fqdn": spec.nodes_named[int(name.rsplit("_", 1)[1]) - 1]}
                ],
            }
            for name in groups
        ],
    }


def dumps(payload: dict) -> str:
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def component_count(spec: DeploymentSpec) -> int:
    return sum(len(components) for components in placement(spec).values())
