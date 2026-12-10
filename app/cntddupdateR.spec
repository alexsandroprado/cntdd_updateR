# -*- mode: python ; coding: utf-8 -*-
#
# cntdd updateR: gera um único arquivo dist\cntddupdateR.exe
#
# No Windows, dentro da pasta app:
#   pip install -r requirements.txt
#   pyinstaller --noconfirm cntddupdateR.spec
#
# A versão vem de APP_VERSION, em cntddupdateR.py, e é gravada nas propriedades do
# executável (Nome do produto e Versão do produto), como exige a SignPath Foundation.

import re

from PyInstaller.utils.hooks import collect_data_files

PRODUTO = 'cntdd updateR'
with open('cntddupdateR.py', encoding='utf-8') as fh:
    VERSAO = re.search(r'^APP_VERSION = "(.+?)"', fh.read(), re.M).group(1)
numeros = tuple((list(map(int, re.findall(r'\d+', VERSAO))) + [0, 0, 0, 0])[:4])

try:  # o módulo de versão do Windows só existe quando o PyInstaller roda no Windows
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)
except ImportError:
    VSVersionInfo = None

info_versao = None if VSVersionInfo is None else VSVersionInfo(
    ffi=FixedFileInfo(filevers=numeros, prodvers=numeros, mask=0x3F, flags=0x0,
                      OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable('041604B0', [
            StringStruct('CompanyName', 'contabiliDados UFERSA'),
            StringStruct('FileDescription', PRODUTO),
            StringStruct('FileVersion', VERSAO),
            StringStruct('InternalName', 'cntddupdateR'),
            StringStruct('LegalCopyright', 'Alexsandro Prado. Licença MIT.'),
            StringStruct('OriginalFilename', 'cntddupdateR.exe'),
            StringStruct('ProductName', PRODUTO),
            StringStruct('ProductVersion', VERSAO),
        ])]),
        VarFileInfo([VarStruct('Translation', [0x0416, 1200])]),
    ],
)

datas = [('cntdd.ico', '.'), ('image.png', '.')]
datas += collect_data_files('customtkinter')  # temas e fontes do CustomTkinter

a = Analysis(
    ['cntddupdateR.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='cntddupdateR',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['cntdd.ico'],
    version=info_versao,
)
