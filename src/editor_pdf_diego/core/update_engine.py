"""Motor de auto-atualização via GitHub Releases para o Editor PDF AA Santos."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import tempfile
from typing import Any, Callable
import urllib.error
import urllib.request

from editor_pdf_diego import APP_NAME, APP_VERSION, GITHUB_REPO_FULL


class UpdateCheckError(RuntimeError):
    """Erro ao consultar ou baixar atualização a partir do GitHub Releases."""


@dataclass
class UpdateInfo:
    """Metadados de uma nova versão disponível no GitHub Releases."""

    version: str
    tag_name: str
    title: str
    release_notes: str
    published_at: str
    html_url: str
    installer_name: str = ""
    installer_url: str = ""
    installer_size: int = 0
    sha256_url: str = ""


def parse_version(raw: str) -> tuple[int, ...]:
    """Converte strings de versão como 'v1.2.10' ou '1.2.10-beta' em tupla numérica comparável."""
    if not raw:
        return (0, 0, 0)
    cleaned = raw.strip().lstrip("vV")
    nums = [int(m) for m in re.findall(r"\d+", cleaned.split("-", 1)[0])]
    if not nums:
        return (0, 0, 0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def normalize_version(raw: str) -> str:
    """Retorna versão normalizada no formato X.Y.Z."""
    parts = parse_version(raw)
    return ".".join(str(p) for p in parts[:3])


def is_newer_version(remote_version: str, current_version: str = APP_VERSION) -> bool:
    """Retorna True se remote_version for estritamente maior que current_version."""
    r = parse_version(remote_version)
    c = parse_version(current_version)
    max_len = max(len(r), len(c))
    r_pad = r + (0,) * (max_len - len(r))
    c_pad = c + (0,) * (max_len - len(c))
    return r_pad > c_pad


def format_bytes(size_bytes: int) -> str:
    """Formata tamanho em bytes de forma amigável (KB / MB / GB)."""
    if size_bytes <= 0:
        return "—"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.0f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    return ctx


def _select_release_assets(assets: list[dict[str, Any]]) -> tuple[str, str, int, str]:
    """Escolhe o instalador Windows (.exe) e eventual arquivo .sha256 dentre os assets da Release."""
    exe_candidates: list[dict[str, Any]] = []
    sha_candidates: list[dict[str, Any]] = []

    for asset in assets:
        name = str(asset.get("name") or "")
        low = name.lower()
        if low.endswith(".exe"):
            exe_candidates.append(asset)
        elif low.endswith(".sha256") or low.endswith(".sha256.txt"):
            sha_candidates.append(asset)

    chosen_exe: dict[str, Any] | None = None
    for a in exe_candidates:
        if "instalador" in str(a.get("name") or "").lower() or "setup" in str(a.get("name") or "").lower():
            chosen_exe = a
            break
    if chosen_exe is None and exe_candidates:
        chosen_exe = exe_candidates[0]

    inst_name = str(chosen_exe.get("name") or "") if chosen_exe else ""
    inst_url = str(chosen_exe.get("browser_download_url") or "") if chosen_exe else ""
    inst_size = int(chosen_exe.get("size") or 0) if chosen_exe else 0

    sha_url = ""
    if chosen_exe and sha_candidates:
        for sa in sha_candidates:
            if inst_name.lower() in str(sa.get("name") or "").lower():
                sha_url = str(sa.get("browser_download_url") or "")
                break
        if not sha_url:
            sha_url = str(sha_candidates[0].get("browser_download_url") or "")

    return (inst_name, inst_url, inst_size, sha_url)


def parse_github_release_payload(
    payload: dict[str, Any],
    current_version: str = APP_VERSION,
) -> UpdateInfo | None:
    """Interpreta o JSON retornado pela API do GitHub Releases e retorna UpdateInfo se houver versão mais nova."""
    if not isinstance(payload, dict):
        return None
    if payload.get("draft") or payload.get("prerelease"):
        return None

    tag = str(payload.get("tag_name") or "").strip()
    if not tag:
        return None

    remote_ver = normalize_version(tag)
    if not is_newer_version(remote_ver, current_version):
        return None

    assets = payload.get("assets") or []
    inst_name, inst_url, inst_size, sha_url = _select_release_assets(assets)

    published_raw = str(payload.get("published_at") or "")
    published_fmt = published_raw[:10]
    if len(published_fmt) == 10 and published_fmt[4] == "-":
        y, m, d = published_fmt.split("-")
        published_fmt = f"{d}/{m}/{y}"

    return UpdateInfo(
        version=remote_ver,
        tag_name=tag,
        title=str(payload.get("name") or f"Versão {remote_ver}").strip(),
        release_notes=str(payload.get("body") or "Melhorias gerais e correções de estabilidade.").strip(),
        published_at=published_fmt,
        html_url=str(payload.get("html_url") or "").strip(),
        installer_name=inst_name,
        installer_url=inst_url,
        installer_size=inst_size,
        sha256_url=sha_url,
    )


def check_for_updates(
    current_version: str = APP_VERSION,
    repo: str = GITHUB_REPO_FULL,
    timeout: float = 6.0,
) -> UpdateInfo | None:
    """Consulta a última Release no GitHub e retorna UpdateInfo se houver versão mais nova (ou None se atualizado)."""
    repo_clean = (repo or GITHUB_REPO_FULL).strip().strip("/")
    url = f"https://api.github.com/repos/{repo_clean}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Editor-PDF-AA-Santos/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_build_ssl_context()) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            payload = json.loads(raw)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            # Repositório existe mas ainda não tem nenhuma Release publicada (ou ainda não foi criado)
            raise UpdateCheckError(
                f"Nenhuma versão publicada encontrada ainda em github.com/{repo_clean}/releases."
            ) from exc
        if exc.code == 403:
            raise UpdateCheckError(
                "Limite temporário de consultas da API do GitHub atingido. Tente novamente em alguns minutos."
            ) from exc
        raise UpdateCheckError(f"Erro HTTP {exc.code} ao consultar atualizações no GitHub.") from exc
    except urllib.error.URLError as exc:
        raise UpdateCheckError(
            "Não foi possível conectar ao GitHub para verificar atualizações. Verifique sua conexão com a internet."
        ) from exc
    except Exception as exc:
        raise UpdateCheckError(f"Erro ao verificar atualizações: {exc}") from exc

    return parse_github_release_payload(payload, current_version=current_version)


def _fetch_expected_sha256(sha_url: str, timeout: float = 10.0) -> str:
    req = urllib.request.Request(
        sha_url,
        headers={"User-Agent": f"Editor-PDF-AA-Santos/{APP_VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=timeout, context=_build_ssl_context()) as resp:
        txt = resp.read().decode("utf-8", errors="replace").strip()
    m = re.search(r"\b([0-9a-fA-F]{64})\b", txt)
    return m.group(1).lower() if m else ""


def download_update_installer(
    info: UpdateInfo,
    dest_dir: Path | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    timeout: float = 30.0,
) -> Path:
    """Baixa o instalador da nova versão com progresso em tempo real e validação SHA-256 (se disponível)."""
    if not info.installer_url:
        raise UpdateCheckError("Esta versão não possui um arquivo instalador (.exe) anexado na Release do GitHub.")

    base_dir = Path(dest_dir) if dest_dir else (Path(tempfile.gettempdir()) / "EditorPDFAASantos_Updates")
    base_dir.mkdir(parents=True, exist_ok=True)

    safe_name = Path(info.installer_name or f"Instalador_Editor_PDF_AA_Santos_v{info.version}.exe").name
    final_path = base_dir / safe_name
    part_path = base_dir / f"{safe_name}.part"

    req = urllib.request.Request(
        info.installer_url,
        headers={"User-Agent": f"Editor-PDF-AA-Santos/{APP_VERSION}"},
    )
    hasher = hashlib.sha256()
    downloaded = 0

    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_build_ssl_context()) as resp:
            hdr_len = resp.headers.get("Content-Length")
            total = int(hdr_len) if (hdr_len and hdr_len.isdigit()) else info.installer_size
            with open(part_path, "wb") as out_f:
                while True:
                    if cancel_check is not None and cancel_check():
                        raise UpdateCheckError("Download da atualização cancelado pelo usuário.")
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if progress_cb is not None:
                        progress_cb(downloaded, total)
    except UpdateCheckError:
        part_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        part_path.unlink(missing_ok=True)
        raise UpdateCheckError(f"Falha ao baixar o instalador da atualização: {exc}") from exc

    # Validação de integridade SHA-256 quando houver arquivo .sha256 na Release
    if info.sha256_url:
        try:
            expected = _fetch_expected_sha256(info.sha256_url)
            actual = hasher.hexdigest().lower()
            if expected and actual != expected:
                part_path.unlink(missing_ok=True)
                raise UpdateCheckError(
                    "Falha na verificação de integridade (SHA-256) do instalador baixado. "
                    "Tente baixar novamente."
                )
        except UpdateCheckError:
            raise
        except Exception:
            # Se o arquivo .sha256 falhar temporariamente na rede, não impede a instalação
            pass

    if final_path.exists():
        try:
            final_path.unlink()
        except OSError:
            pass
    part_path.replace(final_path)
    return final_path


def detect_install_dir() -> Path:
    """Detecta a pasta de instalação atual do Editor PDF AA Santos (ou o padrão LocalAppData\\Programs)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local_app) / "Programs" / APP_NAME


def launch_update_installer(
    installer_exe: Path,
    target_dir: Path | None = None,
    wait_pid: int | None = None,
) -> None:
    """Dispara o novo instalador em modo --update para substituir os arquivos e reabrir o programa automaticamente."""
    exe = Path(installer_exe)
    if not exe.exists():
        raise UpdateCheckError(f"Instalador baixado não encontrado: {exe}")

    install_dir = Path(target_dir) if target_dir else detect_install_dir()
    pid = wait_pid if wait_pid is not None else os.getpid()

    cmd = [
        str(exe),
        "--update",
        f"--wait-pid={pid}",
        f"--dir={install_dir}",
        "--relaunch",
    ]
    creation_flags = 0
    if os.name == "nt":
        creation_flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        )
    subprocess.Popen(cmd, creationflags=creation_flags, close_fds=True)
