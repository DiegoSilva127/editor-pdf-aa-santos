"""Script de empacotamento Windows (.exe) para o Editor de PDF do Diego via PyInstaller."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from editor_pdf_diego import APP_AUTHOR, APP_DESCRIPTION, APP_NAME, APP_VERSION
from editor_pdf_diego.ui.themes import generate_app_ico_file


def _version_tuple(ver: str) -> tuple[int, int, int, int]:
    parts = [int(p) for p in ver.strip().split(".") if p.isdigit()]
    while len(parts) < 4:
        parts.append(0)
    return (parts[0], parts[1], parts[2], parts[3])


_VT = _version_tuple(APP_VERSION)

VERSION_INFO_TEMPLATE = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={_VT},
    prodvers={_VT},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '041604B0',
        [
          StringStruct('CompanyName', '{APP_AUTHOR}'),
          StringStruct('FileDescription', '{APP_NAME} — {APP_DESCRIPTION[:90]}'),
          StringStruct('FileVersion', '{APP_VERSION}.0'),
          StringStruct('InternalName', '{APP_NAME}'),
          StringStruct('LegalCopyright', 'Licenciamento Próprio Ilimitado — {APP_AUTHOR}'),
          StringStruct('OriginalFilename', '{APP_NAME}.exe'),
          StringStruct('ProductName', '{APP_NAME}'),
          StringStruct('ProductVersion', '{APP_VERSION}.0')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1046, 1200])])
  ]
)
"""


def main() -> int:
    ico_path = ROOT / "assets" / "app_icon.ico"
    generate_app_ico_file(str(ico_path))
    print(f"[build] Ícone gerado: {ico_path}")

    ver_file = ROOT / "build" / "version_info.txt"
    ver_file.parent.mkdir(parents=True, exist_ok=True)
    ver_file.write_text(VERSION_INFO_TEMPLATE, encoding="utf-8")

    # Localiza pasta de dados do rapidocr (modelos ONNX + yamls) para embarcar 100% offline
    import rapidocr

    rapidocr_dir = Path(rapidocr.__file__).resolve().parent

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name",
        APP_NAME,
        "--icon",
        str(ico_path),
        "--version-file",
        str(ver_file),
        "--paths",
        str(SRC),
        "--add-data",
        f"{rapidocr_dir / 'models'};rapidocr/models",
        "--add-data",
        f"{rapidocr_dir / 'config.yaml'};rapidocr",
        "--add-data",
        f"{rapidocr_dir / 'default_models.yaml'};rapidocr",
        "--hidden-import",
        "pyhanko.sign.signers",
        "--hidden-import",
        "pyhanko.sign.validation",
        "--hidden-import",
        "pyhanko.stamp",
        "--hidden-import",
        "onnxruntime",
        "--hidden-import",
        "rapidocr",
        "--hidden-import",
        "cv2",
        "--hidden-import",
        "pdfplumber",
        "--hidden-import",
        "docx",
        "--hidden-import",
        "openpyxl",
        "--hidden-import",
        "pptx",
        "--hidden-import",
        "PIL.ImageCms",
        "--hidden-import",
        "PIL._imagingcms",
        "--hidden-import",
        "certifi",
        "--collect-data",
        "certifi",
        "--exclude-module",
        "PySide6.QtWebEngineCore",
        "--exclude-module",
        "PySide6.QtWebEngineWidgets",
        "--exclude-module",
        "PySide6.QtWebEngineQuick",
        "--exclude-module",
        "PySide6.Qt3DCore",
        "--exclude-module",
        "PySide6.Qt3DRender",
        "--exclude-module",
        "PySide6.QtQuick",
        "--exclude-module",
        "PySide6.QtQuickWidgets",
        "--exclude-module",
        "PySide6.QtQml",
        "--exclude-module",
        "PySide6.QtMultimedia",
        "--exclude-module",
        "PySide6.QtDesigner",
        "--exclude-module",
        "PySide6.QtSql",
        "--exclude-module",
        "PySide6.QtTest",
        "--exclude-module",
        "PySide6.QtCharts",
        "--exclude-module",
        "PySide6.QtDataVisualization",
        "--exclude-module",
        "PySide6.QtGraphs",
        "--exclude-module",
        "PySide6.QtPdf",
        "--exclude-module",
        "PySide6.QtPdfWidgets",
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "scipy",
        "--exclude-module",
        "tkinter",
        str(ROOT / "app_main.py"),
    ]

    print("[build] Executando PyInstaller...")
    proc = subprocess.run(cmd, cwd=str(ROOT))
    if proc.returncode != 0:
        print(f"[build] FALHOU com código {proc.returncode}")
        return proc.returncode

    exe_path = ROOT / "dist" / APP_NAME / f"{APP_NAME}.exe"
    print(f"[build] SUCESSO! Executável pronto em: {exe_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
