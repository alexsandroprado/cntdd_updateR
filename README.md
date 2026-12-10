# cntdd updateR

Instala e atualiza, com um clique, o ambiente R usado no [contabiliDados](https://www.contabilidados.com.br) (UFERSA): R, RStudio, Rtools, Quarto, Pandoc, TinyTeX e os pacotes `tidyverse`, `contabilidados` e `quarto`. Cada comando executado, as versões antes e depois e a saída completa dos programas ficam visíveis na janela.

![Janela ao final de uma atualização](docs/janela-concluida.png)

*Prévia da janela ao final de uma atualização (execução simulada).*

## O que o aplicativo faz

| Etapa | Origem | O que acontece |
|---|---|---|
| R, RStudio, Rtools, Quarto e Pandoc | winget | Instala o que falta e atualiza o que já existe |
| TinyTeX | `quarto install tinytex` | Instala a distribuição LaTeX usada para gerar PDF e a adiciona ao PATH |
| Pacotes do R anterior | CRAN | Quando o R muda de versão, reinstala os pacotes que você tinha na versão anterior, depois de mostrar a lista e pedir confirmação |
| Pacotes do CRAN | `update.packages()` | Atualiza todos os pacotes instalados |
| tidyverse, contabilidados e quarto | `install.packages()` | Instala ou atualiza os pacotes (e remove o antigo `cntdd`, se existir) |
| Verificação do ambiente | testes locais | Carrega os pacotes, compila um código C com o Rtools, testa o Pandoc, gera um documento com o Quarto e confere o TinyTeX |

Antes de começar, o aplicativo avisa se o RStudio ou outra sessão do R está aberta e oferece reabrir com permissão de administrador, se for o caso. Os pacotes R vêm de `https://cloud.r-project.org`, que direciona para o servidor do CRAN mais próximo.

![Confirmação dos pacotes do R anterior](docs/pacotes-r-anterior.png)

## Como usar

1. Baixe o `cntddupdateR.exe` na página de [Releases](../../releases/latest).
2. Feche o RStudio e outras sessões do R.
3. Dê duplo clique no arquivo e clique em **Sim** no aviso de administrador.
4. Confira a lista de etapas e clique em **Atualizar**.

Passe o mouse sobre a coluna "Origem" para ver o comando exato de cada etapa. O botão **Salvar registro** grava tudo o que foi feito em um arquivo de texto.

### Modo silencioso (laboratórios)

Em um prompt de comando aberto como administrador:

```
cntddupdateR.exe --silencioso --registro="C:\registros\cntdd.txt"
```

Sem `--registro`, o registro vai para `C:\ProgramData\cntdd_updateR\`. Códigos de saída: `0` sucesso, `1` concluído com avisos, `2` com falhas, `3` sem permissão de administrador, `4` winget ausente.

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

## Code signing policy

Política de assinatura de código do projeto. A assinatura gratuita pela SignPath Foundation está em processo de solicitação; até a aprovação, os executáveis são publicados sem assinatura.

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

- **Autores e revisores (committers and reviewers):** [Alexsandro Prado](https://github.com/alexsandroprado)
- **Aprovadores (approvers):** [Alexsandro Prado](https://github.com/alexsandroprado)

Somente executáveis compilados pelo GitHub Actions a partir do código deste repositório são enviados para assinatura, e cada assinatura é aprovada manualmente.

### Privacidade

Este programa não envia informações a outros sistemas em rede, exceto quando o usuário solicita a instalação ou atualização. Nesse caso, ele baixa programas e pacotes por meio do winget (Microsoft e fabricantes de cada programa), do CRAN (`cloud.r-project.org`) e do Quarto (TinyTeX, a partir do GitHub), que seguem as próprias políticas de privacidade. O aplicativo não coleta dados de uso.

## Versão anterior (script .bat)

Os arquivos `cntdd_updateR.bat`, `updateR.ps1` e `index.html` continuam neste repositório porque os links atuais apontam para eles. O script atualiza R, RStudio, Rtools e os pacotes R pelo terminal.

## Licença

[MIT](LICENSE). Projeto contabiliDados, UFERSA.
