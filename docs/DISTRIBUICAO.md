# Distribuição do devmgr

## Publicar um repositório APT no GitHub Pages

Com isso, quem adicionar o repositório recebe as versões novas pelo próprio `apt upgrade`.

Antes de começar: a chave "devmgr releases" no seu computador (a mesma dos releases) e o `gh`
com a sua conta. Os comandos partem da pasta do projeto.

### 1. Gerar o repositório

```sh
sh packaging/build-deb.sh
sh packaging/make-apt-repo.sh     # pede a senha da chave
```

O resultado fica em `build/apt`: os dois `.deb`, o índice, `InRelease` e a chave pública.

### 2. Criar o ramo `gh-pages` (só na primeira vez)

```sh
git worktree add --orphan -b gh-pages ../devmgr-pages
touch ../devmgr-pages/.nojekyll
```

### 3. Copiar e enviar

```sh
mkdir -p ../devmgr-pages/apt
cp build/apt/* ../devmgr-pages/apt/
git -C ../devmgr-pages add -A
git -C ../devmgr-pages commit -m "Repositório APT"
git -C ../devmgr-pages push -u origin gh-pages
```

Confira antes do envio que `git config user.email` mostra o endereço `noreply` do GitHub.

### 4. Ligar o GitHub Pages (só na primeira vez)

No site: **Settings → Pages → Deploy from a branch → `gh-pages` / `(root)`**. Leva alguns minutos.

### 5. Testar como um usuário

```sh
sudo wget -O /usr/share/keyrings/devmgr-archive-keyring.gpg https://jacsonmc.github.io/devmgr-linux/apt/devmgr-archive-keyring.gpg
```

```sh
gpg --show-keys /usr/share/keyrings/devmgr-archive-keyring.gpg
```

A impressão digital deve ser `1D23 5289 87BD 2350 2219  0FCB FD96 8482 F064 D45D`.

```sh
printf 'Types: deb\nURIs: https://jacsonmc.github.io/devmgr-linux/apt/\nSuites: ./\nSigned-By: /usr/share/keyrings/devmgr-archive-keyring.gpg\n' | sudo tee /etc/apt/sources.list.d/devmgr.sources
```

```sh
sudo apt update && sudo apt install devmgr
```

### A cada versão nova

Repita os passos 1 e 3. O repositório traz só a versão atual; as anteriores continuam nos
[releases](https://github.com/jacsonmc/devmgr-linux/releases).

### Repositórios oficiais (Debian, Ubuntu)

É outro caminho, mais longo: exige o pacote-fonte no padrão Debian (pasta `debian/`), um
mantenedor com e-mail real no lugar do atual `example.org` e, no Debian, um patrocinador
([mentors.debian.net](https://mentors.debian.net)). No Ubuntu, o equivalente mais simples é um PPA
no Launchpad, que também parte do pacote-fonte.

## Flatpak, Snap, AppImage e Docker

O aplicativo tem um serviço que roda como administrador (D-Bus, Polkit, systemd) e lê o APT, o
dpkg e o `/sys` do sistema. Formatos isolados não instalam esse serviço, então **o
`devmgr-helper.deb` continuaria necessário** em qualquer um deles.

| Formato | Viabilidade | O que seria preciso | Recomendação |
|---|---|---|---|
| `.run` | Pronto | `packaging/build-run.sh`: um arquivo com os dois `.deb`, instalados pelo APT | Complemento para baixar e instalar; não atualiza junto com o sistema |
| AppImage | Parcial | Já existe `packaging/build-appimage.sh`, só da interface; usa o Python, o GTK e a libadwaita do sistema | Só se quiser um modo de consulta sem instalar; precisa ser testado |
| Flatpak | Baixa | Mover toda a leitura do sistema para o helper, ou permitir executar comandos fora do isolamento, o que o Flathub restringe | Não compensa |
| Snap | Muito baixa | Confinamento `classic`, com aprovação da loja, e ainda o `.deb` para as regras do Polkit | Não fazer |
| Docker | Não se aplica | Contêiner privilegiado com acesso ao D-Bus, ao APT e à tela do computador, o que anula o isolamento | Usar só para compilar e testar |

A análise é do código e das regras desses formatos; nenhum dos quatro foi construído ou testado
nesta versão.

Para alcançar mais gente, o repositório APT acima é o que mais rende, porque entrega o aplicativo
completo em Debian e derivados.
