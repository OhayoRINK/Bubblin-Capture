import os
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

_ROOT = os.path.abspath(SPECPATH)

datas = [
    (os.path.join(_ROOT, "BubblinCapture.ico"), "."),
    (os.path.join(_ROOT, "new icon.png"), "."),
    (os.path.join(_ROOT, "assets", "ocr_models"), "ocr_models"),
]
binaries = []
hiddenimports = ["pystray._win32", "PIL._tkinter_finder", "cv2", "pyclipper", "shapely"]

datas += collect_data_files("rapidocr_onnxruntime")
binaries += collect_dynamic_libs("onnxruntime")
hiddenimports += collect_submodules("rapidocr_onnxruntime")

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
    ],
    noarchive=False,
    optimize=0,
)

_DROP_BIN_SUBSTRS = (
    "onnxruntime_providers_cuda",
    "onnxruntime_providers_tensorrt",
    "opencv_videoio_ffmpeg",
)
a.binaries = [
    b for b in a.binaries if not any(sub in b[0].lower() for sub in _DROP_BIN_SUBSTRS)
]
a.datas = [
    d
    for d in a.datas
    if not (
        d[0].replace("/", "\\").lower().startswith("rapidocr_onnxruntime\\models\\")
        and d[0].lower().endswith(".onnx")
    )
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="BubblinCapture",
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
