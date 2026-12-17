# -*- mode: python ; coding: utf-8 -*-
import os

block_cipher = None

_ROOT = os.path.dirname(os.path.abspath(SPEC))

datas = [
    ('web/index.html', 'web'),
    ('web/app.js', 'web'),
    ('web/style.css', 'web'),
    ('assets/ledger.ico', 'assets'),
    ('assets/ledger.png', 'assets'),
    ('assets/ledger.png', 'web'),
]

from PyInstaller.utils.hooks import collect_all
_wv_datas, _wv_binaries, _wv_hidden = collect_all('webview')
datas += _wv_datas
_hidden = ['db', 'server', 'app_version', 'exporter', 'backup', 'attachments', 'pystray._win32', 'PIL', 'openpyxl',
           'webview', 'webview.platforms.edgechromium', 'clr', 'pythonnet', 'clr_loader']
_hidden += _wv_hidden

a = Analysis(
    ['main.py'],
    pathex=[os.path.dirname(os.path.abspath(SPEC))],
    binaries=_wv_binaries,
    datas=datas,
    hiddenimports=_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['numpy', 'matplotlib', 'scipy'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='行政助手',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(_ROOT, 'assets', 'ledger.ico'),
    version=os.path.join(_ROOT, 'version_info.txt'),
)
