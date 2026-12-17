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
            for sub in ("stamps", "signatures", "certs", "temp"):
                (cand / sub).mkdir(parents=True, exist_ok=True)
            base = cand
            break
        except OSError:
            continue
    return base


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
    auto_check_updates: bool = True
    skipped_update_version: str = ""
    github_repo: str = ""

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
