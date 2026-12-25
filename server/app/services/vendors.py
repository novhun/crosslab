"""Routers other than MikroTik. Each reads who is on the network; TP-Link Omada, UniFi and Cisco Meraki also block a device.
What each maker's interface cannot do is not offered (see CAN in router.py)."""
from urllib.parse import quote, urlsplit

from . import snmp
from .router import Client, RouterError


class Omada(Client):
    """TP-Link Omada controller (software, OC200/OC300 or cloud): Settings > Platform Integration > Open API."""
    def __init__(self, c):
        super().__init__(c, "", auth=None)
        self.site_name = c.site or "Default"
        if c.username:
            self.org = self.ask("GET", "/api/info")["omadacId"]
            token = self.ask("POST", "/openapi/authorize/token?grant_type=client_credentials", {"omadacId": self.org, "client_id": c.username, "client_secret": c.password})["accessToken"]
            self.http.headers["Authorization"] = f"AccessToken={token}"
        else:  # controller 6.4 and later: one API key instead of the pair
            self.org = self.ask("GET", "/api/info")["omadacId"]
            self.http.headers["Authorization"] = f"Bearer {c.password}"
        sites = self.ask("GET", f"/openapi/v1/{quote(self.org)}/sites?page=1&pageSize=1000")["data"]
        site = next((s for s in sites if self.site_name.lower() in (s["name"].lower(), s["siteId"].lower())), None)
        if not site:
            raise RouterError(f"There is no site called {self.site_name}. The controller has: {', '.join(s['name'] for s in sites)}"[:250])
        self.base = f"/openapi/v1/{quote(self.org)}/sites/{quote(site['siteId'])}"

    def ask(self, method, path, body=None):
        r = self.call(method, path, body)
        if not isinstance(r, dict) or r.get("errorCode"):
            raise RouterError(f"The controller answered: {r.get('msg') or r['errorCode']}"[:250] if isinstance(r, dict) else "This is not an Omada controller")
        return r.get("result") or {}

    def info(self):
        return f"TP-Link Omada, {self.site_name}"

    def neighbours(self):
        out, page = [], 1
        while True:
            r = self.ask("GET", f"{self.base}/clients?page={page}&pageSize=1000")
            rows = r.get("data") or []
            out += [{"mac": c.get("mac", ""), "ip": c.get("ip") or "", "hostname": c.get("hostName") or c.get("name") or ""} for c in rows if c.get("active", True)]
            if len(rows) < 1000:
                return out
            page += 1

    def block(self, mac, on):
        self.ask("POST", f"{self.base}/clients/{mac.replace(':', '-')}/{'block' if on else 'unblock'}")


class Unifi(Client):
    """Ubiquiti UniFi OS console (Dream Machine, Cloud Gateway, Cloud Key) with an API key."""
    def __init__(self, c):
        super().__init__(c, "/proxy/network", auth=None, headers={"X-API-KEY": c.password})
        self.base = f"/api/s/{quote(c.site or 'default')}"

    def ask(self, method, path, body=None):
        r = self.call(method, self.base + path, body)
        if not isinstance(r, dict) or r.get("meta", {}).get("rc") != "ok":
            raise RouterError(f"The console answered: {r.get('meta', {}).get('msg', '?')}"[:250] if isinstance(r, dict) else "This is not a UniFi console")
        return r.get("data") or []

    def info(self):
        s = (self.ask("GET", "/stat/sysinfo") or [{}])[0]
        return f"UniFi Network {s.get('version', '')}, {s.get('name', '')}".rstrip(", ")

    def neighbours(self):
        return [{"mac": c["mac"], "ip": c.get("ip") or "", "hostname": c.get("name") or c.get("hostname") or ""} for c in self.ask("GET", "/stat/sta") if c.get("mac")]

    def block(self, mac, on):
        self.ask("POST", "/cmd/stamgr", {"cmd": "block-sta" if on else "unblock-sta", "mac": mac.lower()})


class Meraki(Client):
    """Cisco Meraki, through Cisco's cloud."""
    def __init__(self, c):
        super().__init__(c, "/api/v1", auth=None, headers={"Authorization": f"Bearer {c.password}"})
        if not c.site:
            names = [f"{n['id']} ({n['name']})" for o in self.call("GET", "/organizations") for n in self.call("GET", f"/organizations/{quote(str(o['id']))}/networks")]
            raise RouterError(f"Enter the network ID. This key can see: {', '.join(names) or 'no network'}"[:600])
        self.base = f"/networks/{quote(c.site)}"

    def info(self):
        n = self.call("GET", self.base)
        return f"Cisco Meraki, {n['name']}"

    def neighbours(self):
        out, after = [], ""
        while True:
            rows = self.call("GET", f"{self.base}/clients?timespan=86400&perPage=1000{after}")
            out += [{"mac": c.get("mac") or "", "ip": c.get("ip") or "", "hostname": c.get("description") or ""} for c in rows if c.get("status") == "Online"]
            if len(rows) < 1000:
                return out
            after = f"&startingAfter={quote(rows[-1]['id'])}"

    def block(self, mac, on):
        self.call("POST", f"{self.base}/clients/provision", {"clients": [{"mac": mac.lower()}], "devicePolicy": "Blocked" if on else "Normal"})


class IosXe(Client):
    """Cisco routers and switches with IOS XE, over RESTCONF."""
    ARP = "Cisco-IOS-XE-arp-oper:arp-data"

    def __init__(self, c):
        super().__init__(c, "/restconf/data", auth=(c.username, c.password), headers={"Accept": "application/yang-data+json"})

    def info(self):
        r = self.call("GET", "/Cisco-IOS-XE-native:native/hostname") or {}
        return f"Cisco IOS XE, {r.get('Cisco-IOS-XE-native:hostname', '?')}"

    def neighbours(self):
        data = (self.call("GET", "/" + self.ARP) or {}).get(self.ARP, {})
        # Newer versions have arp-entry; the older arp-oper lists the same machines.
        return [{"mac": a.get("hardware", ""), "ip": a.get("address", ""), "hostname": ""} for v in data.get("arp-vrf", []) for a in v.get("arp-entry") or v.get("arp-oper") or []]


class Snmp:
    """Any other router or managed switch that has SNMP v2c."""
    def __init__(self, c):
        u = urlsplit(c.url)
        self.to = u.hostname, u.port or 161, c.password

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def _do(self, fn):
        try:
            return fn(*self.to)
        except snmp.SnmpError as e:
            raise RouterError(f"SNMP: {e}")

    def info(self):
        return self._do(snmp.description)

    def neighbours(self):
        return [{"mac": mac.hex(":"), "ip": ip, "hostname": ""} for ip, mac in self._do(snmp.neighbours)]


KINDS = {"omada": Omada, "unifi": Unifi, "meraki": Meraki, "iosxe": IosXe, "snmp": Snmp}
