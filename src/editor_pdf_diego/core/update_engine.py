"""Motor de auto-atualização via GitHub Releases para o Editor PDF AA Santos.

Implementa 3 camadas de resiliência para redes corporativas Windows:
1. HTTPS Python com Windows CA Store + certifi e sem VERIFY_X509_STRICT (evita bloqueio de antivírus/OpenSSL 3).
2. Fallback sem limite de API via redirect/JSON de github.com/<repo>/releases/latest (evita 403 em IP compartilhado).
3. Fallback de transporte via curl.exe nativo do Windows (Schannel + proxy corporativo + --ssl-no-revoke).
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
from typing import Any, Callable
import urllib.error
import urllib.request

from editor_pdf_diego import APP_NAME, APP_VERSION, GITHUB_REPO_FULL


class UpdateCheckError(RuntimeError):
    """Erro ao consultar ou baixar atualização a partir do servidor de atualizações."""


@dataclass
class UpdateInfo:
    """Metadados de uma nova versão disponível."""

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
    """Cria SSLContext tolerante a ambientes corporativos Windows (certifi + Windows CA Store sem STRICT)."""
    ctx = ssl.create_default_context()
    # Python 3.13 ativa VERIFY_X509_STRICT por padrão, que quebra em muitos PCs Windows com antivírus HTTPS / CA legado
    strict_flag = getattr(ssl, "VERIFY_X509_STRICT", 0)
    if strict_flag:
        ctx.verify_flags &= ~strict_flag
    try:
        import certifi

        cafile = certifi.where()
        if cafile and Path(cafile).exists():
            ctx.load_verify_locations(cafile=cafile)
    except Exception:
        pass
    return ctx


def _find_windows_curl() -> str | None:
    if os.name != "nt":
        return shutil.which("curl")
    sys_curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    if sys_curl.exists():
        return str(sys_curl)
    return shutil.which("curl.exe") or shutil.which("curl")


def _http_get_text_urllib(url: str, headers: dict[str, str], timeout: float) -> tuple[str, str]:
    """Faz GET via urllib e retorna (texto, url_final)."""
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=_build_ssl_context()) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        final_url = resp.geturl() or url
        return (raw, final_url)


def _detect_system_https_proxy() -> str:
    """Retorna o proxy HTTPS configurado no Windows (Registro) caso não haja variável de ambiente."""
    if os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"):
        return ""
    try:
        proxies = urllib.request.getproxies()
        return str(proxies.get("https") or proxies.get("http") or "").strip()
    except Exception:
        return ""


def _http_get_text_curl(url: str, headers: dict[str, str], timeout: float) -> tuple[str, str]:
    """Fallback de GET usando curl.exe nativo do Windows (Schannel + proxy corporativo + IPv4/IPv6 automático)."""
    curl_bin = _find_windows_curl()
    if not curl_bin:
        raise RuntimeError("curl não disponível no sistema.")

    cmd = [
        curl_bin,
        "--location",
        "--silent",
        "--show-error",
        "--fail",
        "--connect-timeout",
        str(max(5, int(timeout * 0.6))),
        "--max-time",
        str(max(12, int(timeout))),
    ]
    if os.name == "nt":
        cmd.append("--ssl-no-revoke")
    sys_proxy = _detect_system_https_proxy()
    if sys_proxy:
        cmd.extend(["--proxy", sys_proxy])
    for k, v in headers.items():
        cmd.extend(["-H", f"{k}: {v}"])
    # Escreve a URL efetiva ao final com separador exclusivo
    marker = "\n__EFFECTIVE_URL__:"
    cmd.extend(["-w", f"{marker}%{{url_effective}}", url])

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=max(15, int(timeout) + 5),
        creationflags=creation_flags,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"código {proc.returncode}").strip()
        raise RuntimeError(err)

    out = proc.stdout
    if marker in out:
        body, final_url = out.rsplit(marker, 1)
        return (body, final_url.strip())
    return (out, url)


def _http_get_text_resilient(url: str, headers: dict[str, str], timeout: float) -> tuple[str, str]:
    """Tenta primeiro via urllib (rápido) e, em falha de rede/SSL/proxy, tenta via curl.exe nativo do Windows."""
    try:
        return _http_get_text_urllib(url, headers, timeout)
    except urllib.error.HTTPError as http_exc:
        if http_exc.code == 404 or url.lower().startswith("file://"):
            raise
        try:
            return _http_get_text_curl(url, headers, timeout)
        except Exception:
            raise http_exc
    except Exception as first_exc:
        if url.lower().startswith("file://"):
            raise
        try:
            return _http_get_text_curl(url, headers, timeout)
        except Exception:
            raise first_exc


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


def _build_update_info_from_web_tag(repo_clean: str, tag: str, current_version: str) -> UpdateInfo | None:
    """Monta UpdateInfo diretamente a partir da tag resolvida via github.com/<repo>/releases/latest (sem rate limit)."""
    tag_clean = tag.strip()
    if not tag_clean:
        return None
    remote_ver = normalize_version(tag_clean)
    if not is_newer_version(remote_ver, current_version):
        return None

    safe_name = APP_NAME.replace(" ", "_")
    inst_name = f"Instalador_{safe_name}_v{remote_ver}.exe"
    base_dl = f"https://github.com/{repo_clean}/releases/download/{tag_clean}"
    return UpdateInfo(
        version=remote_ver,
        tag_name=tag_clean,
        title=f"{APP_NAME} v{remote_ver}",
        release_notes=f"Nova versão v{remote_ver} disponível com melhorias e novos recursos.",
        published_at="",
        html_url=f"https://github.com/{repo_clean}/releases/tag/{tag_clean}",
        installer_name=inst_name,
        installer_url=f"{base_dl}/{inst_name}",
        installer_size=0,
        sha256_url=f"{base_dl}/{inst_name}.sha256",
    )


def _check_via_web_latest(repo_clean: str, current_version: str, timeout: float) -> UpdateInfo | None:
    """Consulta leve em github.com/<repo>/releases/latest (sem limite de 60 req/h por IP da API)."""
    web_url = f"https://github.com/{repo_clean}/releases/latest"
    headers = {
        "Accept": "application/json",
        "User-Agent": f"Editor-PDF-AA-Santos/{current_version}",
    }
    body, final_url = _http_get_text_resilient(web_url, headers, timeout)

    tag = ""
    try:
        data = json.loads(body)
        if isinstance(data, dict) and data.get("tag_name"):
            tag = str(data["tag_name"]).strip()
    except Exception:
        pass

    if not tag:
        m = re.search(r"/releases/tag/([^/?#]+)", final_url)
        if m:
            tag = m.group(1).strip()

    if not tag:
        return None
    return _build_update_info_from_web_tag(repo_clean, tag, current_version)


def check_for_updates(
    current_version: str = APP_VERSION,
    repo: str = GITHUB_REPO_FULL,
    timeout: float = 15.0,
) -> UpdateInfo | None:
    """Consulta a última versão disponível com fallback automático contra bloqueios SSL/proxy/rate-limit."""
    repo_clean = (repo or GITHUB_REPO_FULL).strip().strip("/")
    api_url = f"https://api.github.com/repos/{repo_clean}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Editor-PDF-AA-Santos/{current_version}",
    }

    last_err: Exception | None = None
    try:
        raw, _ = _http_get_text_resilient(api_url, headers, timeout)
        payload = json.loads(raw)
        return parse_github_release_payload(payload, current_version=current_version)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateCheckError(
                "Nenhuma atualização publicada foi encontrada no servidor de atualizações."
            ) from exc
        last_err = exc
    except Exception as exc:
        last_err = exc

    # Fallback sem limite de API (e via Schannel/curl se necessário) em github.com/<repo>/releases/latest
    try:
        return _check_via_web_latest(repo_clean, current_version, timeout)
    except Exception as web_exc:
        detail = str(getattr(last_err, "reason", None) or last_err or web_exc).strip()
        if len(detail) > 140:
            detail = detail[:140] + "..."
        raise UpdateCheckError(
            "Não foi possível conectar ao servidor de atualizações. "
            f"Verifique sua conexão com a internet ou firewall da rede.\n\nDetalhe técnico: {detail}"
        ) from web_exc


def _fetch_expected_sha256(sha_url: str, timeout: float = 15.0) -> str:
    headers = {"User-Agent": f"Editor-PDF-AA-Santos/{APP_VERSION}"}
    txt, _ = _http_get_text_resilient(sha_url, headers, timeout)
    m = re.search(r"\b([0-9a-fA-F]{64})\b", txt.strip())
    return m.group(1).lower() if m else ""


def _download_with_curl(
    url: str,
    part_path: Path,
    total_hint: int,
    progress_cb: Callable[[int, int], None] | None,
    cancel_check: Callable[[], bool] | None,
) -> None:
    """Fallback de download do instalador via curl.exe nativo do Windows (Schannel + proxy do sistema)."""
    curl_bin = _find_windows_curl()
    if not curl_bin:
        raise RuntimeError("curl não disponível no sistema.")

    cmd = [
        curl_bin,
        "--location",
        "--fail",
        "--silent",
        "--show-error",
        "--connect-timeout",
        "15",
        "-o",
        str(part_path),
        url,
    ]
    if os.name == "nt":
        cmd.insert(1, "--ssl-no-revoke")
    sys_proxy = _detect_system_https_proxy()
    if sys_proxy:
        cmd.extend(["--proxy", sys_proxy])

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=creation_flags,
    )
    try:
        while proc.poll() is None:
            if cancel_check is not None and cancel_check():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except Exception:
                    proc.kill()
                raise UpdateCheckError("Download da atualização cancelado pelo usuário.")
            if progress_cb is not None and part_path.exists():
                try:
                    progress_cb(part_path.stat().st_size, total_hint)
                except OSError:
                    pass
            try:
                proc.wait(timeout=0.35)
            except subprocess.TimeoutExpired:
                pass
        if proc.returncode != 0:
            err = (proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else "").strip()
            raise RuntimeError(err or f"curl retornou código {proc.returncode}")
        if progress_cb is not None and part_path.exists():
            sz = part_path.stat().st_size
            progress_cb(sz, max(total_hint, sz))
    except Exception:
        if proc.poll() is None:
            proc.kill()
        raise


def _compute_file_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def download_update_installer(
    info: UpdateInfo,
    dest_dir: Path | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    timeout: float = 30.0,
) -> Path:
    """Baixa o instalador da nova versão com progresso em tempo real e validação SHA-256."""
    if not info.installer_url:
        raise UpdateCheckError("Esta versão não possui um arquivo instalador (.exe) disponível.")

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
    used_curl = False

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
    except Exception as urllib_exc:
        part_path.unlink(missing_ok=True)
        if info.installer_url.lower().startswith("file://"):
            raise UpdateCheckError(f"Falha ao baixar o instalador da atualização: {urllib_exc}") from urllib_exc
        # Fallback via curl.exe nativo do Windows (Schannel + proxy corporativo)
        try:
            _download_with_curl(info.installer_url, part_path, info.installer_size, progress_cb, cancel_check)
            used_curl = True
        except UpdateCheckError:
            part_path.unlink(missing_ok=True)
            raise
        except Exception as curl_exc:
            part_path.unlink(missing_ok=True)
            raise UpdateCheckError(
                f"Falha ao baixar o instalador da atualização: {urllib_exc} (fallback: {curl_exc})"
            ) from curl_exc

    # Validação de integridade SHA-256 quando houver arquivo .sha256 na Release
    if info.sha256_url:
        try:
            expected = _fetch_expected_sha256(info.sha256_url)
            actual = _compute_file_sha256(part_path) if used_curl else hasher.hexdigest().lower()
            if expected and actual != expected:
                part_path.unlink(missing_ok=True)
                raise UpdateCheckError(
                    "Falha na verificação de integridade (SHA-256) do instalador baixado. "
                    "Tente baixar novamente."
                )
        except UpdateCheckError:
            raise
        except Exception:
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
