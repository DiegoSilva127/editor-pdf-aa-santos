"""Testes automatizados do motor e diálogo de auto-atualização via GitHub Releases."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from editor_pdf_diego import GITHUB_OWNER, GITHUB_REPO, GITHUB_REPO_FULL
from editor_pdf_diego.core.update_engine import (
    UpdateCheckError,
    UpdateInfo,
    _build_ssl_context,
    _build_update_info_from_web_tag,
    download_update_installer,
    format_bytes,
    is_newer_version,
    normalize_version,
    parse_github_release_payload,
    parse_version,
)
from editor_pdf_diego.ui.update_dialog import UpdateAvailableDialog


def test_version_parsing_and_comparison():
    assert GITHUB_OWNER == "DiegoSilva127"
    assert GITHUB_REPO == "editor-pdf-aa-santos"
    assert GITHUB_REPO_FULL == "DiegoSilva127/editor-pdf-aa-santos"

    # Garante que VERIFY_X509_STRICT foi desativado para compatibilidade com PCs corporativos Windows
    import ssl as _ssl

    ctx = _build_ssl_context()
    strict_flag = getattr(_ssl, "VERIFY_X509_STRICT", 0)
    if strict_flag:
        assert (ctx.verify_flags & strict_flag) == 0

    # Testa fallback web sem limite de API
    web_info = _build_update_info_from_web_tag(GITHUB_REPO_FULL, "v1.0.5", "1.0.0")
    assert web_info is not None
    assert web_info.version == "1.0.5"
    assert web_info.installer_url.endswith("/releases/download/v1.0.5/Instalador_Editor_PDF_AA_Santos_v1.0.5.exe")
    assert web_info.sha256_url.endswith(".sha256")
    assert _build_update_info_from_web_tag(GITHUB_REPO_FULL, "v1.0.0", "1.0.0") is None

    assert parse_version("v1.0.0") == (1, 0, 0)
    assert parse_version("1.10.2") == (1, 10, 2)
    assert normalize_version("v2.3") == "2.3.0"

    assert is_newer_version("1.0.1", "1.0.0") is True
    assert is_newer_version("v1.10.0", "1.2.0") is True
    assert is_newer_version("1.0.0", "1.0.0") is False
    assert is_newer_version("0.9.9", "1.0.0") is False
    assert format_bytes(237 * 1024 * 1024) == "237.0 MB"


def test_parse_github_release_payload_selects_installer_and_sha256():
    payload = {
        "tag_name": "v1.2.0",
        "name": "Editor PDF AA Santos v1.2.0",
        "body": "- Novo módulo de bancos\n- Correções gerais",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-20T15:00:00Z",
        "html_url": "https://github.com/DiegoSilva127/editor-pdf-aa-santos/releases/tag/v1.2.0",
        "assets": [
            {
                "name": "notas.txt",
                "size": 120,
                "browser_download_url": "https://example.com/notas.txt",
            },
            {
                "name": "Instalador_Editor_PDF_AA_Santos_v1.2.0.exe",
                "size": 250000000,
                "browser_download_url": "https://example.com/Instalador_Editor_PDF_AA_Santos_v1.2.0.exe",
            },
            {
                "name": "Instalador_Editor_PDF_AA_Santos_v1.2.0.exe.sha256",
                "size": 110,
                "browser_download_url": "https://example.com/Instalador_Editor_PDF_AA_Santos_v1.2.0.exe.sha256",
            },
        ],
    }

    info = parse_github_release_payload(payload, current_version="1.0.0")
    assert info is not None
    assert info.version == "1.2.0"
    assert info.published_at == "20/12/2026"
    assert info.installer_name == "Instalador_Editor_PDF_AA_Santos_v1.2.0.exe"
    assert info.installer_url.endswith(".exe")
    assert info.sha256_url.endswith(".sha256")

    # Mesma versão ou rascunho não dispara atualização
    assert parse_github_release_payload(payload, current_version="1.2.0") is None
    draft_payload = dict(payload, draft=True)
    assert parse_github_release_payload(draft_payload, current_version="1.0.0") is None


def test_download_update_installer_with_sha256_verification(tmp_path: Path):
    serve_dir = tmp_path / "server"
    serve_dir.mkdir()
    fake_exe = serve_dir / "Instalador_Editor_PDF_AA_Santos_v1.1.0.exe"
    payload_bytes = b"MZ" + (b"EDITOR_PDF_AA_SANTOS_UPDATE_TEST" * 4096)
    fake_exe.write_bytes(payload_bytes)
    good_sha = hashlib.sha256(payload_bytes).hexdigest()
    sha_file = serve_dir / (fake_exe.name + ".sha256")
    sha_file.write_text(f"{good_sha}  {fake_exe.name}\n", encoding="utf-8")

    info = UpdateInfo(
        version="1.1.0",
        tag_name="v1.1.0",
        title="Versão 1.1.0",
        release_notes="Teste",
        published_at="17/12/2026",
        html_url="https://github.com/DiegoSilva127/editor-pdf-aa-santos/releases/tag/v1.1.0",
        installer_name=fake_exe.name,
        installer_url=fake_exe.as_uri(),
        installer_size=len(payload_bytes),
        sha256_url=sha_file.as_uri(),
    )
    progress_events: list[tuple[int, int]] = []
    dest_dir = tmp_path / "downloads"
    out_path = download_update_installer(
        info,
        dest_dir=dest_dir,
        progress_cb=lambda d, tot: progress_events.append((d, tot)),
    )
    assert out_path.exists()
    assert out_path.read_bytes() == payload_bytes
    assert len(progress_events) >= 1
    assert progress_events[-1][0] == len(payload_bytes)

    # Testa rejeição se o SHA-256 não bater (arquivo adulterado/corrompido)
    sha_file.write_text(("0" * 64) + f"  {fake_exe.name}\n", encoding="utf-8")
    with pytest.raises(UpdateCheckError, match="SHA-256"):
        download_update_installer(info, dest_dir=tmp_path / "downloads_bad")


def test_update_available_dialog_ui_smoke(qtbot):
    info = UpdateInfo(
        version="1.1.0",
        tag_name="v1.1.0",
        title="Versão 1.1.0",
        release_notes="- Novo parser\n- Melhorias OFX",
        published_at="17/12/2026",
        html_url="https://github.com/DiegoSilva127/editor-pdf-aa-santos/releases/tag/v1.1.0",
        installer_name="Instalador_Editor_PDF_AA_Santos_v1.1.0.exe",
        installer_url="https://example.com/setup.exe",
        installer_size=240 * 1024 * 1024,
    )
    dlg = UpdateAvailableDialog(info, theme_name="light")
    qtbot.addWidget(dlg)
    assert not hasattr(dlg, "btn_open_web")
    assert "Novo parser" in dlg.notes_box.toPlainText()
    assert dlg.btn_install.isEnabled() is True
    dlg._on_skip()
    assert dlg.user_choice == UpdateAvailableDialog.RESULT_SKIP
