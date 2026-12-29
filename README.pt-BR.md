# devmgr: Gerenciador de Dispositivos e Drivers para Debian e derivados

[English](README.md) · **Português**

Aplicativo gráfico que mostra o hardware instalado e deixa escolher o driver de cada
dispositivo: módulos do kernel, pacotes do Debian, repositórios extras ou código-fonte do
GitHub, GitLab e Codeberg. As alterações ficam em um histórico, de onde podem ser desfeitas
(exceto o registro da chave MOK e a gravação de firmware).

![Janela principal (modo de demonstração)](telas/01-dispositivos.png)

> **Estado:** versão 0.7.0, inicial. Os testes de desenvolvimento foram feitos em máquina
> virtual e contêineres. O programa altera drivers como root: tenha backup e use por sua
> conta e risco.

## Documentação

| Documento | Conteúdo |
|---|---|
| [Instalação](docs/INSTALACAO.md) | requisitos, pacotes prontos, compilação e remoção |
| [Guia de uso](docs/GUIA-DE-USO.md) | cada tela do programa, com capturas |
| [Arquitetura](docs/ARQUITETURA.md) | diagramas de funcionamento e segurança |
| [Referências](docs/REFERENCIAS.md) | base do projeto, componentes e créditos |
| [Documentation in English](docs/en/) | the same guides in English |
| [Pacotes para baixar](https://github.com/jacsonmc/devmgr-linux/releases/latest) | pacotes `.deb`, instalador `.run` e somas SHA-256 |

## Instalar

```sh
sudo apt install ./build/devmgr-helper_0.7.0_all.deb ./build/devmgr_0.7.0_all.deb
```

Abra **Gerenciador de Dispositivos** no menu, ou rode `devmgr`. Para conhecer a janela
com um hardware fictício, sem alterar nada, rode `devmgr --demo`.

Para compilar drivers, instale também `build-essential`, `linux-headers-amd64` e
`bubblewrap`. Para remover tudo: desfaça as alterações pelo histórico e rode
`sudo apt purge devmgr devmgr-helper`.

## Diagnóstico e reparo

A página **Diagnóstico** lê os registros do kernel e dos serviços de hardware desta
inicialização e da anterior e agrupa por dispositivo os erros reconhecidos: travamento de vídeo,
falha de firmware, rede e Bluetooth sem resposta, áudio, suspensão, leitura e gravação de disco,
USB, falhas do kernel, superaquecimento, erros de hardware e de PCIe/ACPI. Conforme o caso,
oferece reiniciar o driver, aplicar um parâmetro conhecido, ativar o backports, trocar de driver
ou instalar uma ferramenta. As regras são fixas; defeito físico não se conserta por software.

O serviço root lê os registros sem pedir senha: só saem as linhas que casam com uma regra, sem
endereços de rede, números de série nem caminhos pessoais.

Depois de um reparo, a página mostra se o erro voltou e oferece desfazer a mudança que não
resolveu. Mostra também a saúde dos discos (SMART e NVMe, com `smartmontools`) e as
temperaturas.

## Se algo der errado

Se a janela não abrir (tela preta após trocar um driver), tecle Ctrl+Alt+F3, ou use o modo de
recuperação do GRUB, e rode:

```sh
sudo devmgr-recover undo     # desfaz a última mudança (também: list, safe)
```

`safe` retira todas as escolhas de driver feitas pelo aplicativo e guarda uma cópia dos arquivos.

## Importação do GitHub

Além da compilação de teste, o aplicativo lê a documentação do repositório (pacotes citados em
`apt install`, instruções de instalação, `BUILD_DEPENDS`), oferece instalar o que falta, explica
falhas de compilação e pode testar outros ramos e tags até um compilar. Scripts do repositório
nunca são executados para você. Uma instalação que falha não deixa restos, e uma que dá certo
pode ser desfeita pelo histórico. Se o módulo estiver em uma subpasta, escolha-a em
**Pasta do módulo**.

## Debian e derivados

A distribuição é detectada por `/etc/os-release`. Nas derivadas (Ubuntu, Mint e outras) o
aplicativo não altera componentes do sistema nem repositórios de fabricantes. Testado em
máquinas virtuais com Debian 13 e Ubuntu 26.04 (sistema instalado) e com Linux Mint 27,
Zorin OS 18.2 e Deepin 25 (sessão *live*; o sistema instalado, imutável no Deepin, não foi
testado). Nenhum teste usou hardware real. Nas derivadas do Ubuntu, os drivers proprietários são
os que o `ubuntu-drivers` indica; a placa NVIDIA dos testes é simulada e o driver não foi
instalado. Os roteiros estão em [tests/vm](tests/vm); sobre repositório APT e outros formatos, veja
[docs/DISTRIBUICAO.md](docs/DISTRIBUICAO.md).
A ISO *live* do Deepin 25.3 traz no `/etc/hosts` uma linha que desvia `github.com` para um
endereço interno; com ela, a atualização e a importação do GitHub não funcionam.
Exige libadwaita 1.5 ou mais nova.

## Relatórios

**Exportar relatório** salva sistema, dispositivos, drivers, licenças, erros dos registros,
sugestões, DKMS, repositórios e histórico em HTML, Markdown, texto ou JSON.

## Idiomas

A interface está em **português**, **inglês** e **espanhol**. Em **Preferências**, no menu,
escolha o idioma ou deixe em **Automático** para seguir o do sistema (outros idiomas caem no
inglês). A troca vale quando o aplicativo abre de novo. As traduções ficam em um único
arquivo, [`translations.json`](gui/devmgr_gui/translations.json).

## Atualizações

Ao abrir, o aplicativo consulta as
[versões publicadas no GitHub](https://github.com/jacsonmc/devmgr-linux/releases) e avisa
quando há uma nova. Em **Preferências** dá para desligar essa consulta; **Verificar
atualizações**, no menu, faz a consulta na hora. Ao confirmar, o serviço root baixa os dois
pacotes deste repositório, confere o SHA-256 e o conteúdo e instala, com a sua senha. Só são
aceitas versões mais novas.

> Os releases são assinados a partir da 0.6.0. Com a 0.6.0 instalada, o aplicativo só aceita
> atualizações assinadas pela chave `1D23 5289 87BD 2350 2219  0FCB FD96 8482 F064 D45D`
> ([chave pública](data/release/devmgr-release.gpg)). A primeira instalação ainda depende de
> confiar neste repositório.

`packaging/make-apt-repo.sh` monta um repositório APT assinado; depois de hospedado, as
atualizações chegam junto com as do sistema.

A atualização pelo aplicativo existe a partir da 0.4.0. Quem tem a 0.3.1 instala a 0.4.0
[à mão](docs/INSTALACAO.md), uma única vez.

## Drivers, licenças e versões

Cada cartão mostra a licença: **Código aberto**, **Proprietário** ou **Misto** (parte
aberta, parte só em binário). Módulos do kernel usam a licença que eles mesmos declaram.
O menu **Versão** lista o que dá para instalar.

| Vídeo | Opção | Licença | De onde vêm as versões |
|---|---|---|---|
| Intel | i915 e xe (kernel) | aberto | kernel estável ou backports |
| Intel | Intel Media e i965 (aceleração de vídeo) | aberto | Debian |
| Intel | as variantes "completo" dos dois | misto | Debian, `non-free` |
| AMD | amdgpu e radeon (kernel) | aberto | kernel estável ou backports |
| AMD | amdgpu-dkms | aberto | repositório da AMD, 6 versões |
| Intel, AMD, nouveau | Mesa (OpenGL e Vulkan) | aberto | estável ou backports |
| NVIDIA | nouveau (kernel) | aberto | kernel estável ou backports |
| NVIDIA | nvidia | proprietário | Debian (550 e 535) e NVIDIA (590, 595, 610) |
| NVIDIA | nvidia-open | misto | NVIDIA (590 a 620) |
| Todos | firmware | proprietário | estável ou backports |

- **AMD não tem driver de vídeo proprietário atual.** A parte fechada é o firmware.
- O amdgpu-dkms é grande: a compilação levou de 16 a 19 minutos nos testes e precisa de uns
  2 GB de memória livre. As versões oferecidas (31.20 a 31.70.1) foram compiladas no kernel
  6.12.122; as anteriores não compilam nele. Se um kernel novo recusar o driver, a versão
  anterior dos pacotes volta sozinha.
- O `nvidia-open-kernel-dkms` 550 do Debian 13 não é oferecido: as duas versões publicadas não
  compilam no kernel 6.12.122. Uma versão corrigida pelo Debian volta a aparecer sozinha.
- **Os drivers do kernel mudam de versão junto com o kernel inteiro.** O kernel anterior
  continua no menu de inicialização.
- **backports e os repositórios da NVIDIA e da AMD** só são ativados com a sua confirmação
  e têm prioridade baixa: não atualizam nada sozinhos. Ao escolher uma série da NVIDIA,
  as atualizações do sistema ficam nela.
- A troca entre i915 e xe só aparece nas placas que os dois módulos dizem atender; em
  várias delas o xe é experimental.

## O que dá para administrar

A lista traz dispositivos PCI e USB, discos, monitores, teclado, touchpad e tela internos,
bateria, TPM, Thunderbolt, SDIO, processador, memória e placa-mãe.

| Parte | O que dá para fazer |
|---|---|
| Driver do kernel | trocar (PCI e USB), mudar de versão, bloquear, ajustar parâmetros |
| Firmware carregado pelo kernel | instalar e escolher a versão, para o que cada módulo declara usar |
| Programas de apoio | instalar e escolher a versão: Bluetooth, som, impressora, scanner, digital, cartão, modem, energia e outros |
| Firmware gravado no aparelho | atualizar ou voltar versão de BIOS, SSD e docks pelo fwupd, quando o fabricante publica no LVFS |
| Dispositivo PCI ou USB | desativar e reativar, em **Detalhes técnicos** |

- Vídeo, discos em uso, hubs USB e partes básicas da placa-mãe não podem ser desativados.
- Gravar firmware em um aparelho **não pode ser desfeito pelo histórico**, e uma falha no
  meio pode inutilizá-lo.
- Impressoras e scanners de rede não aparecem na lista.

## Detecção automática e sugestões

Com a janela aberta, conectar ou retirar um dispositivo atualiza a lista sozinho. No menu,
**Avisar quando o hardware mudar** liga um aviso que funciona com a janela fechada, a
partir do próximo login (vem desligado).

A página **Sugestões** compara o hardware com o sistema. Nada muda sem a sua confirmação, e
cada sugestão pode ser ignorada. Ela procura:

- dispositivo sem driver, ou com o driver bloqueado por este aplicativo
- firmware que o kernel pediu e não achou, e o pacote que o traz
- firmware instalado que não recebe atualização, ou com versão nova no Debian 13
- processador sem microcódigo
- driver DKMS não compilado para o kernel em uso, falta de headers ou de chave MOK
- vídeo sem Mesa, sem aceleração de vídeo Intel, ou preso no modo básico (`nomodeset`)
- aparelho sem o programa de que precisa, e firmware novo publicado pelo fabricante
- driver da NVIDIA disponível para uma placa que usa o nouveau
- reinicialização pendente, Wi-Fi ou Bluetooth desligado, disco USB em porta lenta e SSD
  NVMe com menos pistas PCIe que o máximo

## Como funciona

| Parte | Roda como | Função |
|---|---|---|
| `gui/` | usuário comum | janela GTK4/libadwaita, detecção, revisão e compilação de teste |
| `helper/` e `core/devmgr_core/ops.py` | root, sob demanda | aplica as alterações, com senha pelo Polkit |
| `core/` | ambos | validação, catálogo de pacotes |

- **Troca de driver:** é imediata em PCI e USB. Se o driver novo recusar o dispositivo,
  o anterior volta. Em PCI a escolha vale também após reiniciar; em USB vale até
  reconectar. No vídeo, a troca espera a próxima inicialização.
- **Discos em uso:** o helper recusa trocar ou bloquear o driver de um disco montado.
- **Pacotes:** a janela mostra a lista exata do APT, e o helper recusa se ela mudar.
- **Importação:** o commit fica fixado. A compilação de teste roda sem rede, sem a pasta
  pessoal e sem privilégios. A instalação baixa de novo o mesmo commit, e o DKMS
  compila como root, sem rede. **Leia o código antes: um módulo tem acesso total ao
  computador.** Submódulos do Git não são baixados.
- **Secure Boot:** a janela cria e agenda a chave MOK. O registro termina na tela azul
  do próximo boot, em *Enroll MOK*.

O estado fica em `/var/lib/devmgr`. Os arquivos criados em `/etc` têm `devmgr` no nome.

## Desenvolver

```sh
python3 -m pytest tests
PYTHONPATH=core:gui python3 -m devmgr_gui --demo
sh packaging/build-deb.sh
sh packaging/build-appimage.sh      # opcional; requer o appimagetool
```

## Limites conhecidos

- Drivers de fora do kernel: o catálogo cobre vídeo Intel, AMD e NVIDIA, rede Broadcom e
  Realtek e aparelhos Razer. Outros drivers chegam por repositório ou importação.
- Um repositório sem `dkms.conf` só é aceito se tiver um Makefile de módulo na raiz.
- As sugestões vêm de regras fixas. Elas não medem desempenho, temperatura nem a saúde
  dos discos, e "Nenhuma sugestão" não garante que o hardware esteja perfeito.

## Licença

[GNU LGPL 2.1](LICENSE) (`LGPL-2.1-only`). As chaves públicas em `data/keys/` pertencem
aos fabricantes; veja [Referências](docs/REFERENCIAS.md).
