# Tailscale Secure Private Access Guide

Using **Tailscale Serve** is the recommended way to access XHS Radar on a cloud VPS without exposing its management UI or API to the public internet.

## Why Tailscale Serve?

- XHS Radar stays bound strictly to `127.0.0.1:8000`.
- Tailscale automatically terminates TLS using your tailnet's MagicDNS certificate (`https://<machine>.<tailnet>.ts.net`).
- Only authenticated devices on your private Tailnet (or ACL-permitted users) can open the Web UI or reach `/api/v1/*`.
- No public ports (`80`, `443`, `8000`) need to be opened in your cloud security group.

## Setup Steps

1. Ensure XHS Radar is running locally on `127.0.0.1:8000` (via `deploy/ubuntu/setup.sh` or `scripts/simulate_ubuntu_prod.sh`).
2. Run the Tailscale setup script on the server:
   ```bash
   sudo bash deploy/tailscale/setup-tailscale.sh --with-ufw
   ```
   Or non-interactively with a pre-generated auth key:
   ```bash
   sudo bash deploy/tailscale/setup-tailscale.sh --authkey "tskey-auth-..." --with-ufw
   ```
3. Verify the serve mapping:
   ```bash
   tailscale serve status
   ```
4. Open `https://<your-node>.<your-tailnet>.ts.net/` from any device on your Tailnet (desktop, phone, WSL).

## Useful Commands

- Disable Tailscale Serve proxy:
  ```bash
  sudo tailscale serve reset
  ```
- Inspect Tailscale connection state:
  ```bash
  tailscale status
  ```
