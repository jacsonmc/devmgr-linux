[English](en/ARCHITECTURE.md) · **Português**

# Arquitetura e funcionamento

A janela roda como usuário comum. Só o serviço `devmgr-helper` roda como root, sob demanda,
e encerra depois de 120 segundos sem uso.

## Componentes

```mermaid
flowchart LR
    subgraph U["Usuário comum"]
        GUI["Janela GTK4 / libadwaita<br/>gui/devmgr_gui"]
        LE["Leitura: sysfs, lspci, lsusb,<br/>modinfo, python-apt, dkms status"]
        FW["fwupdmgr"]
    end
    subgraph R["root"]
        H["devmgr-helper<br/>helper/"]
        OPS["Operações<br/>core/devmgr_core/ops.py"]
    end
    PK["Polkit"]
    SYS["sysfs, udev, modprobe.d,<br/>APT, DKMS, mokutil"]
    HIST["/var/lib/devmgr<br/>histórico"]

    LE --> GUI
    GUI -->|D-Bus de sistema| H
    H -->|autoriza?| PK
    H --> OPS
    OPS --> SYS
    OPS --> HIST
    HIST -.->|leitura| GUI
    GUI --> FW
```

| Pasta | Responsabilidade |
|---|---|
| `gui/devmgr_gui/` | janela, detecção de hardware, sugestões, compilação de teste |
| `helper/` | serviço D-Bus: recebe o pedido, consulta o Polkit, chama a operação |
| `core/devmgr_core/` | operações privilegiadas, validação de entrada, catálogo de pacotes, licenças |
| `data/` | regras do Polkit, D-Bus e systemd, atalho, gancho do initramfs, chaves de fabricantes |
| `packaging/` | geração dos `.deb` e do AppImage (opcional) |
| `tests/` | testes sem privilégios |

## Uma alteração, do clique ao histórico

```mermaid
sequenceDiagram
    actor P as Pessoa
    participant G as Janela
    participant H as Helper (root)
    participant K as Polkit
    participant S as Sistema
    P->>G: escolhe e confirma
    G->>H: chamada D-Bus
    H->>K: CheckAuthorization
    K->>P: pede a senha
    P->>K: senha
    K-->>H: autorizado
    H->>S: valida a entrada e aplica
    S-->>G: progresso linha a linha
    H->>S: grava no histórico como desfazer
    H-->>G: resultado
```

As leituras dos registros (`FirmwareErrors` e `KernelEvents`, mais `DiskHealth`) são as únicas operações do
helper que não pedem senha.

## Troca de driver

```mermaid
flowchart TD
    A["Pedido de troca"] --> B{"Há disco em uso<br/>no dispositivo?"}
    B -- sim --> X["Recusa"]
    B -- não --> C{"Placa de vídeo PCI<br/>com driver ativo?"}
    C -- sim --> D["Grava a escolha em modprobe.d,<br/>atualiza o initramfs.<br/>Vale ao reiniciar"]
    C -- não --> E["modprobe, unbind do atual,<br/>bind do novo"]
    E --> F{"O novo aceitou?"}
    F -- não --> G["Volta ao driver anterior"]
    F -- sim --> I["PCI: regra udev e modules-load<br/>USB: vale até reconectar"]
```

## Instalação de pacotes

```mermaid
flowchart TD
    A["Janela simula no APT<br/>e mostra a lista"] --> B["Pessoa confirma e autentica"]
    B --> C["Helper simula de novo"]
    C --> D{"Lista igual à confirmada?"}
    D -- não --> X["Cancela"]
    D -- sim --> E["apt-get install"]
    E --> F{"Falhou?"}
    F -- sim --> G["Restaura as versões anteriores"]
    F -- não --> H["Registra no histórico"]
```

## Importação de código-fonte

```mermaid
flowchart TD
    A["Endereço do repositório"] --> B["Usuário: lista ramos e tags,<br/>fixa o commit e baixa"]
    B --> C["Revisão: dkms.conf, scripts,<br/>links simbólicos, licença"]
    C --> D["Compilação de teste com bubblewrap:<br/>sem rede, sem pasta pessoal"]
    D --> E["Autorização do Polkit"]
    E --> F["Helper baixa o mesmo commit"]
    F --> G["dkms add, build sem rede, install"]
    G --> H["Registra no histórico"]
```

## Atualização do aplicativo

```mermaid
flowchart TD
    A["Janela consulta a última versão no GitHub"] --> B{"É mais nova?"}
    B -- não --> X["Nada a fazer"]
    B -- sim --> C["Pessoa confirma e autentica"]
    C --> D["Helper baixa os .deb e o SHA256SUMS<br/>deste repositório, só por https"]
    D --> E{"Soma, pacote e versão conferem?"}
    E -- não --> Y["Recusa"]
    E -- sim --> F["apt-get install --no-remove"]
    F --> G["Helper encerra; a janela oferece reiniciar"]
```

## Assinatura e recuperação

`packaging/sign-release.sh` assina o `SHA256SUMS`; o helper confere com `sqv` ou `gpgv` usando a
chave pública instalada em `/usr/share/devmgr/release/`. Sem chave no pacote, vale só o SHA-256.
`devmgr-recover` usa o mesmo histórico do serviço, sem D-Bus nem interface gráfica.

## Diagnóstico

```mermaid
flowchart TD
    A["journalctl: kernel e serviços de hardware<br/>inicialização atual e anterior"] --> B["diagnose.py: regras fixas,<br/>sem dados pessoais"]
    B --> C["Janela liga cada erro a um dispositivo"]
    C --> D["Oferece reiniciar driver, ajustar parâmetro,<br/>backports ou outro driver"]
    D --> E["Confirmação e Polkit"]
```

## Idiomas

O português é o texto de origem. `gui/devmgr_gui/i18n.py` traduz apenas na hora de exibir,
usando `translations.json` (`"texto em português": ["English", "Español"]`, com `{}` nos
valores variáveis). O helper continua gravando o histórico em português; a janela traduz.

## Medidas de segurança

- Toda entrada recebida pelo helper é validada (`validate.py`) e os comandos rodam sem shell.
- O `dkms.conf` é lido como texto na revisão, sem ser executado pelo helper antes do DKMS.
- Na importação de código, só são aceitos endereços `https` do GitHub, GitLab e Codeberg.
- Repositórios de fabricantes entram com prioridade 50: não atualizam nada sozinhos.
- A atualização não aceita endereço vindo da janela: o repositório é fixo no código.
- Vídeo, hubs USB, partes básicas da placa-mãe e discos em uso não podem ser desativados.

Limite importante: o código importado é compilado e carregado com poderes de root. O isolamento
da compilação de teste não torna confiável um driver de origem desconhecida.
