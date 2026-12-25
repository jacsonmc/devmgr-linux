**English** · [Português](../ARQUITETURA.md)

# Architecture and operation

The window runs as a regular user. Only the `devmgr-helper` service runs as root, on demand,
and exits after 120 idle seconds.

## Components

```mermaid
flowchart LR
    subgraph U["Regular user"]
        GUI["GTK4 / libadwaita window<br/>gui/devmgr_gui"]
        LE["Reading: sysfs, lspci, lsusb,<br/>modinfo, python-apt, dkms status"]
        FW["fwupdmgr"]
    end
    subgraph R["root"]
        H["devmgr-helper<br/>helper/"]
        OPS["Operations<br/>core/devmgr_core/ops.py"]
    end
    PK["Polkit"]
    SYS["sysfs, udev, modprobe.d,<br/>APT, DKMS, mokutil"]
    HIST["/var/lib/devmgr<br/>history"]

    LE --> GUI
    GUI -->|system D-Bus| H
    H -->|authorized?| PK
    H --> OPS
    OPS --> SYS
    OPS --> HIST
    HIST -.->|read| GUI
    GUI --> FW
```

| Folder | Responsibility |
|---|---|
| `gui/devmgr_gui/` | window, hardware detection, suggestions, test build |
| `helper/` | D-Bus service: receives the request, asks Polkit, calls the operation |
| `core/devmgr_core/` | privileged operations, input validation, package catalog, licenses, update |
| `data/` | Polkit, D-Bus and systemd rules, menu entry, initramfs hook, vendor keys |
| `packaging/` | builds the `.deb` files and the AppImage (optional) |
| `tests/` | unprivileged tests |

## One change, from click to history

```mermaid
sequenceDiagram
    actor P as User
    participant G as Window
    participant H as Helper (root)
    participant K as Polkit
    participant S as System
    P->>G: chooses and confirms
    G->>H: D-Bus call
    H->>K: CheckAuthorization
    K->>P: asks for password
    P->>K: password
    K-->>H: authorized
    H->>S: validates input and applies
    S-->>G: progress line by line
    H->>S: records how to undo
    H-->>G: result
```

Reading the logs (`FirmwareErrors` and `KernelEvents`, plus `DiskHealth`) are the only helper operations that
ask for no password.

## Driver change

```mermaid
flowchart TD
    A["Change requested"] --> B{"Disk in use<br/>on the device?"}
    B -- yes --> X["Refused"]
    B -- no --> C{"PCI video card<br/>with active driver?"}
    C -- yes --> D["Writes the choice to modprobe.d,<br/>updates initramfs.<br/>Applies on restart"]
    C -- no --> E["modprobe, unbind current,<br/>bind new"]
    E --> F{"Did the new one accept?"}
    F -- no --> G["Back to previous driver"]
    F -- yes --> I["PCI: udev rule and modules-load<br/>USB: until reconnected"]
```

## Package installation

```mermaid
flowchart TD
    A["Window simulates with APT<br/>and shows the list"] --> B["User confirms and authenticates"]
    B --> C["Helper simulates again"]
    C --> D{"Same list as confirmed?"}
    D -- no --> X["Cancel"]
    D -- yes --> E["apt-get install"]
    E --> F{"Failed?"}
    F -- yes --> G["Restore previous versions"]
    F -- no --> H["Record in history"]
```

## Source code import

```mermaid
flowchart TD
    A["Repository address"] --> B["User: lists branches and tags,<br/>pins commit and downloads"]
    B --> C["Review: dkms.conf, scripts,<br/>symlinks, license"]
    C --> D["Test build with bubblewrap:<br/>no network, no home folder"]
    D --> E["Polkit authorization"]
    E --> F["Helper downloads the same commit"]
    F --> G["dkms add, offline build, install"]
    G --> H["Record in history"]
```

## Application update

```mermaid
flowchart TD
    A["Window asks GitHub for the latest release"] --> B{"Is it newer?"}
    B -- no --> X["Nothing to do"]
    B -- yes --> C["User confirms and authenticates"]
    C --> D["Helper downloads the .deb files and SHA256SUMS<br/>from this repository, https only"]
    D --> E{"Sum, package and version match?"}
    E -- no --> Y["Refused"]
    E -- yes --> F["apt-get install --no-remove"]
    F --> G["Helper exits; the window offers to restart"]
```

## Signature and recovery

`packaging/sign-release.sh` signs `SHA256SUMS`; the helper verifies it with `sqv` or `gpgv`
against the public key installed in `/usr/share/devmgr/release/`. Without a key in the package,
only SHA-256 applies. `devmgr-recover` uses the service's history, without D-Bus or a desktop.

## Diagnostics

```mermaid
flowchart TD
    A["journalctl: kernel and hardware services<br/>current and previous boot"] --> B["diagnose.py: fixed rules,<br/>personal data removed"]
    B --> C["Window links each error to a device"]
    C --> D["Offers driver restart, module parameter,<br/>backports or another driver"]
    D --> E["Confirmation and Polkit"]
```

## Languages

Portuguese is the source text. `gui/devmgr_gui/i18n.py` translates only for display, using
`translations.json` (`"Portuguese text": ["English", "Español"]`, with `{}` for variable
values). The helper still records history in Portuguese; the window translates it.

## Security measures

- All input received by the helper is validated (`validate.py`) and commands run without a shell.
- `dkms.conf` is read as text during review; the helper does not execute it before DKMS.
- Code import only accepts `https` addresses from GitHub, GitLab and Codeberg.
- Vendor repositories are added with priority 50: they update nothing by themselves.
- The update accepts no address from the window: the repository is hard-coded.
- Video, USB hubs, core motherboard parts and disks in use cannot be disabled.

Important limit: imported code is compiled and loaded with root power. Isolating the test
build does not make a driver of unknown origin trustworthy.
