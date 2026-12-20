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

from resource_management.core.exceptions import Fail
from resource_management.libraries.script.script import Script

from managed_runtime import validate_result
from managed_service_v2 import ManagedServiceV2, observer_environment
from managed_topology import assigned_hosts
from native_config import collect
from observations import observer_python


class JumpServerService(ManagedServiceV2):
    service = "jumpserver"
    component = "server"
    # JUMPSERVER_SERVER has one or more hosts; JUMPSERVER_DATA is a single
    # host.  The data host is kept separate so the application containers
    # always use an external PostgreSQL/Redis and never start a second local
    # database with the same Compose project name.
    topology_fields = {
        "server_hosts": ("jumpserver_server_hosts", False, False),
        "data_host": ("jumpserver_data_hosts", True, False),
    }
    install_timeout = 7200

    def observe(self, action, publish=True):
        config = Script.get_config()
        command = config.get("commandParams") or {}
        missing = [
            name for name in ("mpack_definition_snapshot", "mpack_execution_id")
            if name not in command
        ]
        if missing:
            raise Fail(
                "This JUMPSERVER definition requires the Ambari management pack execution "
                "protocol: missing " + ", ".join(missing)
            )
        request = {
            "schema_version": 1,
            "definition_snapshot": command["mpack_definition_snapshot"],
            "execution_id": command["mpack_execution_id"],
            "task_id": config.get("taskId"),
            "action": action,
            "parameters": assigned_hosts(
                config["configurations"][self.service + "-env"],
                config.get("clusterHostInfo", {}),
                self.topology_fields),
        }
        request["parameters"]["component"] = self.component
        request["parameters"]["native_configs"] = collect(
            config["configurations"], self.service)
        request["parameters"]["hostname"] = config["agentLevelParams"]["hostname"]
        timeout = self.install_timeout if action in {"install", "start"} else 900
        with tempfile.TemporaryDirectory(prefix="ambari-" + self.service + "-") as temporary:
            os.chmod(temporary, 0o700)
            source, destination = (
                Path(temporary) / "request.json", Path(temporary) / "result.json")
            source.write_text(json.dumps(request), encoding="utf-8")
            os.chmod(str(source), 0o600)
            process = subprocess.run(
                [observer_python(), str(Path(__file__).with_name("runtime.py")),
                 str(source), str(destination)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=timeout, check=False, env=observer_environment())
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
                raise Fail(
                    observation.get("observations", {}).get("configuration_error")
                    or "Service action is unresolved; inspect its structured error type"
                )
            return observation

    def install(self, env):
        if Script.get_config().get("repositoryFile"):
            Script.repository_util.create_repo_files()
        self.install_packages(env)
        self.observe("install")
