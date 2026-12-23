# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[('templates', 'templates'), ('static', 'static')],
    hiddenimports=[
        'waitress', 'segno',
        'pystray', 'pystray._win32',
        'PIL', 'PIL.Image', 'PIL.ImageDraw', 'PIL.ImageFont', 'PIL.ImageOps',
        'six', 'openpyxl', 'pdf2docx', 'docx',
        'pythoncom', 'win32com', 'win32com.client', 'pywintypes'
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'matplotlib', 'scipy', 'pandas', 'IPython', 'notebook',
        'pytest', 'unittest', 'pydoc', 'doctest', 'ensurepip',
        'idlelib', 'turtledemo', 'test'
    ],
    noarchive=False,
    optimize=1,
)

# Remove binários pesados não utilizados (codec de vídeo FFmpeg do OpenCV ~29MB e AVIF do Pillow ~7.5MB)
_EXCLUDED_BINARY_PATTERNS = (
    'opencv_videoio_ffmpeg',
    '_avif',
)
a.binaries = [
    b for b in a.binaries
    if not any(pat in b[0].lower() for pat in _EXCLUDED_BINARY_PATTERNS)
]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='RCPDFTool',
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
    icon='static/app_icon.ico',
)
