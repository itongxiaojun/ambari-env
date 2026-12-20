"""Ambari lifecycle entry point for the Cloudeon server component."""

from managed_service_v2 import ManagedServiceV2


class Server(ManagedServiceV2):
    service = "cloudeon"
    component = "server"
    topology_fields = {"server_host": ("cloudeon_server_hosts", True, False)}


if __name__ == "__main__":
    Server().execute()
