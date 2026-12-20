"""Ambari Quick Links based reverse-proxy route generation for the HAProxy mpack.

The module contains pure parsing/rendering helpers plus two read-only
discovery backends (local Ambari agent cache and the Ambari stack API).
It never logs or renders credentials.
"""

import base64
import hashlib
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

WUJIE_VERSION = "2.1.1"

DEFAULT_STATUS_REGEX = r"^(2\d\d|3\d\d|401|403)$"

DIAGNOSTIC_PATH = re.compile(r"(^|/)(jmx|logs|stacks|dump|conf)(/|$)|(^|/)zk\.jsp(?:/|$)")
DIAGNOSTIC_NAME = re.compile(r"(^|_)(jmx|logs|stacks|dump)$|^thread_stacks$|^debug_dump$")
ENDPOINT_HOST = re.compile(
    r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)"
    r"(?:\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?))*$")
SNAPSHOT_STORE = Path("/var/lib/ambari-server/mpack-store/snapshots")
QUICKLINKS_ALIASES = {"MAPREDUCE2": ("YARN", "quicklinks-mapred")}


class Skip(Exception):
    """A single link cannot be proxied; the reason is recorded in the manifest."""


def _bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return default
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "on"):
        return True
    if text in ("false", "0", "no", "off"):
        return False
    raise ValueError("Invalid boolean value")


def _integer(value, minimum, maximum, name):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("Invalid integer value for " + name)
    if not minimum <= number <= maximum:
        raise ValueError("Value out of range for " + name)
    return number


def _patterns(value):
    if not isinstance(value, str) or not value.strip():
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _matches(patterns, text):
    for pattern in patterns:
        try:
            if re.search(pattern, text, re.I):
                return True
        except re.error:
            raise ValueError("Invalid filter expression")
    return False


def parse_proxy(raw):
    raw = raw or {}
    return {
        "enabled": _bool(raw.get("enabled"), False),
        "mode": (raw.get("mode") or "vhost").strip().lower(),
        "base_domain": (raw.get("base_domain") or "").strip().rstrip("."),
        "public_scheme": (raw.get("public_scheme") or "http").strip().lower(),
        "public_port": _integer(raw.get("public_port", "18080"), 1, 65535, "public_port"),
        "public_host": (raw.get("public_host") or "").strip(),
        "include_services": _patterns(raw.get("include_services")),
        "exclude_services": _patterns(raw.get("exclude_services")),
        "include_links": _patterns(raw.get("include_links")),
        "exclude_links": _patterns(raw.get("exclude_links")),
        "include_diagnostics": _bool(raw.get("include_diagnostics"), False),
        "ambari_source": (raw.get("ambari_source") or "auto").strip().lower(),
        "ambari_url": (raw.get("ambari_url") or "").strip().rstrip("/"),
        "ambari_user": (raw.get("ambari_user") or "").strip(),
        "ambari_password": raw.get("ambari_password") or "",
        "health_path": (raw.get("health_path") or "/").strip(),
        "health_status_regex": (raw.get("health_status_regex") or DEFAULT_STATUS_REGEX).strip(),
        "rewrite_internal_redirects": _bool(raw.get("rewrite_internal_redirects"), True),
        "refresh_on_configure": _bool(raw.get("refresh_on_configure"), True),
        "refresh_on_start": _bool(raw.get("refresh_on_start"), True),
        "reload_on_change": _bool(raw.get("reload_on_change"), True),
        "port_base": _integer(raw.get("port_base", "18080"), 1, 65535, "port_base"),
    }


def parse_portal(raw):
    raw = raw or {}
    return {
        "enabled": _bool(raw.get("enabled"), False),
        "title": (raw.get("title") or "Ambari Service Portal").strip(),
        "portal_vhost": (raw.get("portal_vhost") or "").strip().lower().rstrip("."),
        "portal_host": (raw.get("portal_host") or "").strip(),
        "portal_port": _integer(raw.get("portal_port", "18081"), 1, 65535, "portal_port"),
        "portal_backend_port": _integer(raw.get("portal_backend_port", "18090"), 1, 65535, "portal_backend_port"),
        "portal_origin": (raw.get("portal_origin") or "").strip().rstrip("/"),
        "default_embed": (raw.get("default_embed") or "auto").strip().lower(),
        "allow_iframe_fallback": _bool(raw.get("allow_iframe_fallback"), False),
        "iframing_allowlist": [item.strip() for item in (raw.get("iframing_allowlist") or "").split(",") if item.strip()],
        "cors_for_wujie": _bool(raw.get("cors_for_wujie"), True),
    }


def parse_links(text):
    if not isinstance(text, str) or not text.strip():
        return {"extra": [], "overrides": [], "exclude": [], "component_endpoints": []}
    try:
        value = json.loads(text)
    except ValueError:
        raise ValueError("haproxy-links content is not valid JSON")
    if not isinstance(value, dict):
        raise ValueError("haproxy-links content must be a JSON object")
    unknown = set(value) - {"extra", "overrides", "exclude", "component_endpoints"}
    if unknown:
        raise ValueError("Unknown haproxy-links keys: " + ", ".join(sorted(unknown)))
    for key in ("extra", "overrides", "exclude", "component_endpoints"):
        if not isinstance(value.get(key, []), list):
            raise ValueError("haproxy-links/" + key + " must be a list")
        value.setdefault(key, [])
    return value


def _meet(configs, site, prop, desired):
    value = (configs.get(site) or {}).get(prop)
    if desired == "NOT_EXIST":
        return value is None
    if desired == "EXIST":
        return value is not None
    return value == desired


def resolve_scheme(protocol, configs):
    if not isinstance(protocol, dict):
        hdfs = configs.get("hdfs-site") or {}
        return "https" if hdfs.get("dfs.http.policy") == "HTTPS_ONLY" else "http"
    kind = protocol.get("type")
    if kind == "HTTPS_ONLY":
        return "https"
    if kind == "HTTP_ONLY":
        return "http"
    checks = protocol.get("checks")
    if not checks:
        hdfs = configs.get("hdfs-site") or {}
        return "https" if hdfs.get("dfs.http.policy") == "HTTPS_ONLY" else "http"
    met = all(_meet(configs, check.get("site"), check.get("property"), check.get("desired"))
              for check in checks if isinstance(check, dict))
    text = (kind or "http").lower()
    if met:
        return text if text in ("http", "https") else "http"
    return "http" if text == "https" else "https"


def resolve_port(spec, scheme, configs):
    if not isinstance(spec, dict):
        raise Skip("missing_port")
    prop = spec.get(scheme + "_property")
    default = spec.get(scheme + "_default_port")
    site = spec.get("site")
    value = (configs.get(site) or {}).get(prop) if prop and site else None
    if value not in (None, ""):
        regex = spec.get(scheme + "_regex") or spec.get("regex")
        if regex:
            match = re.search(regex, str(value))
            if match:
                captured = match.group(1) if match.groups() else match.group(0)
                if captured and str(captured).isdigit():
                    number = int(captured)
                    if 1 <= number <= 65535:
                        return number
        elif str(value).isdigit():
            number = int(value)
            if 1 <= number <= 65535:
                return number
    if default is not None and str(default).isdigit():
        number = int(default)
        if 1 <= number <= 65535:
            return number
    raise Skip("missing_port")


def _url_path(url):
    if not isinstance(url, str):
        raise Skip("invalid_url")
    if "${" in url:
        raise Skip("config_placeholder_unsupported")
    parts = url.split("%@")
    if len(parts) != 4:
        raise Skip("unsupported_url_template")
    tail = parts[3]
    if not tail:
        return "/"
    if not tail.startswith("/"):
        raise Skip("invalid_url_path")
    return tail


def parse_quicklink(link, service_protocol, configs, component_endpoint=None):
    if not isinstance(link, dict):
        raise Skip("invalid_link")
    name = link.get("name")
    if not isinstance(name, str) or not name:
        raise Skip("missing_name")
    if str(link.get("requires_user_name", "false")).lower() == "true":
        raise Skip("requires_user_name")
    if link.get("removed"):
        raise Skip("removed")
    component = link.get("component_name")
    if not isinstance(component, str) or not component:
        raise Skip("missing_component")
    endpoint = component_endpoint or {}
    protocol = link.get("protocol") or service_protocol
    scheme = endpoint.get("scheme") or resolve_scheme(protocol, configs)
    if endpoint.get("port") is not None:
        port = endpoint["port"]
    else:
        port = resolve_port(link.get("port"), scheme, configs)
    path = _url_path(link.get("url"))
    return {
        "name": name,
        "label": link.get("label") or name,
        "component": component,
        "scheme": scheme,
        "port": port,
        "path": path,
    }


def _is_diagnostic(item):
    return bool(DIAGNOSTIC_PATH.search(item.get("path", "/"))) or bool(
        DIAGNOSTIC_NAME.search(item.get("name", "")))


def _slug(value):
    text = re.sub(r"[^a-z0-9-]+", "-", value.lower())
    text = re.sub(r"-+", "-", text).strip("-")
    return text or "app"


def _server_name(host, index):
    base = re.sub(r"[^a-z0-9]+", "-", host.split(".")[0].lower()).strip("-") or "srv"
    return "srv-%s-%d" % (base[:32], index)


def _host_regex(hosts):
    return "|".join(re.escape(host) for host in hosts)


def _primary(links):
    usable = [item for item in links if not _is_diagnostic(item)]
    return sorted(usable or links, key=lambda item: (item["path"] != "/", len(item["path"]), item["name"]))[0]


def _default_health(service, component):
    if service.upper() == "HDFS" and component.upper() == "NAMENODE":
        return {"path": "/jmx?qry=Hadoop:service=NameNode,name=NameNodeStatus",
                "expect_string": '"State" : "active"'}
    if service.upper() == "YARN" and component.upper() == "RESOURCEMANAGER":
        return {"path": "/ws/v1/cluster/info", "expect_string": '"haState":"ACTIVE"',
                "headers": {"Accept": "application/json"}}
    return None


def _quote(value):
    text = str(value).replace("\\", "\\\\").replace("\"", "\\\"")
    if any(c in text for c in "\r\n"):
        raise ValueError("Invalid quoted configuration value")
    return "\"" + text + "\""


def resolve_embed(requested, portal, group_id):
    if requested == "auto":
        return "tab"
    if not portal.get("enabled") and requested != "tab":
        return "tab"
    if requested == "iframe":
        allowlist = portal.get("iframing_allowlist", [])
        allowed = portal.get("allow_iframe_fallback") and (group_id in allowlist or "*" in allowlist)
        return "iframe" if allowed else "tab"
    return requested if requested in ("wujie", "iframe", "tab") else "tab"


def _endpoint_host(value, label):
    if not isinstance(value, str) or not value or not ENDPOINT_HOST.fullmatch(value):
        raise ValueError("Invalid " + label)
    return value


def _component_endpoints(entries):
    if not isinstance(entries, list):
        raise ValueError("haproxy-links/component_endpoints must be a list")
    result = {}
    allowed = {"service", "component", "host", "hosts", "port", "scheme"}
    for index, entry in enumerate(entries):
        label = "haproxy-links/component_endpoints[%d]" % index
        if not isinstance(entry, dict):
            raise ValueError(label + " must be an object")
        unknown = set(entry) - allowed
        if unknown:
            raise ValueError(label + " has unknown field(s): " + ", ".join(sorted(unknown)))
        service = entry.get("service")
        component = entry.get("component")
        if not isinstance(service, str) or not service or not isinstance(component, str) or not component:
            raise ValueError(label + " requires service and component")
        if (service, component) in result:
            raise ValueError(label + " duplicates %s/%s" % (service, component))
        endpoint = {}
        host = entry.get("host")
        hosts = entry.get("hosts")
        if host not in (None, "") and hosts not in (None, ""):
            raise ValueError(label + " must not set both host and hosts")
        if host not in (None, ""):
            endpoint["host"] = _endpoint_host(host, label + " host")
        if hosts not in (None, ""):
            if not isinstance(hosts, list):
                raise ValueError(label + " hosts must be a list")
            hosts = sorted(set(_endpoint_host(item, label + " hosts") for item in hosts))
            if not hosts:
                raise ValueError(label + " hosts must not be empty")
            endpoint["hosts"] = hosts
        port = entry.get("port")
        if port not in (None, ""):
            endpoint["port"] = _integer(port, 1, 65535, label + " port")
        scheme = entry.get("scheme")
        if scheme not in (None, ""):
            scheme = str(scheme).strip().lower()
            if scheme not in ("http", "https"):
                raise ValueError(label + " scheme must be http or https")
            endpoint["scheme"] = scheme
        if not endpoint:
            raise ValueError(label + " must set at least one of host, hosts, port or scheme")
        result[(service, component)] = endpoint
    return result


def build(proxy, portal, links, configs, services, quicklinks, topology, hostname="", reserved_ports=()):
    """Return generated configuration, internal manifest and public portal manifest."""
    skipped = []
    overrides = {}
    for item in links.get("overrides", []):
        if not isinstance(item, dict) or not isinstance(item.get("service"), str) or not isinstance(item.get("link"), str):
            raise ValueError("Invalid haproxy-links override entry")
        overrides[(item["service"], item["link"])] = item
    component_endpoints = _component_endpoints(links.get("component_endpoints", []))
    link_excludes = [str(item) for item in links.get("exclude", [])]

    def record(service, component, name, reason):
        skipped.append({"service": service, "component": component or "", "link": name or "", "reason": reason})

    resolved = []
    for service in sorted(services):
        if proxy["include_services"] and not _matches(proxy["include_services"], service):
            continue
        if proxy["exclude_services"] and _matches(proxy["exclude_services"], service):
            record(service, "", "", "excluded_service")
            continue
        data = quicklinks.get(service)
        if not data:
            record(service, "", "", "no_quicklinks")
            continue
        service_protocol = data.get("protocol")
        for link in data.get("links", []):
            name = link.get("name") if isinstance(link, dict) else ""
            component = link.get("component_name") if isinstance(link, dict) else ""
            component_endpoint = component_endpoints.get((service, component)) if component else None
            key = "%s/%s" % (service, name)
            try:
                parsed = parse_quicklink(link, service_protocol, configs, component_endpoint)
            except Skip as error:
                record(service, component, name, str(error))
                continue
            override = overrides.get((service, name))
            if override:
                for field in ("scheme", "port", "path"):
                    if override.get(field) not in (None, ""):
                        parsed[field] = override[field]
                if override.get("label"):
                    parsed["label"] = override["label"]
            identifier = "%s/%s" % (service, parsed["name"])
            text = identifier + " " + parsed["path"]
            if proxy["include_links"] and not _matches(proxy["include_links"], text):
                record(service, parsed["component"], parsed["name"], "not_included")
                continue
            if proxy["exclude_links"] and _matches(proxy["exclude_links"], text):
                record(service, parsed["component"], parsed["name"], "excluded_link")
                continue
            if any(item and item in (identifier, parsed["path"]) for item in link_excludes):
                record(service, parsed["component"], parsed["name"], "excluded_link")
                continue
            if not proxy["include_diagnostics"] and _is_diagnostic(parsed) and not _matches(proxy["include_links"], text):
                record(service, parsed["component"], parsed["name"], "diagnostic_link")
                continue
            hosts = list(topology.get((service, parsed["component"]), []))
            if component_endpoint:
                if component_endpoint.get("host"):
                    hosts = [component_endpoint["host"]]
                elif component_endpoint.get("hosts"):
                    hosts = list(component_endpoint["hosts"])
            if override and isinstance(override.get("host"), str) and override["host"]:
                hosts = [override["host"]]
            if not hosts:
                record(service, parsed["component"], parsed["name"], "no_hosts")
                continue
            parsed["service"] = service
            parsed["hosts"] = sorted(hosts)
            parsed["override"] = override or {}
            resolved.append(parsed)

    for extra in links.get("extra", []):
        if not isinstance(extra, dict):
            raise ValueError("Invalid haproxy-links extra entry")
        service = extra.get("service")
        component = extra.get("component")
        name = extra.get("name")
        if not all(isinstance(value, str) and value for value in (service, component, name)):
            raise ValueError("haproxy-links extra entries require service, component and name")
        if service not in services:
            record(service, component, name, "service_not_installed")
            continue
        scheme = (extra.get("scheme") or "http").lower()
        if scheme not in ("http", "https"):
            raise ValueError("Unsupported extra link scheme")
        port = _integer(extra.get("port"), 1, 65535, "extra port")
        path = extra.get("path") or "/"
        if not isinstance(path, str) or not path.startswith("/"):
            raise ValueError("Invalid extra link path")
        hosts = extra.get("hosts")
        if hosts is None:
            hosts = [extra["host"]] if extra.get("host") else list(topology.get((service, component), []))
        if not isinstance(hosts, list) or not hosts or any(not isinstance(item, str) or not item for item in hosts):
            record(service, component, name, "no_hosts")
            continue
        item = {"service": service, "component": component, "name": name,
                "label": extra.get("label") or name, "scheme": scheme, "port": port, "path": path,
                "hosts": sorted(hosts), "override": extra}
        if not proxy["include_diagnostics"] and _is_diagnostic(item):
            record(service, component, name, "diagnostic_link")
            continue
        resolved.append(item)

    groups = {}
    for item in resolved:
        key = (item["service"], item["component"], item["scheme"], tuple(item["hosts"]), item["port"])
        group = groups.get(key)
        if group is None:
            group = {"service": item["service"], "component": item["component"],
                     "scheme": item["scheme"], "hosts": list(item["hosts"]),
                     "port": item["port"], "links": [], "override": {}}
            groups[key] = group
        group["links"].append(item)
        if item.get("override"):
            group["override"] = item["override"]

    ordered = sorted(groups.values(),
                     key=lambda g: (g["service"], g["component"], g["scheme"], g["port"], tuple(g["hosts"])))
    taken = set()
    reserved = set(int(value) for value in reserved_ports)
    port_next = proxy["port_base"]
    for group in ordered:
        base = "%s-%s" % (_slug(group["service"]), _slug(group["component"]))
        identifier, suffix = base, 1
        while identifier in taken:
            suffix += 1
            identifier = "%s-%d" % (base, suffix)
        taken.add(identifier)
        group["id"] = identifier
        group["links"] = sorted(group["links"], key=lambda item: (item["name"], item["path"]))
        primary = _primary(group["links"])
        override = group.get("override") or {}
        embed = override.get("embed") or portal.get("default_embed") or "auto"
        embed = resolve_embed(embed, portal, identifier)
        group["embed"] = embed
        group["embed_verified"] = _bool(override.get("embed_verified"), False)
        group["cors"] = bool(portal.get("enabled") and portal.get("cors_for_wujie") and embed == "wujie")
        group["iframe"] = bool(portal.get("enabled") and embed == "iframe")
        group["primary"] = primary["name"]
        group["health_check"] = _default_health(group["service"], group["component"]) or {}
        if not group["health_check"]:
            group["health_check"] = {"path": primary.get("path") or "/"}
        if isinstance(override.get("health_check"), dict):
            group["health_check"] = dict(override["health_check"])
        if proxy["mode"] == "vhost":
            domain = proxy["base_domain"]
            if not domain:
                raise ValueError("base_domain is required in vhost mode")
            group["vhost"] = ("%s.%s" % (identifier, domain)).lower()
        else:
            while port_next in reserved:
                port_next += 1
            if port_next > 65535:
                raise ValueError("No free port available in port mode")
            group["frontend_port"] = port_next
            reserved.add(port_next)
            port_next += 1

    public_links = []
    for group in ordered:
        primary = _primary(group["links"])
        host = group.get("vhost")
        path = primary["path"] if primary["path"].startswith("/") else "/" + primary["path"]
        if path == "/":
            path = "/"
        if proxy["mode"] == "vhost":
            suffix = "" if proxy["public_port"] in (80, 443) else ":" + str(proxy["public_port"])
            base_url = "%s://%s%s%s" % (proxy["public_scheme"], host, suffix, path)
        else:
            if not proxy["public_host"]:
                raise ValueError("public_host is required in port mode")
            base_url = "%s://%s:%d%s" % (proxy["public_scheme"], proxy["public_host"], group["frontend_port"], path)
        group["public_url"] = base_url
        public_links.append({
            "id": group["id"], "service": group["service"], "component": group["component"],
            "label": primary["label"], "name": primary["name"], "url": base_url,
            "embed": group["embed"], "embed_verified": group["embed_verified"],
            "paths": sorted(set(item["path"] for item in group["links"])),
        })

    portal_origin = None
    if portal["enabled"]:
        if portal["portal_origin"]:
            portal_origin = portal["portal_origin"]
        elif proxy["mode"] == "vhost":
            vhost = portal["portal_vhost"] or ("portal." + proxy["base_domain"])
            suffix = "" if proxy["public_port"] in (80, 443) else ":" + str(proxy["public_port"])
            portal_origin = "%s://%s%s" % (proxy["public_scheme"], vhost, suffix)
        elif portal["portal_host"]:
            portal_origin = "%s://%s:%d" % (proxy["public_scheme"], portal["portal_host"], portal["portal_port"])
        else:
            raise ValueError("portal_origin or portal_host is required for the portal in port mode")
        if not re.fullmatch(r"https?://[A-Za-z0-9][A-Za-z0-9.:-]*", portal_origin):
            raise ValueError("Invalid portal_origin; it must be scheme://host[:port]")
    portal_vhost = None
    if portal["enabled"] and proxy["mode"] == "vhost":
        portal_vhost = (portal["portal_vhost"] or ("portal." + proxy["base_domain"])).lower()

    host_details = [{
        "id": group["id"], "service": group["service"], "component": group["component"],
        "scheme": group["scheme"], "port": group["port"], "hosts": group["hosts"],
        "links": [{"name": item["name"], "label": item["label"], "path": item["path"]} for item in group["links"]],
        "embed": group["embed"], "embed_verified": group["embed_verified"],
        "cors": group["cors"], "iframe": group["iframe"],
        "frontend_port": group.get("frontend_port"),
    } for group in ordered]

    public = None
    if portal["enabled"]:
        public = {
            "schema": 1, "title": portal["title"], "portal_origin": portal_origin,
            "wujie": {"version": WUJIE_VERSION}, "links": public_links,
        }

    config = render(proxy, portal, ordered, portal_origin, portal_vhost)
    internal = {
        "schema": 1, "mode": proxy["mode"], "source": proxy.get("ambari_source"),
        "groups": host_details, "links": public_links, "skipped": skipped,
    }
    return {
        "config": config,
        "manifest": internal,
        "public": public,
        "portal_origin": portal_origin,
        "portal_vhost": portal_vhost,
        "groups": host_details,
        "public_links": public_links,
        "skipped": skipped,
    }


def _frontend_timeouts():
    return ["    timeout client 30s", "    timeout http-request 10s"]


def _backend_timeouts():
    return ["    timeout connect 5s", "    timeout server 30s", "    timeout tunnel 1h"]


def render(proxy, portal, groups, portal_origin, portal_vhost):
    enabled_proxy = proxy["enabled"]
    enabled_portal = portal["enabled"]
    if not enabled_proxy and not enabled_portal:
        return ("# Ambari generated HAProxy routes; proxy generation disabled\n"
                "backend ambari_haproxy_generated_empty\n"
                "    mode http\n"
                "    http-request return status 404 content-type text/plain string \"not found\"\n")
    lines = ["# Ambari generated HAProxy routes; regenerated by the HAProxy service. Do not edit."]
    if portal.get("enabled"):
        proxy = dict(proxy)
        proxy["portal_enabled"] = True
        proxy["portal_backend_port"] = portal["portal_backend_port"]
    if proxy["mode"] == "vhost":
        lines.extend(render_vhost_frontend(proxy, portal, groups, portal_origin, portal_vhost))
        lines.extend(render_backends(proxy, groups))
    else:
        lines.extend(render_port_frontends(proxy, portal, groups, portal_origin))
        lines.extend(render_backends(proxy, groups))
    if not lines:
        return ("backend ambari_haproxy_generated_empty\n"
                "    mode http\n"
                "    http-request return status 404 content-type text/plain string \"not found\"\n")
    lines.append("")
    return "\n".join(lines)


def _host_patterns(host, port):
    return host + " " + host + ":" + str(port)


def _portal_acl_lines(proxy, portal, portal_vhost):
    lines = []
    if proxy["mode"] == "vhost":
        vhost = portal_vhost or ("portal." + proxy["base_domain"])
        lines.append("    acl host_portal hdr(host) -i " + _host_patterns(vhost, proxy["public_port"]))
    return lines


def render_vhost_frontend(proxy, portal, groups, portal_origin, portal_vhost):
    lines = ["frontend ambari_proxy_public", "    mode http", "    bind *:%d" % proxy["public_port"]]
    lines.extend(_frontend_timeouts())
    portal_on = bool(portal["enabled"] and portal_origin)
    if portal_on:
        lines.extend(_portal_acl_lines(proxy, portal, portal_vhost))

    wujie_hosts = [group["vhost"] for group in groups if group.get("cors")]
    if portal_on and portal["cors_for_wujie"] and wujie_hosts:
        lines.append("    acl portal_origin req.hdr(Origin) -m str " + portal_origin)
        lines.append("    acl wujie_host hdr(host) -i " + " ".join(
            _host_patterns(host, proxy["public_port"]) for host in wujie_hosts))
        lines.append("    http-request set-var(txn.ambari_cors_origin) req.hdr(Origin) if portal_origin wujie_host")
        lines.append("    http-request set-var(txn.ambari_cors_headers) req.hdr(Access-Control-Request-Headers) if portal_origin wujie_host")
        lines.append("    http-request return status 204 if METH_OPTIONS portal_origin wujie_host")
        lines.extend(_cors_after_response())
    iframe_hosts = [group["vhost"] for group in groups if group.get("iframe")]
    if portal_on and iframe_hosts:
        lines.append("    acl iframe_host hdr(host) -i " + " ".join(
            _host_patterns(host, proxy["public_port"]) for host in iframe_hosts))
        lines.append("    http-request set-var(txn.ambari_iframe) str(1) if iframe_host")
        lines.append("    http-response del-header X-Frame-Options if { var(txn.ambari_iframe) -m found }")
        lines.append("    http-after-response add-header Content-Security-Policy \"frame-ancestors %s\" if { var(txn.ambari_iframe) -m found }" % portal_origin)

    if portal_on:
        lines.append("    use_backend be_portal_static if host_portal")
    index = 0
    for group in groups:
        index += 1
        lines.append("    acl host_%d hdr(host) -i %s" % (index, _host_patterns(group["vhost"], proxy["public_port"])))
    index = 0
    for group in groups:
        index += 1
        lines.append("    use_backend %s if host_%d" % (_backend_name(group), index))
    lines.append("    default_backend ambari_proxy_not_found")
    lines.append("")
    lines.append("backend ambari_proxy_not_found")
    lines.append("    mode http")
    lines.append("    http-request return status 404 content-type text/plain string \"unknown host\"")
    lines.append("")
    return lines


def _backend_name(group):
    return "be_" + group["id"].replace("-", "_")


def _cors_after_response():
    condition = "{ var(txn.ambari_cors_origin) -m found }"
    return [
        "    http-after-response set-header Access-Control-Allow-Origin \"%[var(txn.ambari_cors_origin)]\" if " + condition,
        "    http-after-response set-header Access-Control-Allow-Credentials \"true\" if " + condition,
        "    http-after-response set-header Access-Control-Allow-Methods \"GET, HEAD, POST, PUT, DELETE, PATCH, OPTIONS\" if " + condition,
        "    http-after-response set-header Access-Control-Allow-Headers \"%[var(txn.ambari_cors_headers)]\" if " + condition,
        "    http-after-response set-header Access-Control-Max-Age \"600\" if " + condition,
        "    http-after-response add-header Vary Origin if " + condition,
    ]


def render_port_frontends(proxy, portal, groups, portal_origin):
    lines = []
    lines.append("frontend ambari_proxy_portal")
    lines.append("    mode http")
    lines.append("    bind *:%d" % portal["portal_port"])
    lines.extend(_frontend_timeouts())
    lines.append("    default_backend be_portal_static")
    lines.append("")
    reserved = set()
    for group in groups:
        lines.append("frontend fe_" + group["id"].replace("-", "_"))
        lines.append("    mode http")
        lines.append("    bind *:%d" % group["frontend_port"])
        lines.extend(_frontend_timeouts())
        if portal["enabled"] and portal["cors_for_wujie"] and group.get("cors") and portal_origin:
            lines.append("    acl portal_origin req.hdr(Origin) -m str " + portal_origin)
            lines.append("    http-request set-var(txn.ambari_cors_origin) req.hdr(Origin) if portal_origin")
            lines.append("    http-request set-var(txn.ambari_cors_headers) req.hdr(Access-Control-Request-Headers) if portal_origin")
            lines.append("    http-request return status 204 if METH_OPTIONS portal_origin")
            lines.extend(_cors_after_response())
        if portal["enabled"] and group.get("iframe") and portal_origin:
            lines.append("    http-response del-header X-Frame-Options")
            lines.append("    http-after-response add-header Content-Security-Policy \"frame-ancestors %s\"" % portal_origin)
        lines.append("    default_backend " + _backend_name(group))
        lines.append("")
    lines.append("backend ambari_proxy_not_found")
    lines.append("    mode http")
    lines.append("    http-request return status 404 content-type text/plain string \"not found\"")
    lines.append("")
    return lines


def render_backends(proxy, groups):
    lines = []
    if proxy.get("portal_enabled"):
        lines.append("backend be_portal_static")
        lines.append("    mode http")
        lines.extend(_backend_timeouts())
        lines.append("    option httpchk")
        lines.append("    http-check send meth GET uri /")
        lines.append("    http-check expect rstatus ^(2\\d\\d|3\\d\\d)$")
        lines.append("    server portal_static 127.0.0.1:%d check inter 3s fall 3 rise 2" % proxy["portal_backend_port"])
        lines.append("")
    for group in groups:
        lines.append("backend " + _backend_name(group))
        lines.append("    mode http")
        lines.extend(_backend_timeouts())
        lines.append("    balance roundrobin")
        lines.append("    option httpchk")
        health_check = group.get("health_check") if isinstance(group.get("health_check"), dict) else {}
        path = health_check.get("path") or proxy["health_path"]
        if not isinstance(path, str) or not path.startswith("/"):
            raise ValueError("Invalid health check path")
        check_line = "    http-check send meth GET uri " + path
        headers = health_check.get("headers")
        if isinstance(headers, dict):
            for key in sorted(headers):
                value = str(headers[key])
                if not re.fullmatch(r"[A-Za-z0-9-]+", key) or any(c in value for c in "\r\n\""):
                    raise ValueError("Invalid health check header")
                check_line += " hdr " + key + " " + value
        lines.append(check_line)
        expect_string = health_check.get("expect_string")
        if expect_string:
            lines.append("    http-check expect string " + _quote(expect_string))
        else:
            regex = health_check.get("status_regex") or proxy["health_status_regex"]
            if any(c in str(regex) for c in "\r\n "):
                raise ValueError("Invalid health check status regex")
            lines.append("    http-check expect rstatus " + regex)
        for index, host in enumerate(group["hosts"], 1):
            server = "    server %s %s:%d" % (_server_name(host, index), host, group["port"])
            if group["scheme"] == "https":
                server += " ssl verify none"
            server += " check inter 3s fall 3 rise 2"
            lines.append(server)
        rewrite = proxy.get("rewrite_internal_redirects") and (
            (proxy["mode"] == "vhost" and group.get("vhost")) or
            (proxy["mode"] == "port" and proxy.get("public_host")))
        if rewrite:
            if proxy["mode"] == "vhost":
                suffix = "" if proxy["public_port"] in (80, 443) else ":" + str(proxy["public_port"])
                target = "%s://%s%s" % (proxy["public_scheme"], group["vhost"], suffix)
            else:
                target = "%s://%s:%d" % (proxy["public_scheme"], proxy["public_host"], group["frontend_port"])
            hosts = _host_regex(group["hosts"])
            lines.append("    http-response replace-header Location ^https?://(%s)(:[0-9]+)?(/.*)$ %s\\3" % (hosts, target))
            lines.append("    http-response replace-header Location ^https?://(%s)(:[0-9]+)?$ %s" % (hosts, target))
        lines.append("")
    return lines


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def _single_cluster(entry):
    if not isinstance(entry, dict) or len(entry) != 1:
        raise ValueError("Cannot determine the Ambari cluster from the local agent cache")
    return next(iter(entry.values()))


def _stack_chain(stack_root, version):
    chain = []
    seen = set()
    current = version
    while current and current not in seen:
        chain.append(current)
        seen.add(current)
        meta = stack_root / current / "metainfo.xml"
        if not meta.is_file():
            break
        text = meta.read_text(encoding="utf-8", errors="replace")
        match = re.search(r"<extends>\s*([^<\s]+)\s*</extends>", text)
        current = match.group(1) if match else None
    return chain


def _load_quicklinks(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    config = data.get("configuration") if isinstance(data, dict) else None
    if isinstance(config, dict) and isinstance(config.get("links"), list):
        return config
    return None


def _local_quicklinks_path(stack_root, chain, service):
    for item in chain:
        path = stack_root / item / "services" / service / "quicklinks" / "quicklinks.json"
        if path.is_file():
            return path
    alias = QUICKLINKS_ALIASES.get(service)
    if alias:
        owner, folder = alias
        for item in chain:
            path = stack_root / item / "services" / owner / folder / "quicklinks.json"
            if path.is_file():
                return path
    return None


def _extension_quicklinks(snapshot, stack, version, services, store_root=None):
    """Read bound extension quicklinks from a local Ambari server snapshot.

    The agent cache does not contain quicklinks for extension services, while
    the Ambari server keeps the effective definition snapshot under its mpack
    store. This is used only as an enrichment for local discovery; the API
    source remains available for hosts that do not share the server filesystem.
    """
    if not snapshot:
        return {}
    store = (Path(store_root) if store_root else SNAPSHOT_STORE) / snapshot
    meta = store / "snapshot.json"
    root = store / "resources"
    if not meta.is_file() or not root.is_dir():
        return {}
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    wanted = set(services)
    found = {}
    for binding in data.get("bindings", []):
        if not isinstance(binding, dict):
            continue
        if binding.get("stack_name") != stack or binding.get("stack_version") != version:
            continue
        name = binding.get("extension_name")
        number = binding.get("extension_version")
        if not isinstance(name, str) or not isinstance(number, str):
            continue
        base = root / "extensions" / name / number / "services"
        if not base.is_dir():
            continue
        for service_dir in base.iterdir():
            service = service_dir.name
            if service not in wanted or service in found:
                continue
            config = _load_quicklinks(service_dir / "quicklinks" / "quicklinks.json")
            if config:
                found[service] = config
    return found


def discover_local(stack, version, snapshot=None):
    cache = Path("/var/lib/ambari-agent/cache")
    topology_path = cache / "cluster_cache" / "topology.json"
    if not topology_path.is_file():
        raise ValueError("The local Ambari agent topology cache is not available")
    entry = _single_cluster(json.loads(topology_path.read_text(encoding="utf-8")))
    id_to_host = {item.get("hostId"): item.get("hostName") for item in entry.get("hosts", [])}
    topology = {}
    for component in entry.get("components", []):
        service = component.get("serviceName")
        name = component.get("componentName")
        hosts = [id_to_host[item] for item in component.get("hostIds", []) if item in id_to_host]
        if service and name and hosts:
            topology[(service, name)] = sorted(set(hosts))
    services = sorted(set(service for (service, _) in topology))
    stack_root = cache / "stacks" / stack
    chain = _stack_chain(stack_root, version)
    quicklinks = {}
    for service in services:
        path = _local_quicklinks_path(stack_root, chain, service)
        if path:
            config = _load_quicklinks(path)
            if config:
                quicklinks[service] = config
    for service, config in _extension_quicklinks(snapshot, stack, version, services).items():
        quicklinks.setdefault(service, config)
    return {"services": services, "topology": topology, "quicklinks": quicklinks,
            "source": "local", "stack_chain": chain, "snapshot": snapshot or ""}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _json_get(url, auth, timeout=20):
    request = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "Authorization": "Basic " + auth,
    })
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(request, timeout=timeout) as response:
        if response.status != 200:
            raise ValueError("Ambari API returned an unexpected status")
        payload = response.read(16 * 1024 * 1024 + 1)
    if len(payload) > 16 * 1024 * 1024:
        raise ValueError("Ambari API response exceeds the size limit")
    return json.loads(payload.decode("utf-8"))


def discover_api(base_url, user, password, cluster, stack, version):
    if not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise ValueError("ambari_url must be an http or https URL")
    auth = base64.b64encode((user + ":" + password).encode("utf-8")).decode("ascii")
    services_url = ("%s/api/v1/clusters/%s/services?fields=ServiceInfo/service_name,"
                    "components/ServiceComponentInfo/component_name,"
                    "components/host_components/HostRoles/host_name,"
                    "components/host_components/HostRoles/state&minimal_response=true") % (
                        base_url, urllib.parse.quote(cluster, safe=""))
    listing = _json_get(services_url, auth)
    topology = {}
    services = []
    for item in listing.get("items", []):
        service = ((item.get("ServiceInfo") or {}).get("service_name"))
        if not service:
            continue
        services.append(service)
        for component in item.get("components", []):
            name = (component.get("ServiceComponentInfo") or {}).get("component_name")
            hosts = []
            for holder in component.get("host_components", []):
                roles = holder.get("HostRoles") or {}
                host = roles.get("host_name")
                state = roles.get("state")
                if host and (state in (None, "", "STARTED")):
                    hosts.append(host)
            if name and hosts:
                topology[(service, name)] = sorted(set(hosts))
    quicklinks = {}
    for service in sorted(set(services)):
        url = ("%s/api/v1/stacks/%s/versions/%s/services/%s/quicklinks?"
               "fields=QuickLinkInfo/quicklink_data,QuickLinkInfo/default") % (
                   base_url, urllib.parse.quote(stack, safe=""), urllib.parse.quote(version, safe=""),
                   urllib.parse.quote(service, safe=""))
        try:
            data = _json_get(url, auth)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                continue
            raise
        for item in data.get("items", []):
            info = item.get("QuickLinkInfo") or {}
            if not info.get("default"):
                continue
            raw = info.get("quicklink_data") or {}
            config = ((raw.get("QuickLinksConfiguration") or {}).get("configuration"))
            if isinstance(config, dict) and isinstance(config.get("links"), list):
                quicklinks[service] = config
    return {"services": sorted(set(services)), "topology": topology, "quicklinks": quicklinks,
            "source": "api", "stack_chain": [version]}
