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

from kube_service import KubeService


class KubeMaster(KubeService):
    component = "master"
    topology_fields = {"master_host": ("kube_master_hosts", True, False)}

    def headlamp_deploy(self, env):
        self.observe("headlamp_deploy")

    def headlamp_undeploy(self, env):
        self.observe("headlamp_undeploy")


if __name__ == "__main__":
    KubeMaster().execute()
