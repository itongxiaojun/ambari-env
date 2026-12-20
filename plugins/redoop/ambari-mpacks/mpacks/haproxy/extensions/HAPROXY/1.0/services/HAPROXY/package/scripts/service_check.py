"""HAProxy service check entry point."""

from managed_service_v2 import ManagedServiceV2


class Check(ManagedServiceV2):
    service = "haproxy"
    component = "check"
    topology_fields = {"server_hosts": ("haproxy_server_hosts", False, False)}


if __name__ == "__main__":
    Check().execute()
