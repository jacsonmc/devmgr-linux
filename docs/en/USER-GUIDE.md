**English** · [Português](../GUIA-DE-USO.md)

# User guide

Screenshots use demo mode (`devmgr --demo`), with fictitious hardware, except where noted.

## Main window

Categories on the left, one card per device and, on each card, the driver options with license
and version. The bottom bar shows the last change and lets you undo it.

![Devices](../../telas/en/01-devices.png)

**To change a driver:** open the card, pick the option and version, click **Apply**, check what
will change and enter your password. Video driver changes take effect at the next boot.

## Suggestions

Problems and improvements found. Nothing changes without confirmation.

![Suggestions](../../telas/en/03-suggestions.png)

## Diagnostics

Hardware errors found in the logs. Open a row to see the explanation, the logged line and the
possible actions. Every fix asks for confirmation.

After a repair, the row tells whether the error came back, did not recur, or needs a restart.
When a parameter change does not help, **Undo the repair** appears. Below are disk health
(requires `smartmontools`) and the temperatures of recognized sensors.

![Diagnostics](../../telas/en/16-diagnostics.png)

## Device firmware

Versions published by vendors on LVFS, through `fwupd`. **Flashing firmware cannot be undone**,
and a failure midway can brick the device.

![Device firmware](../../telas/en/04-device-firmware.png)

## History and rollback

![History](../../telas/en/05-history.png)

If two changes touched the same thing, undo the most recent one first. MOK key enrollment
cannot be undone here.

## DKMS drivers and repositories

![DKMS drivers](../../telas/en/06-dkms-drivers.png)
![Repositories](../../telas/en/07-repositories.png)

## Import source code

Accepts GitHub, GitLab and Codeberg. Enter the address, choose a branch or tag, read the
warnings, run the test build and only then install.

**A kernel module has full access to the computer. Only import from authors you trust.**

![Import from GitHub (Portuguese interface)](../../telas/08-importar-do-github.png)

## Preferences: language and updates

![Preferences](../../telas/en/15-preferences.png)

- **Language:** automatic, Portuguese, English or Spanish. Applies when the application reopens.
- **Check when the application opens:** asks GitHub for a newer version.
- **Check now:** checks immediately; if there is a new version, shows its notes and asks
  before installing.

## Recovery from the terminal

If the window does not open, use the console (Ctrl+Alt+F3) or the GRUB recovery mode:

| Command | What it does |
|---|---|
| `sudo devmgr-recover list` | shows the history |
| `sudo devmgr-recover undo [ID]` | undoes a change; without ID, the last one |
| `sudo devmgr-recover safe` | moves driver choices, parameters and blocks to `/var/lib/devmgr/recovery` |

Then restart the computer.

## Secure Boot

Compiled drivers must be signed. Use **Set up MOK key**, choose a temporary password (8 to 64
characters), restart and choose *Enroll MOK* on the blue screen.

## Where changes are stored

| Path | Contents |
|---|---|
| `/var/lib/devmgr/history.json` | history (last 300 entries) |
| `~/.config/devmgr/settings.json` | language and update check (per user) |
| `/var/lib/devmgr/dkms/` | origin and commit of imported drivers |
| `/etc/modprobe.d/devmgr-*` | module blocks, choices and parameters |
| `/etc/udev/rules.d/60-devmgr-*` | chosen driver or disabled device |
| `/etc/modules-load.d/devmgr-*` | modules loaded at boot |
| `/etc/apt/sources.list.d/devmgr-*` | enabled repositories |
| `/etc/apt/preferences.d/devmgr-*` | priorities and pinned versions |
