"""HAProxy Ambari component lifecycle entry point."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from resource_management.core.exceptions import Fail
from resource_management.libraries.script.script import Script

from managed_runtime import validate_result
from managed_service_v2 import ManagedServiceV2, observer_environment
from managed_topology import assigned_hosts
from native_config import collect
from observations import observer_python


class Haproxy(ManagedServiceV2):
    service = "haproxy"
    component = "server"
    topology_fields = {"server_hosts": ("haproxy_server_hosts", False, False)}

    def observe(self, action, publish=True):
        config = Script.get_config()
        command = config["commandParams"]
        parameters = assigned_hosts(config["configurations"][self.service + "-env"],
                                    config.get("clusterHostInfo", {}), self.topology_fields)
        request = {
            "schema_version": 1,
            "definition_snapshot": command["mpack_definition_snapshot"],
            "execution_id": command["mpack_execution_id"],
            "task_id": config.get("taskId"),
            "action": action,
            "parameters": parameters,
        }
        parameters["component"] = self.component
        parameters["native_configs"] = collect(config["configurations"], self.service)
        parameters["hostname"] = config["agentLevelParams"]["hostname"]
        parameters["cluster_configurations"] = config.get("configurations", {})
        parameters["cluster_host_info"] = config.get("clusterHostInfo", {})
        parameters["cluster_name"] = config.get("clusterName", "")
        levels = {}
        levels.update(config.get("hostLevelParams") or {})
        levels.update(config.get("clusterLevelParams") or {})
        parameters["stack_name"] = levels.get("stack_name", "")
        parameters["stack_version"] = levels.get("stack_version", "")
        parameters["definition_snapshot"] = command.get("mpack_definition_snapshot", "")
        with tempfile.TemporaryDirectory(prefix="ambari-haproxy-") as temporary:
            os.chmod(temporary, 0o700)
            source = Path(temporary) / "request.json"
            destination = Path(temporary) / "result.json"
            source.write_text(json.dumps(request), encoding="utf-8")
            process = subprocess.run(
                [observer_python(), str(Path(__file__).with_name("runtime.py")),
                 str(source), str(destination)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=self.install_timeout if action == "install" else 900,
                check=False, env=observer_environment())
            if not destination.is_file() or destination.stat().st_size > 1024 * 1024:
                raise Fail("HAProxy action has no bounded structured result")
            try:
                observation = validate_result(request, json.loads(destination.read_text()))
            except (TypeError, ValueError):
                raise Fail("HAProxy result has no matching execution identity")
            if publish:
                self.put_structured_out({"software_observation": observation})
            if process.returncode != 0 or observation["outcome"] != "APPLIED":
                raise Fail(observation.get("observations", {}).get("configuration_error") or
                           "HAProxy action is unresolved; inspect its structured error type")
            return observation

    def refresh_proxy_config(self, env):
        self.observe("refresh_proxy")


if __name__ == "__main__":
    Haproxy().execute()
