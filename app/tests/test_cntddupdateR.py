# -*- coding: utf-8 -*-
"""Testes das funções que interpretam a saída do winget, do Quarto e do R.

Executar a partir da raiz do repositório:  python -m pytest app/tests
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cntddupdateR as app  # noqa: E402


def test_vkey_ordena_versoes_numericamente():
    assert app.vkey("4.10.0") > app.vkey("4.9.3")
    assert app.vkey("v2025.10") == (2025, 10)
    assert app.vkey(None) == ()


def test_winget_list_com_versao_disponivel():
    saida = ("Nome                 Id          Versão  Disponível Origem\n"
             "--------------------------------------------------------\n"
             "R for Windows 4.4.1  RProject.R  4.4.1   4.5.2      winget\n")
    assert app.parse_winget_list(saida, "RProject.R") == ("4.4.1", "4.5.2")


def test_winget_list_sem_atualizacao_e_id_parecido():
    saida = "Rtools 4.5  RProject.Rtools  4.5.6608.6492  winget\n"
    assert app.parse_winget_list(saida, "RProject.Rtools") == ("4.5.6608.6492", None)
    # "RProject.R" não pode casar com "RProject.Rtools"
    assert app.parse_winget_list(saida, "RProject.R") == (None, None)


def test_winget_list_varias_versoes_instaladas():
    saida = ("R for Windows 4.4.1  RProject.R  4.4.1  4.5.2  winget\n"
             "R for Windows 4.5.2  RProject.R  4.5.2  winget\n")
    assert app.parse_winget_list(saida, "RProject.R") == ("4.5.2", "4.5.2")


def test_quarto_list_tools():
    nao = "tinytex                   Not installed     ---           v2025.10\n"
    sim = "tinytex                   Up to date        v2025.10      v2025.10\n"
    nova = "tinytex                   Update available  v2024.11      v2025.10\n"
    assert app.parse_quarto_tools(nao) == ("Not installed", None, "v2025.10")
    assert app.parse_quarto_tools(sim) == ("Up to date", "v2025.10", "v2025.10")
    assert app.parse_quarto_tools(nova) == ("Update available", "v2024.11", "v2025.10")
    assert app.parse_quarto_tools("chromium  Not installed  ---  869685\n") == (None, None, None)


def test_marcadores_do_r():
    saida = "texto qualquer\nCNTDD_N 2\nCNTDD_PKG dplyr 1.1.3 1.1.4\nCNTDD_PKG rlang 1.1.4 1.1.6\nCNTDD_MISSING \n"
    m = app.markers(saida)
    assert m["CNTDD_N"] == [["2"]]
    assert m["CNTDD_PKG"][1] == ["rlang", "1.1.4", "1.1.6"]
    assert app.marker_value(m, "CNTDD_N") == "2"
    assert app.marker_value(m, "CNTDD_MISSING") == "NA"
    assert app.marker_value(m, "CNTDD_INEXISTENTE") == "NA"


def test_limpeza_da_saida():
    assert app.clean_line("  -  ") is None
    assert app.clean_line("\\") is None
    assert app.clean_line("  \u2588\u2588\u2588\u2592\u2592  40.0 MB / 85.1 MB") is None
    assert app.clean_line("\x1b[0GBaixando\rInstalado com sucesso") == "Instalado com sucesso"
    assert app.clean_line("==========") is None


def test_pacote_concluido_em_ingles_e_portugues():
    assert app.PKG_DONE_RE.search("package \u2018dplyr\u2019 successfully unpacked and MD5 sums checked")
    assert app.PKG_DONE_RE.search("pacote \u2018data.table\u2019 desempacotado com sucesso e somas MD5 verificadas")
    assert app.PKG_DONE_RE.search("* DONE (fixest)").group(2) == "fixest"


def test_codigo_r_gerado_sem_marcadores_pendentes():
    assert app.r_quote(r"C:\Program Files\R") == "'C:/Program Files/R'"
    assert app.r_quote("D'Avila") == "'D\\'Avila'"
    for codigo in (app.r_info("quarto"), app.r_after("quarto"),
                   app.r_migrate_scan([("4.4.1", "4.4", r"C:\Program Files\R\R-4.4.1\library")]),
                   app.r_migrate_install(["praise", "dplyr"]), app.r_verify(app.R_PACKAGES)):
        assert "@@" not in codigo
        assert '"' not in codigo  # o R recebe o código entre aspas duplas na linha de comando
    assert app.CRAN_URL in app.r_info("quarto")


def test_etapas_completas():
    tipos = {"winget", "tinytex", "migrate", "cran_update", "rpkg", "verify"}
    for etapa in app.STEPS:
        assert etapa["kind"] in tipos
        assert etapa["item"] and etapa["origem"] and etapa["comandos"]
    assert app.R_PACKAGES == ["tidyverse", "contabilidados", "quarto"]
    assert app.winget_meaning(0x8A15002B) == "nenhuma atualização disponível"


def test_resumo_final():
    linhas = [dict(state="ok", before="4.4.1", after="4.5.2", status="Atualizado"),
              dict(state="same", before="3.10", after="3.10", status="Já estava em dia"),
              dict(state="warn", before="", after="6 de 7 ok", status="1 problema")]
    texto, contagem = app.summarize(linhas)
    assert contagem["ok"] == 1 and contagem["warn"] == 1
    assert texto == "1 item instalado ou atualizado, 1 já em dia, 1 com aviso."
    resumo = app.summary_lines(linhas, ["Nota."])
    assert resumo[0] == "R: 4.4.1 \u2192 4.5.2 (atualizado)"
    assert resumo[1] == "RStudio: 3.10 (já estava em dia)"
    assert resumo[2] == "Rtools: 6 de 7 ok (1 problema)"
    assert resumo[-1] == "Nota."


def test_formato_do_registro():
    assert app.format_log("", "blank") == ""
    assert app.format_log("saída", "out") == " " * 10 + "saída"
    assert app.format_log("winget --version", "cmd").endswith("  $ winget --version")


def test_tarefa_agendada_elevada_e_com_caminho_escapado():
    exe = r"C:\Program Files\cntdd updateR & cia\cntddupdateR.exe"
    conteudo = app.task_xml(exe, "S-1-5-21-1-2-3-1001")
    assert "<RunLevel>HighestAvailable</RunLevel>" in conteudo
    assert "<LogonType>InteractiveToken</LogonType>" in conteudo
    assert "<UserId>S-1-5-21-1-2-3-1001</UserId>" in conteudo
    assert "<Command>C:\\Program Files\\cntdd updateR &amp; cia\\cntddupdateR.exe</Command>" in conteudo
    assert "<Arguments>--executar</Arguments>" in conteudo
    assert "<WorkingDirectory>C:\\Program Files\\cntdd updateR &amp; cia</WorkingDirectory>" in conteudo
    from xml.dom import minidom
    minidom.parseString(conteudo.split("\n", 1)[1])  # XML bem formado


def test_instala_so_quando_falta_ou_esta_desatualizado():
    assert app.needs_install(None, "2.0.1")
    assert app.needs_install("2.0.0", "2.0.1")
    assert not app.needs_install("2.0.1", "2.0.1")
    assert not app.needs_install("2.1.0", "2.0.1")  # versão baixada mais antiga não rebaixa


def test_atalhos_com_aspas_simples_no_caminho():
    script = app.shortcut_script(r"C:\Users\D'Ávila\cntddupdateR.exe")
    assert "$lnk.TargetPath = 'C:\\Users\\D''Ávila\\cntddupdateR.exe'" in script
    assert "GetFolderPath('Desktop')" in script and "GetFolderPath('Programs')" in script
    remover = app.shortcut_script(r"C:\x\cntddupdateR.exe", remove=True)
    assert "Remove-Item" in remover and "CreateShortcut" not in remover


def test_fora_do_executavel_abre_a_janela_direto():
    # rodando como script (não compilado), não há instalação nem tarefa
    assert app.route_start([]) is True


def test_rtools_e_opcional():
    rtools = [s for s in app.STEPS if s["item"] == "Rtools"][0]
    assert rtools["optional"] == "rtools"
    assert sum(1 for s in app.STEPS if s.get("optional")) == 1


def test_rtools_padrao_segue_escolha_salva_ou_instalacao():
    assert app.default_options(prefs={}, rtools_found=False) == {"rtools": False}
    assert app.default_options(prefs={}, rtools_found=True) == {"rtools": True}
    assert app.default_options(prefs={"rtools": False}, rtools_found=True) == {"rtools": False}
    assert app.default_options(prefs={"rtools": True}, rtools_found=False) == {"rtools": True}


def test_verificacao_so_compila_com_rtools():
    assert "SHLIB" in app.r_verify(["tidyverse"], build=True)
    sem = app.r_verify(["tidyverse"], build=False)
    assert "SHLIB" not in sem and "CNTDD_PKGOK" in sem


def test_plano_mostra_rtools_opcional():
    textos = " ".join(t for t, _ in app.plan_lines({"rtools": False}))
    assert "Rtools" in textos and "não marcado, será pulado" in textos
    textos = " ".join(t for t, _ in app.plan_lines({"rtools": True}))
    assert "marcado, será incluído" in textos


def _rodar_worker(opcoes, monkeypatch):
    import queue
    eventos = queue.Queue()
    w = app.UpdateWorker(eventos, interactive=False, options=opcoes)
    chamadas = []
    monkeypatch.setattr(w, "check_winget", lambda: True)
    monkeypatch.setattr(w, "step_winget_pkg", lambda i: chamadas.append(app.STEPS[i]["item"]))
    monkeypatch.setattr(w, "step_tinytex", lambda i: None)
    monkeypatch.setattr(w, "step_verify", lambda i: None)
    monkeypatch.setattr(w, "get_rscript", lambda: None)
    monkeypatch.setattr(app, "is_admin", lambda: True)
    w.run()
    linhas = []
    while not eventos.empty():
        linhas.append(eventos.get())
    return chamadas, linhas


def test_worker_pula_rtools_desmarcado(monkeypatch):
    chamadas, eventos = _rodar_worker({"rtools": False}, monkeypatch)
    assert "Rtools" not in chamadas and "R" in chamadas and "Quarto" in chamadas
    idx = [s["item"] for s in app.STEPS].index("Rtools")
    assert ("row", idx, {"state": "off", "status": "Não marcado (opcional)"}) in eventos
    chamadas, _ = _rodar_worker({"rtools": True}, monkeypatch)
    assert "Rtools" in chamadas


def test_rtools_desmarcado_nao_conta_como_nao_executado():
    estados = [dict(state="ok", before="", after="", status="")] * 3 + \
              [dict(state="off", before="", after="", status="Não marcado (opcional)")]
    texto, contagem = app.summarize(estados)
    assert contagem["skipped"] == 0 and "não executado" not in texto
