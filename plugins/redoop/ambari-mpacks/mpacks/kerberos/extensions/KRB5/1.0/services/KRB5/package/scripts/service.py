"""Kerberos KDC Ambari service lifecycle entry point."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from resource_management.core.exceptions import ComponentIsNotRunning, Fail
from resource_management.libraries.script.script import Script

from observations import observer_python, validate_result
import kdc_config


class Service(Script):
    def observe(self, action, publish=True):
        config = Script.get_config()
        params = config.get("commandParams", {})
        missing = [name for name in ("mpack_definition_snapshot", "mpack_execution_id")
                   if name not in params]
        if missing:
            raise Fail("This Kerberos KDC definition requires the Ambari management pack execution protocol")
        require_host = action in ("configure", "start", "health")
        kdc_host = kdc_config.kdc_host_from_config(config, required=require_host)
        environment = kdc_config.parameters_from_configurations(
            config.get("configurations", {}), kdc_host, config.get("clusterHostInfo"),
            require_host=require_host)
        request = {
            "schema_version": 1,
            "definition_snapshot": params["mpack_definition_snapshot"],
            "execution_id": params["mpack_execution_id"],
            "task_id": config.get("taskId"),
            "action": action,
            "parameters": environment,
        }
        with tempfile.TemporaryDirectory(prefix="ambari-service-") as directory:
            os.chmod(directory, 0o700)
            source = Path(directory) / "request.json"
            result = Path(directory) / "result.json"
            source.write_text(json.dumps(request), encoding="utf-8")
            os.chmod(str(source), 0o600)
            process = subprocess.run(
                [observer_python(), str(Path(__file__).with_name("observer.py")),
                 str(source), str(result)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=3600, check=False)
            if not result.is_file() or result.stat().st_size > 1024 * 1024:
                raise Fail("Service action has no bounded structured result")
            with result.open(encoding="utf-8") as output:
                observation = json.load(output)
            if observation.get("outcome") == "UNRESOLVED":
                for key in ("schema_version", "definition_snapshot", "execution_id", "task_id", "action"):
                    if type(observation.get(key)) is not type(request[key]) or observation.get(key) != request[key]:
                        raise Fail("Service failure result belongs to another execution")
                if not isinstance(observation.get("observations"), dict):
                    raise Fail("Service failure result has no structured observations")
                if publish:
                    self.put_structured_out({"software_observation": observation})
                details = observation["observations"]
                message = (details.get("configuration_error") or details.get("detail")
                           or "Service action failed; inspect the structured error type")
                raise Fail(message)
            try:
                validate_result(request, observation)
            except ValueError as error:
                raise Fail(str(error))
            if process.returncode != 0 or observation.get("outcome") != "APPLIED":
                raise Fail("Service action did not produce a verified result")
            if publish:
                self.put_structured_out({"software_observation": observation})
            return observation

    def install(self, env):
        if Script.get_config().get("repositoryFile"):
            Script.repository_util.create_repo_files()
        self.install_packages(env)
        self.observe("install")

    def configure(self, env):
        self.observe("configure")

    def start(self, env):
        self.observe("start")

    def stop(self, env):
        self.observe("stop")

    def status(self, env):
        try:
            self.observe("health", publish=False)
        except Fail:
            raise ComponentIsNotRunning()

    def version_check(self, env):
        self.observe("version")


if __name__ == "__main__":
    Service().execute()
