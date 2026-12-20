#!/usr/bin/env python3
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

import os
import secrets
import string
import traceback

from ambari_commons import import_utils

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STACKS_DIR = os.path.join(SCRIPT_DIR, "../../../../../stacks/")
PARENT_FILE = os.path.join(STACKS_DIR, "service_advisor.py")

try:
  if "BASE_SERVICE_ADVISOR" in os.environ:
    PARENT_FILE = os.environ["BASE_SERVICE_ADVISOR"]
  with open(PARENT_FILE, "rb") as parent_file:
    service_advisor = import_utils.load_module(
      "service_advisor",
      parent_file,
      PARENT_FILE,
      (".py", "rb", import_utils.PY_SOURCE),
    )
except Exception:
  traceback.print_exc()
  raise

TOKEN_ALPHABET = string.ascii_lowercase + string.digits


def generate_bootstrap_token():
  """Return a kubeadm bootstrap token of the form abcdef.0123456789abcdef."""
  return (
    "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(6))
    + "."
    + "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(16))
  )


class K8SServiceAdvisor(service_advisor.ServiceAdvisor):
  def __init__(self, *args, **kwargs):
    super().__init__(*args, **kwargs)
    self.initialize_logger("K8SServiceAdvisor")

  @staticmethod
  def _service_names(services):
    return {
      service.get("StackServices", {}).get("service_name")
      for service in (services or {}).get("services", [])
    }

  @staticmethod
  def _configured_token(configurations, services):
    for source in (configurations, (services or {}).get("configurations", {})):
      properties = ((source or {}).get("k8s-env", {}) or {}).get("properties", {})
      token = properties.get("bootstrap_token")
      if token:
        return token.strip()
    return ""

  def getServiceConfigurationRecommendations(
    self, configurations, clusterData, services, hosts
  ):
    if "K8S" not in self._service_names(services):
      return
    if self._configured_token(configurations, services):
      return
    put_k8s_env = self.putProperty(configurations, "k8s-env", services)
    put_k8s_env("bootstrap_token", generate_bootstrap_token())
