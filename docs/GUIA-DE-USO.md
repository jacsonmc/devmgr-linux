[English](en/USER-GUIDE.md) · **Português**

# Guia de uso

As capturas 01 a 09 usam o modo de demonstração (`devmgr --demo`), com hardware fictício.
As capturas 10 a 14 são de uma máquina virtual.

## Janela principal

Categorias à esquerda, um cartão por dispositivo e, em cada cartão, as opções de driver com
licença e versão. A barra inferior mostra a última alteração e permite desfazê-la.

![Dispositivos](../telas/01-dispositivos.png)
![Rede](../telas/02-rede.png)

**Para trocar um driver:** abra o cartão, escolha a opção e a versão, clique em **Aplicar**,
confira o que vai mudar e informe sua senha. Trocas de driver de vídeo valem na próxima
inicialização.

## Sugestões

Problemas e melhorias encontrados. Nada muda sem confirmação.

![Sugestões](../telas/03-sugestoes.png)

## Diagnóstico

Erros de hardware encontrados nos registros. Abra uma linha para ver a explicação, a linha
registrada e as ações possíveis. Toda correção pede confirmação.

Depois de um reparo, a linha informa se o erro voltou, se não se repetiu ou se falta reiniciar.
Quando um ajuste de parâmetro não resolve, aparece **Desfazer o reparo**. Abaixo ficam a saúde
dos discos (requer `smartmontools`) e as temperaturas dos sensores reconhecidos.

![Diagnóstico](../telas/16-diagnostico.png)

## Firmware dos aparelhos

Versões publicadas pelos fabricantes no LVFS, pelo `fwupd`. **Gravar firmware não pode ser
desfeito**, e uma falha no meio pode inutilizar o aparelho.

![Firmware](../telas/04-firmware-dos-aparelhos.png)

## Histórico e rollback

![Histórico](../telas/05-historico.png)

Se duas alterações mexeram na mesma coisa, desfaça primeiro a mais recente. O registro da
chave MOK não pode ser desfeito por aqui.

## Drivers DKMS e repositórios

![DKMS](../telas/06-drivers-dkms.png)
![Repositórios](../telas/07-repositorios.png)

## Importar código-fonte

Aceita GitHub, GitLab e Codeberg. Informe o endereço, escolha o ramo ou a tag, leia os avisos,
faça a compilação de teste e só então instale.

**Um módulo do kernel tem acesso total ao computador. Importe só de autores em quem você confia.**

![Importar](../telas/08-importar-do-github.png)

## Detalhes técnicos

![Detalhes](../telas/09-detalhes-tecnicos.png)

## Em uma máquina virtual

| | |
|---|---|
| Dispositivo retirado com a janela aberta | ![](../telas/10-vm-hardware-removido.png) |
| Sugestão de desbloqueio | ![](../telas/11-vm-sugestao-desbloquear.png) |
| Parâmetros do driver | ![](../telas/12-vm-parametros-do-driver.png) |
| Compilação de teste | ![](../telas/13-vm-github-compilado.png) |
| Firmware | ![](../telas/14-vm-firmware.png) |

## Preferências: idioma e atualizações

![Preferências](../telas/15-preferencias.png)

- **Idioma:** automático, português, inglês ou espanhol. Vale ao reabrir o aplicativo.
- **Verificar ao abrir o aplicativo:** consulta o GitHub por uma versão nova.
- **Verificar agora:** consulta na hora; se houver versão nova, mostra as notas e pergunta
  antes de instalar.

## Recuperação pelo terminal

Se a janela não abrir, use o console (Ctrl+Alt+F3) ou o modo de recuperação do GRUB:

| Comando | O que faz |
|---|---|
| `sudo devmgr-recover list` | mostra o histórico |
| `sudo devmgr-recover undo [ID]` | desfaz uma mudança; sem ID, a última |
| `sudo devmgr-recover safe` | move para `/var/lib/devmgr/recovery` as escolhas de driver, parâmetros e bloqueios |

Depois, reinicie o computador.

## Secure Boot

Drivers compilados precisam ser assinados. Use **Configurar chave MOK**, defina uma senha
temporária (8 a 64 caracteres), reinicie e escolha *Enroll MOK* na tela azul.

## Onde ficam as alterações

| Caminho | Conteúdo |
|---|---|
| `/var/lib/devmgr/history.json` | histórico (últimas 300 entradas) |
| `~/.config/devmgr/settings.json` | idioma e verificação de atualização (do usuário) |
| `/var/lib/devmgr/dkms/` | origem e commit dos drivers importados |
| `/etc/modprobe.d/devmgr-*` | bloqueios, escolhas e parâmetros de módulos |
| `/etc/udev/rules.d/60-devmgr-*` | driver escolhido ou dispositivo desativado |
| `/etc/modules-load.d/devmgr-*` | módulos carregados no boot |
| `/etc/apt/sources.list.d/devmgr-*` | repositórios ativados |
| `/etc/apt/preferences.d/devmgr-*` | prioridades e versões fixadas |
