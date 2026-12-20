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
import re
import sys
import uuid
from pathlib import Path

COLLECTION_PREFIX = "ambari_mpack_milvus_"
DIMENSION = 4


def normalize_version(value):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if value.startswith("v"):
        value = value[1:]
    return value


def version_ok(value):
    return re.match(r"^2\.6\.3([-+].*)?$", normalize_version(value)) is not None


def sanitize(value, secret):
    text = str(value)
    if secret:
        text = text.replace(secret, "***")
    return text[:300]


def is_auth_error(value):
    text = str(value).lower()
    return any(token in text for token in (
        "unauthenticated", "authentication", "password", "credential",
        "permission denied", "user root does not exist"))


def run_check(request, client_factory=None, sdk_version=None):
    execution_id = request["execution_id"]
    collection = COLLECTION_PREFIX + uuid.UUID(execution_id).hex
    result = {
        "schema_version": 1, "execution_id": execution_id, "outcome": "UNRESOLVED",
        "stage": "client", "collection": collection, "cleanup": True,
        "inserted": 0, "search_id": None, "query_count": 0,
        "server_version": None, "sdk_version": sdk_version,
    }
    secret = request.get("root_password")
    client = None
    created = False
    try:
        if client_factory is None:
            import pymilvus
            from pymilvus import MilvusClient
            result["sdk_version"] = getattr(pymilvus, "__version__", None)

            def client_factory(uri, token):
                return MilvusClient(uri=uri, token=token, timeout=10)

        uri = "http://%s:%d" % (request["host"], int(request["port"]))
        token = str(request.get("root_user", "root")) + ":" + str(secret)
        result["stage"] = "client"
        try:
            client = client_factory(uri=uri, token=token)
            server_version = client.get_server_version()
        except Exception as error:
            if is_auth_error(error):
                result["stage"] = "authentication"
            raise
        result["server_version"] = server_version
        if not version_ok(server_version):
            result["stage"] = "version"
            raise ValueError("Milvus server version differs from 2.6.3")

        result["stage"] = "create"
        client.create_collection(
            collection_name=collection, dimension=DIMENSION, primary_field_name="id",
            id_type="int", vector_field_name="vector", metric_type="L2",
            auto_id=False, consistency_level="Strong")
        created = True

        result["stage"] = "insert"
        inserted = client.insert(collection, [
            {"id": 1, "vector": [0.1, 0.2, 0.3, 0.4]},
            {"id": 2, "vector": [0.9, 0.8, 0.7, 0.6]},
        ])
        if not isinstance(inserted, dict) or inserted.get("insert_count") != 2:
            raise RuntimeError("Milvus insert did not report two rows")
        result["inserted"] = 2

        result["stage"] = "flush"
        client.flush(collection)

        result["stage"] = "search"
        hits = client.search(collection, data=[[0.1, 0.2, 0.3, 0.4]], limit=1,
                             output_fields=["id"],
                             search_params={"metric_type": "L2", "params": {}})
        if not hits or not hits[0]:
            raise RuntimeError("Milvus search returned no hits")
        first = hits[0][0]
        search_id = int(first["id"] if isinstance(first, dict) else first.id)
        result["search_id"] = search_id
        if search_id != 1:
            raise RuntimeError("Milvus search returned an unexpected id")

        result["stage"] = "query"
        rows = client.query(collection, filter="id in [1, 2]", output_fields=["id"])
        ids = sorted(int(row["id"]) for row in rows)
        result["query_count"] = len(ids)
        if ids != [1, 2]:
            raise RuntimeError("Milvus query returned unexpected rows")

        result["stage"] = "cleanup"
        client.drop_collection(collection)
        created = False
        result["cleanup"] = True
        result["stage"] = "verified"
    except Exception as error:
        result["error_type"] = type(error).__name__
        result["error"] = sanitize(error, secret)
        if is_auth_error(error):
            result["stage"] = "authentication"
    finally:
        if created and client is not None:
            try:
                client.drop_collection(collection)
                result["cleanup"] = True
            except Exception as error:
                result["cleanup"] = False
                result["stage"] = "cleanup"
                if not result.get("error_type"):
                    result["error_type"] = type(error).__name__
                result["error"] = sanitize(error, secret)
        result["outcome"] = (
            "APPLIED" if result["stage"] == "verified" and result["cleanup"]
            and not result.get("error_type") else "UNRESOLVED")
    return result


def main():
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    result = run_check(request)
    destination = Path(sys.argv[2])
    destination.write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
    try:
        os.chmod(str(destination), 0o600)
    except OSError:
        pass


if __name__ == "__main__":
    main()
