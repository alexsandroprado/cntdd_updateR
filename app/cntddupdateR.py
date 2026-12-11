# -*- coding: utf-8 -*-
"""
cntdd updateR 2.0

Instala e atualiza o ambiente R usado no contabilidados: R, RStudio, Rtools,
Quarto, Pandoc e TinyTeX (via winget e Quarto), reinstala no R novo os pacotes
da versão anterior, atualiza os pacotes do CRAN, instala os pacotes tidyverse,
contabilidados e quarto e, ao final, testa se o ambiente funciona.

Cada comando executado, as versões antes e depois e a saída completa dos
programas ficam visíveis na janela e podem ser salvas em um arquivo de texto.

Primeiro uso: o aplicativo pede a permissão de administrador uma única vez, se
copia para C:\\Program Files\\cntdd updateR, registra uma tarefa agendada que o
abre já como administrador e cria o atalho "cntdd updateR" na Área de Trabalho
e no Menu Iniciar. Das próximas vezes, o atalho abre a janela sem o aviso do
Windows. Para desfazer: cntddupdateR.exe --remover

O Rtools é opcional: só entra na atualização quando a caixa ao lado do nome
está marcada (ou, no modo silencioso, com --rtools ou se já estiver instalado).

Modo silencioso (laboratórios):
    cntddupdateR.exe --silencioso [--registro="C:\\caminho\\registro.txt"] [--rtools | --sem-rtools]
    Executa todas as etapas sem janela e grava o registro em
    C:\\ProgramData\\cntdd_updateR\\ (ou no caminho indicado).
    Códigos de saída: 0 sucesso, 1 avisos, 2 falhas, 3 sem permissão de
    administrador, 4 winget ausente.

Dependências (para executar ou compilar):
    pip install -r requirements.txt
    pyinstaller --noconfirm cntddupdateR.spec
"""

import os
import re
import sys
import json
import glob
import time
import queue
import base64
import ntpath
import shutil
import ctypes
import platform
import tempfile
import threading
import subprocess
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, filedialog, font as tkfont
from xml.sax.saxutils import escape as xml_escape

import customtkinter as ctk
from PIL import Image


# ---------------------------------------------------------------------------
# Configurações gerais
# ---------------------------------------------------------------------------

APP_NAME = "cntdd updateR"
APP_VERSION = "2.0.3"  # fonte única da versão (o .spec e o workflow leem daqui)
SITE_URL = "https://www.contabilidados.com.br"
# cloud.r-project.org redireciona para o servidor do CRAN mais próximo
CRAN_URL = "https://cloud.r-project.org"
STORE_APP_INSTALLER = "ms-windows-store://pdp/?ProductId=9NBLGGH4NNS1"

EXIT_OK, EXIT_WARN, EXIT_FAIL, EXIT_NO_ADMIN, EXIT_NO_WINGET = 0, 1, 2, 3, 4

WINGET_FLAGS = ["-e", "--accept-source-agreements",
                "--accept-package-agreements", "--silent"]

# Programas que, abertos, impedem a atualização de pacotes e programas
WATCH_PROCS = {
    "rstudio.exe": "RStudio",
    "rsession.exe": "Sessão do R aberta pelo RStudio",
    "rsession-utf8.exe": "Sessão do R aberta pelo RStudio",
    "rgui.exe": "R (Rgui)",
    "rterm.exe": "R no terminal",
    "r.exe": "R no terminal",
    "rscript.exe": "Script do R em execução",
    "positron.exe": "Positron",
    "quarto.exe": "Quarto (pré-visualização)",
}


def r_quote(text):
    """Texto Python como string R entre aspas simples."""
    return "'" + text.replace("\\", "/").replace("'", "\\'") + "'"


# Comandos R executados (exatamente estes textos aparecem no registro)
R_UPDATE_ALL = "update.packages(ask = FALSE, repos = '%s')" % CRAN_URL


def r_install(pkg):
    return "install.packages('%s', repos = '%s')" % (pkg, CRAN_URL)


# Consultas somente leitura, usadas para mostrar o "antes" e o "depois"
R_LIST_OUTDATED = (
    "options(warn = 1); "
    "op <- old.packages(repos = '%s'); "
    "cat('CNTDD_RVER', paste(R.version$major, R.version$minor, sep = '.'), '\\n'); "
    "cat('CNTDD_LIB', .libPaths()[1], '\\n'); "
    "if (is.null(op)) cat('CNTDD_N 0\\n') else { "
    "cat('CNTDD_N', nrow(op), '\\n'); "
    "for (i in seq_len(nrow(op))) "
    "cat('CNTDD_PKG', op[i, 'Package'], op[i, 'Installed'], op[i, 'ReposVer'], '\\n') }"
) % CRAN_URL


def r_info(pkg):
    """Versão instalada, versão no CRAN e dependências que faltam (não altera nada)."""
    return (
        "options(warn = 1); "
        "ap <- available.packages(repos = '@@CRAN@@'); "
        "inst <- rownames(installed.packages()); "
        "cur <- if ('@@PKG@@' %in% inst) as.character(packageVersion('@@PKG@@')) else 'NA'; "
        "cran <- if ('@@PKG@@' %in% rownames(ap)) ap['@@PKG@@', 'Version'] else 'NA'; "
        "deps <- tools::package_dependencies('@@PKG@@', db = ap, "
        "which = c('Depends', 'Imports', 'LinkingTo'), recursive = TRUE)[[1]]; "
        "miss <- setdiff(deps, c(inst, 'R')); "
        "cat('CNTDD_INSTALLED', cur, '\\n'); "
        "cat('CNTDD_CRAN', cran, '\\n'); "
        "cat('CNTDD_MISSING', miss, '\\n')"
    ).replace("@@PKG@@", pkg).replace("@@CRAN@@", CRAN_URL)


def r_after(pkg):
    return ("cat('CNTDD_AFTER', tryCatch(as.character(packageVersion('@@PKG@@')), "
            "error = function(e) 'NA'), '\\n')").replace("@@PKG@@", pkg)


R_REMOVE_CNTDD = (
    "ip <- installed.packages(); w <- ip[ip[, 'Package'] == 'cntdd', , drop = FALSE]; "
    "if (nrow(w)) { for (l in unique(w[, 'LibPath'])) remove.packages('cntdd', lib = l); "
    "cat('CNTDD_REMOVED', w[1, 'Version'], '\\n') } else cat('CNTDD_REMOVED NA\\n')"
)


def r_migrate_scan(cands):
    """Procura, da versão anterior mais recente para a mais antiga, os pacotes
    instalados pelo usuário que não existem no R atual (não altera nada).
    cands: lista de (versão, maior.menor, pasta 'library' do R antigo)."""
    items = ", ".join("c(%s, %s, %s)" % (r_quote(v), r_quote(mm), r_quote(lib))
                      for v, mm, lib in cands)
    return (
        "options(warn = 1); cands <- list(@@CANDS@@); "
        "home <- path.expand('~'); found <- 'NA'; old <- character(0); "
        "for (cv in cands) { "
        "libs <- c(cv[3], file.path(Sys.getenv('LOCALAPPDATA'), 'R', 'win-library', cv[2]), "
        "file.path(home, 'R', 'win-library', cv[2])); "
        "libs <- unique(libs[dir.exists(libs)]); if (!length(libs)) next; "
        "ip <- installed.packages(lib.loc = libs, priority = 'NA'); "
        "if (nrow(ip)) { found <- cv[1]; old <- unique(rownames(ip)); break } }; "
        "have <- rownames(installed.packages()); "
        "todo <- setdiff(old, c(have, 'cntdd')); on <- character(0); off <- character(0); "
        "if (length(todo)) { ap <- available.packages(repos = '@@CRAN@@'); "
        "on <- intersect(todo, rownames(ap)); off <- setdiff(todo, rownames(ap)) }; "
        "cat('CNTDD_FROM', found, '\\n'); cat('CNTDD_OLDN', length(old), '\\n'); "
        "cat('CNTDD_TODO', on, '\\n'); cat('CNTDD_OFF', off, '\\n')"
    ).replace("@@CANDS@@", items).replace("@@CRAN@@", CRAN_URL)


def r_migrate_install(pkgs):
    vec = "c(" + ", ".join(r_quote(p) for p in pkgs) + ")"
    return (
        "options(warn = 1); pk <- @@PK@@; install.packages(pk, repos = '@@CRAN@@'); "
        "cat('CNTDD_STILL', setdiff(pk, rownames(installed.packages())), '\\n')"
    ).replace("@@PK@@", vec).replace("@@CRAN@@", CRAN_URL)


def r_verify(pkgs, build=True):
    """Carrega os pacotes e, se pedido, compila um código C mínimo com o Rtools."""
    vec = "c(" + ", ".join(r_quote(p) for p in pkgs) + ")"
    code = (
        "options(warn = 1); "
        "for (p in @@PK@@) { ok <- tryCatch({ suppressPackageStartupMessages("
        "library(p, character.only = TRUE)); TRUE }, error = function(e) FALSE); "
        "cat('CNTDD_PKGOK', p, ok, '\\n') }"
    ).replace("@@PK@@", vec)
    if not build:
        return code
    return code + "; " + (
        "d <- tempfile('cntdd'); dir.create(d); setwd(d); "
        "writeLines('int cntdd_teste(void) { return 0; }', 'teste.c'); "
        "out <- suppressWarnings(system2(file.path(R.home('bin'), 'R'), "
        "c('CMD', 'SHLIB', 'teste.c'), stdout = TRUE, stderr = TRUE)); "
        "ok <- file.exists(paste0('teste', .Platform$dynlib.ext)); "
        "if (!ok) writeLines(out); cat('CNTDD_BUILD', ok, '\\n')"
    )


QMD_TESTE = """---
title: "Teste do cntdd updateR"
format: html
---

```{r}
1 + 1
```
"""

# Códigos de retorno do winget (documentação oficial da Microsoft)
WG_UPDATE_NOT_APPLICABLE = 0x8A15002B
WG_NO_APPS_FOUND = 0x8A150014
WG_ALREADY_INSTALLED = (0x8A150061, 0x8A15010D)
WG_REBOOT_TO_FINISH = (0x8A150109, 0x8A15010B)
WINGET_CODES = {
    0x8A150008: "falha no download do instalador",
    0x8A150010: "nenhum instalador compatível com este computador",
    0x8A150011: "o arquivo baixado não confere com o esperado (hash)",
    0x8A150014: "pacote não encontrado",
    0x8A15002B: "nenhuma atualização disponível",
    0x8A150061: "o pacote já está instalado",
    0x8A150101: "o programa está aberto; feche-o e tente de novo",
    0x8A150102: "outra instalação está em andamento; tente mais tarde",
    0x8A150103: "há arquivos em uso; feche o programa e tente de novo",
    0x8A150104: "falta uma dependência no sistema",
    0x8A150105: "sem espaço em disco",
    0x8A150106: "memória insuficiente; feche outros programas",
    0x8A150107: "sem conexão com a internet",
    0x8A150108: "o instalador encontrou um erro",
    0x8A150109: "reinicie o computador para concluir a instalação",
    0x8A15010A: "reinicie o computador e tente de novo",
    0x8A15010B: "o computador será reiniciado para concluir a instalação",
    0x8A15010C: "instalação cancelada",
    0x8A15010D: "outra versão já está instalada",
    0x8A15010E: "uma versão mais nova já está instalada",
    0x8A15010F: "bloqueado por política da organização",
    0x8A150110: "falha ao instalar dependências do pacote",
    0x8A150111: "o programa está em uso por outro aplicativo",
}

# Etapas, na ordem em que são executadas
#   kind: winget, tinytex, migrate, cran_update, rpkg ou verify
STEPS = [
    {"kind": "winget", "item": "R", "pkg": "RProject.R",
     "nota": "Linguagem R. Versões novas são instaladas ao lado das antigas."},
    {"kind": "winget", "item": "RStudio", "pkg": "Posit.RStudio",
     "nota": "Ambiente de desenvolvimento para o R."},
    {"kind": "winget", "item": "Rtools", "pkg": "RProject.Rtools", "optional": "rtools",
     "nota": "Opcional. Ferramentas para compilar pacotes R a partir do código-fonte (por exemplo, "
             "pacotes do GitHub). Os pacotes do CRAN para Windows já vêm compilados e não precisam "
             "dele. Marque a caixa ao lado do nome para instalar ou atualizar o Rtools."},
    {"kind": "winget", "item": "Quarto", "pkg": "Posit.Quarto",
     "nota": "Sistema de publicação da Posit para documentos, artigos, livros e sites."},
    {"kind": "winget", "item": "Pandoc", "pkg": "JohnMacFarlane.Pandoc",
     "nota": "Conversor de documentos usado pelo R Markdown e pelo Quarto."},
    {"kind": "tinytex", "item": "TinyTeX", "origem": "Quarto: install tinytex",
     "nota": "Distribuição LaTeX leve, usada para gerar PDF no Quarto e no R Markdown. "
             "Fica na pasta do usuário (%APPDATA%\\TinyTeX) e é adicionada ao PATH.",
     "comandos": ["quarto list tools   (consulta, não altera nada)",
                  "quarto install tinytex --no-prompt --update-path   (se ainda não estiver instalado)",
                  "quarto update tinytex --no-prompt   (se houver versão mais nova)"]},
    {"kind": "migrate", "item": "Pacotes do R anterior", "origem": "CRAN: install.packages()",
     "nota": "Cada versão do R tem sua própria pasta de pacotes, e a versão nova começa vazia. "
             "Esta etapa encontra os pacotes da versão anterior que faltam na atual, mostra a "
             "lista e, com a sua confirmação, reinstala-os a partir do CRAN.",
     "comandos": ['Rscript -e "installed.packages(<pastas do R anterior>)"   (consulta, não altera nada)',
                  'Rscript -e "install.packages(<pacotes que faltam>, repos = \'%s\')"   '
                  '(após sua confirmação)' % CRAN_URL]},
    {"kind": "cran_update", "item": "Pacotes do CRAN", "origem": "CRAN: update.packages()",
     "comandos": ['Rscript -e "old.packages(...)"   (consulta, não altera nada)',
                  'Rscript -e "%s"' % R_UPDATE_ALL],
     "nota": "Atualiza todos os pacotes R instalados que tenham versão mais nova no CRAN."},
    {"kind": "rpkg", "item": "Pacote tidyverse", "rpkg": "tidyverse",
     "nota": "Coleção de pacotes para ciência de dados (dplyr, ggplot2, tidyr, readr, purrr e outros). "
             "Em um R recém-instalado, pode baixar dezenas de dependências."},
    {"kind": "rpkg", "item": "Pacote contabilidados", "rpkg": "contabilidados", "remove_old": "cntdd",
     "nota": "Instala ou atualiza o pacote contabilidados e as dependências que faltarem. "
             "Antes, remove o pacote antigo cntdd (versão do GitHub), se estiver instalado."},
    {"kind": "rpkg", "item": "Pacote quarto", "rpkg": "quarto",
     "nota": "Pacote R que renderiza documentos Quarto a partir do R (usa o Quarto instalado acima)."},
    {"kind": "verify", "item": "Verificação do ambiente", "origem": "Testes, sem instalar nada",
     "nota": "Testa se o ambiente funciona de fato. Não instala nem altera nada.",
     "comandos": ['Rscript -e "library(tidyverse); library(contabilidados); library(quarto)"',
                  "R CMD SHLIB teste.c   (compila um código C mínimo com o Rtools, se ele estiver marcado)",
                  "pandoc --version",
                  "quarto render teste.qmd   (documento HTML com um bloco de código R)",
                  "quarto list tools   (confere se o TinyTeX está instalado)"]},
]
for _s in STEPS:
    if _s["kind"] == "winget":
        _flags = " ".join(WINGET_FLAGS)
        _s["origem"] = "winget: %s" % _s["pkg"]
        _s["comandos"] = [
            "winget list --id %s -e   (consulta, não altera nada)" % _s["pkg"],
            "winget upgrade --id %s %s   (se já estiver instalado)" % (_s["pkg"], _flags),
            "winget install --id %s %s   (se ainda não estiver instalado)" % (_s["pkg"], _flags),
        ]
    elif _s["kind"] == "rpkg":
        _s["origem"] = "CRAN: install.packages()"
        _s["comandos"] = ['Rscript -e "available.packages(...)"   (consulta, não altera nada)']
        if _s.get("remove_old"):
            _s["comandos"].append('Rscript -e "remove.packages(\'%s\')"   (só se o pacote antigo '
                                  'estiver instalado)' % _s["remove_old"])
        _s["comandos"].append('Rscript -e "%s"' % r_install(_s["rpkg"]))
R_PACKAGES = [s["rpkg"] for s in STEPS if s["kind"] == "rpkg"]

# Paleta
PAPEL = "#FFFFFF"
GRAFITE = "#3E3E43"
TEXTO = "#2B2B2F"
APAGADO = "#7A7A82"
REGUA = "#E4E4E8"
LARANJA = "#F57224"
LARANJA_HOVER = "#DD5F14"
LARANJA_TEXTO = "#C4541A"
FAIXA_ATIVA = "#FFF3EA"
VERDE = "#1E8A4C"
AMBAR = "#A66A10"
VERMELHO = "#C2362B"

LOG_FUNDO = "#2A2A2E"
LOG_CORES = {
    "time": "#77777F",
    "cmd": "#FFA36B",
    "info": "#ECECEF",
    "head": "#FFFFFF",
    "out": "#A3A3AC",
    "ok": "#62D394",
    "warn": "#F2C14E",
    "err": "#FF7F73",
    "plan": "#D6D6DB",
    "muted": "#8E8E97",
}

STATE_STYLE = {
    "pending": (APAGADO, None),
    "running": (LARANJA_TEXTO, None),
    "ok": (VERDE, "\u2713"),
    "same": (VERDE, "\u2713"),
    "warn": (AMBAR, "!"),
    "error": (VERMELHO, "\u2715"),
    "skipped": (APAGADO, "\u2013"),
    "off": (APAGADO, "\u2013"),
}

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
SPINNER_RE = re.compile(r"^[\s\-\\|/]*$")
PKG_DONE_RE = re.compile(
    r"[\u2018'\"]([A-Za-z0-9.]+)[\u2019'\"]\s+(?:successfully unpacked|desempacotado)"
    r"|\*\s+DONE\s+\(([A-Za-z0-9.]+)\)")


# ---------------------------------------------------------------------------
# Funções auxiliares
# ---------------------------------------------------------------------------

def resource_path(name):
    """Localiza arquivos de apoio tanto no .py quanto no .exe (onefile/onedir)."""
    bases = []
    if getattr(sys, "_MEIPASS", None):
        bases.append(sys._MEIPASS)
    if getattr(sys, "frozen", False):
        bases.append(os.path.dirname(sys.executable))
    bases.append(os.path.dirname(os.path.abspath(__file__)))
    bases.append(os.getcwd())
    for base in bases:
        path = os.path.join(base, name)
        if os.path.exists(path):
            return path
    return None


def open_url(url):
    try:
        os.startfile(url)  # Windows
    except AttributeError:
        import webbrowser
        webbrowser.open(url)


def lower_first(text):
    return text[:1].lower() + text[1:]


def plural(n, singular, plural_form):
    return "%d %s" % (n, singular if n == 1 else plural_form)


def vkey(version):
    return tuple(int(x) for x in re.findall(r"\d+", version or ""))


def winget_meaning(rc):
    return WINGET_CODES.get(rc, "erro não identificado")


def clean_line(raw):
    """Remove animações de progresso e códigos de controle da saída dos programas."""
    text = ANSI_RE.sub("", raw)
    last = ""
    for seg in reversed(text.split("\r")):
        if seg.strip():
            last = seg
            break
    last = last.rstrip()
    if not last.strip() or SPINNER_RE.match(last):
        return None
    if any(ch in last for ch in "\u2588\u2592\u2591\u2593"):
        return None
    if re.fullmatch(r"\s*[=|]+\s*", last):
        return None
    return last


def decode(raw_bytes):
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return raw_bytes.decode("cp1252", errors="replace")


def parse_winget_list(output, pkg_id):
    """Extrai versão instalada e disponível da tabela do 'winget list'."""
    installed, available = [], None
    for raw in output.splitlines():
        line = raw.split("\r")[-1]
        toks = line.split()
        idx = next((i for i, t in enumerate(toks) if t.lower() == pkg_id.lower()), None)
        if idx is None:
            continue
        rest = toks[idx + 1:]
        if rest and rest[0] in ("<", ">") and len(rest) > 1:
            rest = [rest[0] + " " + rest[1]] + rest[2:]
        if not rest:
            continue
        installed.append(rest[0])
        if len(rest) >= 2 and re.match(r"^\d", rest[1]):
            if available is None or vkey(rest[1]) > vkey(available):
                available = rest[1]
    current = max(installed, key=vkey) if installed else None
    return current, available


def parse_quarto_tools(output):
    """Lê a linha do TinyTeX em 'quarto list tools': (situação, instalada, mais recente)."""
    for line in output.splitlines():
        toks = line.split()
        if toks and toks[0].lower() == "tinytex":
            vers = [t for t in toks[1:] if re.match(r"^v?\d", t) or t == "---"]
            status = " ".join(t for t in toks[1:] if t not in vers)
            installed = vers[0] if vers and vers[0] != "---" else None
            latest = vers[1] if len(vers) > 1 and vers[1] != "---" else None
            return status, installed, latest
    return None, None, None


def markers(output):
    found = {}
    for line in output.splitlines():
        if line.startswith("CNTDD_"):
            parts = line.split()
            found.setdefault(parts[0], []).append(parts[1:])
    return found


def marker_value(m, key, default="NA"):
    vals = (m.get(key) or [[default]])[0]
    return vals[0] if vals else default


def is_admin():
    if sys.platform != "win32":
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return True


def relaunch_as_admin():
    """Reabre o aplicativo pedindo permissão de administrador (UAC)."""
    params = [a for a in sys.argv[1:] if a.lower() != RUN_ARG]
    if not any(a.lower().startswith(USER_ARG) for a in params):
        params.append(USER_ARG + (current_user_sid() or ""))  # quem clicou, para o atalho sem aviso
    return relaunch_elevated(params)


def relaunch_elevated(params):
    """Abre o executável como administrador com os parâmetros indicados."""
    if getattr(sys, "frozen", False):
        exe, args = sys.executable, list(params)
    else:
        exe, args = sys.executable, [os.path.abspath(sys.argv[0])] + list(params)
    try:
        return ctypes.windll.shell32.ShellExecuteW(
            None, "runas", exe, subprocess.list2cmdline(args), None, 1) > 32
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Atalho sem aviso do Windows (mesmo esquema do Atualizar Apps)
# ---------------------------------------------------------------------------
# No primeiro uso, o aplicativo pede a permissão de administrador uma vez, se
# copia para "Arquivos de Programas" (pasta que só administradores alteram, para
# que nenhum outro programa troque o executável que a tarefa abre), registra uma
# tarefa agendada que o abre já como administrador e cria o atalho na Área de
# Trabalho e no Menu Iniciar. O atalho aponta para a cópia instalada, que não
# tem a marca de "baixado da internet": por isso não há aviso do SmartScreen
# nem do UAC nas próximas vezes.

TASK_NAME = "cntdd updateR"
SHORTCUT_NAME = "cntdd updateR"
INSTALL_ARG, RUN_ARG, REMOVE_ARG, USER_ARG = "--instalar", "--executar", "--remover", "--usuario="
STARTUP_NOTES = []  # mensagens da instalação, exibidas no registro da janela


def install_dir():
    base = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
    return os.path.join(base, APP_NAME)


def installed_exe():
    return os.path.join(install_dir(), "cntddupdateR.exe")


def installed_version():
    try:
        with open(os.path.join(install_dir(), "versao.txt"), encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def needs_install(installed, current):
    """Instala quando não há cópia instalada ou quando ela é de uma versão anterior."""
    return not installed or vkey(installed) < vkey(current)


def is_installed_copy():
    return os.path.normcase(os.path.abspath(sys.executable)) == os.path.normcase(installed_exe())


def run_quiet(cmd, timeout=90):
    """Executa um comando sem janela; devolve (código de saída, saída)."""
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
        return p.returncode, decode(p.stdout) + decode(p.stderr)
    except Exception as exc:
        return -1, str(exc)


def run_powershell(script):
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return run_quiet(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                      "-EncodedCommand", encoded])


def ps_quote(text):
    return "'" + text.replace("'", "''") + "'"


def task_exists():
    return run_quiet(["schtasks.exe", "/query", "/tn", TASK_NAME])[0] == 0


def current_user_sid():
    rc, out = run_quiet(["whoami.exe", "/user", "/fo", "csv", "/nh"])
    m = re.search(r'"(S-1-[0-9-]+)"', out) if rc == 0 else None
    return m.group(1) if m else None


def task_xml(exe, sid):
    """Tarefa sob demanda que abre o aplicativo com privilégios elevados na sessão do usuário."""
    e = xml_escape
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\r\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\r\n'
        '  <RegistrationInfo>\r\n'
        '    <Description>Abre o %s como administrador, sem o aviso do UAC. '
        'Disparada pelo atalho "%s".</Description>\r\n'
        '  </RegistrationInfo>\r\n'
        '  <Principals>\r\n'
        '    <Principal id="Author">\r\n'
        '      <UserId>%s</UserId>\r\n'
        '      <LogonType>InteractiveToken</LogonType>\r\n'
        '      <RunLevel>HighestAvailable</RunLevel>\r\n'
        '    </Principal>\r\n'
        '  </Principals>\r\n'
        '  <Settings>\r\n'
        '    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\r\n'
        '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\r\n'
        '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\r\n'
        '    <AllowHardTerminate>true</AllowHardTerminate>\r\n'
        '    <StartWhenAvailable>false</StartWhenAvailable>\r\n'
        '    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\r\n'
        '    <AllowStartOnDemand>true</AllowStartOnDemand>\r\n'
        '    <Enabled>true</Enabled>\r\n'
        '    <Hidden>false</Hidden>\r\n'
        '    <RunOnlyIfIdle>false</RunOnlyIfIdle>\r\n'
        '    <WakeToRun>false</WakeToRun>\r\n'
        '    <ExecutionTimeLimit>PT6H</ExecutionTimeLimit>\r\n'
        '    <Priority>5</Priority>\r\n'
        '  </Settings>\r\n'
        '  <Actions Context="Author">\r\n'
        '    <Exec>\r\n'
        '      <Command>%s</Command>\r\n'
        '      <Arguments>%s</Arguments>\r\n'
        '      <WorkingDirectory>%s</WorkingDirectory>\r\n'
        '    </Exec>\r\n'
        '  </Actions>\r\n'
        '</Task>\r\n'
    ) % (e(APP_NAME), e(SHORTCUT_NAME), e(sid), e(exe), RUN_ARG, e(ntpath.dirname(exe)))


def shortcut_script(exe, remove=False):
    """Script do PowerShell que cria (ou apaga) os atalhos na Área de Trabalho e no Menu Iniciar."""
    lines = ["$ErrorActionPreference = 'Stop'",
             "$sh = New-Object -ComObject WScript.Shell",
             "foreach ($pasta in @([Environment]::GetFolderPath('Desktop'), "
             "[Environment]::GetFolderPath('Programs'))) {",
             "  $arq = Join-Path $pasta %s" % ps_quote(SHORTCUT_NAME + ".lnk")]
    if remove:
        lines.append("  if (Test-Path -LiteralPath $arq) { Remove-Item -LiteralPath $arq -Force }")
    else:
        lines += ["  $lnk = $sh.CreateShortcut($arq)",
                  "  $lnk.TargetPath = %s" % ps_quote(exe),
                  "  $lnk.WorkingDirectory = %s" % ps_quote(ntpath.dirname(exe)),
                  "  $lnk.IconLocation = %s" % ps_quote(exe + ",0"),
                  "  $lnk.Description = %s" % ps_quote("Instala e atualiza o ambiente R do contabiliDados"),
                  "  $lnk.Save()"]
    lines.append("}")
    return "\n".join(lines)


def install_app():
    """Copia o aplicativo, registra a tarefa elevada e cria os atalhos (exige administrador)."""
    folder, destino = install_dir(), installed_exe()
    os.makedirs(folder, exist_ok=True)
    if not is_installed_copy():
        try:
            shutil.copyfile(sys.executable, destino)
        except OSError:
            raise RuntimeError("não foi possível copiar o aplicativo para %s. Feche a outra janela "
                               "do cntdd updateR que estiver aberta e tente de novo." % folder)
    try:
        os.remove(destino + ":Zone.Identifier")  # marca de "arquivo baixado da internet"
    except OSError:
        pass
    with open(os.path.join(folder, "versao.txt"), "w", encoding="utf-8") as fh:
        fh.write(APP_VERSION)

    sid = current_user_sid()
    if not sid:
        raise RuntimeError("não foi possível identificar o usuário do Windows.")
    # o XML fica na pasta do programa, que só administradores alteram, até a tarefa ser criada
    xml_path = os.path.join(folder, "tarefa.xml")
    with open(xml_path, "w", encoding="utf-16", newline="") as fh:
        fh.write(task_xml(destino, sid))
    try:
        rc, out = run_quiet(["schtasks.exe", "/create", "/tn", TASK_NAME, "/xml", xml_path, "/f"])
    finally:
        try:
            os.remove(xml_path)
        except OSError:
            pass
    if rc != 0:
        raise RuntimeError("não foi possível criar a tarefa agendada (código %s). %s" % (rc, out.strip()))

    notes = [("Instalado em %s. A tarefa agendada \"%s\" abre o aplicativo como administrador."
              % (folder, TASK_NAME), "ok")]
    rc, out = run_powershell(shortcut_script(destino))
    if rc == 0:
        notes.append(("Atalho \"%s\" criado na Área de Trabalho e no Menu Iniciar. Das próximas vezes, "
                      "use o atalho: a janela abre sem o aviso do Windows." % SHORTCUT_NAME, "ok"))
    else:
        notes.append(("A tarefa foi criada, mas não foi possível criar o atalho: %s" % out.strip(), "warn"))
    return notes


def uninstall_app():
    """Remove a tarefa, os atalhos e, se possível, a cópia instalada (exige administrador)."""
    run_quiet(["schtasks.exe", "/delete", "/tn", TASK_NAME, "/f"])
    run_powershell(shortcut_script(installed_exe(), remove=True))
    left = []
    for name in ("cntddupdateR.exe", "versao.txt"):
        path = os.path.join(install_dir(), name)
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            left.append(path)
    try:
        os.rmdir(install_dir())
    except OSError:
        pass
    return left


def route_start(args):
    """Decide o que fazer ao abrir o aplicativo sem o modo silencioso.

    Devolve True para abrir a janela neste processo, ou False quando outro
    processo (a tarefa agendada ou a cópia elevada) vai abri-la."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return True
    lowered = [a.lower() for a in args]
    if RUN_ARG in lowered:  # aberto pela tarefa agendada
        return True
    if REMOVE_ARG in lowered:
        if not is_admin():
            relaunch_elevated([REMOVE_ARG])
            return False
        left = uninstall_app()
        msg = "A tarefa agendada e os atalhos do %s foram removidos." % APP_NAME
        if left:
            msg += ("\n\nNão foi possível apagar a cópia instalada. Feche o aplicativo e apague a pasta:\n%s"
                    % install_dir())
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(APP_NAME, msg, parent=root)
        root.destroy()
        return False

    if not is_admin():
        installed = installed_version()
        if (not needs_install(installed, APP_VERSION) and os.path.isfile(installed_exe())
                and task_exists()):
            # já instalado: a tarefa abre a janela como administrador, sem aviso
            if run_quiet(["schtasks.exe", "/run", "/tn", TASK_NAME])[0] == 0:
                return False
        # primeiro uso (ou versão nova): pede a permissão de administrador uma vez
        sid = current_user_sid() or ""
        if relaunch_elevated([INSTALL_ARG, USER_ARG + sid]):
            return False
        return True  # permissão negada: abre a janela sem ela (a janela oferece reabrir)

    # já é administrador: instala (ou atualiza) o atalho e abre a janela
    origem = next((a.split("=", 1)[1] for a in args if a.lower().startswith(USER_ARG)), "")
    if origem and origem != (current_user_sid() or ""):
        # a permissão veio de outra conta (usuário padrão que digitou a senha de um administrador):
        # a tarefa não funcionaria para quem clicou, então só abre a janela
        STARTUP_NOTES.append(("A permissão de administrador veio de outra conta do Windows. O atalho sem "
                              "aviso não foi criado; o aplicativo continua pedindo a permissão a cada uso.",
                              "warn"))
        return True
    if INSTALL_ARG in lowered or needs_install(installed_version(), APP_VERSION) or not task_exists():
        try:
            STARTUP_NOTES.extend(install_app())
        except Exception as exc:
            STARTUP_NOTES.append(("O atalho sem aviso não foi criado: %s" % exc, "warn"))
    return True


def running_r_programs():
    """Lista programas do ecossistema R abertos (usa o tasklist do Windows)."""
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True,
                             creationflags=CREATE_NO_WINDOW, timeout=20).stdout
    except Exception:
        return []
    names = []
    for line in decode(out).splitlines():
        exe = line.split('","')[0].strip().strip('"').lower()
        label = WATCH_PROCS.get(exe)
        if label and label not in names:
            names.append(label)
    return names


def system_path():
    """PATH atualizado (sistema + usuário), incluindo o que os instaladores acabaram de gravar."""
    parts = []
    if sys.platform == "win32":
        import winreg
        keys = ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                (winreg.HKEY_CURRENT_USER, "Environment"))
        for root, sub in keys:
            try:
                with winreg.OpenKey(root, sub) as key:
                    value, _ = winreg.QueryValueEx(key, "Path")
                    parts.append(os.path.expandvars(value))
            except OSError:
                pass
    parts.append(os.environ.get("PATH", ""))
    return os.pathsep.join(p for p in parts if p)


def fresh_env(**extra):
    env = dict(os.environ)
    env["PATH"] = system_path()
    env.update(extra)
    return env


def first_existing(*paths):
    for p in paths:
        if p and os.path.isfile(p):
            return p
    return None


def _prog_dirs():
    pf = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
    local = os.environ.get("LOCALAPPDATA", "")
    return pf, local


def locate_quarto():
    pf, local = _prog_dirs()
    return first_existing(
        os.path.join(pf, "Quarto", "bin", "quarto.exe"),
        os.path.join(local, "Programs", "Quarto", "bin", "quarto.exe"),
        shutil.which("quarto", path=system_path()),
        os.path.join(pf, "RStudio", "resources", "app", "bin", "quarto", "bin", "quarto.exe"))


def locate_pandoc():
    pf, local = _prog_dirs()
    return first_existing(
        os.path.join(pf, "Pandoc", "pandoc.exe"),
        os.path.join(local, "Pandoc", "pandoc.exe"),
        shutil.which("pandoc", path=system_path()))


def list_r_installations():
    """Todas as instalações do R encontradas: [(chave de versão, versão, pasta), ...]."""
    pf, local = _prog_dirs()
    bases = [r"C:\Program Files\R", os.path.join(pf, "R")]
    if local:
        bases.append(os.path.join(local, "Programs", "R"))
    found = {}
    for base in dict.fromkeys(bases):
        if not os.path.isdir(base):
            continue
        for d in os.listdir(base):
            home = os.path.join(base, d)
            if os.path.isfile(os.path.join(home, "bin", "Rscript.exe")):
                version = d[2:] if d.startswith("R-") else d
                found[os.path.normcase(home)] = (vkey(version), version, home)
    return sorted(found.values(), reverse=True)


def rtools_installed():
    """Procura uma instalação do Rtools 4.x (C:\\rtools45, C:\\rtools44...) ou da série antiga."""
    root = (os.environ.get("SystemDrive") or "C:") + "\\"
    for folder in glob.glob(os.path.join(root, "rtools4*")) + glob.glob(os.path.join(root, "Rtools")):
        if os.path.isdir(os.path.join(folder, "usr")):
            return True
    return False


def prefs_path():
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "cntdd_updateR", "preferencias.json")


def load_prefs():
    try:
        with open(prefs_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_prefs(data):
    try:
        os.makedirs(os.path.dirname(prefs_path()), exist_ok=True)
        with open(prefs_path(), "w", encoding="utf-8") as fh:
            json.dump(data, fh)
    except OSError:
        pass


def default_options(prefs=None, rtools_found=None):
    """Etapas opcionais: vale a última escolha salva; sem ela, o Rtools entra só se já estiver instalado."""
    prefs = load_prefs() if prefs is None else prefs
    rtools = prefs.get("rtools")
    if not isinstance(rtools, bool):
        rtools = rtools_installed() if rtools_found is None else rtools_found
    return {"rtools": rtools}


def optional_off_status(step):
    return "Opcional: marque a caixa para incluir"


def locate_rscript():
    """Rscript.exe da versão mais recente do R."""
    installs = list_r_installations()
    return os.path.join(installs[0][2], "bin", "Rscript.exe") if installs else None


def summarize(row_state):
    states = [r["state"] for r in row_state]
    counts = {k: sum(s == k for s in states) for k in ("ok", "same", "warn", "error", "skipped")}
    parts = []
    if counts["ok"]:
        parts.append(plural(counts["ok"], "item instalado ou atualizado", "itens instalados ou atualizados"))
    if counts["same"]:
        parts.append("%d já em dia" % counts["same"])
    if counts["warn"]:
        parts.append("%d com aviso" % counts["warn"])
    if counts["error"]:
        parts.append("%d com falha" % counts["error"])
    if counts["skipped"]:
        parts.append(plural(counts["skipped"], "não executado", "não executados"))
    text = ", ".join(parts) + "." if parts else "Nenhuma etapa concluída."
    return text, counts


def summary_lines(row_state, notes):
    lines = []
    for step, r in zip(STEPS, row_state):
        if r["before"] or r["after"]:
            if not r["before"] or r["before"] == r["after"]:
                versions = r["after"] or r["before"]
            elif not r["after"]:
                versions = r["before"]
            else:
                versions = "%s \u2192 %s" % (r["before"], r["after"])
            lines.append("%s: %s (%s)" % (step["item"], versions, lower_first(r["status"])))
        else:
            lines.append("%s: %s" % (step["item"], lower_first(r["status"])))
    return lines + list(notes)


def format_log(text, tag):
    """Linha do registro, igual na janela e no arquivo do modo silencioso."""
    if tag == "blank":
        return ""
    if tag == "out":
        return " " * 10 + text
    return "%s  %s%s" % (datetime.now().strftime("%H:%M:%S"), "$ " if tag == "cmd" else "", text)


def plan_lines(options=None):
    options = options or {}
    lines = [
        ("Nada foi alterado no seu computador até agora.", "head"),
        ("Ao clicar em Atualizar, o aplicativo confere se o winget está disponível "
         "(winget --version) e executa as etapas abaixo, nesta ordem.", "plan"),
        ("", None),
    ]
    for i, step in enumerate(STEPS):
        opt = step.get("optional")
        if opt:
            sel = "marcado, será incluído" if options.get(opt) else \
                "não marcado, será pulado; marque a caixa ao lado do nome na tabela para incluir"
            lines.append(("%d. %s (%s), opcional: %s" % (i + 1, step["item"], step["origem"], sel), "plan"))
        else:
            lines.append(("%d. %s (%s)" % (i + 1, step["item"], step["origem"]), "plan"))
        for c in step["comandos"]:
            lines.append(("     " + c, "muted" if "(consulta" in c else "cmd"))
    lines += [
        ("", None),
        ("As opções --accept-source-agreements e --accept-package-agreements aceitam "
         "automaticamente os termos de uso da fonte winget e de cada programa instalado.", "muted"),
        ("Os pacotes R vêm do CRAN pelo endereço %s, que direciona para o servidor mais próximo." % CRAN_URL,
         "muted"),
        ("Antes e depois de cada etapa o aplicativo consulta as versões instaladas, sem alterar nada, "
         "e mostra o resultado na tabela acima. Toda a saída dos programas aparece aqui.", "muted"),
        ("Permissão de administrador: %s" % ("sim" if is_admin() else
                                             "não (algumas instalações podem falhar)"),
         "plan" if is_admin() else "warn"),
        ("Dica: feche o RStudio e outras sessões do R antes de começar.", "warn"),
    ]
    return lines


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------------------
# Execução das etapas (roda em uma thread separada da janela)
# ---------------------------------------------------------------------------

class UpdateWorker:
    def __init__(self, events, interactive=True, options=None):
        self.q = events
        self.interactive = interactive
        self.options = dict(options or {})
        self.proc = None
        self.pending = None
        self.cancelled = False
        self.total = len(STEPS)
        self.rscript = None

    # comunicação com a janela
    def log(self, text, tag="info"):
        self.q.put(("log", text, tag))

    def row(self, idx, **fields):
        self.q.put(("row", idx, fields))

    def progress(self, value, label):
        self.q.put(("progress", value, label))

    def note(self, text):
        self.q.put(("note", text))

    def ask(self, kind, payload, default):
        """Pergunta algo ao usuário e espera a resposta (no modo silencioso, usa o padrão)."""
        if not self.interactive:
            return default
        holder = {"answer": default, "event": threading.Event()}
        self.pending = holder
        self.q.put(("ask", kind, payload, holder))
        holder["event"].wait()
        self.pending = None
        self.check_cancel()
        return holder["answer"]

    def cancel(self):
        self.cancelled = True
        if self.pending:
            self.pending["event"].set()
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass

    def check_cancel(self):
        if self.cancelled:
            raise Cancelled()

    def run_cmd(self, args, shown=None, echo=True, hook=None, env=None):
        """Executa um comando, mostrando-o e transmitindo a saída linha a linha."""
        self.check_cancel()
        self.log(shown or subprocess.list2cmdline(args), "cmd")
        try:
            self.proc = subprocess.Popen(
                args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW, env=env)
        except (FileNotFoundError, OSError):
            self.log("Programa não encontrado: %s" % args[0], "err")
            return None, ""
        lines = []
        for raw in iter(self.proc.stdout.readline, b""):
            line = clean_line(decode(raw).rstrip("\n"))
            if line is None:
                continue
            lines.append(line)
            if line.startswith("CNTDD_"):
                continue
            if hook:
                hook(line)
            if echo:
                self.log(line, "out")
        self.proc.wait()
        rc = self.proc.returncode & 0xFFFFFFFF
        self.proc = None
        self.check_cancel()
        return rc, "\n".join(lines)

    def start_step(self, idx, label):
        self.q.put(("step", idx))
        self.log("", "blank")
        self.log("Etapa %d de %d: %s" % (idx + 1, self.total, STEPS[idx]["item"]), "head")
        self.row(idx, state="running", status=label)
        self.progress(idx / self.total, "Etapa %d de %d: %s" % (idx + 1, self.total, lower_first(label)))

    def sub_progress(self, idx, frac, label):
        self.progress((idx + 0.05 + 0.9 * frac) / self.total,
                      "Etapa %d de %d: %s" % (idx + 1, self.total, label))

    def get_rscript(self):
        if self.rscript is None:
            self.rscript = locate_rscript()
            if self.rscript:
                self.log("Rscript em uso: %s" % self.rscript, "ok")
        return self.rscript

    # orquestração
    def run(self):
        try:
            self.log("Permissão de administrador: %s" % ("sim" if is_admin() else "não"),
                     "info" if is_admin() else "warn")
            if not self.check_winget():
                for i in range(self.total):
                    self.row(i, state="skipped", status="Não executado")
                return
            r_warned = False
            for idx, step in enumerate(STEPS):
                kind = step["kind"]
                opt = step.get("optional")
                if opt and not self.options.get(opt):
                    self.row(idx, state="off", status="Não marcado (opcional)")
                    self.log("", "blank")
                    self.log("%s não foi marcado: etapa opcional pulada." % step["item"], "muted")
                    continue
                if kind == "winget":
                    self.step_winget_pkg(idx)
                elif kind == "tinytex":
                    self.step_tinytex(idx)
                elif kind == "verify":
                    self.step_verify(idx)
                else:
                    if not self.get_rscript():
                        self.row(idx, state="skipped", status="R não encontrado")
                        if not r_warned:
                            r_warned = True
                            self.log("Nenhum Rscript.exe foi encontrado em C:\\Program Files\\R nem em "
                                     "%LOCALAPPDATA%\\Programs\\R.", "err")
                            self.q.put(("fatal", "R não encontrado",
                                        "Não foi possível localizar o R neste computador.\n\n"
                                        "As etapas de pacotes R não serão executadas. Verifique se a "
                                        "etapa do R terminou sem erros e tente novamente."))
                        continue
                    if kind == "migrate":
                        self.step_migrate(idx)
                    elif kind == "cran_update":
                        self.step_cran(idx)
                    elif kind == "rpkg":
                        self.step_r_package(idx, step["rpkg"], step.get("remove_old"))
        except Cancelled:
            self.log("Atualização interrompida pelo usuário.", "warn")
        except Exception as exc:  # erro inesperado: registra e encerra
            self.log("Erro inesperado: %s" % exc, "err")
            self.q.put(("fatal", "Erro inesperado", str(exc)))
        finally:
            self.q.put(("finished",))

    def check_winget(self):
        self.log("Conferindo o gerenciador de pacotes do Windows:", "head")
        rc, out = self.run_cmd(["winget", "--version"])
        if rc != 0 or not out.strip():
            self.log("O winget não foi encontrado. Ele vem com o App Installer da Microsoft Store.", "err")
            self.q.put(("no_winget",))
            return False
        self.log("winget %s disponível." % out.strip().splitlines()[-1].lstrip("v"), "ok")
        return True

    # programas via winget
    def step_winget_pkg(self, idx):
        step = STEPS[idx]
        pkg, name = step["pkg"], step["item"]
        self.start_step(idx, "Consultando %s" % name)
        list_args = ["winget", "list", "--id", pkg, "-e", "--accept-source-agreements"]

        rc, out = self.run_cmd(list_args)
        id_listed = any(t.lower() == pkg.lower() for ln in out.splitlines() for t in ln.split())
        installed = id_listed or rc == 0
        current, available = parse_winget_list(out, pkg) if installed else (None, None)
        before = current or ("instalado" if installed else "não instalado")
        self.row(idx, before=before)
        if installed:
            extra = ("versão mais nova disponível: %s" % available) if available \
                else "o winget não lista versão mais nova"
            self.log("%s instalado: %s (%s)." % (name, current or "versão não identificada", extra))
            action, verb = "upgrade", "Atualizando"
        else:
            self.log("%s não está instalado neste computador. Será instalado agora." % name)
            action, verb = "install", "Instalando"

        self.row(idx, status="%s %s" % (verb, name))
        self.sub_progress(idx, 0.3, "%s %s" % (verb.lower(), name))
        rc, _ = self.run_cmd(["winget", action, "--id", pkg] + WINGET_FLAGS)
        if action == "upgrade" and rc == WG_NO_APPS_FOUND:
            self.log("O winget não reconheceu a instalação existente; tentando instalar.", "warn")
            installed = False
            rc, _ = self.run_cmd(["winget", "install", "--id", pkg] + WINGET_FLAGS)

        if rc == 0 or rc in WG_REBOOT_TO_FINISH:
            _, out2 = self.run_cmd(list_args, echo=False)
            after, _ = parse_winget_list(out2, pkg)
            after = after or "?"
            if rc in WG_REBOOT_TO_FINISH:
                state, status = "warn", "Reinicie o computador"
            elif not installed:
                state, status = "ok", "Instalado"
            elif current and after != "?" and vkey(after) > vkey(current):
                state, status = "ok", "Atualizado"
            else:
                state, status = "same", "Já estava em dia"
            self.row(idx, state=state, after=after, status=status)
            self.log("%s: %s (%s)." % (name, lower_first(status), after),
                     "ok" if state != "warn" else "warn")
        elif rc == WG_UPDATE_NOT_APPLICABLE:
            self.row(idx, state="same", after=current or before, status="Já estava em dia")
            self.log("%s já está na versão mais recente." % name, "ok")
        elif rc in WG_ALREADY_INSTALLED:
            self.row(idx, state="same", after=current or "instalado", status="Já instalado")
            self.log("%s já está instalado." % name, "ok")
        else:
            code = "0x%08X" % rc if rc is not None else "sem código"
            self.row(idx, state="error", after="", status="Falhou (%s)" % code)
            self.log("%s: o winget terminou com o código %s, %s." % (name, code, winget_meaning(rc)), "err")

    # TinyTeX via Quarto
    def step_tinytex(self, idx):
        self.start_step(idx, "Localizando o Quarto")
        quarto = locate_quarto()
        if not quarto:
            self.row(idx, state="error", status="Quarto não encontrado")
            self.log("O Quarto não foi encontrado, então o TinyTeX não pode ser instalado. "
                     "Verifique a etapa do Quarto.", "err")
            return
        self.log("Quarto em uso: %s" % quarto)
        env = fresh_env()
        self.row(idx, status="Consultando o TinyTeX")
        _, out = self.run_cmd([quarto, "list", "tools"], env=env)
        status, installed, latest = parse_quarto_tools(out)
        self.row(idx, before=installed or "não instalado")
        if installed and (not latest or vkey(latest) <= vkey(installed)):
            self.row(idx, state="same", after=installed, status="Já estava em dia")
            self.log("TinyTeX %s já está na versão mais recente." % installed, "ok")
            return
        if installed:
            self.log("TinyTeX instalado: %s; versão mais nova: %s." % (installed, latest))
            args, verb = [quarto, "update", "tinytex", "--no-prompt"], "Atualizando"
        else:
            self.log("O TinyTeX não está instalado. Será baixado agora (cerca de 100 MB) e "
                     "adicionado ao PATH para que o R Markdown também o encontre.")
            args, verb = [quarto, "install", "tinytex", "--no-prompt", "--update-path"], "Instalando"
        self.row(idx, status="%s o TinyTeX" % verb)
        self.sub_progress(idx, 0.3, "%s o TinyTeX" % verb.lower())
        rc, _ = self.run_cmd(args, env=env)
        _, out2 = self.run_cmd([quarto, "list", "tools"], echo=False, env=env)
        _, after, _ = parse_quarto_tools(out2)
        if rc == 0 and after:
            ok_status = "Instalado" if not installed else (
                "Atualizado" if vkey(after) > vkey(installed) else "Já estava em dia")
            self.row(idx, state="ok" if ok_status != "Já estava em dia" else "same",
                     after=after, status=ok_status)
            self.log("TinyTeX: %s (%s)." % (lower_first(ok_status), after), "ok")
        else:
            self.row(idx, state="error", after=after or "", status="Falhou")
            self.log("O Quarto não conseguiu %s o TinyTeX (código %s). Veja as mensagens acima."
                     % ("instalar" if not installed else "atualizar", rc), "err")

    # pacotes da versão anterior do R
    def step_migrate(self, idx):
        rscript = self.rscript
        self.start_step(idx, "Procurando R anterior")
        installs = list_r_installations()
        current_key = vkey(os.path.basename(os.path.dirname(os.path.dirname(rscript))))
        older = [(v, ".".join(v.split(".")[:2]), os.path.join(home, "library"))
                 for key, v, home in installs if key < current_key]
        current_v = ".".join(str(x) for x in current_key)
        if not older:
            self.row(idx, state="same", before="sem R anterior", after="", status="Nada a reinstalar")
            self.log("Só existe uma versão do R neste computador (%s). Nada a reinstalar." % current_v, "ok")
            return
        self.log("Versões anteriores do R encontradas: %s" % ", ".join(v for v, _, _ in older))
        self.row(idx, status="Comparando pacotes")
        _, out = self.run_cmd([rscript, "-e", r_migrate_scan(older)],
                              shown='Rscript -e "installed.packages(<pastas do R %s>)"'
                                    % "/".join(v for v, _, _ in older))
        m = markers(out)
        source = marker_value(m, "CNTDD_FROM")
        todo = (m.get("CNTDD_TODO") or [[]])[0]
        off = (m.get("CNTDD_OFF") or [[]])[0]
        if source == "NA":
            self.row(idx, state="same", before="nenhum pacote", after="", status="Nada a reinstalar")
            self.log("As versões anteriores do R não têm pacotes instalados pelo usuário.", "ok")
            return
        self.log("Pacotes instalados no R %s: %s." % (source, marker_value(m, "CNTDD_OLDN", "?")))
        if off:
            self.log("Não estão no CRAN e precisam ser reinstalados manualmente (por exemplo, do GitHub): %s."
                     % ", ".join(off), "warn")
        if not todo:
            state = "warn" if off else "same"
            self.row(idx, state=state, before="nada faltando" if not off else "%d fora do CRAN" % len(off),
                     after="", status="%d fora do CRAN" % len(off) if off else "Já estava em dia")
            self.log("Todos os pacotes do R %s disponíveis no CRAN já estão no R %s." % (source, current_v),
                     "ok" if not off else "warn")
            return

        n = len(todo)
        self.row(idx, before="%d faltando" % n, status="Aguardando confirmação")
        self.log("Faltam no R %s (%s): %s" % (current_v, plural(n, "pacote", "pacotes"), ", ".join(todo)))
        answer = self.ask("migrate", {"source": source, "current": current_v, "todo": todo, "off": off}, True)
        if not answer:
            self.row(idx, state="skipped", after="", status="Pulado por você")
            self.log("Reinstalação dos pacotes do R %s pulada por escolha do usuário." % source, "warn")
            return

        done = set()

        def hook(line):
            mt = PKG_DONE_RE.search(line)
            if mt:
                done.add(mt.group(1) or mt.group(2))
                k = min(len(done), n)
                self.row(idx, status="Reinstalando %d de %d" % (k, n))
                self.sub_progress(idx, k / n, "reinstalando pacotes do R %s (%d de %d)" % (source, k, n))

        self.row(idx, status="Reinstalando 0 de %d" % n)
        _, out2 = self.run_cmd([rscript, "-e", r_migrate_install(todo)],
                               shown='Rscript -e "install.packages(pk, repos = \'%s\')"   '
                                     '(pk = os %d pacotes listados acima)' % (CRAN_URL, n), hook=hook)
        still = (markers(out2).get("CNTDD_STILL") or [[]])[0]
        ok_n = n - len(still)
        after = plural(ok_n, "reinstalado", "reinstalados")
        if still:
            self.row(idx, state="warn", after=after, status="%d não instalado%s" % (len(still), "s" if len(still) > 1 else ""))
            self.log("Não foram reinstalados: %s. Veja as mensagens acima." % ", ".join(still), "warn")
        elif off:
            self.row(idx, state="warn", after=after, status="%d fora do CRAN" % len(off))
            self.log("%s do R %s; %d fora do CRAN (listados acima)." % (after.capitalize(), source, len(off)),
                     "warn")
        else:
            self.row(idx, state="ok", after=after, status="Reinstalados")
            self.log("%s do R %s no R %s." % (after.capitalize(), source, current_v), "ok")

    # atualização geral do CRAN
    def step_cran(self, idx):
        rscript = self.rscript
        self.start_step(idx, "Consultando pacotes")
        rc, out = self.run_cmd([rscript, "-e", R_LIST_OUTDATED],
                               shown='Rscript -e "old.packages(repos = \'%s\')"' % CRAN_URL)
        m = markers(out)
        if "CNTDD_N" not in m:
            self.row(idx, state="error", status="Falhou na consulta")
            self.log("Não foi possível consultar o CRAN. Verifique a conexão com a internet.", "err")
            return
        if "CNTDD_RVER" in m:
            self.log("Versão do R em uso: %s" % " ".join(m["CNTDD_RVER"][0]))
        if "CNTDD_LIB" in m:
            self.log("Biblioteca de pacotes: %s" % " ".join(m["CNTDD_LIB"][0]))
        pkgs = m.get("CNTDD_PKG", [])
        n = len(pkgs)
        if n == 0:
            self.row(idx, state="same", before="todos em dia", after="todos em dia",
                     status="Já estava em dia")
            self.log("Todos os pacotes já estão na versão mais recente do CRAN.", "ok")
            return

        self.row(idx, before="%d desatualizado%s" % (n, "s" if n > 1 else ""))
        self.log("Pacotes que serão atualizados (%d):" % n)
        for p in pkgs:
            if len(p) >= 3:
                self.log("%s  %s \u2192 %s" % (p[0], p[1], p[2]), "out")

        done = set()

        def hook(line):
            mt = PKG_DONE_RE.search(line)
            if mt:
                done.add(mt.group(1) or mt.group(2))
                k = min(len(done), n)
                self.row(idx, status="Atualizando %d de %d" % (k, n))
                self.sub_progress(idx, k / n, "atualizando pacotes do CRAN (%d de %d)" % (k, n))

        self.row(idx, status="Atualizando 0 de %d" % n)
        self.run_cmd([rscript, "-e", "options(warn = 1); " + R_UPDATE_ALL],
                     shown='Rscript -e "%s"' % R_UPDATE_ALL, hook=hook)

        self.log("Conferindo o resultado:")
        _, out2 = self.run_cmd([rscript, "-e", R_LIST_OUTDATED], echo=False,
                               shown='Rscript -e "old.packages(repos = \'%s\')"' % CRAN_URL)
        m2 = markers(out2)
        remaining = [p[0] for p in m2.get("CNTDD_PKG", []) if p]
        updated = n - len(remaining) if "CNTDD_N" in m2 else len(done)
        after = "%d atualizado%s" % (updated, "s" if updated != 1 else "")
        if remaining:
            self.row(idx, state="warn", after=after,
                     status="%d não atualizado%s" % (len(remaining), "s" if len(remaining) > 1 else ""))
            self.log("Não foram atualizados: %s. Feche o RStudio e outras sessões do R e "
                     "execute novamente." % ", ".join(remaining), "warn")
        else:
            self.row(idx, state="ok", after=after, status="Atualizado")
            self.log("Todos os %d pacotes foram atualizados." % n, "ok")

    # pacote R específico
    def step_r_package(self, idx, pkg, remove_old=None):
        rscript = self.rscript
        self.start_step(idx, "Consultando o CRAN")
        if remove_old:
            _, out0 = self.run_cmd([rscript, "-e", R_REMOVE_CNTDD],
                                   shown='Rscript -e "remove.packages(\'%s\')"   (só se estiver instalado)'
                                         % remove_old)
            removed = marker_value(markers(out0), "CNTDD_REMOVED")
            if removed != "NA":
                self.log("Pacote antigo %s %s removido; ele foi substituído pelo %s." % (remove_old, removed, pkg),
                         "ok")
                self.note("Pacote antigo %s %s removido (substituído pelo %s)." % (remove_old, removed, pkg))
            else:
                self.log("O pacote antigo %s não estava instalado." % remove_old)

        _, out = self.run_cmd([rscript, "-e", r_info(pkg)],
                              shown='Rscript -e "available.packages(repos = \'%s\')"' % CRAN_URL)
        m = markers(out)
        cur = marker_value(m, "CNTDD_INSTALLED")
        cran = marker_value(m, "CNTDD_CRAN")
        missing = (m.get("CNTDD_MISSING") or [[]])[0]

        self.row(idx, before=cur if cur != "NA" else "não instalado")
        self.log("%s, versão instalada: %s" % (pkg, cur if cur != "NA" else "nenhuma"))
        if cran != "NA":
            self.log("%s, versão disponível no CRAN: %s" % (pkg, cran))
        else:
            self.log("O CRAN não respondeu com a versão de %s; a instalação será tentada mesmo assim."
                     % pkg, "warn")
        if missing:
            self.log("Dependências que serão instaladas junto (%d): %s"
                     % (len(missing), ", ".join(missing)))
        else:
            self.log("Todas as dependências de %s já estão instaladas." % pkg)

        total_pkgs = len(missing) + 1
        done = set()

        def hook(line):
            mt = PKG_DONE_RE.search(line)
            if mt:
                done.add(mt.group(1) or mt.group(2))
                k = min(len(done), total_pkgs)
                self.row(idx, status="Instalando %d de %d" % (k, total_pkgs))
                self.sub_progress(idx, k / total_pkgs, "instalando %s (%d de %d)" % (pkg, k, total_pkgs))

        self.row(idx, status="Instalando")
        self.sub_progress(idx, 0.0, "instalando %s" % pkg)
        _, out2 = self.run_cmd([rscript, "-e", "options(warn = 1); %s; %s" % (r_install(pkg), r_after(pkg))],
                               shown='Rscript -e "%s"' % r_install(pkg), hook=hook)
        after = marker_value(markers(out2), "CNTDD_AFTER")

        if after == "NA":
            self.row(idx, state="error", after="", status="Falhou")
            self.log("O pacote %s não foi instalado. Veja as mensagens acima." % pkg, "err")
        elif cran != "NA" and vkey(after) < vkey(cran):
            self.row(idx, state="warn", after=after, status="Não chegou à %s" % cran)
            self.log("%s continua na versão %s; o CRAN tem a %s. Feche o RStudio e tente de novo."
                     % (pkg, after, cran), "warn")
        elif cur == "NA":
            self.row(idx, state="ok", after=after, status="Instalado")
            self.log("%s %s instalado." % (pkg, after), "ok")
        elif vkey(after) > vkey(cur):
            self.row(idx, state="ok", after=after, status="Atualizado")
            self.log("%s atualizado de %s para %s." % (pkg, cur, after), "ok")
        else:
            self.row(idx, state="same", after=after, status="Já estava em dia")
            self.log("%s %s reinstalado (já era a versão mais recente)." % (pkg, after), "ok")

    # verificação final
    def step_verify(self, idx):
        self.start_step(idx, "Testando o ambiente")
        results = []  # (descrição, ok, dica)
        rscript = self.get_rscript()
        env = fresh_env()

        build = bool(self.options.get("rtools")) or rtools_installed()
        if rscript:
            self.row(idx, status="Testando o R")
            shown = 'Rscript -e "library(%s)"' % "); library(".join(R_PACKAGES)
            _, out = self.run_cmd([rscript, "-e", r_verify(R_PACKAGES, build)],
                                  shown=shown + (" e R CMD SHLIB teste.c" if build else ""))
            m = markers(out)
            loaded = {p[0]: p[1] == "TRUE" for p in m.get("CNTDD_PKGOK", []) if len(p) >= 2}
            for pkg in R_PACKAGES:
                results.append(("O pacote %s carrega no R" % pkg, loaded.get(pkg, False),
                                "reinstale com install.packages('%s')" % pkg))
            if build:
                results.append(("O Rtools compila código C", marker_value(m, "CNTDD_BUILD") == "TRUE",
                                "reinicie o computador; se persistir, reinstale o Rtools"))
            else:
                self.log("Teste de compilação pulado: o Rtools não foi marcado e não está instalado.",
                         "muted")
        else:
            results.append(("O R está instalado", False, "verifique a etapa do R"))

        self.row(idx, status="Testando o Pandoc")
        pandoc = locate_pandoc()
        rc = None
        if pandoc:
            rc, out = self.run_cmd([pandoc, "--version"], env=env)
            if rc == 0 and out:
                self.log("Pandoc: %s" % out.splitlines()[0])
        results.append(("O Pandoc responde", pandoc is not None and rc == 0,
                        "reinicie o computador; se persistir, reinstale o Pandoc"))

        quarto = locate_quarto()
        if quarto:
            self.row(idx, status="Testando o Quarto")
            tmp = tempfile.mkdtemp(prefix="cntdd_teste_")
            qmd = os.path.join(tmp, "teste.qmd")
            with open(qmd, "w", encoding="utf-8") as fh:
                fh.write(QMD_TESTE)
            extra = {"QUARTO_R": os.path.dirname(rscript)} if rscript else {}
            self.run_cmd([quarto, "render", qmd, "--to", "html"], env=fresh_env(**extra),
                         shown="quarto render teste.qmd --to html   (em %s)" % tmp)
            rendered = os.path.isfile(os.path.join(tmp, "teste.html"))
            shutil.rmtree(tmp, ignore_errors=True)
            results.append(("O Quarto gera um documento com código R", rendered,
                            "veja as mensagens do quarto render acima"))
            self.row(idx, status="Testando o TinyTeX")
            _, out = self.run_cmd([quarto, "list", "tools"], env=env, echo=False)
            _, tinytex, _ = parse_quarto_tools(out)
            results.append(("O TinyTeX está instalado%s" % (" (%s)" % tinytex if tinytex else ""),
                            tinytex is not None, "execute quarto install tinytex"))
        else:
            results.append(("O Quarto está instalado", False, "verifique a etapa do Quarto"))

        self.log("Resultado dos testes:", "head")
        for desc, ok, hint in results:
            self.log(("\u2713 %s" % desc) if ok else ("\u2715 %s: %s" % (desc, hint)), "ok" if ok else "err")
        failed = [r for r in results if not r[1]]
        total = len(results)
        after = "%d de %d ok" % (total - len(failed), total)
        if failed:
            self.row(idx, state="warn", before="", after=after,
                     status=plural(len(failed), "problema", "problemas"))
            self.note("Verificação: " + "; ".join("%s (%s)" % (d, h) for d, _, h in failed) + ".")
        else:
            self.row(idx, state="ok", before="", after=after, status="Ambiente pronto")
        self.progress((idx + 1) / self.total, "Etapa %d de %d: concluída" % (idx + 1, self.total))


# ---------------------------------------------------------------------------
# Janela
# ---------------------------------------------------------------------------

class Tooltip:
    def __init__(self, widget, text, font):
        self.widget, self.text, self.font = widget, text, font
        self.tip = None
        widget.bind("<Enter>", self.show)
        widget.bind("<Leave>", self.hide)

    def show(self, _event=None):
        if self.tip:
            return
        x = self.widget.winfo_rootx()
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry("+%d+%d" % (x, y))
        tk.Label(self.tip, text=self.text, justify="left", bg=LOG_FUNDO, fg="#F2F2F4",
                 font=self.font, padx=12, pady=8, wraplength=640).pack()

    def hide(self, _event=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None


class UpdaterApp(ctk.CTk):
    COLS = [  # (título, largura mínima, alinhamento)
        ("", 34, "w"),
        ("Item", 160, "w"),
        ("Origem", 200, "w"),
        ("Antes", 118, "e"),
        ("Depois", 118, "e"),
        ("Situação", 0, "w"),
    ]

    def __init__(self):
        super().__init__()
        self.title("%s %s" % (APP_NAME, APP_VERSION))
        try:
            scale = self._get_window_scaling()
        except Exception:
            scale = 1.0
        screen_h = self.winfo_screenheight() / (scale or 1.0)
        height = int(max(640, min(820, screen_h - 90)))
        self.geometry("980x%d" % height)
        self.minsize(920, 600)
        self.configure(fg_color=PAPEL)
        ico = resource_path("cntdd.ico")
        if ico and sys.platform == "win32":
            try:
                self.iconbitmap(ico)
            except Exception:
                pass

        self._pick_fonts()
        self.events = queue.Queue()
        self.worker = None
        self.running = False
        self.started_at = None
        self.notes = []
        self.rows = []
        self.options = default_options()
        self.opt_boxes = {}
        self.row_state = [self._initial_row(i) for i in range(len(STEPS))]
        self._dialog = None

        self._build_header()
        self._build_table()
        self._build_footer()
        self._build_log()
        self._append_raw(plan_lines(self.options))
        if STARTUP_NOTES:
            self._append_logs(STARTUP_NOTES)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(60, self._poll)
        if not is_admin():
            self.after(600, self._offer_admin)

    # --- tipografia -------------------------------------------------------
    def _pick_fonts(self):
        fams = set(tkfont.families(self))

        def pick(*names):
            for n in names:
                if n in fams:
                    return n
            return "TkDefaultFont"

        body = pick("Segoe UI", "Inter", "DejaVu Sans")
        mono = pick("Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New")
        if "Bahnschrift SemiBold" in fams:
            disp, disp_w = "Bahnschrift SemiBold", "normal"
        elif "Bahnschrift" in fams:
            disp, disp_w = "Bahnschrift", "bold"
        else:
            disp, disp_w = pick("Segoe UI Semibold", "Inter Display SemiBold", "DejaVu Sans"), "normal"
        num = pick("Bahnschrift", "Segoe UI", "Inter", "DejaVu Sans")
        # marca: "cntdd" pesado e "updateR" leve, como o Contabili/Dados do logotipo
        brand_strong = pick("Bahnschrift", "Segoe UI", "Inter Display", "Inter", "DejaVu Sans")
        brand_light = pick("Bahnschrift Light", "Bahnschrift SemiLight", "Segoe UI Light",
                           "Segoe UI Semilight", "Inter Display Light", "Inter Light", "Inter", "DejaVu Sans")

        self.f_brand_strong = ctk.CTkFont(family=brand_strong, size=30, weight="bold")
        self.f_brand_light = ctk.CTkFont(family=brand_light, size=30, weight="normal")
        self.f_badge = ctk.CTkFont(family=body, size=11, weight="bold")
        self.f_h2 = ctk.CTkFont(family=disp, size=16, weight=disp_w)
        self.f_body = ctk.CTkFont(family=body, size=13)
        self.f_body_b = ctk.CTkFont(family=body, size=13, weight="bold")
        self.f_link_hover = ctk.CTkFont(family=body, size=13, underline=True)
        self.f_small = ctk.CTkFont(family=body, size=12)
        self.f_head = ctk.CTkFont(family=body, size=12)
        self.f_num = ctk.CTkFont(family=num, size=14)
        self.f_step = ctk.CTkFont(family=disp, size=15, weight=disp_w)
        self.f_mono = ctk.CTkFont(family=mono, size=12)
        self.f_mono_small = ctk.CTkFont(family=mono, size=11)
        self.f_btn = ctk.CTkFont(family=body, size=14, weight="bold")
        self.f_quote = ctk.CTkFont(family=body, size=12, slant="italic")
        self.tip_font = (mono, 9)

    # --- construção da janela ---------------------------------------------
    def _build_header(self):
        header = ctk.CTkFrame(self, fg_color=PAPEL, corner_radius=0)
        header.pack(fill="x", padx=32, pady=(14, 6))
        header.grid_columnconfigure(1, weight=1)

        logo_path = resource_path("image.png")
        if logo_path:
            try:
                img = Image.open(logo_path)
                self.logo = ctk.CTkImage(light_image=img, dark_image=img, size=(54, 54))
                logo = ctk.CTkLabel(header, image=self.logo, text="")
            except Exception:
                # alternativa sem Pillow, caso o ImageTk falhe no executável
                try:
                    raw = tk.PhotoImage(file=logo_path)
                    self.logo = raw.subsample(max(1, raw.width() // 54))
                    logo = tk.Label(header, image=self.logo, bg=PAPEL, bd=0)
                except Exception:
                    logo = None
            if logo is not None:
                logo.grid(row=0, column=0, rowspan=2, padx=(0, 14))

        brand = ctk.CTkFrame(header, fg_color=PAPEL, corner_radius=0)
        brand.grid(row=0, column=1, sticky="sw")
        ctk.CTkLabel(brand, text="cntdd", font=self.f_brand_strong, text_color=GRAFITE,
                     height=36).pack(side="left")
        ctk.CTkLabel(brand, text="updateR", font=self.f_brand_light, text_color=LARANJA,
                     height=36).pack(side="left", padx=(7, 0))
        ctk.CTkLabel(brand, text="v" + APP_VERSION, font=self.f_badge, text_color=LARANJA_TEXTO,
                     fg_color=FAIXA_ATIVA, corner_radius=9, width=54, height=20).pack(
            side="left", padx=(12, 0), pady=(8, 0))
        ctk.CTkLabel(header, text="Instala e atualiza o ambiente R usado no contabilidados.",
                     font=self.f_small, text_color=APAGADO, anchor="w").grid(row=1, column=1, sticky="nw")

        link = ctk.CTkLabel(header, text="contabilidados.com.br", font=self.f_body,
                            text_color=LARANJA_TEXTO, cursor="hand2", anchor="e")
        link.grid(row=0, column=2, sticky="se")
        ctk.CTkLabel(header, text="\u201cIn God we trust, all others must bring data.\u201d  W. Edwards Deming",
                     font=self.f_quote, text_color=APAGADO, anchor="e").grid(row=1, column=2, sticky="ne")
        link.bind("<Button-1>", lambda e: open_url(SITE_URL))
        link.bind("<Enter>", lambda e: link.configure(font=self.f_link_hover))
        link.bind("<Leave>", lambda e: link.configure(font=self.f_body))

    def _build_table(self):
        box = ctk.CTkFrame(self, fg_color=PAPEL, corner_radius=0)
        box.pack(fill="x", padx=32)

        top = ctk.CTkFrame(box, fg_color=PAPEL, corner_radius=0)
        top.pack(fill="x", pady=(0, 4))
        self.table_title = ctk.CTkLabel(top, text="O que será feito no seu computador",
                                        font=self.f_h2, text_color=TEXTO, anchor="w")
        self.table_title.pack(side="left")
        ctk.CTkLabel(top, text="Passe o mouse na origem para ver o comando exato",
                     font=self.f_small, text_color=APAGADO).pack(side="right")

        # Uma única grade para todas as linhas, assim as colunas ficam alinhadas
        grid = tk.Frame(box, bg=PAPEL, bd=0, highlightthickness=0)
        grid.pack(fill="x")
        ncol = len(self.COLS)
        for i, (_, width, _) in enumerate(self.COLS):
            grid.grid_columnconfigure(i, minsize=width, weight=1 if width == 0 else 0)

        def hline(r, color=REGUA, pady=0):
            tk.Frame(grid, height=1, bg=color, bd=0, highlightthickness=0).grid(
                row=r, column=0, columnspan=ncol, sticky="ew", pady=pady)

        pad = lambda i: (10 if i == 0 else 8, 8)
        for i, (title, _, align) in enumerate(self.COLS):
            ctk.CTkLabel(grid, text=title, font=self.f_head, text_color=APAGADO, height=24,
                         anchor=align).grid(row=0, column=i, sticky="ew", padx=pad(i))
        hline(1, GRAFITE)

        r = 2
        for idx, step in enumerate(STEPS):
            strip = tk.Frame(grid, bg=PAPEL, bd=0, highlightthickness=0)
            strip.grid(row=r, column=0, columnspan=ncol, sticky="nsew")
            cells = {}
            spec = [
                ("num", str(idx + 1), self.f_step, APAGADO, "w"),
                ("item", step["item"], self.f_body_b, TEXTO, "w"),
                ("origem", step["origem"], self.f_body, APAGADO, "w"),
                ("before", "", self.f_num, TEXTO, "e"),
                ("after", "", self.f_num, TEXTO, "e"),
                ("status", self.row_state[idx]["status"], self.f_body, APAGADO, "w"),
            ]
            opt = step.get("optional")
            for i, (key, text, fnt, color, align) in enumerate(spec):
                if key == "item" and opt:
                    # etapa opcional: a caixa ao lado do nome decide se ela entra na atualização
                    box_var = tk.BooleanVar(value=bool(self.options.get(opt)))
                    lbl = ctk.CTkCheckBox(
                        grid, text=text, font=fnt, text_color=TEXTO, variable=box_var,
                        onvalue=True, offvalue=False, checkbox_width=17, checkbox_height=17,
                        border_width=2, corner_radius=4, fg_color=LARANJA, hover_color=LARANJA_HOVER,
                        border_color=APAGADO, bg_color=PAPEL,
                        command=lambda k=opt, v=box_var, i=idx: self._toggle_optional(k, v, i))
                    lbl.grid(row=r, column=i, sticky="w", padx=pad(i))
                    Tooltip(lbl, "Opcional. Marque para instalar ou atualizar o %s; desmarque para "
                                 "pular esta etapa. A escolha fica salva para as próximas vezes."
                            % step["item"], self.tip_font)
                    self.opt_boxes[opt] = lbl
                else:
                    lbl = ctk.CTkLabel(grid, text=text, font=fnt, text_color=color, height=26,
                                       anchor=align, fg_color=PAPEL, corner_radius=0)
                    lbl.grid(row=r, column=i, sticky="ew", padx=pad(i))
                cells[key] = lbl
            cells["origem"].configure(cursor="question_arrow")
            tip = "\n".join(step["comandos"])
            if step.get("nota"):
                tip = step["nota"] + "\n\n" + tip
            Tooltip(cells["origem"], tip, self.tip_font)
            for w in [strip] + [c for c in cells.values() if not isinstance(c, ctk.CTkCheckBox)]:
                w.bind("<Button-1>", lambda e, i=idx: self._jump_to_step(i))
            self.rows.append((strip, cells))
            r += 1
            if idx < len(STEPS) - 1:
                hline(r)
                r += 1

        # fechamento em linha dupla, como no total de um balancete
        hline(r, GRAFITE, pady=(0, 2))
        hline(r + 1, GRAFITE)
        ctk.CTkLabel(grid, text="Resultado", font=self.f_body_b, text_color=TEXTO, height=28,
                     anchor="w").grid(row=r + 2, column=1, sticky="ew", padx=pad(1))
        self.result_lbl = ctk.CTkLabel(grid, text="Nenhuma alteração feita até agora.",
                                       font=self.f_body, text_color=APAGADO, height=28, anchor="w")
        self.result_lbl.grid(row=r + 2, column=2, columnspan=ncol - 2, sticky="ew", padx=pad(2))

    def _build_log(self):
        box = ctk.CTkFrame(self, fg_color=PAPEL, corner_radius=0)
        box.pack(fill="both", expand=True, padx=32, pady=(10, 0))

        top = ctk.CTkFrame(box, fg_color=PAPEL, corner_radius=0)
        top.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(top, text="Registro detalhado", font=self.f_h2, text_color=TEXTO,
                     anchor="w").pack(side="left")
        btn_style = dict(height=28, corner_radius=6, fg_color="transparent", border_width=1,
                         border_color=REGUA, text_color=GRAFITE, hover_color="#F2F2F4",
                         font=self.f_small)
        ctk.CTkButton(top, text="Salvar registro", width=118, command=self._save_log,
                      **btn_style).pack(side="right")
        self.copy_btn = ctk.CTkButton(top, text="Copiar", width=76, command=self._copy_log, **btn_style)
        self.copy_btn.pack(side="right", padx=(0, 8))

        self.log = ctk.CTkTextbox(box, fg_color=LOG_FUNDO, text_color=LOG_CORES["info"],
                                  font=self.f_mono, corner_radius=8, border_width=0, height=90,
                                  border_spacing=10, wrap="word",
                                  scrollbar_button_color="#4A4A50",
                                  scrollbar_button_hover_color="#5E5E66")
        self.log.pack(fill="both", expand=True)
        for tag, color in LOG_CORES.items():
            self.log.tag_config(tag, foreground=color)
        self.log.configure(state="disabled")

    def _build_footer(self):
        foot = ctk.CTkFrame(self, fg_color=PAPEL, corner_radius=0)
        foot.pack(side="bottom", fill="x", padx=32, pady=(12, 16))
        foot.grid_columnconfigure(0, weight=1)

        status = ctk.CTkFrame(foot, fg_color=PAPEL, corner_radius=0)
        status.grid(row=0, column=0, sticky="ew", padx=(0, 24))
        status.grid_columnconfigure(0, weight=1)
        self.progress_lbl = ctk.CTkLabel(status, text="Pronto para começar", font=self.f_small,
                                         text_color=APAGADO, anchor="w", height=20)
        self.progress_lbl.grid(row=0, column=0, sticky="w")
        self.elapsed_lbl = ctk.CTkLabel(status, text="00:00", font=self.f_num, text_color=APAGADO,
                                        anchor="e", height=20)
        self.elapsed_lbl.grid(row=0, column=1, sticky="e")
        self.progress = ctk.CTkProgressBar(status, height=6, corner_radius=3, fg_color=REGUA,
                                           progress_color=REGUA, mode="determinate")
        self.progress.set(0)
        self.progress.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        self.update_btn = ctk.CTkButton(foot, text="Atualizar", width=168, height=42, corner_radius=8,
                                        fg_color=LARANJA, hover_color=LARANJA_HOVER, text_color="#FFFFFF",
                                        text_color_disabled="#FFFFFF", font=self.f_btn,
                                        command=self._start)
        self.update_btn.grid(row=0, column=1, sticky="e")

    # --- diálogos -----------------------------------------------------------
    def _ask_choice(self, title, message, buttons, details=None):
        """Diálogo com botões próprios. O primeiro botão é a ação principal;
        o último é a resposta ao fechar a janela."""
        dlg = ctk.CTkToplevel(self)
        dlg.title(title)
        dlg.configure(fg_color=PAPEL)
        dlg.resizable(False, False)
        dlg.transient(self)
        result = {"value": buttons[-1]}

        ctk.CTkLabel(dlg, text=title, font=self.f_h2, text_color=TEXTO, anchor="w").pack(
            fill="x", padx=24, pady=(20, 6))
        ctk.CTkLabel(dlg, text=message, font=self.f_body, text_color=TEXTO, anchor="w",
                     justify="left", wraplength=500).pack(fill="x", padx=24, pady=(0, 10))
        if details:
            box = ctk.CTkTextbox(dlg, height=150, width=500, font=self.f_mono_small, fg_color="#F4F4F6",
                                 text_color=TEXTO, corner_radius=6, wrap="word", border_spacing=8)
            box.insert("1.0", details)
            box.configure(state="disabled")
            box.pack(padx=24, pady=(0, 12))

        bar = ctk.CTkFrame(dlg, fg_color=PAPEL, corner_radius=0)
        bar.pack(fill="x", padx=24, pady=(4, 20))
        widgets = []

        def choose(value):
            result["value"] = value
            dlg.destroy()

        for i, label in reversed(list(enumerate(buttons))):
            primary = i == 0
            b = ctk.CTkButton(
                bar, text=label, height=34, corner_radius=7, font=self.f_body_b if primary else self.f_body,
                fg_color=LARANJA if primary else "transparent", hover_color=LARANJA_HOVER if primary else "#F2F2F4",
                text_color="#FFFFFF" if primary else GRAFITE, border_width=0 if primary else 1,
                border_color=REGUA, width=max(110, 9 * len(label)), command=lambda v=label: choose(v))
            b.pack(side="right", padx=(8, 0))
            widgets.insert(0, b)

        dlg.protocol("WM_DELETE_WINDOW", lambda: choose(buttons[-1]))
        ico = resource_path("cntdd.ico")
        if ico and sys.platform == "win32":
            dlg.after(250, lambda: dlg.iconbitmap(ico))
        dlg.update_idletasks()
        x = self.winfo_rootx() + max(0, (self.winfo_width() - dlg.winfo_reqwidth()) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - dlg.winfo_reqheight()) // 3)
        dlg.geometry("+%d+%d" % (x, y))
        dlg.lift()
        try:
            dlg.wait_visibility()
            dlg.grab_set()
            dlg.focus_force()
        except tk.TclError:
            pass
        self._dialog = (dlg, widgets)
        self.wait_window(dlg)
        self._dialog = None
        return result["value"]

    def _offer_admin(self):
        choice = self._ask_choice(
            "Permissão de administrador",
            "O cntdd updateR foi aberto sem permissão de administrador. Sem ela, a instalação do R, "
            "do RStudio e dos outros programas pode falhar ou pedir confirmação várias vezes.\n\n"
            "Deseja reabrir o aplicativo como administrador? O Windows vai pedir sua confirmação.",
            ["Reabrir como administrador", "Continuar sem permissão"])
        if choice == "Reabrir como administrador":
            if relaunch_as_admin():
                self.destroy()
                return
            self._append_logs([("Não foi possível reabrir como administrador. "
                                "Continuando sem essa permissão.", "warn")])
        else:
            self._append_logs([("Continuando sem permissão de administrador, por escolha do usuário.",
                                "warn")])

    def _confirm_closed_programs(self):
        """Pede para fechar o RStudio e outras sessões do R antes de começar."""
        while True:
            progs = running_r_programs()
            if not progs:
                return True
            choice = self._ask_choice(
                "Feche o RStudio e o R antes de continuar",
                "Estes programas estão abertos e podem impedir a atualização de pacotes e programas "
                "(arquivos em uso não podem ser substituídos):",
                ["Verificar de novo", "Continuar assim mesmo", "Cancelar"],
                details="\n".join("\u2022 " + p for p in progs) +
                        "\n\nSalve seu trabalho, feche-os e clique em Verificar de novo.")
            if choice == "Continuar assim mesmo":
                self._append_logs([("Atualização iniciada com estes programas abertos: %s."
                                    % ", ".join(progs), "warn")])
                return True
            if choice != "Verificar de novo":
                return False

    def _ask_migrate(self, payload):
        todo, off = payload["todo"], payload["off"]
        details = ", ".join(todo)
        if off:
            details += ("\n\nNão estão no CRAN e não serão reinstalados (reinstale manualmente, "
                        "por exemplo do GitHub): " + ", ".join(off))
        choice = self._ask_choice(
            "Pacotes do R %s" % payload["source"],
            "Estes %s estavam instalados no R %s e faltam no R %s. Deseja reinstalá-los agora, "
            "a partir do CRAN? Isso pode levar alguns minutos."
            % (plural(len(todo), "pacote", "pacotes"), payload["source"], payload["current"]),
            ["Reinstalar", "Pular"], details=details)
        return choice == "Reinstalar"

    # --- registro ----------------------------------------------------------
    def _append_raw(self, items):
        self.log.configure(state="normal")
        for text, tag in items:
            self.log.insert("end", text + "\n", tag)
        self.log.configure(state="disabled")

    def _append_logs(self, items):
        self.log.configure(state="normal")
        for text, tag in items:
            if tag == "blank":
                self.log.insert("end", "\n")
                continue
            if tag == "out":
                self.log.insert("end", " " * 10 + text + "\n", "out")
            else:
                self.log.insert("end", datetime.now().strftime("%H:%M:%S") + "  ", "time")
                self.log.insert("end", ("$ " if tag == "cmd" else "") + text + "\n", tag)
        self.log.configure(state="disabled")
        self.log.see("end")

    def _jump_to_step(self, idx):
        if "step%d" % idx in self.log.mark_names():
            self.log.see("step%d" % idx)

    def _log_text(self):
        header = ("%s %s, registro de execução\nData: %s\nSistema: %s\n\n"
                  % (APP_NAME, APP_VERSION, datetime.now().strftime("%d/%m/%Y %H:%M"),
                     platform.platform()))
        return header + self.log.get("1.0", "end").rstrip() + "\n"

    def _copy_log(self):
        self.clipboard_clear()
        self.clipboard_append(self._log_text())
        self.copy_btn.configure(text="Copiado")
        self.after(1600, lambda: self.copy_btn.configure(text="Copiar"))

    def _save_log(self):
        name = "cntdd_updateR_registro_%s.txt" % datetime.now().strftime("%Y-%m-%d_%H%M")
        path = filedialog.asksaveasfilename(parent=self, title="Salvar registro", initialfile=name,
                                            defaultextension=".txt",
                                            filetypes=[("Arquivo de texto", "*.txt")])
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self._log_text())
            self._append_logs([("Registro salvo em %s" % path, "muted")])

    # --- tabela ------------------------------------------------------------
    def _set_row(self, idx, **fields):
        data = self.row_state[idx]
        data.update(fields)
        strip, cells = self.rows[idx]
        color, symbol = STATE_STYLE.get(data["state"], (APAGADO, None))
        bg = FAIXA_ATIVA if data["state"] == "running" else PAPEL
        strip.configure(bg=bg)
        for lbl in cells.values():
            if isinstance(lbl, ctk.CTkCheckBox):
                lbl.configure(bg_color=bg)
            else:
                lbl.configure(fg_color=bg)
        cells["num"].configure(text=symbol or str(idx + 1), text_color=color)
        cells["before"].configure(text=data["before"])
        cells["after"].configure(text=data["after"])
        cells["status"].configure(text=data["status"], text_color=color)

    def _initial_row(self, idx):
        step = STEPS[idx]
        opt = step.get("optional")
        status = optional_off_status(step) if opt and not self.options.get(opt) else "Aguardando"
        return dict(state="pending", before="", after="", status=status)

    def _toggle_optional(self, key, var, idx):
        self.options[key] = bool(var.get())
        prefs = load_prefs()
        prefs[key] = self.options[key]
        save_prefs(prefs)
        if not self.running:
            self.row_state[idx] = self._initial_row(idx)
            self._set_row(idx)
        self._append_logs([("%s %s: a escolha fica salva para as próximas vezes."
                            % (STEPS[idx]["item"], "marcado" if self.options[key] else "desmarcado"),
                            "muted")])

    def _reset_rows(self):
        for idx in range(len(STEPS)):
            self.row_state[idx] = self._initial_row(idx)
            self._set_row(idx)

    # --- execução ----------------------------------------------------------
    def _start(self):
        if self.running:
            return
        if not self._confirm_closed_programs():
            return
        self.running = True
        self.started_at = time.time()
        self.notes = []
        self._reset_rows()
        self.table_title.configure(text="O que está sendo feito no seu computador")
        self.result_lbl.configure(text="Em andamento. As versões aparecem aqui à medida que cada etapa termina.",
                                  text_color=APAGADO)
        self.update_btn.configure(state="disabled", text="Atualizando\u2026", fg_color="#F6A877")
        self.progress.set(0)
        self.progress.configure(progress_color=LARANJA)
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self._append_logs([("Início da atualização (%s %s)" % (APP_NAME, APP_VERSION), "head")])
        for box in self.opt_boxes.values():
            box.configure(state="disabled")
        self.worker = UpdateWorker(self.events, options=self.options)
        threading.Thread(target=self.worker.run, daemon=True).start()
        self._tick()

    def _tick(self):
        if not self.running:
            return
        el = int(time.time() - self.started_at)
        self.elapsed_lbl.configure(text="%02d:%02d" % (el // 60, el % 60))
        self.after(1000, self._tick)

    def _poll(self):
        logs = []
        try:
            for _ in range(500):
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "log":
                    logs.append((ev[1], ev[2]))
                    continue
                if logs:
                    self._append_logs(logs)
                    logs = []
                if kind == "row":
                    self._set_row(ev[1], **ev[2])
                elif kind == "step":
                    self.log.mark_set("step%d" % ev[1], "end-1c")
                    self.log.mark_gravity("step%d" % ev[1], "left")
                elif kind == "progress":
                    self.progress.set(max(0.0, min(1.0, ev[1])))
                    self.progress_lbl.configure(text=ev[2], text_color=TEXTO)
                elif kind == "note":
                    self.notes.append(ev[1])
                elif kind == "ask":
                    _, ask_kind, payload, holder = ev
                    if ask_kind == "migrate":
                        holder["answer"] = self._ask_migrate(payload)
                    holder["event"].set()
                elif kind == "no_winget":
                    if messagebox.askyesno(
                            "Winget não encontrado",
                            "O winget, gerenciador de pacotes do Windows, não foi encontrado.\n\n"
                            "Ele faz parte do App Installer da Microsoft Store. "
                            "Deseja abrir a página do App Installer agora?", parent=self):
                        open_url(STORE_APP_INSTALLER)
                elif kind == "fatal":
                    messagebox.showerror(ev[1], ev[2], parent=self)
                elif kind == "finished":
                    self._finish()
        except queue.Empty:
            pass
        if logs:
            self._append_logs(logs)
        self.after(60, self._poll)

    def _finish(self):
        self.running = False
        for box in self.opt_boxes.values():
            box.configure(state="normal")
        el = int(time.time() - self.started_at)
        tempo = "%02d:%02d" % (el // 60, el % 60)
        self.elapsed_lbl.configure(text=tempo)
        self.update_btn.configure(state="normal", text="Atualizar", fg_color=LARANJA)
        self.table_title.configure(text="O que foi feito no seu computador")

        summary, counts = summarize(self.row_state)
        errors, warns = counts["error"], counts["warn"]
        color = VERMELHO if errors else (AMBAR if warns else VERDE)
        self.result_lbl.configure(text=summary, text_color=color)

        if self.worker is not None and self.worker.cancelled:
            self.progress_lbl.configure(text="Atualização interrompida", text_color=AMBAR)
            return
        if not errors:
            self.progress.set(1.0)
        if errors:
            self.progress_lbl.configure(text="Atualização concluída com falhas, veja o registro",
                                        text_color=color)
        elif warns:
            self.progress_lbl.configure(text="Atualização concluída com avisos, veja o registro",
                                        text_color=color)
        else:
            self.progress_lbl.configure(text="Atualização concluída em %s" % tempo, text_color=VERDE)

        self._append_logs([("", "blank"), ("Resumo: %s Tempo total: %s." % (summary, tempo),
                                           "err" if errors else ("warn" if warns else "ok"))]
                          + [(n, "info") for n in self.notes])
        body = "\n".join(summary_lines(self.row_state, self.notes))
        if errors:
            messagebox.showwarning("Atualização concluída com falhas",
                                   body + "\n\nVeja o registro detalhado para entender o que falhou.",
                                   parent=self)
        else:
            messagebox.showinfo("Atualização concluída", body, parent=self)

    def _on_close(self):
        if self.running:
            if not messagebox.askyesno(
                    "Atualização em andamento",
                    "Uma atualização está em andamento. Sair agora pode deixar uma instalação "
                    "incompleta.\n\nDeseja interromper e fechar?", parent=self):
                return
            if self.worker:
                self.worker.cancel()
        self.destroy()


# ---------------------------------------------------------------------------
# Modo silencioso (sem janela), para laboratórios
# ---------------------------------------------------------------------------

def run_silent(log_path=None, options=None):
    if not log_path:
        base = os.path.join(os.environ.get("ProgramData") or tempfile.gettempdir(), "cntdd_updateR")
        os.makedirs(base, exist_ok=True)
        log_path = os.path.join(base, "registro_%s.txt" % datetime.now().strftime("%Y-%m-%d_%H%M%S"))
    else:
        folder = os.path.dirname(os.path.abspath(log_path))
        os.makedirs(folder, exist_ok=True)

    with open(log_path, "w", encoding="utf-8") as fh:
        def write(text, tag="info"):
            fh.write(format_log(text, tag) + "\n")
            fh.flush()

        fh.write("%s %s, registro de execução (modo silencioso)\nData: %s\nSistema: %s\n\n"
                 % (APP_NAME, APP_VERSION, datetime.now().strftime("%d/%m/%Y %H:%M"), platform.platform()))
        if not is_admin():
            write("Sem permissão de administrador. No modo silencioso, execute o aplicativo a partir "
                  "de um prompt de comando aberto como administrador.", "err")
            return EXIT_NO_ADMIN
        progs = running_r_programs()
        if progs:
            write("Programas abertos que podem impedir a atualização: %s." % ", ".join(progs), "warn")

        options = options or default_options()
        write("Rtools: %s." % ("incluído" if options.get("rtools") else
                               "pulado (opcional; use --rtools para incluir)"), "info")
        events = queue.Queue()
        worker = UpdateWorker(events, interactive=False, options=options)
        threading.Thread(target=worker.run, daemon=True).start()
        row_state = [dict(state="pending", before="", after="", status="Aguardando") for _ in STEPS]
        notes, no_winget = [], False
        started = time.time()
        while True:
            ev = events.get()
            kind = ev[0]
            if kind == "log":
                write(ev[1], ev[2])
            elif kind == "row":
                row_state[ev[1]].update(ev[2])
            elif kind == "note":
                notes.append(ev[1])
            elif kind == "no_winget":
                no_winget = True
            elif kind == "fatal":
                write("%s: %s" % (ev[1], ev[2].replace("\n", " ")), "err")
            elif kind == "finished":
                break

        summary, counts = summarize(row_state)
        el = int(time.time() - started)
        write("", "blank")
        write("Resumo: %s Tempo total: %02d:%02d." % (summary, el // 60, el % 60), "head")
        for line in summary_lines(row_state, notes):
            write(line, "out")
        if no_winget:
            return EXIT_NO_WINGET
        if counts["error"]:
            return EXIT_FAIL
        if counts["warn"]:
            return EXIT_WARN
        return EXIT_OK


def main():
    args = sys.argv[1:]
    lowered = [a.lower() for a in args]
    if any(a in ("--silencioso", "/silencioso", "--silent", "/s") for a in lowered):
        log_path = None
        for i, a in enumerate(args):
            if a.lower().startswith("--registro="):
                log_path = a.split("=", 1)[1].strip('"')
            elif a.lower() == "--registro" and i + 1 < len(args):
                log_path = args[i + 1]
        options = default_options()
        if "--rtools" in lowered:
            options["rtools"] = True
        elif "--sem-rtools" in lowered:
            options["rtools"] = False
        sys.exit(run_silent(log_path, options))
    if not route_start(args):
        return
    ctk.set_appearance_mode("light")
    app = UpdaterApp()
    app.mainloop()


if __name__ == "__main__":
    main()
