"""Assistente de build e publicação de atualizações do Editor PDF AA Santos no GitHub Releases.

Exemplos de uso:
  # Gerar instalador + SHA-256 da versão atual (ou nova versão):
  python publicar_atualizacao.py --versao 1.0.1 --notas "Melhorias no módulo OFX"

  # Gerar e publicar automaticamente no GitHub Releases (requer GITHUB_TOKEN):
  $env:GITHUB_TOKEN = "ghp_..."
  python publicar_atualizacao.py --versao 1.0.1 --notas "Melhorias no módulo OFX" --publicar

  # Publicar um instalador já compilado em dist/ sem recompilar:
  python publicar_atualizacao.py --pular-build --publicar --notas "Versão inicial"
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from editor_pdf_diego import APP_DESCRIPTION, APP_NAME, APP_VERSION, GITHUB_REPO_FULL

_IGNORE_DIRS = {
    ".venv",
    "venv",
    "build",
    "dist",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
}
_IGNORE_EXTS = {".pyc", ".pyo", ".spec", ".log", ".tmp", ".bak", ".ico"}


def _update_version_files(new_version: str) -> None:
    if not re.match(r"^\d+\.\d+\.\d+$", new_version):
        raise ValueError(f"Versão inválida '{new_version}'. Use o formato X.Y.Z (ex.: 1.0.1).")

    init_py = SRC / "editor_pdf_diego" / "__init__.py"
    txt = init_py.read_text(encoding="utf-8")
    txt_new = re.sub(r'APP_VERSION\s*=\s*"[^"]+"', f'APP_VERSION = "{new_version}"', txt, count=1)
    init_py.write_text(txt_new, encoding="utf-8")

    pyproj = ROOT / "pyproject.toml"
    if pyproj.exists():
        ptxt = pyproj.read_text(encoding="utf-8")
        ptxt_new = re.sub(r'(?m)^version\s*=\s*"[^"]+"', f'version = "{new_version}"', ptxt, count=1)
        pyproj.write_text(ptxt_new, encoding="utf-8")

    print(f"[release] Versão atualizada para {new_version} em __init__.py e pyproject.toml.")


def _run_step(cmd: list[str], label: str) -> None:
    print(f"\n[release] >>> {label}...")
    rc = subprocess.call(cmd, cwd=str(ROOT))
    if rc != 0:
        raise RuntimeError(f"Etapa '{label}' falhou com código {rc}.")


def _github_api_json(url: str, token: str, method: str = "GET", body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "User-Agent": f"Editor-PDF-AA-Santos-Release/{APP_VERSION}",
            **({"Content-Type": "application/json"} if data is not None else {}),
        },
    )
    with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _upload_release_asset(upload_url_template: str, file_path: Path, token: str) -> str:
    base_url = upload_url_template.split("{", 1)[0]
    qs = urllib.parse.urlencode({"name": file_path.name})
    url = f"{base_url}?{qs}"
    size = file_path.stat().st_size
    content_type = "application/octet-stream" if file_path.suffix.lower() == ".exe" else "text/plain; charset=utf-8"

    print(f"[release] Enviando {file_path.name} ({size / (1024 * 1024):.1f} MB) para o GitHub Releases...")
    with open(file_path, "rb") as f:
        req = urllib.request.Request(
            url,
            data=f,
            method="POST",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "Content-Type": content_type,
                "Content-Length": str(size),
                "User-Agent": f"Editor-PDF-AA-Santos-Release/{APP_VERSION}",
            },
        )
        with urllib.request.urlopen(req, timeout=600, context=ssl.create_default_context()) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            return str(res.get("browser_download_url") or "")


def _ensure_public_repo(repo: str, token: str) -> None:
    """Garante que o repositório público exista no GitHub (cria automaticamente se não existir)."""
    owner, repo_name = repo.split("/", 1)
    try:
        _github_api_json(f"https://api.github.com/repos/{repo}", token, method="GET")
        print(f"[release] Repositório https://github.com/{repo} encontrado.")
        return
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise

    print(f"[release] Criando repositório público '{repo_name}' em {owner}...")
    _github_api_json(
        "https://api.github.com/user/repos",
        token,
        method="POST",
        body={
            "name": repo_name,
            "description": f"{APP_NAME} — {APP_DESCRIPTION}",
            "private": False,
            "auto_init": True,
        },
    )
    print(f"[release] Repositório público criado: https://github.com/{repo}")


def _collect_source_files() -> list[Path]:
    files: list[Path] = []
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if any(part in _IGNORE_DIRS or part.endswith(".egg-info") for part in rel.parts):
            continue
        if p.suffix.lower() in _IGNORE_EXTS:
            continue
        if p.stat().st_size > 20 * 1024 * 1024:
            continue
        files.append(p)
    return files


def _push_source_via_api(repo: str, version: str, token: str) -> None:
    """Envia todos os arquivos de código-fonte para a branch main via API do GitHub (sem precisar instalar Git)."""
    api_base = f"https://api.github.com/repos/{repo}"
    repo_info = _github_api_json(api_base, token, method="GET")
    branch = str(repo_info.get("default_branch") or "main")

    ref_info = _github_api_json(f"{api_base}/git/ref/heads/{branch}", token, method="GET")
    parent_sha = ref_info["object"]["sha"]
    parent_commit = _github_api_json(f"{api_base}/git/commits/{parent_sha}", token, method="GET")
    base_tree_sha = parent_commit["tree"]["sha"]

    src_files = _collect_source_files()
    print(f"[release] Enviando {len(src_files)} arquivos de código-fonte para {repo} ({branch})...")

    tree_entries: list[dict[str, str]] = []
    for idx, fp in enumerate(src_files, start=1):
        rel_posix = fp.relative_to(ROOT).as_posix()
        b64 = base64.b64encode(fp.read_bytes()).decode("ascii")
        blob = _github_api_json(
            f"{api_base}/git/blobs",
            token,
            method="POST",
            body={"content": b64, "encoding": "base64"},
        )
        tree_entries.append(
            {
                "path": rel_posix,
                "mode": "100644",
                "type": "blob",
                "sha": blob["sha"],
            }
        )
        if idx % 10 == 0 or idx == len(src_files):
            print(f"  -> {idx}/{len(src_files)} arquivos enviados...")

    new_tree = _github_api_json(
        f"{api_base}/git/trees",
        token,
        method="POST",
        body={"base_tree": base_tree_sha, "tree": tree_entries},
    )
    new_commit = _github_api_json(
        f"{api_base}/git/commits",
        token,
        method="POST",
        body={
            "message": f"Release v{version} — {APP_NAME}",
            "tree": new_tree["sha"],
            "parents": [parent_sha],
        },
    )
    _github_api_json(
        f"{api_base}/git/refs/heads/{branch}",
        token,
        method="PATCH",
        body={"sha": new_commit["sha"], "force": False},
    )
    print(f"[release] Código-fonte sincronizado na branch '{branch}' (commit {new_commit['sha'][:7]}).")


def _publish_github_release(repo: str, version: str, notes: str, installer_exe: Path, sha_file: Path, token: str) -> None:
    tag = f"v{version}"
    api_base = f"https://api.github.com/repos/{repo}"

    # Verifica se já existe Release para essa tag; se não, cria
    release_obj: dict | None = None
    try:
        release_obj = _github_api_json(f"{api_base}/releases/tags/{tag}", token, method="GET")
        print(f"[release] Release {tag} já existe no GitHub. Reaproveitando...")
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise

    if release_obj is None:
        release_obj = _github_api_json(
            f"{api_base}/releases",
            token,
            method="POST",
            body={
                "tag_name": tag,
                "name": f"{APP_NAME} v{version}",
                "body": notes,
                "draft": False,
                "prerelease": False,
            },
        )
        print(f"[release] Release {tag} criada: {release_obj.get('html_url')}")

    # Remove assets anteriores com o mesmo nome (se reenviando)
    existing_assets = {a["name"]: a["id"] for a in (release_obj.get("assets") or [])}
    for fpath in (installer_exe, sha_file):
        if fpath.exists() and fpath.name in existing_assets:
            aid = existing_assets[fpath.name]
            req = urllib.request.Request(
                f"{api_base}/releases/assets/{aid}",
                method="DELETE",
                headers={
                    "Accept": "application/vnd.github+json",
                    "Authorization": f"Bearer {token}",
                    "User-Agent": f"Editor-PDF-AA-Santos-Release/{version}",
                },
            )
            with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()):
                pass

    upload_tpl = str(release_obj["upload_url"])
    exe_url = _upload_release_asset(upload_tpl, installer_exe, token)
    if sha_file.exists():
        _upload_release_asset(upload_tpl, sha_file, token)

    print("\n[release] PUBLICAÇÃO CONCLUÍDA COM SUCESSO!")
    print(f"  • Página da Release: {release_obj.get('html_url')}")
    print(f"  • Link direto do Instalador: {exe_url}")
    print("  • Todos os usuários receberão o aviso de atualização ao abrir o programa!")


def _get_github_token() -> str:
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if tok:
        return tok
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as key:
                val, _ = winreg.QueryValueEx(key, "GITHUB_TOKEN")
                return str(val or "").strip()
        except OSError:
            pass
    return ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Compila e publica atualização do Editor PDF AA Santos no GitHub Releases.")
    parser.add_argument("--versao", default="", help="Nova versão no formato X.Y.Z (ex.: 1.0.1). Se omitida, usa APP_VERSION atual.")
    parser.add_argument("--notas", default="Melhorias gerais, novos recursos e correções de estabilidade.", help="Notas da versão (changelog).")
    parser.add_argument("--repo", default=GITHUB_REPO_FULL, help=f"Repositório GitHub (padrão: {GITHUB_REPO_FULL}).")
    parser.add_argument("--pular-testes", action="store_true", help="Não executa pytest antes do build.")
    parser.add_argument("--pular-build", action="store_true", help="Usa o instalador já existente em dist/ sem recompilar.")
    parser.add_argument("--criar-repo", action="store_true", help="Cria o repositório público no GitHub caso ainda não exista.")
    parser.add_argument("--subir-codigo", action="store_true", help="Envia o código-fonte para a branch main via API do GitHub (sem precisar de Git).")
    parser.add_argument("--publicar", action="store_true", help="Cria a Release e sobe o instalador via API do GitHub (requer GITHUB_TOKEN).")
    args = parser.parse_args()

    target_version = args.versao.strip() or APP_VERSION
    if args.versao.strip() and args.versao.strip() != APP_VERSION:
        _update_version_files(target_version)

    if not args.pular_build:
        if not args.pular_testes:
            _run_step([sys.executable, "-m", "pytest", "-q"], "Testes automatizados (pytest)")
        _run_step([sys.executable, str(ROOT / "build_exe.py")], "Compilação do executável (PyInstaller)")
        _run_step([sys.executable, str(ROOT / "build_installer.py")], "Geração do instalador único + SHA-256")

    safe_name = APP_NAME.replace(" ", "_")
    installer_exe = ROOT / "dist" / f"Instalador_{safe_name}_v{target_version}.exe"
    sha_file = installer_exe.with_name(installer_exe.name + ".sha256")
    if not installer_exe.exists():
        print(f"[release] ERRO: instalador não encontrado em {installer_exe}")
        return 1

    print(f"\n[release] Arquivos prontos para Release v{target_version}:")
    print(f"  1) {installer_exe}")
    if sha_file.exists():
        print(f"  2) {sha_file}")

    if args.publicar or args.criar_repo or args.subir_codigo:
        token = _get_github_token()
        if not token or token == "ghp_SEU_TOKEN_AQUI":
            print(
                "\n[release] Variável GITHUB_TOKEN não definida.\n"
                "Defina no PowerShell antes de publicar automaticamente:\n"
                '  $env:GITHUB_TOKEN = "ghp_seu_token_com_permissao_repo"\n'
                f"Ou crie a Release v{target_version} manualmente em:\n"
                f"  https://github.com/{args.repo}/releases/new?tag=v{target_version}"
            )
            return 1
        if args.criar_repo or args.publicar or args.subir_codigo:
            _ensure_public_repo(args.repo, token)
        if args.subir_codigo:
            _push_source_via_api(args.repo, target_version, token)
        if args.publicar:
            _publish_github_release(args.repo, target_version, args.notas, installer_exe, sha_file, token)
    else:
        print(
            f"\n[release] Para publicar manualmente no GitHub:\n"
            f"  1. Acesse: https://github.com/{args.repo}/releases/new?tag=v{target_version}\n"
            f"  2. Anexe os dois arquivos listados acima e clique em 'Publish release'."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
