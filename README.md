# devmgr: Device and Driver Manager for Debian and derivatives

**English** · [Português](README.pt-BR.md)

A graphical application that shows the installed hardware and lets you choose the driver for
each device: kernel modules, Debian packages, extra repositories or source code from GitHub,
GitLab and Codeberg. Changes are kept in a history and can be undone from it (except MOK key
enrollment and firmware flashing).

![Main window (demo mode)](telas/en/01-devices.png)

> **Status:** version 0.7.0, early. Development testing was done in virtual machines and
> containers. The program changes drivers as root: keep a backup and use it at your own risk.

## Documentation

| Document | Contents |
|---|---|
| [Installation](docs/en/INSTALL.md) | requirements, packages, building, updating, removal |
| [User guide](docs/en/USER-GUIDE.md) | every screen, with screenshots |
| [Architecture](docs/en/ARCHITECTURE.md) | how it works and security, with diagrams |
| [References](docs/en/REFERENCES.md) | project base, components and credits |
| [Downloads](https://github.com/jacsonmc/devmgr-linux/releases/latest) | `.deb` packages, `.run` installer and SHA-256 sums |

## Install

```sh
sudo apt install ./build/devmgr-helper_0.7.0_all.deb ./build/devmgr_0.7.0_all.deb
```

Open **Device Manager** from the menu, or run `devmgr`. To explore the window with fictitious
hardware, changing nothing, run `devmgr --demo`.

To build drivers, also install `build-essential`, `linux-headers-amd64` and `bubblewrap`.
To remove everything: undo your changes from the history, then run
`sudo apt purge devmgr devmgr-helper`.

## Diagnostics and repair

The **Diagnostics** page reads the kernel and hardware service logs of the current and previous
boot and groups recognized errors by device: GPU hangs, firmware crashes, network and Bluetooth
timeouts, audio codec failures, suspend failures, disk I/O errors, USB failures, kernel
crashes, overheating, machine checks and PCIe/ACPI errors. Depending on the case it offers to
restart the driver, apply a known module parameter, enable backports, switch drivers or install
a tool. Rules are fixed; physical faults cannot be repaired by software.

Logs are read by the root service without a password: only lines matching a rule are returned,
with network addresses, serial numbers and home paths removed.

After a repair, the page shows whether the error came back, and offers to undo a change that did
not help. It also shows disk health (SMART and NVMe, with `smartmontools`) and temperatures.

## If something goes wrong

If the window does not open (black screen after a driver change), press Ctrl+Alt+F3, or use
the GRUB recovery mode, and run:

```sh
sudo devmgr-recover undo     # undoes the last change (also: list, safe)
```

`safe` removes every driver choice made by the application and keeps a copy of the files.

## Importing from GitHub

Besides the test build, the application reads the repository's documentation (packages named in
`apt install` commands, installation notes, `BUILD_DEPENDS`), offers to install what is missing,
explains build failures and can try other branches and tags until one builds. Scripts from the
repository are never run for you. A failed installation leaves nothing behind, and a
successful one can be undone from the history. If the module is in a subfolder, choose it in
**Module folder**.

## Debian and derivatives

The distribution is detected from `/etc/os-release`. On derivatives (Ubuntu, Mint and others)
the application does not change system components or vendor repositories. Tested on virtual
machines with Debian 13 and Ubuntu 26.04 (installed system) and with Linux Mint 27,
Zorin OS 18.2 and Deepin 25 (live session; the installed system, immutable on Deepin, was not
tested). No test used real hardware. On Ubuntu derivatives, the proprietary drivers offered are
the ones `ubuntu-drivers` suggests; the NVIDIA card in the tests is simulated and the driver was
not installed. The test scripts are in [tests/vm](tests/vm); for an APT repository and other formats, see
[docs/DISTRIBUICAO.md](docs/DISTRIBUICAO.md) (Portuguese).
The Deepin 25.3 live ISO ships an `/etc/hosts` line that redirects `github.com` to an internal
address; with it, updating and importing from GitHub do not work.
libadwaita 1.5 or newer is required.

## Reports

**Export report** saves the system, devices, drivers, licenses, log errors, suggestions, DKMS,
repositories and history as HTML, Markdown, text or JSON.

## Languages

The interface is available in **Portuguese**, **English** and **Spanish**. In **Preferences**,
in the menu, pick a language or leave it on **Automatic** to follow the system (other system
languages fall back to English). The change applies when the application reopens. All
translations live in one file, [`translations.json`](gui/devmgr_gui/translations.json).

## Updates

When it opens, the application checks the
[releases published on GitHub](https://github.com/jacsonmc/devmgr-linux/releases) and tells
you when there is a new one. You can turn this off in **Preferences**; **Check for updates**,
in the menu, checks on demand. When you confirm, the root service downloads both packages from
this repository, verifies their SHA-256 sums and contents, and installs them after asking for
your password. Only newer versions are accepted.

> Releases from 0.6.0 on are signed. Once 0.6.0 is installed, the application only accepts
> updates signed with the key `1D23 5289 87BD 2350 2219  0FCB FD96 8482 F064 D45D`
> ([public key](data/release/devmgr-release.gpg)). The first installation still relies on
> trusting this repository.

`packaging/make-apt-repo.sh` builds a signed APT repository, so that updates can arrive with
those of the system once it is hosted.

In-app updating exists from 0.4.0 on. If you have 0.3.1, install 0.4.0
[by hand](docs/en/INSTALL.md) once.

## Drivers, licenses and versions

Each card shows the license: **Open source**, **Proprietary** or **Mixed** (partly open, partly
binary only). The **Version** menu lists what can be installed.

| Video | Option | License | Where versions come from |
|---|---|---|---|
| Intel | i915 and xe (kernel) | open | stable kernel or backports |
| Intel | Intel Media and i965 (video acceleration) | open | Debian |
| Intel | the "full" variants of both | mixed | Debian, `non-free` |
| AMD | amdgpu and radeon (kernel) | open | stable kernel or backports |
| AMD | amdgpu-dkms | open | AMD repository, 6 versions |
| Intel, AMD, nouveau | Mesa (OpenGL and Vulkan) | open | stable or backports |
| NVIDIA | nouveau (kernel) | open | stable kernel or backports |
| NVIDIA | nvidia | proprietary | Debian (550 and 535) and NVIDIA (590, 595, 610) |
| NVIDIA | nvidia-open | mixed | NVIDIA (590 to 620) |
| All | firmware | proprietary | stable or backports |

- **AMD has no current proprietary video driver.** The closed part is the firmware.
- amdgpu-dkms is large: building it took 16 to 19 minutes in testing and needs about 2 GB of
  free memory. The versions offered (31.20 to 31.70.1) were built on kernel 6.12.122.
- Debian 13's `nvidia-open-kernel-dkms` 550 is not offered: the published versions do not build
  on kernel 6.12.122.
- **In-kernel drivers change version together with the whole kernel.** The previous kernel
  stays in the boot menu.
- **backports and the NVIDIA and AMD repositories** are only enabled with your confirmation and
  have low priority: they update nothing by themselves.

## What it manages

PCI and USB devices, disks, monitors, internal keyboard, touchpad and screen, battery, TPM,
Thunderbolt, SDIO, processor, memory and motherboard.

| Part | What you can do |
|---|---|
| Kernel driver | change (PCI and USB), change version, block, set parameters |
| Firmware loaded by the kernel | install it and choose the version |
| Support programs | install and choose the version: Bluetooth, sound, printer, scanner, fingerprint, card, modem, power and others |
| Firmware flashed on the device | update or downgrade BIOS, SSD and docks through fwupd, when the vendor publishes on LVFS |
| PCI or USB device | disable and re-enable, under **Technical details** |

- Video, disks in use, USB hubs and core motherboard parts cannot be disabled.
- Flashing firmware **cannot be undone from the history**, and a failure midway can brick the device.
- Network printers and scanners are not listed.

The **Suggestions** page compares the hardware with the system (missing drivers or firmware,
missing microcode, unbuilt DKMS modules, pending restart and more). Nothing changes without
your confirmation.

## How it works

| Part | Runs as | Role |
|---|---|---|
| `gui/` | regular user | GTK4/libadwaita window, detection, review and test build |
| `helper/` and `core/devmgr_core/ops.py` | root, on demand | applies changes, with a Polkit password prompt |
| `core/` | both | validation, package catalog, update |

State is kept in `/var/lib/devmgr`. Files created in `/etc` have `devmgr` in their name.
**Read imported code before installing it: a kernel module has full access to the computer.**

## Develop

```sh
python3 -m pytest tests
PYTHONPATH=core:gui python3 -m devmgr_gui --demo
sh packaging/build-deb.sh
```

New texts in the code need an entry in `translations.json`; a test fails otherwise.

## License

[GNU LGPL 2.1](LICENSE) (`LGPL-2.1-only`). The public keys in `data/keys/` belong to their
vendors; see [References](docs/en/REFERENCES.md).
