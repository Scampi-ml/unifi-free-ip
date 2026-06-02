from __future__ import annotations

from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network, ip_address, ip_network
from typing import Any, Dict, List, Optional, Tuple

from unifi_free_ip.unifi_client import UnifiClient


@dataclass(frozen=True)
class AllocationResult:
    network_name: str
    vlan_id: Optional[int]
    cidr: str
    gateway: Optional[str]
    dhcp_range: Optional[str]
    exclude_first_n_hosts: int
    include_dhcp_pool: bool
    used_ip_count: int
    candidates: List[str]
    debug: Dict[str, Any]


def _parse_dhcp_range(range_str: Optional[str]) -> Optional[Tuple[IPv4Address, IPv4Address]]:
    if not range_str:
        return None
    s = range_str.strip()
    if "-" not in s:
        return None
    a, b = [x.strip() for x in s.split("-", 1)]
    try:
        start = ip_address(a)
        end = ip_address(b)
    except ValueError:
        return None
    if not isinstance(start, IPv4Address) or not isinstance(end, IPv4Address):
        return None
    if int(start) > int(end):
        start, end = end, start
    return start, end


def _in_range(ip: IPv4Address, start_end: Optional[Tuple[IPv4Address, IPv4Address]]) -> bool:
    if not start_end:
        return False
    start, end = start_end
    return int(start) <= int(ip) <= int(end)


def _select_network(
    networks: List[Dict[str, Any]],
    *,
    vlan_id: Optional[int],
    name_prefix: Optional[str],
) -> Dict[str, Any]:
    if vlan_id is not None:
        for n in networks:
            v = n.get("vlan")
            try:
                if v is not None and int(v) == int(vlan_id):
                    return n
            except Exception:
                pass

    if name_prefix:
        p = name_prefix.strip().lower()
        for n in networks:
            name = (n.get("name") or "").strip().lower()
            if name.startswith(p):
                return n

    raise RuntimeError(
        "Could not find target network. Try `unifi-free-ip list-networks` and pass --vlan or --network."
    )


def allocate_free_ip(
    *,
    client: UnifiClient,
    vlan_id: Optional[int],
    network_name_prefix: Optional[str],
    fallback_cidr: Optional[str] = None,
    count: int = 1,
    include_dhcp_pool: bool = False,
    exclude_first_n_hosts: int = 20,
) -> AllocationResult:
    networks = client.list_networks()
    target = _select_network(networks, vlan_id=vlan_id, name_prefix=network_name_prefix)

    name = target.get("name") or ""
    cidr = target.get("cidr") or fallback_cidr or ""
    if not cidr:
        raise RuntimeError(
            f"Network '{name}' does not expose a subnet/cidr via API. "
            "Provide --cidr (or set UNIFI_CIDR), e.g. 10.0.40.0/24."
        )

    net = ip_network(cidr, strict=False)
    if not isinstance(net, IPv4Network):
        raise RuntimeError(f"Only IPv4 networks are supported. Got: {cidr}")

    gateway = target.get("gateway")
    dhcp_range = target.get("dhcp_range")
    dhcp_start_end = _parse_dhcp_range(dhcp_range)

    used_ips, used_debug = client.get_used_ips()
    used_set = {ip_address(ip) for ip in used_ips if ip}

    candidates: List[str] = []
    debug: Dict[str, Any] = {
        "selected": {"name": name, "vlan": target.get("vlan"), "cidr": cidr},
        "used_sources": used_debug.get("sources", {}),
    }

    gw_ip = ip_address(gateway) if gateway else None

    host_iter_all = list(net.hosts())

    def _allowed(ip: IPv4Address) -> bool:
        if ip in used_set:
            return False
        if gw_ip and ip == gw_ip:
            return False
        return True

    # Selection strategy:
    # - If include_dhcp_pool=True and we know the pool range, prefer picking inside the DHCP pool first.
    # - Otherwise, pick outside the pool by default.
    preferred_iter: List[IPv4Address] = []
    fallback_iter: List[IPv4Address] = []

    if include_dhcp_pool and dhcp_start_end:
        start, end = dhcp_start_end
        # Iterate in DHCP pool order (clamped to subnet).
        for i in range(int(start), int(end) + 1):
            ip = IPv4Address(i)
            if ip in net:
                preferred_iter.append(ip)
        # Fallback: the rest of the subnet's hosts (still allowed).
        fallback_iter = host_iter_all
    else:
        # Default behavior: exclude DHCP pool.
        preferred_iter = host_iter_all

    # Apply "exclude first N hosts" only to the general host iterator (not to DHCP-pool preference).
    if exclude_first_n_hosts > 0 and preferred_iter is host_iter_all:
        preferred_iter = preferred_iter[exclude_first_n_hosts:]

    def _consume(it: List[IPv4Address], *, skip_dhcp_pool: bool) -> None:
        nonlocal candidates
        for ip in it:
            if len(candidates) >= max(1, count):
                return
            if not _allowed(ip):
                continue
            if skip_dhcp_pool and dhcp_start_end and _in_range(ip, dhcp_start_end):
                continue
            candidates.append(str(ip))

    if include_dhcp_pool and dhcp_start_end:
        _consume(preferred_iter, skip_dhcp_pool=False)
        if len(candidates) < max(1, count):
            _consume(fallback_iter, skip_dhcp_pool=False)
    else:
        _consume(preferred_iter, skip_dhcp_pool=True)

    return AllocationResult(
        network_name=name,
        vlan_id=int(target.get("vlan")) if target.get("vlan") not in (None, "") else None,
        cidr=str(net),
        gateway=gateway,
        dhcp_range=dhcp_range,
        exclude_first_n_hosts=exclude_first_n_hosts,
        include_dhcp_pool=include_dhcp_pool,
        used_ip_count=len(used_set),
        candidates=candidates,
        debug=debug,
    )

