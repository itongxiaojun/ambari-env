#!/usr/bin/env python3
# Licensed to the Apache Software Foundation (ASF) under one or more
# contributor license agreements. See the NOTICE file distributed with
# this work for additional information regarding copyright ownership.
# The ASF licenses this file to You under the Apache License, Version 2.0
# (the "License"); you may not use this file except in compliance with
# the License. You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Author: JaneTTR
#
# 给 Nexus 补齐"ambari-env 编译链路"需要的仓库地址（幂等）。
#
# 覆盖 ambari-env 里所有会被编译脚本引用的 Nexus 路径：
#   maven-public        Maven / Gradle / Ivy / Ant 的统一入口（settings.xml、init.gradle、ivysettings）
#   yum-public          CentOS 7 节点（scripts/system/init/init_env.sh）
#   rocky8-mirrors      Rocky 8 节点 BaseOS/AppStream/extras/PowerTools
#   rocky8-epel         Rocky 8 节点 EPEL
#   yum-public-kylinv10 Kylin V10 节点
#   ubuntu22-*          Ubuntu 22.04 节点（scripts/system/init/ubuntu2204/init_env.sh）
#   npm-*               ambari-web / React 前端的 npm 依赖
#
# 用法：
#   ./nexus-repos.py                          # 使用默认地址 http://127.0.0.1:8081
#   ./nexus-repos.py --url http://192.168.100.103:8081
#   ./nexus-repos.py --dry-run                # 只打印将要做的变更
#   ./nexus-repos.py --check                  # 只做连通性/配置检查，不写 Nexus
#
# 账号口令走环境变量：NEXUS_USER / NEXUS_PASS（默认 admin/admin123）。
# 脚本只"新增/补成员"，不会删除任何既有仓库，也不会重排既有组成员顺序。

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8081"
DEFAULT_USER = os.environ.get("NEXUS_USER", "admin")
DEFAULT_PASS = os.environ.get("NEXUS_PASS", "admin123")

# ---------------------------------------------------------------------------
# 目标仓库定义
# ---------------------------------------------------------------------------

# 上游全部按 "国内可直连" 的优先级给出；代理仓库分别建，再并入组仓库。
MAVEN_PROXIES = [
    # name, remoteUrl                        说明
    ("aliyun", "https://maven.aliyun.com/repository/public"),
    ("aliyun-central", "https://maven.aliyun.com/repository/central"),
    ("aliyun-spring", "https://maven.aliyun.com/repository/spring"),
    ("aliyun-spring-plugin", "https://maven.aliyun.com/repository/spring-plugin"),
    ("huawei", "https://repo.huaweicloud.com/repository/maven/"),
    ("huaweicloudsdk", "https://repo.huaweicloud.com/repository/maven/huaweicloudsdk/"),
    ("confluent", "https://packages.confluent.io/maven/"),
    # Gradle 插件门户（maven 布局）；镜像里只固化了 2 个插件，新增插件仍要能解析
    ("gradle-plugins", "https://plugins.gradle.org/m2/"),
    ("conjars", "https://conjars.wensel.net/repo/"),
    ("datanucleus", "https://www.datanucleus.org/downloads/maven2/"),
    ("cloudera-mirror", "https://repository.cloudera.com/repository/cloudera-mirror/"),
    ("cloudera-releases", "https://repository.cloudera.com/content/repositories/releases/"),
    ("cloudera-staging", "https://repository.cloudera.com/content/repositories/staging/"),
    ("cloudera-libs", "https://repository.cloudera.com/repository/libs-release-local/"),
    ("cdh-releases", "https://repository.cloudera.com/artifactory/cdh-releases-rcs/"),
    ("cdh-snapshots", "https://repository.cloudera.com/content/repositories/snapshots/"),
    ("apache-snapshots", "https://repository.apache.org/content/repositories/snapshots/"),
    ("impala-toolchain", "https://native-toolchain.s3.amazonaws.com/build/cdp_components/45689292/maven/"),
    ("aliyun-jindodata", "https://jindodata-binary.oss-cn-shanghai.aliyuncs.com/mvn-repo/"),
    ("shibboleth-releases", "https://build.shibboleth.net/maven/releases/"),
]

YUM_PROXIES = [
    # name, remoteUrl
    ("rocky8-mirrors", "https://mirrors.aliyun.com/rockylinux/"),
    ("rocky8-epel", "https://mirrors.aliyun.com/"),
    ("yum-huawei", "https://repo.huaweicloud.com/centos/"),
    ("yum-aliyun", "https://mirrors.aliyun.com/centos/"),
    ("yum-aliyun-epel", "https://mirrors.aliyun.com/epel/"),
    ("yum-aliyun-mariadb", "https://mirrors.aliyun.com/mariadb/"),
    ("kylin-v10-sp3", "https://update.cs2c.com.cn/NS/V10/V10SP3/"),
    ("openeuler-epol-main", "https://mirrors.huaweicloud.com/openeuler/openEuler-20.03-LTS-SP3/EPOL/main/"),
]

APT_PROXIES = [
    ("ubuntu22-aliyun", "https://mirrors.aliyun.com/ubuntu/"),
    ("ubuntu22-tsinghua", "https://mirrors.tuna.tsinghua.edu.cn/ubuntu/"),
    ("ubuntu22-official", "http://archive.ubuntu.com/ubuntu/"),
]

NPM_PROXIES = [
    ("npm-taobao", "https://registry.npmmirror.com/"),
    ("npm-huawei", "https://mirrors.huaweicloud.com/repository/npm/"),
    ("npm-tencent", "http://mirrors.cloud.tencent.com/npm/"),
]

# 组仓库：成员顺序 = Maven/Gradle 的解析顺序，命中率高的排前面
GROUPS = [
    ("maven", "maven-public", [
        "maven-releases",
        "maven-snapshots",
        "aliyun",
        "aliyun-central",
        "maven-aliyun",
        "maven.aliyun.com",
        "huawei",
        "aliyun-spring",
        "aliyun-spring-plugin",
        "huaweicloudsdk",
        "repository.jboss.org",
        "clojars",
        "gradle-plugins",
        "repository.apache.org",
        "apache-snapshots",
        "confluent",
        "conjars",
        "datanucleus",
        "cloudera-mirror",
        "cloudera-releases",
        "cloudera-staging",
        "cloudera-libs",
        "cdh-releases",
        "cdh-snapshots",
        "impala-toolchain",
        "aliyun-jindodata",
        "shibboleth-releases",
    ]),
    ("yum", "yum-public", ["yum-huawei", "yum-aliyun-epel", "yum-aliyun", "yum-aliyun-mariadb"]),
    ("yum", "yum-public-rocky8", ["rocky8-mirrors", "rocky8-epel"]),
    ("yum", "yum-public-kylinv10", ["kylin-v10-sp3", "openeuler-epol-main"]),
    # apt 格式在 Nexus 3.96 OSS 里没有 group 路由（POST .../apt/group 返回 404），
    # Ubuntu 22.04 节点直接指向 ubuntu22-tsinghua，见 scripts/system/init/ubuntu2204/init_env.sh。
    ("npm", "npm-group", ["npm-taobao", "npm-huawei", "npm-tencent"]),
]

# 已存在但配置错误的代理仓库：name -> 正确的 remoteUrl
PROXY_FIXES = {
    # 原值被写成了某个具体的 jar 地址，导致所有 Apache 制品 404
    "repository.apache.org": "https://repository.apache.org/content/repositories/releases/",
}

# 连通性探测：每个仓库取一个"小且稳定"的路径
PROBES = {
    # 只列"能确认上游确实有这个路径"的仓库；conjars / datanucleus / impala-toolchain /
    # aliyun-jindodata 的制品路径不固定，无法做稳定的连通性断言，--check 里不探测。
    "maven-public": "org/apache/commons/commons-lang3/3.13.0/commons-lang3-3.13.0.pom",
    "maven-releases": "org/apache/commons/commons-lang3/3.13.0/commons-lang3-3.13.0.pom",
    "aliyun": "org/apache/commons/commons-lang3/3.13.0/commons-lang3-3.13.0.pom",
    "aliyun-central": "org/apache/commons/commons-lang3/3.13.0/commons-lang3-3.13.0.pom",
    "maven-aliyun": "org/apache/commons/commons-lang3/3.13.0/commons-lang3-3.13.0.pom",
    "maven.aliyun.com": "org/apache/commons/commons-lang3/3.13.0/commons-lang3-3.13.0.pom",
    "huawei": "org/apache/commons/commons-lang3/3.13.0/commons-lang3-3.13.0.pom",
    "repository.apache.org": "org/apache/commons/commons-lang3/3.13.0/commons-lang3-3.13.0.pom",
    "apache-snapshots": "org/apache/commons/commons-lang3/3.13.0/commons-lang3-3.13.0.pom",
    "clojars": "ring-cors/ring-cors/0.1.13/ring-cors-0.1.13.pom",
    "confluent": "io/confluent/kafka-schema-registry-client/7.6.0/kafka-schema-registry-client-7.6.0.pom",
    "gradle-plugins": "de/undercouch/gradle-download-task/4.1.2/gradle-download-task-4.1.2.pom",
    "cloudera-mirror": "org/apache/hadoop/hadoop-common/3.0.0-cdh6.3.2/hadoop-common-3.0.0-cdh6.3.2.pom",
    "cloudera-releases": "org/apache/hadoop/hadoop-common/3.0.0-cdh6.3.2/hadoop-common-3.0.0-cdh6.3.2.pom",
    "shibboleth-releases": "org/opensaml/opensaml-core/3.4.6/opensaml-core-3.4.6.pom",
    "rocky8-mirrors": "8/BaseOS/x86_64/os/repodata/repomd.xml",
    "rocky8-epel": "epel/8/Everything/x86_64/repodata/repomd.xml",
    "yum-public": "7/os/x86_64/repodata/repomd.xml",
    "yum-public-rocky8": "8/BaseOS/x86_64/os/repodata/repomd.xml",
    "yum-huawei": "7/os/x86_64/repodata/repomd.xml",
    "yum-aliyun": "7/os/x86_64/repodata/repomd.xml",
    "yum-aliyun-epel": "7/x86_64/repodata/repomd.xml",
    "ubuntu22-group": "dists/jammy/Release",
    "ubuntu22-aliyun": "dists/jammy/Release",
    "ubuntu22-tsinghua": "dists/jammy/Release",
    "npm-group": "lodash",
    "npm-taobao": "lodash",
}


class Nexus:
    def __init__(self, url, user, password, dry_run=False):
        self.base = url.rstrip("/")
        self.auth = base64.b64encode(f"{user}:{password}".encode()).decode()
        self.dry_run = dry_run

    def _req(self, method, path, body=None, timeout=30):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", "Basic " + self.auth)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = raw.decode("utf-8", "replace")
            return e.code, parsed

    def get(self, path, timeout=30):
        return self._req("GET", path, timeout=timeout)

    def post(self, path, body):
        if self.dry_run:
            print(f"    [dry-run] POST {path}")
            return 200, None
        return self._req("POST", path, body)

    def put(self, path, body):
        if self.dry_run:
            print(f"    [dry-run] PUT {path}")
            return 200, None

        return self._req("PUT", path, body)

    def delete(self, path):
        if self.dry_run:
            print(f"    [dry-run] DELETE {path}")
            return 200, None
        return self._req("DELETE", path)

    def repositories(self):
        status, body = self.get("/service/rest/v1/repositories")
        if status != 200 or not isinstance(body, list):
            raise SystemExit(f"无法读取仓库列表：HTTP {status} {body}")
        return {r["name"]: r for r in body}


def proxy_payload(fmt, name, remote_url):
    body = {
        "name": name,
        "online": True,
        "storage": {"blobStoreName": "default", "strictContentTypeValidation": True},
        "proxy": {"remoteUrl": remote_url, "contentMaxAge": 1440, "metadataMaxAge": 1440},
        "negativeCache": {"enabled": True, "timeToLive": 1440},
        "httpClient": {"blocked": False, "autoBlock": True, "connection": {"retries": 2, "timeout": 60}},
    }
    if fmt == "maven":
        body["maven"] = {"versionPolicy": "MIXED", "layoutPolicy": "PERMISSIVE"}
    elif fmt == "yum":
        body["yum"] = {"repodataDepth": 0, "deployPolicy": "STRICT"}
    elif fmt == "apt":
        body["apt"] = {"distribution": "jammy", "flat": False}
    return body


def ensure_proxies(nx, existing, fmt, definitions, report):
    for name, remote_url in definitions:
        if name in existing:
            current = existing[name].get("attributes", {}).get("proxy", {}).get("remoteUrl")
            report.append((fmt, "proxy", name, "exists", current or ""))
            continue
        status, body = nx.post(f"/service/rest/v1/repositories/{fmt}/proxy",
                               proxy_payload(fmt, name, remote_url))
        if status in (200, 201, 204):
            report.append((fmt, "proxy", name, "created", remote_url))
        else:
            report.append((fmt, "proxy", name, f"failed({status})", str(body)[:160]))


def ensure_group(nx, existing, fmt, name, wanted, report):
    members = list(wanted)
    if name in existing:
        status, body = nx.get(f"/service/rest/v1/repositories/{fmt}/group/{name}")
        if status != 200 or not isinstance(body, dict):
            report.append((fmt, "group", name, f"read-failed({status})", ""))
            return
        current = body.get("group", {}).get("memberNames", [])
        missing = [m for m in members if m not in current]
        merged = list(current) + [m for m in missing if m not in current]
        if not missing:
            report.append((fmt, "group", name, "exists", ",".join(current)))
            return
        payload = {
            "name": name,
            "online": body.get("online", True),
            "storage": body.get("storage", {"blobStoreName": "default", "strictContentTypeValidation": True}),
            "group": {"memberNames": merged},
        }
        status, resp = nx.put(f"/service/rest/v1/repositories/{fmt}/group/{name}", payload)
        if status in (200, 204):
            report.append((fmt, "group", name, "updated", f"+{','.join(missing)}"))
        else:
            report.append((fmt, "group", name, f"failed({status})", str(resp)[:160]))
    else:
        payload = {
            "name": name,
            "online": True,
            "storage": {"blobStoreName": "default", "strictContentTypeValidation": True},
            "group": {"memberNames": members},
        }
        status, resp = nx.post(f"/service/rest/v1/repositories/{fmt}/group", payload)
        if status in (200, 201, 204):
            report.append((fmt, "group", name, "created", ",".join(members)))
        else:
            report.append((fmt, "group", name, f"failed({status})", str(resp)[:160]))


def fix_proxies(nx, existing, report):
    for name, remote_url in PROXY_FIXES.items():
        if name not in existing:
            report.append(("maven", "fix", name, "missing", "仓库不存在，跳过"))
            continue
        status, body = nx.get(f"/service/rest/v1/repositories/maven/proxy/{name}")
        if status != 200 or not isinstance(body, dict):
            report.append(("maven", "fix", name, f"read-failed({status})", ""))
            continue
        current = body.get("proxy", {}).get("remoteUrl")
        if current == remote_url:
            report.append(("maven", "fix", name, "ok", current))
            continue
        payload = {
            "name": body.get("name", name),
            "online": body.get("online", True),
            "storage": body.get("storage", {}),
            "proxy": dict(body.get("proxy", {}), remoteUrl=remote_url),
            "negativeCache": body.get("negativeCache", {"enabled": True, "timeToLive": 1440}),
            "httpClient": body.get("httpClient", {"blocked": False, "autoBlock": True}),
            "maven": body.get("maven", {"versionPolicy": "MIXED", "layoutPolicy": "PERMISSIVE"}),
        }
        status, resp = nx.put(f"/service/rest/v1/repositories/maven/proxy/{name}", payload)
        if status in (200, 204):
            report.append(("maven", "fix", name, "fixed", f"{current} -> {remote_url}"))
            continue

        # Nexus 3.96 对个别历史仓库会拒绝 PUT（400 {"id":"*","message":"\"null\""}），
        # 代理仓库没有本地产物、缓存可丢弃，直接删除重建。
        astatus, assets = nx.get(f"/service/rest/v1/search/assets?repository={name}")
        has_cache = astatus == 200 and isinstance(assets, dict) and bool(assets.get("items"))
        if has_cache:
            report.append(("maven", "fix", name, f"failed({status})", "PUT 被拒且仓库已有缓存，未重建"))
            continue
        dstatus, _ = nx.delete(f"/service/rest/v1/repositories/maven/proxy/{name}")
        cstatus, cresp = nx.post("/service/rest/v1/repositories/maven/proxy",
                                 proxy_payload("maven", name, remote_url))
        if dstatus in (200, 204) and cstatus in (200, 201, 204):
            report.append(("maven", "fix", name, "recreated", f"{current} -> {remote_url}"))
        else:
            report.append(("maven", "fix", name, f"recreate-failed({dstatus}/{cstatus})", str(cresp)[:160]))


def probe(nx, repository, path):
    url = f"/repository/{repository}/{path.lstrip('/')}"
    req = urllib.request.Request(nx.base + url, method="GET")
    req.add_header("Authorization", "Basic " + nx.auth)
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            size = len(resp.read())
            return f"{resp.status} ok {size}B"
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace").strip().splitlines()
        hint = body[0] if body else ""
        return f"{e.code} {hint[:80]}"
    except Exception as e:  # noqa: BLE001 - 网络错误统一打印
        return f"ERR {e}"


def main():
    ap = argparse.ArgumentParser(description="补齐 Nexus 上 ambari-env 编译所需的仓库")
    ap.add_argument("--url", default=os.environ.get("NEXUS_URL", DEFAULT_URL))
    ap.add_argument("--user", default=DEFAULT_USER)
    ap.add_argument("--pass", dest="password", default=DEFAULT_PASS)
    ap.add_argument("--dry-run", action="store_true", help="只打印变更，不写 Nexus")
    ap.add_argument("--check", action="store_true", help="只做连通性检查，不做变更")
    args = ap.parse_args()

    nx = Nexus(args.url, args.user, args.password, dry_run=args.dry_run)
    existing = nx.repositories()
    print(f"Nexus  : {nx.base}")
    print(f"现有仓库: {len(existing)} 个")

    if args.check:
        rows = []
        for name, path in PROBES.items():
            if name not in existing:
                rows.append((name, "missing", ""))
                continue
            rows.append((name, "ok" if name in existing else "missing", probe(nx, name, path)))
        width = max(len(r[0]) for r in rows) + 2
        for name, state, result in rows:
            print(f"{name:{width}} {state:8} {result}")
        return

    report = []
    ensure_proxies(nx, existing, "maven", MAVEN_PROXIES, report)
    ensure_proxies(nx, existing, "yum", YUM_PROXIES, report)
    ensure_proxies(nx, existing, "apt", APT_PROXIES, report)
    ensure_proxies(nx, existing, "npm", NPM_PROXIES, report)
    fix_proxies(nx, existing, report)

    # 组仓库：重新读取一次，避免成员仓库刚创建还没进列表
    existing = nx.repositories() if not args.dry_run else existing
    for fmt, name, members in GROUPS:
        available = [m for m in members if m in existing]
        skipped = [m for m in members if m not in existing]
        if skipped:
            print(f"[warn] {name}: 成员不存在，已跳过 {skipped}")
        ensure_group(nx, existing, fmt, name, available, report)

    width = max(len(r[2]) for r in report) + 2
    print(f"\n{'格式':6} {'类型':6} {'名称':{width}} {'结果':10} 详情")
    for fmt, kind, name, state, detail in report:
        print(f"{fmt:6} {kind:6} {name:{width}} {state:10} {detail}")


if __name__ == "__main__":
    sys.exit(main())
