# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=['webview.platforms.cocoa'],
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
    name='MemoNote',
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
)
app = BUNDLE(
    exe,
    name='MemoNote.app',
    icon=None,
    bundle_identifier='com.germankhazaymiya.memonote',
    version='1.0.0',
    info_plist={
        'CFBundleDisplayName': 'MemoNote',
        'CFBundleName': 'MemoNote',
        'CFBundleShortVersionString': '1.0.0',
        'CFBundleVersion': '1',
        'LSMinimumSystemVersion': '12.0',
        'NSMicrophoneUsageDescription': 'MemoNote usa il microfono solo per dettatura, trascrizione e registrazioni MemoRepetition.',
        'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True},
    },
)
