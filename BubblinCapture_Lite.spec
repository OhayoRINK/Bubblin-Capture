import os

_ROOT = os.path.abspath(SPECPATH)

datas = [
    (os.path.join(_ROOT, "BubblinCapture.ico"), "."),
    (os.path.join(_ROOT, "new icon.png"), "."),
]
binaries = []
hiddenimports = ["pystray._win32", "PIL._tkinter_finder"]

a = Analysis(
    [os.path.join(_ROOT, "BubblinCapture.py")],
    pathex=[_ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PyQt5",
        "scipy",
        "IPython",
        "pytest",
        "tensorflow",
        "keras",
        "torch",
        "torchvision",
        "torchaudio",
        "sympy",
        "numba",
        "rapidocr_onnxruntime",
        "onnxruntime",
        "cv2",
        "pyclipper",
        "shapely",
    ],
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
    name="BubblinCapture_Lite",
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
    icon=[os.path.join(_ROOT, "BubblinCapture.ico")],
)
