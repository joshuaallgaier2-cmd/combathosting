<p align="center"><img src="assets/icon.png" width="96" alt="CombatHosting logo"></p>

<h1 align="center">CombatHosting</h1>

<p align="center">Run and manage several Minecraft Java servers on your own computer, on Windows, macOS and Linux.</p>

![Server page](docs/server.png)

## Download

| OS | Download | Notes |
|----|----------|-------|
| Windows 10/11 | [CombatHosting-Windows.exe](https://github.com/joshuaallgaier2-cmd/combathosting/releases/latest/download/CombatHosting-Windows.exe) | One file, nothing to install |
| macOS 13+ (Apple Silicon) | [CombatHosting-macOS.zip](https://github.com/joshuaallgaier2-cmd/combathosting/releases/latest/download/CombatHosting-macOS.zip) | Unzip, then drag CombatHosting.app to Applications |
| Linux x64 (Ubuntu 22.04+, Debian 12+ or similar) | [CombatHosting-Linux](https://github.com/joshuaallgaier2-cmd/combathosting/releases/latest/download/CombatHosting-Linux) | One file, run `chmod +x` first |

All releases: <https://github.com/joshuaallgaier2-cmd/combathosting/releases>

### "Unknown app" warnings

CombatHosting isn't code-signed, so your OS will warn you the first time:

- **Windows (SmartScreen):** "Windows protected your PC" → click **More info** → **Run anyway**.
- **macOS (Gatekeeper):** "can't be opened because it is from an unidentified developer" → in Finder, **right-click CombatHosting.app → Open → Open**. On macOS 15+, if there's no Open button, go to **System Settings → Privacy & Security** and click **Open Anyway**.
- **Linux:** make the file executable, then run it:
  ```sh
  chmod +x CombatHosting-Linux
  ./CombatHosting-Linux
  ```
  If it complains about `libxcb-cursor`, install it (`sudo apt install libxcb-cursor0` on Debian/Ubuntu).

## Features

- **Many servers, one window.** Pick a folder (default `~/CombatHosting`); every folder inside it is one server. The bar at the top switches between them.
- **Run servers side by side.** When you switch away from a running server you choose: stop it, keep it running in parallel, or cancel. Each server has its own process, console and status.
- **New-server wizard.** Name, Minecraft version (from Mojang's official list), Vanilla or Fabric (with Fabric API), RAM, seed and EULA. Everything is downloaded for you, including the right Java (Eclipse Temurin) if you don't have it.
- **Import existing servers**: keep them where they are, or move them into the CombatHosting servers folder (never while running; a different-drive move is copied, verified and rolled back on any problem). Servers already running from another program are detected, shown as "Running elsewhere", and never stopped by CombatHosting.
- **Ports.** New servers get a free port, and you can choose one yourself when creating, importing or editing a server (1-65535). A port already taken by another program or another server is refused with a clear message and a free suggestion.
- **Scheduled backups** per server: choose the interval and how many to keep. Backups pause world saving for a consistent copy, and you can restore with one click.
- **Live CPU and RAM** usage for every server.
- **Console** with command history, plus **Players** (whitelist, operators, bans), **Mods**, **Options** (memory, Java, server.properties) and **Files**.
- **Self-update from GitHub Releases.** It downloads the right file for your OS and restarts only the app. Servers the app is running are stopped cleanly first, because closing the app stops them.
- **Safe closing.** If servers are running, the app asks first and saves the worlds before stopping them.

![Options](docs/options.png)

## Where things are stored

| | Windows | macOS | Linux |
|-|---------|-------|-------|
| App settings | `%APPDATA%\CombatHosting` | `~/Library/Application Support/CombatHosting` | `~/.config/CombatHosting` |
| Servers (default) | `%USERPROFILE%\CombatHosting` | `~/CombatHosting` | `~/CombatHosting` |
| Downloaded Java | `<servers folder>/_runtime` | same | same |

Each server keeps its CombatHosting settings in `combathosting.json` and its backups in `backups/`.

## Run from source / build

Requires Python 3.10+.

```sh
pip install -r requirements.txt
python run_combathosting.py

# build a single-file app for the current OS into release/
pip install pyinstaller pillow
python build.py
```

Pushing a tag like `v1.0.1` makes GitHub Actions build Windows, macOS and Linux and attach the files to the release (`.github/workflows/release.yml`).

## License

MIT. See [LICENSE](LICENSE).

CombatHosting is not affiliated with Mojang or Microsoft. Minecraft is a trademark of Mojang Synergies AB.
