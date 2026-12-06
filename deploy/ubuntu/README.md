# Ubuntu Cloud Server Deployment Guide

This guide covers deploying **XHS Radar** on an Ubuntu 22.04 / 24.04 cloud VPS behind `systemd` and either **Nginx** (for public/HTTPS domain access) or **Tailscale Serve** (recommended for private zero-trust access; see `../tailscale/README.md`).

## Architecture Overview

- **Single-Worker Invariant**: FastAPI runs via `uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1`. Keeping `--workers 1` ensures APScheduler runs exactly one in-process scheduler without duplicate cron executions.
- **Local Loopback Binding**: The application binds exclusively to `127.0.0.1:8000`. External traffic enters through Nginx (`:80` / `:443`) or Tailscale Serve.
- **Persistence**: SQLite (WAL mode) at `/opt/xhs-radar/data/xhs_radar.db` with `0750` directory permissions owned by the `xhsradar` system user.
- **Secret Hygiene**: Credentials (Xiaohongshu cookies, LLM API keys, SMTP/Webhook secrets) are stored only in the runtime SQLite database (entered via the Web UI Settings page) and `/etc/xhs-radar/xhs-radar.env` (`chmod 0640`). Never copy `docs/secret.md` onto tracked git repositories.

## Quick Automated Setup

1. Clone or upload the repository (excluding `docs/secret.md` and local `data/`) to your Ubuntu server.
2. Run the bootstrap script (add `--with-nginx` if you want Nginx reverse proxy configured):
   ```bash
   sudo bash deploy/ubuntu/setup.sh --with-nginx
   ```
3. Verify the systemd unit and local health check:
   ```bash
   sudo systemctl status xhs-radar
   curl -fsS http://127.0.0.1:8000/healthz
   ```
4. View live logs:
   ```bash
   sudo journalctl -u xhs-radar -f
   ```

## Enabling HTTPS with Let's Encrypt (Nginx)

If you expose XHS Radar on a public domain via Nginx:
```bash
sudo apt-get install -y certbot python3-certbot-nginx
sudo certbot --nginx -d radar.yourdomain.com
```
And lock down direct access to port 8000:
```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw deny 8000/tcp
sudo ufw enable
```

## Backups & Upgrades

- **SQLite Safe Backup** (safe while WAL mode is active):
  ```bash
  sudo -u xhsradar sqlite3 /opt/xhs-radar/data/xhs_radar.db ".backup '/tmp/xhs_radar_backup.db'"
  ```
- **Upgrade**: Re-run `sudo bash deploy/ubuntu/setup.sh` (or `git pull` + `uv sync` + `npm run build` + `sudo systemctl restart xhs-radar`). `/etc/xhs-radar/xhs-radar.env` and `/opt/xhs-radar/data/` are preserved across upgrades.
