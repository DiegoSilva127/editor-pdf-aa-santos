"""Gerenciamento de configurações, arquivos recentes, carimbos e assinaturas locais."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


def get_data_dir() -> Path:
    """Retorna o diretório de dados persistentes do usuário com fallback seguro para modo portátil/restrito."""
    import tempfile

    candidates: list[Path] = []
    env_dir = os.environ.get("EDITOR_PDF_AA_SANTOS_DATA_DIR") or os.environ.get("EDITOR_PDF_DIEGO_DATA_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    else:
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / "EditorPDFAASantos")
        candidates.append(Path.home() / ".editor_pdf_aa_santos")
    candidates.append(Path(tempfile.gettempdir()) / "EditorPDFAASantos")

    base = candidates[-1]
    for cand in candidates:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            for sub in ("stamps", "signatures", "certs", "temp", "autosave"):
                (cand / sub).mkdir(parents=True, exist_ok=True)
            base = cand
            break
        except OSError:
            continue
    return base


def get_autosave_dir() -> Path:
    d = get_data_dir() / "autosave"
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_autosave_draft(
    draft_id: str,
    pdf_bytes: bytes,
    original_path: str,
    display_name: str,
) -> Path:
    """Grava rascunho temporário atômico para recuperação automática em caso de fechamento inesperado."""
    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in draft_id) or "draft"
    ad = get_autosave_dir()
    pdf_path = ad / f"{safe_id}.pdf"
    meta_path = ad / f"{safe_id}.json"
    tmp_pdf = ad / f"{safe_id}.pdf.tmp"
    tmp_pdf.write_bytes(pdf_bytes)
    tmp_pdf.replace(pdf_path)
    meta = {
        "draft_id": safe_id,
        "pdf_path": str(pdf_path),
        "original_path": original_path or "",
        "display_name": display_name or "Documento.pdf",
        "saved_at": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return pdf_path


def list_autosave_drafts() -> list[dict[str, Any]]:
    """Lista todos os rascunhos de auto-save pendentes para recuperação."""
    ad = get_autosave_dir()
    drafts: list[dict[str, Any]] = []
    for meta_path in sorted(ad.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            pdf_p = Path(str(data.get("pdf_path") or ""))
            if pdf_p.exists() and pdf_p.stat().st_size > 100:
                drafts.append(data)
        except Exception:
            continue
    return drafts


def remove_autosave_draft(draft_id: str) -> None:
    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in draft_id) or "draft"
    ad = get_autosave_dir()
    for ext in (".pdf", ".json", ".pdf.tmp"):
        try:
            (ad / f"{safe_id}{ext}").unlink(missing_ok=True)
        except OSError:
            pass


def clear_all_autosave_drafts() -> None:
    ad = get_autosave_dir()
    for p in list(ad.glob("*")):
        try:
            if p.is_file():
                p.unlink(missing_ok=True)
        except OSError:
            pass


DEFAULT_FAVORITE_STAMPS: list[dict[str, Any]] = [
    {"name": "AA SANTOS — CONFERIDO", "text": "AA SANTOS\nCONFERIDO", "color_rgb": [234, 88, 12], "dynamic": True, "image_path": ""},
    {"name": "PAGO", "text": "PAGO", "color_rgb": [22, 163, 74], "dynamic": True, "image_path": ""},
    {"name": "APROVADO", "text": "APROVADO", "color_rgb": [29, 78, 216], "dynamic": True, "image_path": ""},
    {"name": "CÓPIA FIEL", "text": "CÓPIA FIEL", "color_rgb": [100, 116, 139], "dynamic": False, "image_path": ""},
]


@dataclass
class RecentFile:
    path: str
    opened_at: str
    starred: bool = False
    pages: int = 0


@dataclass
class AppSettings:
    theme: str = "light"  # "light" | "dark"
    author: str = "AA Santos"
    default_layout: str = "single_continuous"  # single | single_continuous | facing | facing_continuous
    default_zoom: float = 1.0
    unit: str = "mm"  # mm | cm | in | pt
    ocr_language: str = "pt"
    ocr_dpi: int = 200
    max_undo_steps: int = 25
    night_reading_mode: bool = False
    show_left_sidebar: bool = True
    show_right_panel: bool = True
    recent_files: list[dict[str, Any]] = field(default_factory=list)
    default_output_dir: str = ""
    last_pdf_dir: str = ""
    last_ofx_dir: str = ""
    autosave_enabled: bool = True
    autosave_interval_sec: int = 120
    auto_check_updates: bool = True
    skipped_update_version: str = ""
    github_repo: str = ""
    ofx_memo_rules: list[dict[str, Any]] = field(default_factory=list)
    favorite_stamps: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def load(cls) -> "AppSettings":
        cfg_path = get_data_dir() / "settings.json"
        if not cfg_path.exists():
            return cls()
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
            filtered = {k: v for k, v in data.items() if k in valid_fields}
            return cls(**filtered)
        except Exception:
            return cls()

    def save(self) -> None:
        cfg_path = get_data_dir() / "settings.json"
        cfg_path.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add_recent_file(self, path: str, pages: int = 0) -> None:
        norm = str(Path(path).resolve())
        existing_star = False
        new_list: list[dict[str, Any]] = []
        for item in self.recent_files:
            if os.path.normcase(item.get("path", "")) == os.path.normcase(norm):
                existing_star = bool(item.get("starred", False))
            else:
                new_list.append(item)
        entry = asdict(
            RecentFile(
                path=norm,
                opened_at=datetime.now().strftime("%d/%m/%Y %H:%M"),
                starred=existing_star,
                pages=pages,
            )
        )
        new_list.insert(0, entry)
        self.recent_files = new_list[:30]
        self.save()

    def toggle_star(self, path: str) -> bool:
        norm = os.path.normcase(str(Path(path).resolve()))
        starred = False
        for item in self.recent_files:
            if os.path.normcase(item.get("path", "")) == norm:
                item["starred"] = not bool(item.get("starred", False))
                starred = item["starred"]
                break
        self.save()
        return starred

    def clear_recent(self, keep_starred: bool = True) -> None:
        if keep_starred:
            self.recent_files = [r for r in self.recent_files if r.get("starred")]
        else:
            self.recent_files = []
        self.save()

    def get_last_dir(self, kind: str = "pdf") -> str:
        raw = self.last_ofx_dir if kind == "ofx" else self.last_pdf_dir
        if raw and Path(raw).is_dir():
            return raw
        return ""

    def remember_dir(self, path: str, kind: str = "pdf") -> None:
        if not path:
            return
        p = Path(path)
        folder = str(p if p.is_dir() else p.parent)
        if not folder or not Path(folder).is_dir():
            return
        if kind == "ofx":
            if self.last_ofx_dir != folder:
                self.last_ofx_dir = folder
                self.save()
        else:
            if self.last_pdf_dir != folder:
                self.last_pdf_dir = folder
                self.save()

    def get_favorite_stamps(self) -> list[dict[str, Any]]:
        if not self.favorite_stamps:
            self.favorite_stamps = [dict(item) for item in DEFAULT_FAVORITE_STAMPS]
        return list(self.favorite_stamps)

    def add_favorite_stamp(
        self,
        name: str,
        text: str = "",
        color_rgb: tuple[int, int, int] = (234, 88, 12),
        dynamic: bool = True,
        image_path: str = "",
    ) -> dict[str, Any]:
        stamps = self.get_favorite_stamps()
        entry = {
            "name": name.strip() or text.strip() or "CARIMBO",
            "text": text.strip() or name.strip() or "CARIMBO",
            "color_rgb": [int(color_rgb[0]), int(color_rgb[1]), int(color_rgb[2])],
            "dynamic": bool(dynamic),
            "image_path": image_path.strip(),
        }
        stamps = [s for s in stamps if s.get("name", "").lower() != entry["name"].lower()]
        stamps.insert(0, entry)
        self.favorite_stamps = stamps[:30]
        self.save()
        return entry

    def remove_favorite_stamp(self, name: str) -> None:
        stamps = self.get_favorite_stamps()
        self.favorite_stamps = [s for s in stamps if s.get("name", "").lower() != name.strip().lower()]
        self.save()


PAGE_SIZES_PT: dict[str, tuple[float, float]] = {
    "A4 (210 × 297 mm)": (595.28, 841.89),
    "Carta (216 × 279 mm)": (612.0, 792.0),
    "Ofício / Legal (216 × 356 mm)": (612.0, 1008.0),
    "A3 (297 × 420 mm)": (841.89, 1190.55),
    "A5 (148 × 210 mm)": (419.53, 595.28),
    "B5 (176 × 250 mm)": (498.90, 708.66),
    "B4 (250 × 353 mm)": (708.66, 1000.63),
}

UNIT_TO_PT: dict[str, float] = {
    "pt": 1.0,
    "mm": 72.0 / 25.4,
    "cm": 72.0 / 2.54,
    "in": 72.0,
}
