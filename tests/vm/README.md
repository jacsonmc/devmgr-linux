# Testes em máquina virtual

Instalam os pacotes de `build/` numa VM descartável e conferem o aplicativo lá dentro: helper,
diagnóstico pelos registros, saúde do disco, mudanças e `devmgr-recover`, DKMS, Polkit,
atualização assinada pelo GitHub e a janela.

```sh
sh packaging/build-deb.sh
python3 tests/vm/run.py mint   ~/Downloads/linuxmint-27-cinnamon-64bit.iso
python3 tests/vm/run.py zorin  ~/Downloads/Zorin-OS-18.2-Core-64-bit.iso
python3 tests/vm/run.py deepin ~/Downloads/deepin-desktop-community-25.3.0-amd64.iso
python3 tests/vm/run.py ubuntu ~/Downloads/ubuntu-26.04-server-cloudimg-amd64.img
```

- Precisa de KVM, `qemu-system-x86_64`, `qemu-img`, `7z` e internet. Cada teste leva vários minutos.
- Baixe as imagens nos sites oficiais e confira o SHA-256.
- Cada execução cria uma pasta em `~/.cache/devmgr-vm-tests`, com registros, relatórios e capturas
  de tela. Nada é apagado: remova as pastas antigas quando quiser.
- Mint, Zorin e Deepin rodam a sessão *live*; só o Ubuntu testa um sistema instalado e dois boots.
- No Deepin, o teste confere se o erro de rede aponta a linha do `/etc/hosts` que desvia o GitHub,
  retira a linha e adiciona o repositório principal, ausente na sessão *live*.
- `guest.py` altera o sistema como root: ele só deve rodar dentro da VM.
