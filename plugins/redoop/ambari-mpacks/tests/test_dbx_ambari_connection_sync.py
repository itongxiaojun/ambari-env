import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "dbx_ambari_connection_sync.py"
CATALOGUE = ROOT / "tools" / "dbx_ambari_connections.json"

spec = importlib.util.spec_from_file_location("dbx_ambari_connection_sync", str(TOOL))
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


class ConnectionSyncTest(unittest.TestCase):
    def test_catalogue_is_read_only_and_has_no_plaintext_passwords(self):
        catalogue = json.loads(CATALOGUE.read_text(encoding="utf-8"))
        enabled = [item for item in catalogue["connections"] if item["enabled"]]
        disabled = [item for item in catalogue["connections"] if not item["enabled"]]
        self.assertEqual(17, len(enabled))
        self.assertEqual(set(),
                         {item["id"] for item in disabled})
        for item in catalogue["connections"]:
            self.assertNotIn("password", item)
            self.assertNotIn("root_password", item)
        for item in enabled:
            self.assertIs(True, item["read_only"])
            self.assertIs(True, item["is_production"])
        kafka = next(item for item in enabled if item["id"] == "ambari-dbx-kafka")
        self.assertEqual("mq", kafka["db_type"])
        self.assertEqual("kafka", kafka["driver_profile"])
        self.assertEqual("node1.ambari-cluster.local:9092",
                         kafka["external_config"]["extra"]["bootstrapServers"])
        oracle = next(item for item in enabled
                      if item["id"] == "ambari-dbx-oracle")
        self.assertEqual("oracle", oracle["db_type"])
        self.assertEqual("FREEPDB1", oracle["database"])
        self.assertEqual("DBX_READONLY", oracle["username"])
        clickhouse = next(item for item in enabled
                          if item["id"] == "ambari-dbx-clickhouse")
        self.assertEqual("clickhouse", clickhouse["db_type"])
        self.assertEqual("ck", clickhouse["username"])
        cloudberry = next(item for item in enabled
                          if item["id"] == "ambari-dbx-cloudberry")
        self.assertEqual("postgres", cloudberry["db_type"])
        self.assertEqual("cloudberry", cloudberry["database"])
        self.assertEqual("dbx_readonly", cloudberry["username"])
        oceanbase = next(item for item in enabled
                         if item["id"] == "ambari-dbx-oceanbase")
        self.assertEqual("mysql", oceanbase["db_type"])
        self.assertEqual("oceanbase", oceanbase["driver_profile"])
        self.assertEqual("node2.ambari-cluster.local", oceanbase["host"])
        self.assertEqual(2881, oceanbase["port"])
        self.assertEqual("dbx_readonly@sys", oceanbase["username"])
        self.assertEqual("OCEANBASE_RO_PASSWORD", oceanbase["password_env"])
        trino = next(item for item in enabled
                     if item["id"] == "ambari-dbx-trino")
        self.assertEqual("trino", trino["db_type"])
        self.assertEqual("node4.ambari-cluster.local", trino["host"])
        self.assertEqual(8086, trino["port"])
        self.assertEqual("dbx_readonly", trino["username"])
        self.assertNotIn("password_env", trino)
        self.assertIs(True, trino["read_only"])
        self.assertIs(True, trino["is_production"])
        presto = next(item for item in enabled
                      if item["id"] == "ambari-dbx-presto")
        self.assertEqual("prestosql", presto["db_type"])
        self.assertEqual("node4.ambari-cluster.local", presto["host"])
        self.assertEqual(8089, presto["port"])
        self.assertEqual("dbx_readonly", presto["username"])
        self.assertEqual("io.prestosql.jdbc.PrestoDriver",
                         presto["jdbc_driver_class"])
        self.assertEqual([
            "/var/lib/ambari-dbx/data/plugins/jdbc/drivers/maven/"
            "io.prestosql_presto-jdbc_350/jars/presto-jdbc-350.jar"
        ], presto["jdbc_driver_paths"])
        self.assertNotIn("password_env", presto)
        self.assertIs(True, presto["read_only"])
        self.assertIs(True, presto["is_production"])

    def test_build_config_injects_secret_and_rejects_unsafe_entries(self):
        entry = {
            "id": "x", "name": "X", "db_type": "mysql", "host": "db",
            "port": 1, "read_only": True, "is_production": True,
            "password_env": "TEST_PASSWORD",
        }
        config = sync.build_config(entry, {"TEST_PASSWORD": "secret"})
        self.assertEqual("secret", config["password"])
        self.assertNotIn("password_env", config)

        unsafe = dict(entry, read_only=False)
        with self.assertRaises(ValueError):
            sync.build_config(unsafe, {"TEST_PASSWORD": "secret"})
        with self.assertRaises(ValueError):
            sync.build_config(entry, {})

    def test_env_file_parsing(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as handle:
            name = handle.name
            handle.write("# comment\nA=one\nB=two=three\nEMPTY=\n")
        self.assertEqual({"A": "one", "B": "two=three", "EMPTY": ""},
                         sync.load_env_file(name))
        Path(name).unlink()


if __name__ == "__main__":
    unittest.main()
