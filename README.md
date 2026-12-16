# PS5 Save Sync — Prototype 0.3

A local, English-language web interface for managing PS5 saves on a Beelink running ZimaOS. This version does not incorporate or modify Garlic's source code. Direct SaveMgr title-archive downloads are implemented. Regular-console extraction, save conversion and restoration remain manual, with guided steps. The progress bar reflects user confirmations, not live console telemetry. The app does not connect to PSN, perform destructive restores, or automate physical authorization.

## Installation

1. Clone the repository:

   ```bash
   git clone https://github.com/Nic0t1ne/Ps5-save-sync.git
   cd Ps5-save-sync
   cp .env.example .env
   ```

2. Edit `.env`. Set a long, unique password (at least 12 characters) and set `BIND_IP` to your Beelink's LAN IP address. Keep `127.0.0.1` if testing on the server itself.
3. Start the application with `docker compose up -d --build`.
4. In Safari, open `http://YOUR-BEELINK-IP:8085`. Sign in as `admin` with the password you configured. HTTP Basic authentication does not encrypt the password. Use only a trusted private network, never expose this port to the internet, and configure HTTPS for ongoing use.
5. Turn on both PS5 consoles and connect them to the same LAN as the Beelink. Under **Registered consoles**, choose **Discover consoles**, then select a detected console for each role. The IP fields fill automatically. Enter the game title IDs and account references, then select **Save profiles**. Discovery cannot identify jailbreak status or extract title IDs and accounts yet. If discovery fails, enter the IP addresses manually. No PSN credentials are required.

The Linux/ZimaOS deployment uses Docker host networking so local DDP broadcast can reach the physical LAN. The app binds only to `BIND_IP`, on `SYNC_PORT` (8085 by default); configure your Beelink LAN IP rather than exposing the service publicly. Keep other services on their existing ports. Discovery is based on the upstream [GarlicTransfer DDP discovery implementation](https://github.com/earthonion/GarlicTransfer/blob/main/poc/dt_discovery.py), but has not yet been tested on physical consoles.

## Transfer workflow

1. Choose **Regular → Jailbroken** or **Jailbroken → Regular**.
2. Follow the on-screen instructions for the source console.
3. For Jailbroken → Regular, send `garlic-savemgr.elf` to the existing elfldr service using the supported method for your console, then check the SaveMgr web UI at `http://YOUR-PS5-IP:8082`. At the backup step, choose **Download from SaveMgr** to fetch the registered title through the documented `/api/cloud/package_title` API. This may include multiple local users; it does not select or convert individual saves. The server checks ZIP integrity, calculates SHA-256 and stores the archive in its backup volume. Alternatively, export your save with the appropriate Garlic tool and select the file in the web interface. The app stores a separate backup and calculates its SHA-256 checksum. Manual uploads are stored with a .bin extension without changing their bytes; direct SaveMgr exports retain .zip. A checksum does not prove that the game can load the save.
4. Follow the remaining region, account and destination instructions using the relevant Garlic tools. Back up existing destination saves independently before replacing anything.
5. Launch the game on the destination console and verify the save before confirming completion.

The **Check SaveMgr** action queries `/api/cloud/status` on the configured private IP address, port 8082. It does not install or launch payloads. Refer to the upstream guide for starting a compatible SaveMgr version. This endpoint and firmware 13.60 compatibility still require validation on real hardware.

## Backups

To retrieve backups from the Docker volume:

```bash
docker compose cp save-sync:/data/backups ./backups
```

Do not run `docker compose down -v` if you want to preserve backups and history. The current file limit is 512 MiB. A source backup is not a substitute for a separate destination backup.

## Integration status

- [GarlicTransfer](https://github.com/earthonion/GarlicTransfer): host profiles, Python backend and console-authorized sessions. Upload may require removing existing saves. Retain physical confirmations and verify destination backups before writes. Review upstream licensing (reported GPL-3.0) before incorporating code.
- [Garlic SaveMgr](https://github.com/earthonion/garlic-savemgr/): the title-package API is wired into the wizard. Validate actual responses and firmware 13.60 compatibility on hardware. Do not confuse SaveMgr with GarlicTransfer's local worker.
- Next milestone: adapters for pinned, verified upstream versions; inventory and metadata discovery; nondestructive export testing; explicit account and region selection; conversion testing with disposable saves; and finally restoration with a destination backup and confirmation. Changing a title ID alone does not guarantee save compatibility.
- No physical console or Beelink Docker tests have been performed yet. This prototype uses Python's standard library without third-party dependencies. The SaveMgr endpoint is documented upstream; its use is not yet verified against a physical console.
