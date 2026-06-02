# UniFi Free IP

`unifi-free-ip` is a small Python CLI that asks your UniFi Network application for active clients and network config, then returns a “free” IP you can assign to a new service.

- **Target**: any IPv4 subnet (CIDR), optionally narrowed by VLAN or UniFi network name
- **Auth**: UniFi Network **Integration API key** (sent as `X-API-KEY`)

## What “free” means here

By default, the tool will only return an IP that is:

- Not currently used by a known UniFi client (`stat/sta`)
- Not present in UniFi’s DHCP lease/reservation sources (when available)
- Not inside the DHCP pool range (unless you set `UNIFI_INCLUDE_DHCP_POOL=true` or pass `--include-dhcp-pool`)
- Not the gateway IP

## Install

```bash
python -m pip install -e .
```

## Windows quick start (`.bat`)

From PowerShell or Command Prompt in the project directory:

```bat
start.bat
```

The window will stay open at the end (it pauses) so you can read any output/errors.

Pass any CLI args through to the tool (example: list networks):

```bat
start.bat list-networks
```

## Configure

### Get a UniFi Integration API key

1. Sign in to the UniFi machine OS (your UDM/UDM Pro).
2. Navigate to the **Integrations** page.
3. Select **Create New API Key**.
4. Copy the generated key and store it securely (it is only displayed once).
5. Paste it into your `.env` file as `UNIFI_API_KEY`.

## Settings

Tip: you can copy `.env.example` to `.env`.

Create a local `.env` file in the project folder (recommended) and the tool will load it automatically:

```env
UNIFI_BASE_URL=https://<your-udm-ip>
UNIFI_API_KEY=YOUR_KEY_HERE
UNIFI_SITE=default
UNIFI_VERIFY_SSL=false
# Pick ONE primary input method:
# 1) Allocate from a specific subnet (recommended):
UNIFI_CIDR=192.168.40.0/24
#
# 2) Or let UniFi select the subnet (optional):
# UNIFI_VLAN_ID=40
# UNIFI_NETWORK_NAME=Servers

UNIFI_INCLUDE_DHCP_POOL=false
```

### Example `.env`

For example: your network is called `Servers` and the IPv4 Address is `192.168.40.0` with a VLAN ID of `40` with a Netmask of `/24`.

```env
UNIFI_BASE_URL=https://192.168.1.1
UNIFI_API_KEY=ABCDEFGHIJKLM-ABCDEFGHIJKLMNOPQR
UNIFI_SITE=default
UNIFI_VERIFY_SSL=false
UNIFI_CIDR=192.168.40.0/24
UNIFI_INCLUDE_DHCP_POOL=false
```

or

```env
UNIFI_BASE_URL=https://192.168.1.1
UNIFI_API_KEY=ABCDEFGHIJKLM-ABCDEFGHIJKLMNOPQR
UNIFI_SITE=default
UNIFI_VERIFY_SSL=false
UNIFI_VLAN_ID=40
UNIFI_NETWORK_NAME=Servers
UNIFI_INCLUDE_DHCP_POOL=false
```

## Usage

- Print a single free IP from the CIDR in `.env` (`UNIFI_CIDR`) (default output is just the IP):

```bash
unifi-free-ip allocate
```

- Or pass it explicitly:

```bash
unifi-free-ip allocate --cidr 192.168.40.0/24
```

- If you want UniFi to select the subnet (optional):

```bash
unifi-free-ip allocate --vlan 40
```

- Show debug details (subnet, DHCP range, used-IP counts, candidates):

```bash
unifi-free-ip allocate --count 5 --json
```

- Or select by name prefix:

```bash
unifi-free-ip allocate --network "Servers"
```

- List networks UniFi exposes:

```bash
unifi-free-ip list-networks
```

## Notes / Troubleshooting

- **SSL errors**: set `UNIFI_VERIFY_SSL=false` (or pass `--verify-ssl false`).
- **Auth errors (401/403)**: ensure the token is a UniFi OS API token and has access to the Network app.
- **404s**: this tool calls the UniFi OS Network proxy path `.../proxy/network/api/...`.
- **Network not found**: run `unifi-free-ip list-networks` then use `--vlan 40` (preferred) or `--network "Servers"`.

## Limitation: “virgin” (never-before-used) IPs

UniFi DHCP may hand out the same IP again to a client that previously had it (for example, a device that was last seen at some IP may request that address again when it comes back online).

This tool can avoid IPs that are **currently** in use (based on what UniFi reports), but it **cannot reliably guarantee** that an IP has *never* been used before, because historical DHCP lease data is not always accessible via the UniFi Integration API key (`X-API-KEY`) on all installs.