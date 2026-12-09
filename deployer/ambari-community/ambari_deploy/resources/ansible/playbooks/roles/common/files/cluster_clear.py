"""
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import os
import pwd
import shutil
import subprocess
import sys

DEBIAN_OS = "debian"
SUPPORTED_STACKS = frozenset({"bigtop"})
SUPPORTED_SYSTEM_TYPES = frozenset({DEBIAN_OS, "redhat"})
PROTECTED_PATHS = frozenset(
    {
        "/",
        "/bin",
        "/boot",
        "/dev",
        "/etc",
        "/home",
        "/lib",
        "/lib64",
        "/media",
        "/mnt",
        "/opt",
        "/proc",
        "/root",
        "/run",
        "/sbin",
        "/srv",
        "/sys",
        "/tmp",
        "/usr",
        "/usr/bin",
        "/usr/include",
        "/usr/lib",
        "/usr/local",
        "/usr/sbin",
        "/usr/share",
        "/var",
    }
)
NAME_SEPARATORS = ("-", "_", ".", ":")
FOUNDATION_PACKAGE_PREFIXES = (
    "bigtop",
    "bigtop-groovy",
    "bigtop-jsvc",
    "bigtop-select",
    "bigtop-utils",
)
SERVICE_PACKAGE_PREFIXES = {
    "alluxio": ("alluxio",),
    "ambari": ("ambari",),
    "metrics": ("ambari-metrics",),
    "celeborn": ("celeborn",),
    "flink": ("flink",),
    "hbase": ("hbase",),
    "hdfs": ("hadoop", "hdfs"),
    "hive": ("hive", "tez", "webhcat"),
    "infra_solr": ("ambari-infra-solr", "infra-solr"),
    "kafka": ("kafka",),
    "knox": ("knox",),
    "kyuubi": ("kyuubi",),
    "ranger": ("ranger",),
    "ranger_kms": ("ranger-kms",),
    "router": ("hadoop",),
    "solr": ("solr",),
    "spark": ("spark",),
    "trino": ("trino",),
    "yarn": ("yarn", "mapred"),
    "zookeeper": ("zookeeper",),
}
MANAGED_BINARIES = (
    "beeline",
    "hadoop",
    "hbase",
    "hcat",
    "hdfs",
    "hive",
    "hiveserver2",
    "kafka",
    "mapred",
    "python-wrap",
    "ranger-admin",
    "ranger-admin-start",
    "ranger-admin-stop",
    "ranger-kms",
    "ranger-usersync",
    "ranger-usersync-start",
    "ranger-usersync-stop",
    "solr",
    "yarn",
    "zookeeper-client",
    "zookeeper-server",
    "zookeeper-server-cleanup",
)
MANAGED_SERVICE_USERS = (
    "alluxio",
    "ambari",
    "ambari-qa",
    "ams",
    "celeborn",
    "flink",
    "hadoop",
    "hbase",
    "hcat",
    "hdfs",
    "hive",
    "infra-solr",
    "kafka",
    "kms",
    "knox",
    "kyuubi",
    "mapred",
    "ranger",
    "solr",
    "spark",
    "tez",
    "trino",
    "yarn",
    "yarn-ats",
    "zookeeper",
)


class CleanupError(RuntimeError):
    pass


class ClusterClear:
    def __init__(self, stack_name, data_dirs_str, system_type):
        if stack_name not in SUPPORTED_STACKS:
            raise CleanupError(
                f"Unsupported stack '{stack_name}'; expected one of: "
                f"{', '.join(sorted(SUPPORTED_STACKS))}"
            )
        if system_type not in SUPPORTED_SYSTEM_TYPES:
            raise CleanupError(
                f"Unsupported system type '{system_type}'; expected one of: "
                f"{', '.join(sorted(SUPPORTED_SYSTEM_TYPES))}"
            )

        self.system_type = system_type
        self.stack_name = stack_name
        self.data_dirs = self.get_data_dirs(data_dirs_str)

    def get_info(self):
        package_prefixes = tuple(
            dict.fromkeys(
                FOUNDATION_PACKAGE_PREFIXES
                + tuple(
                    prefix
                    for prefixes in SERVICE_PACKAGE_PREFIXES.values()
                    for prefix in prefixes
                )
            )
        )
        return {
            "components": package_prefixes,
            "bins": MANAGED_BINARIES,
            "service_users": MANAGED_SERVICE_USERS,
            "special_paths": [
                f"/usr/{self.stack_name}",
                "/tmp/hadoop-hdfs",
                "/tmp/cluster_cache",
                "/var/kafka-logs",
                f"/etc/default/{self.stack_name}",
                "/hadoop",
                "/kafka",
                "/etc/init.d/ambari",
                "/etc/security/keytabs",
            ],
        }

    @staticmethod
    def _matches_managed_name(name, managed_name):
        return name == managed_name or any(
            name.startswith(f"{managed_name}{separator}")
            for separator in NAME_SEPARATORS
        )

    def patterns_delete(self, dirname, managed_name):
        if not os.path.isdir(dirname):
            return
        for item in os.listdir(dirname):
            if self._matches_managed_name(item, managed_name):
                item_path = os.path.join(dirname, item)
                print(f"Removing managed path {item_path}")
                self.safe_delete(item_path)

    def terminate_user_processes(self, username):
        try:
            user_id = pwd.getpwnam(username).pw_uid
        except KeyError:
            return

        self.run_command(
            ["pkill", "-TERM", "-u", str(user_id)], allowed_return_codes={0, 1}
        )

    def remove_special_paths(self, paths):
        for path in paths:
            if os.path.lexists(path):
                print(f"Removing managed path {path}")
                self.safe_delete(path)

    def batch_delete(self, managed_names, target_dir):
        for managed_name in managed_names:
            self.patterns_delete(target_dir, managed_name)

    def uninstall_packages(self, components):
        if self.system_type == DEBIAN_OS:
            query_command = ["dpkg-query", "-W", "-f=${binary:Package}\n"]
        else:
            query_command = ["rpm", "-qa", "--qf", "%{NAME}\n"]

        result = self.run_command(query_command)
        installed_packages = {
            package.strip() for package in result.stdout.splitlines() if package.strip()
        }
        managed_packages = sorted(
            package
            for package in installed_packages
            if any(
                self._matches_managed_name(package, component)
                for component in components
            )
        )
        if not managed_packages:
            return

        print(f"Removing {len(managed_packages)} managed packages")
        if self.system_type == DEBIAN_OS:
            command = ["apt-get", "purge", "-y", *managed_packages]
            environment = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
        else:
            command = ["yum", "remove", "-y", *managed_packages]
            environment = None
        self.run_command(command, env=environment)

    @staticmethod
    def run_command(command, allowed_return_codes=None, env=None):
        allowed_return_codes = allowed_return_codes or {0}
        try:
            result = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                env=env,
            )
        except OSError as exc:
            raise CleanupError(f"Could not execute '{command[0]}': {exc}") from exc

        if result.returncode not in allowed_return_codes:
            detail = (result.stderr or result.stdout).strip() or "no error output"
            raise CleanupError(
                f"Command '{command[0]}' failed with exit code "
                f"{result.returncode}: {detail}"
            )
        return result

    def clean(self):
        info = self.get_info()
        components = info["components"]

        print("Terminating processes owned by managed service users")
        for user in info["service_users"]:
            self.terminate_user_processes(user)

        self.uninstall_packages(components)
        self.remove_special_paths(info["special_paths"])

        for target_dir in (
            "/etc/security/limits.d",
            "/opt",
            "/var/lib",
            "/usr/lib",
            "/var/log",
            "/etc",
            "/var/run",
        ):
            self.batch_delete(components, target_dir)

        self.batch_delete(info["bins"], "/usr/bin")

        for data_dir in self.data_dirs:
            if os.path.isdir(data_dir):
                self.batch_delete(components, data_dir)

    @staticmethod
    def get_data_dirs(data_dirs_str):
        if not isinstance(data_dirs_str, str):
            raise CleanupError(
                "Data directories must be supplied as a comma-separated string"
            )

        raw_paths = data_dirs_str.split(",")
        if not raw_paths or any(not path.strip() for path in raw_paths):
            raise CleanupError("At least one non-empty data directory is required")

        data_dirs = []
        resolved_paths = set()
        for raw_path in raw_paths:
            path = raw_path.strip()
            if not os.path.isabs(path):
                raise CleanupError(f"Data directory '{path}' must be absolute")
            normalized_path = os.path.normpath(path)
            if path != normalized_path:
                raise CleanupError(
                    f"Data directory '{path}' must be normalized and must not contain "
                    "'.' or '..'"
                )
            resolved_path = os.path.realpath(normalized_path)
            if normalized_path in PROTECTED_PATHS or resolved_path in PROTECTED_PATHS:
                raise CleanupError(f"Data directory '{path}' is protected")
            if resolved_path in resolved_paths:
                raise CleanupError(f"Duplicate data directory '{path}'")
            resolved_paths.add(resolved_path)
            data_dirs.append(normalized_path)
        return data_dirs

    @staticmethod
    def is_path_important(path):
        normalized_path = os.path.normpath(path)
        return (
            not os.path.isabs(path)
            or normalized_path in PROTECTED_PATHS
            or os.path.realpath(normalized_path) in PROTECTED_PATHS
        )

    def safe_delete(self, path):
        normalized_path = os.path.normpath(path)
        if not os.path.isabs(path) or normalized_path in PROTECTED_PATHS:
            raise CleanupError(f"Refusing to delete protected path '{path}'")

        try:
            if os.path.islink(path):
                os.unlink(path)
            elif self.is_path_important(path):
                raise CleanupError(f"Refusing to delete protected path '{path}'")
            elif os.path.isfile(path):
                os.remove(path)
            elif os.path.isdir(path):
                shutil.rmtree(path)
        except OSError as exc:
            raise CleanupError(f"Could not delete '{path}': {exc}") from exc


def main(arguments=None):
    arguments = sys.argv[1:] if arguments is None else arguments
    if len(arguments) != 3:
        raise CleanupError("Usage: cluster_clear.py STACK_NAME DATA_DIRS SYSTEM_TYPE")

    stack_name, data_dirs, system_type = arguments
    ClusterClear(stack_name, data_dirs, system_type).clean()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CleanupError as error:
        print(f"Cluster reset failed: {error}", file=sys.stderr)
        sys.exit(2)
