[English](en/REFERENCES.md) · **Português**

# Base, componentes e créditos

## Base do projeto

O protótipo v0.1 e o desenho da janela principal estão em [`referencias/`](../referencias/).

## Componentes do sistema usados pelo programa

Não são redistribuídos aqui; vêm do Debian.

| Componente | Uso |
|---|---|
| [GTK 4](https://gtk.org) e [libadwaita](https://gitlab.gnome.org/GNOME/libadwaita), via PyGObject | interface |
| [Polkit](https://github.com/polkit-org/polkit), D-Bus, systemd | autorização e serviço |
| [APT](https://salsa.debian.org/apt-team/apt) e python-apt | pacotes |
| [DKMS](https://github.com/dell/dkms) | módulos compilados |
| [fwupd](https://github.com/fwupd/fwupd) e [LVFS](https://fwupd.org) | firmware de aparelhos |
| [bubblewrap](https://github.com/containers/bubblewrap) | compilação de teste isolada |
| pciutils, usbutils, kmod, udev, mokutil, git, openssl | detecção e operações |
| [appimagetool](https://github.com/AppImage/appimagetool) | AppImage (opcional) |

## Dados e fontes de terceiros

| Item | Origem |
|---|---|
| `core/devmgr_core/nvidia_ids.py` | IDs PCI extraídos de `nvidia.ids`, pacote `nvidia-detect` 550.163.01-2 do Debian |
| `data/keys/nvidia.asc` | chave pública do [repositório da NVIDIA](https://developer.download.nvidia.com/compute/cuda/repos/debian13/x86_64) |
| `data/keys/amd.asc` | chave pública do [repositório da AMD](https://repo.radeon.com) |

As chaves públicas pertencem aos respectivos fabricantes e não são cobertas pela licença
deste projeto. Os drivers e firmwares que o programa instala têm licenças próprias, mostradas
em cada cartão. Os nomes de produtos são marcas dos seus donos.
