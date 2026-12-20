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

from managed_service_v2 import ManagedServiceV2
from resource_management.libraries.script.script import Script


class Server(ManagedServiceV2):
    service = "onlyoffice"
    component = "server"
    topology_fields = {"server_host": ("onlyoffice_documentserver_hosts", True, False)}

    def install(self, env):
        # The vendor RPM creates the "ds" user and owns /var/lib/onlyoffice.
        # Creating an Ambari "onlyoffice" user with the same home would take
        # over that directory (mode 0700) and break the vendor services.
        if Script.get_config().get("repositoryFile"):
            Script.repository_util.create_repo_files()
        self.install_packages(env)
        self.observe("install")


if __name__ == "__main__":
    Server().execute()
