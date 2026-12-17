"""Gerador do Instalador Windows Único (.exe) para o Editor PDF AA Santos.

Compila o assistente gráfico nativo (WinForms .NET 4.8 x64, presente nativamente no Windows 10/11)
e embute todo o pacote compilado do aplicativo + desinstalador em um único arquivo:
    dist/Instalador_Editor_PDF_AA_Santos_v1.0.0.exe
"""

from __future__ import annotations

import hashlib
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from editor_pdf_diego import APP_NAME, APP_VERSION
from editor_pdf_diego.ui.themes import generate_app_ico_file

CSC_PATH = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
MAGIC_FOOTER = b"EDPDSETUP1"


def _compile_csharp(
    source_files: list[Path],
    output_exe: Path,
    icon_ico: Path,
    manifest_path: Path,
    extra_refs: list[str] | None = None,
) -> None:
    if not CSC_PATH.exists():
        raise FileNotFoundError(f"Compilador C# nativo do Windows não encontrado em: {CSC_PATH}")

    output_exe.parent.mkdir(parents=True, exist_ok=True)
    refs = [
        "System.dll",
        "System.Core.dll",
        "System.Drawing.dll",
        "System.Windows.Forms.dll",
        *(extra_refs or []),
    ]
    cmd = [
        str(CSC_PATH),
        "/nologo",
        "/optimize+",
        "/codepage:65001",
        "/target:winexe",
        "/platform:x64",
        f"/out:{output_exe}",
        f"/win32icon:{icon_ico}",
        f"/win32manifest:{manifest_path}",
        *[f"/r:{r}" for r in refs],
        *[str(src) for src in source_files],
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(
            f"Falha ao compilar {source_files[0].name} (código {proc.returncode}):\n"
            f"{proc.stdout}\n{proc.stderr}"
        )


def main() -> int:
    app_dist_dir = ROOT / "dist" / APP_NAME
    main_app_exe = app_dist_dir / f"{APP_NAME}.exe"
    if not main_app_exe.exists():
        print("[installer] Pacote dist não encontrado. Executando build_exe.py primeiro...")
        rc = subprocess.call([sys.executable, str(ROOT / "build_exe.py")], cwd=str(ROOT))
        if rc != 0:
            return rc

    ico_path = ROOT / "assets" / "app_icon.ico"
    generate_app_ico_file(str(ico_path))

    installer_src_dir = ROOT / "installer"
    manifest_path = installer_src_dir / "app.manifest"
    uninstaller_cs = installer_src_dir / "Uninstaller.cs"
    wizard_cs = installer_src_dir / "SetupWizard.cs"

    stage_dir = ROOT / "build" / "installer_stage"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    # 0. Gera arquivo C# de versão dinâmica a partir de APP_VERSION
    v_parts = [int(p) for p in APP_VERSION.strip().split(".") if p.isdigit()]
    while len(v_parts) < 4:
        v_parts.append(0)
    ver_4 = ".".join(str(x) for x in v_parts[:4])
    version_cs = stage_dir / "BuildMeta.cs"
    version_cs.write_text(
        "using System.Reflection;\n"
        f'[assembly: AssemblyVersion("{ver_4}")]\n'
        f'[assembly: AssemblyFileVersion("{ver_4}")]\n'
        "namespace EditorPdfAASantosInstaller {\n"
        f'    internal static class BuildMeta {{ public const string AppVersion = "{APP_VERSION}"; }}\n'
        "}\n",
        encoding="utf-8",
    )

    # 1. Compila o Desinstalador e copia para dentro da pasta do aplicativo
    uninstaller_name = f"Desinstalar {APP_NAME}.exe"
    uninstaller_exe = stage_dir / uninstaller_name
    print(f"[installer] Compilando desinstalador: {uninstaller_name}")
    _compile_csharp([uninstaller_cs, version_cs], uninstaller_exe, ico_path, manifest_path)
    shutil.copy2(uninstaller_exe, app_dist_dir / uninstaller_name)

    # 2. Compila o Assistente Gráfico de Instalação (SetupStub.exe)
    stub_exe = stage_dir / "SetupStub.exe"
    print("[installer] Compilando assistente gráfico de instalação (SetupWizard)...")
    _compile_csharp(
        [wizard_cs, version_cs],
        stub_exe,
        ico_path,
        manifest_path,
        extra_refs=["System.IO.Compression.dll", "System.IO.Compression.FileSystem.dll"],
    )

    # 3. Empacota toda a árvore dist/Editor de PDF do Diego em ZIP comprimido
    payload_zip = stage_dir / "payload.zip"
    all_files = sorted(p for p in app_dist_dir.rglob("*") if p.is_file())
    print(f"[installer] Comprimindo {len(all_files)} arquivos do aplicativo (isso leva ~20-40s)...")
    with zipfile.ZipFile(payload_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for idx, file_path in enumerate(all_files, start=1):
            arcname = file_path.relative_to(app_dist_dir).as_posix()
            zf.write(file_path, arcname=arcname)
            if idx % 250 == 0 or idx == len(all_files):
                print(f"  -> {idx}/{len(all_files)} arquivos comprimidos...")

    # 4. Une SetupStub.exe + payload.zip + rodapé indexado de 26 bytes em um único .exe distribuível
    safe_name = APP_NAME.replace(" ", "_")
    installer_filename = f"Instalador_{safe_name}_v{APP_VERSION}.exe"
    final_installer = ROOT / "dist" / installer_filename
    if final_installer.exists():
        final_installer.unlink()

    stub_size = stub_exe.stat().st_size
    zip_size = payload_zip.stat().st_size
    footer = struct.pack("<QQ10s", stub_size, zip_size, MAGIC_FOOTER)

    print(f"[installer] Montando instalador único: {final_installer.name}")
    with open(final_installer, "wb") as out_f:
        with open(stub_exe, "rb") as sf:
            shutil.copyfileobj(sf, out_f, length=1024 * 1024)
        with open(payload_zip, "rb") as zf:
            shutil.copyfileobj(zf, out_f, length=1024 * 1024)
        out_f.write(footer)

    # 5. Valida integridade interna do pacote embutido
    verify_proc = subprocess.run([str(final_installer), "--verify-payload"])
    if verify_proc.returncode != 0:
        print(f"[installer] ERRO: verificação de integridade retornou código {verify_proc.returncode}")
        return verify_proc.returncode

    # 6. Gera arquivo de checksum SHA-256 para validação segura no auto-atualizador via GitHub Releases
    sha = hashlib.sha256()
    with open(final_installer, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            sha.update(chunk)
    sha_hex = sha.hexdigest()
    sha_file = final_installer.with_name(final_installer.name + ".sha256")
    sha_file.write_text(f"{sha_hex}  {final_installer.name}\n", encoding="utf-8")

    # Limpa payload temporário para economizar espaço em disco
    payload_zip.unlink(missing_ok=True)

    final_mb = final_installer.stat().st_size / (1024 * 1024)
    print(f"[installer] SHA-256 gerado: {sha_file.name} ({sha_hex[:16]}...)")
    print(f"[installer] SUCESSO! Instalador pronto ({final_mb:.1f} MB): {final_installer}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
