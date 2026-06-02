from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from typing import Optional

import typer
from dotenv import load_dotenv

from unifi_free_ip.allocator import AllocationResult, allocate_free_ip
from unifi_free_ip.unifi_client import UnifiClient, UnifiClientConfig

app = typer.Typer(add_completion=False, no_args_is_help=True)

# Auto-load local .env file (if present) so you don't have
# to re-enter tokens every session.
load_dotenv(override=False)


def _env(name: str, default: Optional[str] = None) -> Optional[str]:
    v = os.getenv(name)
    return v if v not in (None, "") else default


@dataclass(frozen=True)
class CliConfig:
    base_url: str
    api_token: str
    site: str
    verify_ssl: bool
    network_name: Optional[str]
    vlan_id: Optional[int]
    cidr: Optional[str]


def _cli_config(
    base_url: Optional[str],
    api_token: Optional[str],
    site: Optional[str],
    verify_ssl: Optional[bool],
    network: Optional[str],
    vlan: Optional[int],
    cidr: Optional[str],
) -> CliConfig:
    base = base_url or _env("UNIFI_BASE_URL", "https://10.0.0.1")
    token = api_token or _env("UNIFI_API_KEY") or _env("UNIFI_API_TOKEN")
    if not token:
        raise typer.BadParameter(
            "Missing UniFi API key. Provide --api-token or set UNIFI_API_KEY (or UNIFI_API_TOKEN)."
        )

    resolved_site = site or _env("UNIFI_SITE", "default")

    if verify_ssl is None:
        env_verify = _env("UNIFI_VERIFY_SSL", "true").strip().lower()
        resolved_verify = env_verify not in ("0", "false", "no", "off")
    else:
        resolved_verify = verify_ssl

    net = network or _env("UNIFI_NETWORK_NAME")
    resolved_vlan = vlan if vlan is not None else None
    if resolved_vlan is None:
        env_vlan = _env("UNIFI_VLAN_ID")
        resolved_vlan = int(env_vlan) if env_vlan else None

    resolved_cidr = cidr or _env("UNIFI_CIDR")

    if net is None and resolved_vlan is None and resolved_cidr is None:
        raise typer.BadParameter(
            "Provide --cidr (or set UNIFI_CIDR), or use --vlan/--network to select a UniFi network."
        )

    return CliConfig(
        base_url=base,
        api_token=token,
        site=resolved_site,
        verify_ssl=resolved_verify,
        network_name=net,
        vlan_id=resolved_vlan,
        cidr=resolved_cidr,
    )


@app.command()
def list_networks(
    base_url: Optional[str] = typer.Option(None, help="UniFi base URL, e.g. https://10.0.0.1"),
    api_token: Optional[str] = typer.Option(None, help="UniFi Network Integration API key."),
    site: Optional[str] = typer.Option(None, help="UniFi site name (default: default)."),
    verify_ssl: Optional[bool] = typer.Option(
        None, help="Verify SSL certs (default: from UNIFI_VERIFY_SSL)."
    ),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    cfg = _cli_config(base_url, api_token, site, verify_ssl, network=None, vlan=None, cidr=None)

    client = UnifiClient(
        UnifiClientConfig(
            base_url=cfg.base_url,
            api_token=cfg.api_token,
            site=cfg.site,
            verify_ssl=cfg.verify_ssl,
        )
    )
    nets = client.list_networks()
    if json_output:
        typer.echo(json.dumps(nets, indent=2))
    else:
        for n in nets:
            vlan_val = n.get("vlan") or n.get("vlan_id") or ""
            name = n.get("name") or n.get("network_name") or ""
            cidr = n.get("cidr") or ""
            dhcp = n.get("dhcp_range") or ""
            typer.echo(f"{name}\tVLAN={vlan_val}\t{cidr}\tDHCP={dhcp}")


@app.command()
def allocate(
    base_url: Optional[str] = typer.Option(None, help="UniFi base URL, e.g. https://10.0.0.1"),
    api_token: Optional[str] = typer.Option(None, help="UniFi Network Integration API key."),
    site: Optional[str] = typer.Option(None, help="UniFi site name (default: default)."),
    verify_ssl: Optional[bool] = typer.Option(
        None, help="Verify SSL certs (default: from UNIFI_VERIFY_SSL)."
    ),
    cidr: Optional[str] = typer.Option(
        None, "--cidr", help="CIDR to allocate from (e.g. 10.0.40.0/24)."
    ),
    network: Optional[str] = typer.Option(
        None, "--network", help='Optional: UniFi network name (prefix match), e.g. "Services".'
    ),
    vlan: Optional[int] = typer.Option(
        None, "--vlan", help="Optional: VLAN ID (e.g. 40)."
    ),
    count: int = typer.Option(1, help="Return up to N candidate IPs."),
    include_dhcp_pool: bool = typer.Option(
        False, help="Allow selecting IPs inside DHCP pool range (not recommended)."
    ),
    exclude_first: int = typer.Option(
        1, help="Exclude first N host addresses (default: 1)."
    ),
    json_output: bool = typer.Option(False, "--json", help="Output JSON."),
):
    cfg = _cli_config(base_url, api_token, site, verify_ssl, network=network, vlan=vlan, cidr=cidr)
    if not include_dhcp_pool:
        env_include = _env("UNIFI_INCLUDE_DHCP_POOL")
        if env_include is not None:
            include_dhcp_pool = env_include.strip().lower() in ("1", "true", "yes", "on")

    client = UnifiClient(
        UnifiClientConfig(
            base_url=cfg.base_url,
            api_token=cfg.api_token,
            site=cfg.site,
            verify_ssl=cfg.verify_ssl,
        )
    )

    result: AllocationResult = allocate_free_ip(
        client=client,
        vlan_id=cfg.vlan_id,
        network_name_prefix=cfg.network_name,
        fallback_cidr=cfg.cidr,
        count=count,
        include_dhcp_pool=include_dhcp_pool,
        exclude_first_n_hosts=exclude_first,
    )

    if json_output:
        typer.echo(json.dumps(asdict(result), indent=2))
    else:
        if not result.candidates:
            typer.echo(
                "No free IP candidates found. "
                "Tip: try `--include-dhcp-pool` or lower `--exclude-first`, or pass `--json` to inspect details.",
                err=True,
            )
            raise typer.Exit(code=2)
        typer.echo(result.candidates[0])


def main() -> None:
    app()


if __name__ == "__main__":
    main()

