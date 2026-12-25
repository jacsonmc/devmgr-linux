**English** · [Português](../REFERENCIAS.md)

# Base, components and credits

## Project base

The v0.1 prototype and the main window design are in [`referencias/`](../../referencias/).

## System components used by the program

Not redistributed here; they come from Debian.

| Component | Use |
|---|---|
| [GTK 4](https://gtk.org) and [libadwaita](https://gitlab.gnome.org/GNOME/libadwaita), via PyGObject | interface |
| [Polkit](https://github.com/polkit-org/polkit), D-Bus, systemd | authorization and service |
| [APT](https://salsa.debian.org/apt-team/apt) and python-apt | packages |
| [DKMS](https://github.com/dell/dkms) | compiled modules |
| [fwupd](https://github.com/fwupd/fwupd) and [LVFS](https://fwupd.org) | device firmware |
| [bubblewrap](https://github.com/containers/bubblewrap) | isolated test build |
| pciutils, usbutils, kmod, udev, mokutil, git, openssl | detection and operations |
| [appimagetool](https://github.com/AppImage/appimagetool) | AppImage (optional) |

## Third-party data and sources

| Item | Origin |
|---|---|
| `core/devmgr_core/nvidia_ids.py` | PCI IDs extracted from `nvidia.ids`, Debian package `nvidia-detect` 550.163.01-2 |
| `data/keys/nvidia.asc` | public key of the [NVIDIA repository](https://developer.download.nvidia.com/compute/cuda/repos/debian13/x86_64) |
| `data/keys/amd.asc` | public key of the [AMD repository](https://repo.radeon.com) |

The public keys belong to their vendors and are not covered by this project's license. The
drivers and firmware the program installs have their own licenses, shown on each card. Product
names are trademarks of their owners.
