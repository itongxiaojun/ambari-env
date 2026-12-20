"""Kerberos KDC service check: verify the applied configuration and live ticket issuance."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from resource_management.core.exceptions import Fail
from resource_management.libraries.script.script import Script

from observations import observer_python
import kdc_config as cfg


def run_probe(settings):
    with tempfile.TemporaryDirectory(prefix="ambari-kdc-probe-") as directory:
        os.chmod(directory, 0o700)
        source = Path(directory) / "settings.json"
        result = Path(directory) / "result.json"
        source.write_text(json.dumps(settings, sort_keys=True), encoding="utf-8")
        os.chmod(str(source), 0o600)
        process = subprocess.run(
            [observer_python(), str(Path(__file__).with_name("probe.py")), str(source), str(result)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180, check=False,
        )
        if not result.is_file():
            raise Fail("The Kerberos KDC health probe produced no result")
        try:
            value = json.loads(result.read_text(encoding="utf-8"))
        except ValueError:
            raise Fail("The Kerberos KDC health probe returned invalid JSON")
        if process.returncode != 0 or not value.get("ok"):
            raise Fail("Kerberos KDC health check failed: " +
                       str(value.get("detail") or "inspect the KDC host"))
        return value["observations"]


class Check(Script):
    def service_check(self, env):
        config = self.get_config()
        try:
            host = cfg.kdc_host_from_config(config)
            parameters = cfg.parameters_from_configurations(
                config.get("configurations", {}), host, config.get("clusterHostInfo"))
            values = cfg.settings(parameters)
            rendered = cfg.render_configuration(parameters)
            cfg.validate_configuration(values, rendered)
            applied = cfg.verify_applied(values, rendered)
            health = run_probe(cfg.probe_settings(values))
        except Exception as error:
            if isinstance(error, Fail):
                raise
            raise Fail(str(error))
        self.put_structured_out({
            "host": host,
            "configuration_sha256": applied["configuration_sha256"],
            "applied": applied,
            "health": health,
        })


if __name__ == "__main__":
    Check().execute()
