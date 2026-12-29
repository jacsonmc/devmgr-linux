[English](en/INSTALL.md) · **Português**

# Instalação

## Requisitos

- Debian 13 (trixie), arquitetura amd64.
- Um usuário com permissão de administrador (grupo `sudo`).
- Uma sessão gráfica com agente do Polkit (KDE Plasma e GNOME já trazem).

## Pelos pacotes prontos

Baixe os dois pacotes e o arquivo de somas da
[versão mais recente](https://github.com/jacsonmc/devmgr-linux/releases/latest) para uma pasta
vazia e, dentro dela:

```sh
sha256sum -c SHA256SUMS
sudo apt install ./devmgr-helper_0.7.0_all.deb ./devmgr_0.7.0_all.deb
```

O `SHA256SUMS` é assinado. Para conferir a autoria, baixe também o `SHA256SUMS.asc` e a
[chave pública](../data/release/devmgr-release.gpg):

```sh
sqv --keyring ./devmgr-release.gpg SHA256SUMS.asc SHA256SUMS
```

A impressão digital da chave é `1D23 5289 87BD 2350 2219  0FCB FD96 8482 F064 D45D`.

| Pacote | Conteúdo |
|---|---|
| `devmgr` | janela, atalho do menu, ícone e o comando `devmgr` |
| `devmgr-helper` | serviço que aplica as alterações como root, com autorização do Polkit |

## Pelo instalador `.run`

Um arquivo só, com os dois pacotes. Baixe o `devmgr-0.7.0.run`, o `SHA256SUMS`, o
`SHA256SUMS.asc` e a chave pública. **Confira antes de rodar**, porque o instalador age como root:

```sh
sqv --keyring ./devmgr-release.gpg SHA256SUMS.asc SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
sh devmgr-0.7.0.run
```

Rode como usuário comum: o instalador pede o `sudo` (ou, para quem não é do grupo de
administradores, a senha do root pelo `su`). As dependências vêm do APT; se faltarem na lista, rode
`sudo apt update` antes. Outras opções: `--list`, `--extract PASTA` e `-y` (sem perguntas).

## A partir do código-fonte

```sh
git clone https://github.com/jacsonmc/devmgr-linux.git
cd devmgr-linux
sh packaging/build-deb.sh
sudo apt install ./build/devmgr-helper_0.7.0_all.deb ./build/devmgr_0.7.0_all.deb
```

## Opcionais

Para compilar drivers importados:

```sh
sudo apt install build-essential linux-headers-amd64 bubblewrap
```

Para atualizar firmware de aparelhos, instale o `fwupd`.

## Abrir

No menu: **Sistema → Gerenciador de Dispositivos**. No terminal: `devmgr`.
Para conhecer a janela com hardware fictício, sem alterar nada: `devmgr --demo`.

Se o atalho não aparecer no KDE, rode `kbuildsycoca6`.

## Atualizar

Pelo aplicativo: menu → **Verificar atualizações**. Da versão 0.3.1 para a 0.4.0 a
atualização é manual: baixe os pacotes e instale como acima.

## Remover

Primeiro desfaça as alterações pela página **Histórico e rollback**. Depois:

```sh
sudo apt purge devmgr devmgr-helper
```

O `purge` apaga o histórico em `/var/lib/devmgr`; sem ele não dá mais para desfazer pelo
aplicativo.
