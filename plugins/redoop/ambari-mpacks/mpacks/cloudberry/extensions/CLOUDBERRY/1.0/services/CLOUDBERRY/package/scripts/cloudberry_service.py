"""
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License. You may obtain a copy of the License at
http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from managed_service_v2 import ManagedServiceV2
from managed_topology import assigned_hosts
from managed_runtime import validate_result
from native_config import collect
from observations import observer_python
from resource_management.core.exceptions import Fail
from resource_management.libraries.script.script import Script

TOPOLOGY_FIELDS = {
    "coordinator_host": ("cloudberry_coordinator_hosts", True, False),
    "standby_host": ("cloudberry_standby_coordinator_hosts", True, True),
    "segment_hosts": ("cloudberry_segment_hosts", False, False),
}

ACTION_TIMEOUTS = {
    "install": 7200,
    "configure": 900,
    "start": 7200,
    "stop": 900,
    "status": 300,
    "version": 300,
    "check": 1200,
}


def observer_environment():
    return {key: value for key, value in os.environ.items()
            if key not in {"PYTHONPATH", "PYTHONHOME"}}


class CloudBerryService(ManagedServiceV2):
    service = "cloudberry"
    topology_fields = TOPOLOGY_FIELDS

    def observe(self, action, publish=True):
        config = Script.get_config()
        command = config["commandParams"]
        request = {
            "schema_version": 1,
            "definition_snapshot": command["mpack_definition_snapshot"],
            "execution_id": command["mpack_execution_id"],
            "task_id": config.get("taskId"),
            "action": action,
            "parameters": assigned_hosts(
                config["configurations"][self.service + "-env"],
                config.get("clusterHostInfo", {}),
                self.topology_fields,
            ),
        }
        request["parameters"]["component"] = self.component
        request["parameters"]["native_configs"] = collect(
            config["configurations"], self.service)
        request["parameters"]["hostname"] = config["agentLevelParams"]["hostname"]
        with tempfile.TemporaryDirectory(prefix="ambari-" + self.service + "-") as temporary:
            os.chmod(temporary, 0o700)
            source = Path(temporary) / "request.json"
            destination = Path(temporary) / "result.json"
            source.write_text(json.dumps(request), encoding="utf-8")
            process = subprocess.run(
                [observer_python(), str(Path(__file__).with_name("runtime.py")),
                 str(source), str(destination)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=ACTION_TIMEOUTS.get(action, 900),
                check=False,
                env=observer_environment(),
            )
            if not destination.is_file() or destination.stat().st_size > 1024 * 1024:
                raise Fail("Service action has no bounded structured result")
            try:
                observation = validate_result(
                    request, json.loads(destination.read_text(encoding="utf-8")))
            except (TypeError, ValueError):
                raise Fail("Service result has no matching execution identity")
            if publish:
                self.put_structured_out({"software_observation": observation})
            if process.returncode != 0 or observation["outcome"] != "APPLIED":
                details = observation.get("observations", {})
                message = details.get("configuration_error") or details.get("error_summary")
                if not message:
                    message = "Service action is unresolved: " + str(
                        details.get("error_type", "unknown error"))
                raise Fail(message)
            return observation

    def install(self, env):
        if Script.get_config().get("repositoryFile"):
            Script.repository_util.create_repo_files()
        self.install_packages(env)
        self.observe("install")
