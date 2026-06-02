from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import requests
from urllib3.exceptions import InsecureRequestWarning


@dataclass(frozen=True)
class UnifiClientConfig:
    base_url: str
    api_token: str
    site: str = "default"
    verify_ssl: bool = True
    timeout_s: int = 20
    api_key_header: str = "x-api-key"  # auto | bearer | x-api-key


class UnifiApiError(RuntimeError):
    pass


class UnifiClient:
    """
    Minimal UniFi OS Network API client.

    Targets UniFi OS devices (UDM/UDM-Pro) where Network API is behind /proxy/network.
    """

    def __init__(self, cfg: UnifiClientConfig):
        self.cfg = cfg
        self._session = requests.Session()
        self._session.verify = cfg.verify_ssl
        if not cfg.verify_ssl:
            # Avoid noisy warnings when using self-signed UDM certificates.
            requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)
        self._session.headers.update({"Accept": "application/json", "Content-Type": "application/json"})
        self._set_auth_headers()

        self._integration_site_id: Optional[str] = None

    def _set_auth_headers(self) -> None:
        token = self.cfg.api_token
        # Clear both possibilities first
        self._session.headers.pop("Authorization", None)
        self._session.headers.pop("X-API-KEY", None)

        mode = (self.cfg.api_key_header or "auto").strip().lower()
        if mode == "x-api-key":
            self._session.headers["X-API-KEY"] = token
        elif mode == "bearer":
            self._session.headers["Authorization"] = f"Bearer {token}"
        else:
            # auto: prefer integration keys first, fallback to bearer
            self._session.headers["X-API-KEY"] = token

    def _url(self, path: str) -> str:
        base = self.cfg.base_url.rstrip("/")
        if not path.startswith("/"):
            path = "/" + path
        return f"{base}{path}"

    def _get_json(
        self, path: str, *, allow_404: bool = False, allow_400: bool = False
    ) -> Optional[Dict[str, Any]]:
        url = self._url(path)
        r = self._session.get(url, timeout=self.cfg.timeout_s)

        if allow_404 and r.status_code == 404:
            return None
        if allow_400 and r.status_code == 400:
            return None

        if r.status_code in (401, 403):
            # If we're in auto mode, attempt the other header style once.
            mode = (self.cfg.api_key_header or "auto").strip().lower()
            if mode == "auto":
                if "X-API-KEY" in self._session.headers:
                    # try bearer
                    self._session.headers.pop("X-API-KEY", None)
                    self._session.headers["Authorization"] = f"Bearer {self.cfg.api_token}"
                else:
                    # try x-api-key
                    self._session.headers.pop("Authorization", None)
                    self._session.headers["X-API-KEY"] = self.cfg.api_token

                r2 = self._session.get(url, timeout=self.cfg.timeout_s)
                if allow_404 and r2.status_code == 404:
                    return None
                if r2.status_code < 400:
                    return r2.json()

            raise UnifiApiError(
                f"Auth failed calling {url} (HTTP {r.status_code}). "
                "If you generated the key under UniFi Network -> Integrations, set "
                "UNIFI_API_KEY_HEADER=x-api-key and use the integration endpoints."
            )
        if r.status_code >= 400:
            raise UnifiApiError(f"HTTP {r.status_code} calling {url}: {r.text}")

        try:
            return r.json()
        except Exception as e:  # pragma: no cover
            raise UnifiApiError(f"Non-JSON response from {url}: {e}") from e

    @staticmethod
    def _data(payload: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not payload:
            return []
        data = payload.get("data")
        return data if isinstance(data, list) else []

    def get_self(self) -> Dict[str, Any]:
        # Prefer integration info because it matches X-API-KEY keys
        payload = self._get_json("/proxy/network/integration/v1/info", allow_404=True)
        if payload is not None:
            return payload
        return self._get_json("/proxy/network/api/self") or {}

    def list_networkconf_raw(self) -> List[Dict[str, Any]]:
        payload = self._get_json(f"/proxy/network/api/s/{self.cfg.site}/rest/networkconf", allow_404=True)
        return self._data(payload)

    def list_clients_raw(self) -> List[Dict[str, Any]]:
        payload = self._get_json(f"/proxy/network/api/s/{self.cfg.site}/stat/sta", allow_404=True)
        return self._data(payload)

    def _integration_get_page(self, path: str, *, limit: int = 200) -> List[Dict[str, Any]]:
        # Integration API returns {offset, limit, count, totalCount, data:[...]}
        out: List[Dict[str, Any]] = []
        offset = 0
        while True:
            payload = self._get_json(f"{path}?offset={offset}&limit={limit}", allow_404=True)
            if payload is None:
                return out
            data = payload.get("data")
            if not isinstance(data, list):
                return out
            out.extend([x for x in data if isinstance(x, dict)])
            count = payload.get("count")
            total = payload.get("totalCount")
            if not isinstance(count, int) or count <= 0:
                break
            offset += count
            if isinstance(total, int) and offset >= total:
                break
        return out

    def list_sites_integration(self) -> List[Dict[str, Any]]:
        payload = self._get_json("/proxy/network/integration/v1/sites", allow_404=True)
        if not payload:
            return []
        data = payload.get("data")
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(payload, list):
            return [x for x in payload if isinstance(x, dict)]
        return []

    def _resolve_integration_site_id(self) -> Optional[str]:
        if self._integration_site_id:
            return self._integration_site_id

        site = (self.cfg.site or "").strip()
        if len(site) >= 32 and "-" in site:
            self._integration_site_id = site
            return site

        sites = self.list_sites_integration()
        if not sites:
            return None

        # Match by exact name, else first site.
        lowered = site.lower()
        for s in sites:
            if (s.get("name") or "").strip().lower() == lowered:
                self._integration_site_id = s.get("id")
                return self._integration_site_id

        self._integration_site_id = sites[0].get("id")
        return self._integration_site_id

    def list_dhcp_leases_raw(self) -> List[Dict[str, Any]]:
        candidates = [
            f"/proxy/network/api/s/{self.cfg.site}/stat/dhcpd",
            f"/proxy/network/api/s/{self.cfg.site}/stat/dhcplease",
            f"/proxy/network/api/s/{self.cfg.site}/rest/dhcplease",
        ]
        for path in candidates:
            payload = self._get_json(path, allow_404=True, allow_400=True)
            if payload is not None:
                return self._data(payload)
        return []

    def list_users_raw(self) -> List[Dict[str, Any]]:
        payload = self._get_json(
            f"/proxy/network/api/s/{self.cfg.site}/rest/user", allow_404=True, allow_400=True
        )
        return self._data(payload)

    @staticmethod
    def _to_ipv4(value: Any) -> Optional[str]:
        if not isinstance(value, str):
            return None
        v = value.strip()
        return v if v.count(".") == 3 else None

    def list_networks(self) -> List[Dict[str, Any]]:
        # Try legacy controller API first (has subnet + DHCP pool).
        legacy = self.list_networkconf_raw()
        if legacy:
            nets: List[Dict[str, Any]] = []
            for n in legacy:
                name = n.get("name")
                vlan = n.get("vlan") if n.get("vlan") not in (None, "") else n.get("vlan_id")

                subnet = n.get("ip_subnet") or n.get("subnet") or n.get("network") or None
                cidr = subnet if isinstance(subnet, str) else None

                gw = self._to_ipv4(n.get("gateway_ip") or n.get("gw") or n.get("gw_ip"))
                if not gw and isinstance(cidr, str) and "/" in cidr:
                    # UniFi commonly encodes the gateway as the host part of ip_subnet, e.g. 10.0.40.1/24
                    gw = self._to_ipv4(cidr.split("/", 1)[0])

                dhcp_start = self._to_ipv4(n.get("dhcpd_start") or n.get("dhcp_start"))
                dhcp_end = self._to_ipv4(
                    n.get("dhcpd_stop") or n.get("dhcpd_end") or n.get("dhcp_end")
                )
                if not dhcp_start:
                    dhcp_start = self._to_ipv4(n.get("dhcpd_ip_start"))
                if not dhcp_end:
                    dhcp_end = self._to_ipv4(n.get("dhcpd_ip_end"))
                dhcp_range = f"{dhcp_start}-{dhcp_end}" if dhcp_start and dhcp_end else None

                nets.append(
                    {
                        "name": name,
                        "vlan": vlan,
                        "cidr": cidr,
                        "gateway": gw,
                        "dhcp_range": dhcp_range,
                        "_raw": n,
                    }
                )
            return nets

        # Integration API (X-API-KEY) - does NOT include subnet/dhcp range in current schema.
        site_id = self._resolve_integration_site_id()
        if not site_id:
            return []

        rows = self._integration_get_page(f"/proxy/network/integration/v1/sites/{site_id}/networks")
        nets = []
        for n in rows:
            nets.append(
                {
                    "name": n.get("name"),
                    "vlan": n.get("vlanId"),
                    "cidr": None,
                    "gateway": None,
                    "dhcp_range": None,
                    "_raw": n,
                }
            )
        return nets

    def get_used_ips(self) -> Tuple[List[str], Dict[str, Any]]:
        used: set[str] = set()
        debug: Dict[str, Any] = {"sources": {}}

        clients = self.list_clients_raw()
        client_ips: List[str] = []
        for c in clients:
            ip = self._to_ipv4(c.get("ip"))
            if ip:
                used.add(ip)
                client_ips.append(ip)

        if not clients:
            # integration API clients endpoint
            site_id = self._resolve_integration_site_id()
            if site_id:
                rows = self._integration_get_page(
                    f"/proxy/network/integration/v1/sites/{site_id}/clients"
                )
                for c in rows:
                    ip = self._to_ipv4(c.get("ipAddress"))
                    if ip:
                        used.add(ip)
                        client_ips.append(ip)

        debug["sources"]["clients"] = {"count": len(client_ips)}

        leases = self.list_dhcp_leases_raw()
        lease_ips: List[str] = []
        for l in leases:
            ip = self._to_ipv4(l.get("ip") or l.get("fixed_ip") or l.get("address"))
            if ip:
                used.add(ip)
                lease_ips.append(ip)
        debug["sources"]["leases"] = {"count": len(lease_ips)}

        users = self.list_users_raw()
        reserved_ips: List[str] = []
        for u in users:
            fixed = self._to_ipv4(u.get("fixed_ip"))
            if fixed:
                used.add(fixed)
                reserved_ips.append(fixed)
        debug["sources"]["reservations"] = {"count": len(reserved_ips)}

        return sorted(used), debug

