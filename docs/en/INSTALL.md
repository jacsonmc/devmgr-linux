**English** · [Português](../INSTALACAO.md)

# Installation

## Requirements

- Debian 13 (trixie), amd64.
- A user with administrator rights (`sudo` group).
- A graphical session with a Polkit agent (KDE Plasma and GNOME include one).

## From the packages

Download both packages and the sums file from the
[latest release](https://github.com/jacsonmc/devmgr-linux/releases/latest) into an empty
folder and, inside it:

```sh
sha256sum -c SHA256SUMS
sudo apt install ./devmgr-helper_0.7.0_all.deb ./devmgr_0.7.0_all.deb
```

`SHA256SUMS` is signed. To check the author, also download `SHA256SUMS.asc` and the
[public key](../../data/release/devmgr-release.gpg):

```sh
sqv --keyring ./devmgr-release.gpg SHA256SUMS.asc SHA256SUMS
```

The key fingerprint is `1D23 5289 87BD 2350 2219  0FCB FD96 8482 F064 D45D`.

| Package | Contents |
|---|---|
| `devmgr` | window, menu entry, icon and the `devmgr` command |
| `devmgr-helper` | service that applies changes as root, authorized by Polkit |

## With the `.run` installer

A single file holding both packages. Download `devmgr-0.7.0.run`, `SHA256SUMS`,
`SHA256SUMS.asc` and the public key. **Verify before running it**, since the installer acts as root:

```sh
sqv --keyring ./devmgr-release.gpg SHA256SUMS.asc SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
sh devmgr-0.7.0.run
```

Run it as a normal user: the installer asks for `sudo` (or, if you are not in the administrators
group, for the root password through `su`). Dependencies come from APT; if the package lists are
empty, run `sudo apt update` first. Other options: `--list`, `--extract DIR` and `-y` (no questions).

## From source

```sh
git clone https://github.com/jacsonmc/devmgr-linux.git
cd devmgr-linux
sh packaging/build-deb.sh
sudo apt install ./build/devmgr-helper_0.7.0_all.deb ./build/devmgr_0.7.0_all.deb
```

## Optional

To build imported drivers:

```sh
sudo apt install build-essential linux-headers-amd64 bubblewrap
```

To update device firmware, install `fwupd`.

## Open

From the menu: **System → Device Manager**. From a terminal: `devmgr`.
To explore with fictitious hardware, changing nothing: `devmgr --demo`.

If the menu entry does not show up in KDE, run `kbuildsycoca6`.

## Update

In the application: menu → **Check for updates**. Going from 0.3.1 to 0.4.0 is manual:
download the packages and install them as above.

## Remove

First undo your changes on the **History and rollback** page. Then:

```sh
sudo apt purge devmgr devmgr-helper
```

`purge` deletes the history in `/var/lib/devmgr`; without it the application can no longer
undo anything.
