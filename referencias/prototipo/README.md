# devmgr — Gerenciador de Dispositivos e Drivers para Debian

Arquitetura híbrida:

| Componente | Roda como | Distribuição |
|---|---|---|
| `gui/` — interface GTK4/libadwaita | usuário comum | AppImage (ou .deb) |
| `helper/` — serviço D-Bus de sistema | root, sob demanda | `.deb` (`devmgr-helper`) |

A GUI só lê `/sys` e conversa com o helper pelo D-Bus de sistema. Cada operação
privilegiada passa por uma ação do Polkit (`data/org.devmgr.policy`), que pede a senha.

## Dependências (Debian 13)

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 pciutils \
                 dkms git build-essential linux-headers-$(uname -r)
```

## Rodar em desenvolvimento

```sh
python3 gui/devmgr_gui/hardware.py   # testa a detecção no terminal
cd gui && python3 -m devmgr_gui       # abre a interface
```

Sem o helper instalado a GUI abre normalmente, mas as ações retornam erro.

## Empacotar

```sh
sh packaging/build-deb.sh           # build/devmgr-helper_0.1.0_all.deb
sudo apt install ./build/devmgr-helper_0.1.0_all.deb
sh packaging/build-appimage.sh      # build/DevMgr-x86_64.AppImage
```

## O que já funciona (v0.1)

- Lista dispositivos PCI e USB, driver em uso e módulos candidatos (via modalias).
- Troca de driver PCI (`driver_override` + `drivers_probe`) com backup do driver anterior.
- Blacklist de módulos em `/etc/modprobe.d/`.
- Importação de driver DKMS do GitHub fixando o hash do commit.

## Próximos passos

1. Rollback pela GUI (lendo `/var/lib/devmgr/backup`).
2. Compilação em sandbox (`bwrap`) e revisão do código antes de instalar.
3. Assinatura MOK para Secure Boot.
4. Repositórios APT extras e pacotes de firmware (`non-free-firmware`).
5. Executar as ações em segundo plano para não travar a janela.
