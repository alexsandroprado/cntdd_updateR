<p align="center">
  <img src="docs/icone.png" width="128" height="128" alt="Ícone do cntdd updateR">
</p>

<h1 align="center">cntdd updateR</h1>

Instala e atualiza, com um clique, o ambiente R usado no [contabiliDados](https://www.contabilidados.com.br) (UFERSA): R, RStudio, Quarto, Pandoc, TinyTeX, os pacotes `tidyverse`, `contabilidados` e `quarto` e, se você quiser, o Rtools. Cada comando executado, as versões antes e depois e a saída completa dos programas ficam visíveis na janela.

![Janela ao final de uma atualização](docs/janela-concluida.png)

*Prévia da janela ao final de uma atualização (execução simulada).*

## O que o aplicativo faz

| Etapa | Origem | O que acontece |
|---|---|---|
| R, RStudio, Quarto e Pandoc | winget | Instala o que falta e atualiza o que já existe |
| Rtools (opcional) | winget | Só entra na atualização se a caixa ao lado do nome estiver marcada. Ele serve para compilar pacotes a partir do código-fonte (do GitHub, por exemplo); os pacotes do CRAN para Windows não precisam dele. A caixa começa marcada se o Rtools já estiver instalado, e a escolha fica salva para as próximas vezes |
| TinyTeX | `quarto install tinytex` | Instala a distribuição LaTeX usada para gerar PDF e a adiciona ao PATH |
| Pacotes do R anterior | CRAN | Quando o R muda de versão, reinstala os pacotes que você tinha na versão anterior, depois de mostrar a lista e pedir confirmação |
| Pacotes do CRAN | `update.packages()` | Atualiza todos os pacotes instalados |
| tidyverse, contabilidados e quarto | `install.packages()` | Instala ou atualiza os pacotes (e remove o antigo `cntdd`, se existir) |
| Verificação do ambiente | testes locais | Carrega os pacotes, compila um código C com o Rtools (se ele estiver marcado ou instalado), testa o Pandoc, gera um documento com o Quarto e confere o TinyTeX |

Antes de começar, o aplicativo avisa se o RStudio ou outra sessão do R está aberta e oferece reabrir com permissão de administrador, se for o caso. Os pacotes R vêm de `https://cloud.r-project.org`, que direciona para o servidor do CRAN mais próximo.

![Confirmação dos pacotes do R anterior](docs/pacotes-r-anterior.png)

## Como usar

1. Baixe o `cntddupdateR.exe` na página de [Releases](../../releases/latest).
2. Antes de abrir, clique com o botão direito no arquivo, escolha **Propriedades**, marque **Desbloquear** e clique em **OK**. Assim o Windows não mostra o aviso de arquivo baixado da internet.
3. Feche o RStudio e outras sessões do R.
4. Dê duplo clique no arquivo e clique em **Sim** no aviso de administrador. Essa autorização só é pedida na primeira vez.
5. Confira a lista de etapas e clique em **Atualizar**.

No primeiro uso, o aplicativo se copia para `C:\Program Files\cntdd updateR`, registra uma tarefa agendada que o abre como administrador e cria o atalho **cntdd updateR** na Área de Trabalho e no Menu Iniciar. Das próximas vezes, use o atalho: a janela abre direto, sem o aviso do administrador (UAC) nem o do SmartScreen. Quando uma versão nova for baixada e aberta, ela atualiza a cópia instalada, pedindo a autorização mais uma vez.

O executável não tem assinatura digital. Se o passo 2 for pulado, o Windows pode mostrar o aviso "O Windows protegeu o computador": clique em **Mais informações** e depois em **Executar assim mesmo**. O código-fonte e a compilação ficam públicos neste repositório, para quem quiser conferir.

Para remover a tarefa, os atalhos e a cópia instalada, execute `cntddupdateR.exe --remover`.

Passe o mouse sobre a coluna "Origem" para ver o comando exato de cada etapa. O botão **Salvar registro** grava tudo o que foi feito em um arquivo de texto.

### Modo silencioso (laboratórios)

Em um prompt de comando aberto como administrador:

```
cntddupdateR.exe --silencioso --registro="C:\registros\cntdd.txt"
```

Sem `--registro`, o registro vai para `C:\ProgramData\cntdd_updateR\`. O Rtools só é incluído se já estiver instalado; use `--rtools` para instalá-lo ou `--sem-rtools` para pulá-lo. Códigos de saída: `0` sucesso, `1` concluído com avisos, `2` com falhas, `3` sem permissão de administrador, `4` winget ausente.

O winget costuma não funcionar na conta de sistema usada por ferramentas de implantação; execute a partir de um usuário administrador. O TinyTeX é instalado no perfil do usuário que executou o aplicativo.

## Como compilar

O executável é gerado automaticamente pelo GitHub Actions (`.github/workflows/compilar.yml`) a cada alteração, e publicado em uma Release quando uma tag `v*` é criada (por exemplo, `v2.0.0`, que deve coincidir com `APP_VERSION` em `app/cntddupdateR.py`).

Para compilar no seu computador (Windows, Python 3.12):

```
cd app
pip install -r requirements.txt
python -m pytest tests
pyinstaller --noconfirm cntddupdateR.spec
```

O executável fica em `app\dist\cntddupdateR.exe`. O script `app\assinar.ps1` assina uma cópia local com um certificado de assinatura de código.

## Privacidade

Este programa não envia informações a outros sistemas em rede, exceto quando o usuário solicita a instalação ou atualização. Nesse caso, ele baixa programas e pacotes por meio do winget (Microsoft e fabricantes de cada programa), do CRAN (`cloud.r-project.org`) e do Quarto (TinyTeX, a partir do GitHub), que seguem as próprias políticas de privacidade. O aplicativo não coleta dados de uso.

## Versão anterior (script .bat)

Os arquivos `cntdd_updateR.bat`, `updateR.ps1` e `index.html` continuam neste repositório porque os links atuais apontam para eles. O script atualiza R, RStudio, Rtools e os pacotes R pelo terminal.

## Licença

[MIT](LICENSE). Projeto contabiliDados, UFERSA.
