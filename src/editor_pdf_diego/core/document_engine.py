"""Núcleo de gerenciamento de documentos PDF, renderização, busca, marcadores, anexos, camadas e Undo/Redo."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF

from editor_pdf_diego import APP_NAME, APP_VERSION


class PasswordRequiredError(Exception):
    """Lançada quando um PDF protegido exige senha de abertura."""


class InvalidPasswordError(Exception):
    """Lançada quando a senha fornecida para o PDF está incorreta."""


@dataclass
class SearchMatch:
    page_index: int
    rect: tuple[float, float, float, float]
    snippet: str
    file_path: str = ""


@dataclass
class RenderedPage:
    page_index: int
    width: int
    height: int
    stride: int
    samples: bytes
    scale: float
    pdf_width: float
    pdf_height: float


@dataclass
class BookmarkItem:
    level: int
    title: str
    page_number: int  # 1-based


@dataclass
class LayerInfo:
    xref: int
    name: str
    on: bool
    intent: str = ""


@dataclass
class DocumentMetadata:
    title: str = ""
    author: str = ""
    subject: str = ""
    keywords: str = ""
    creator: str = ""
    producer: str = ""
    creation_date: str = ""
    mod_date: str = ""
    page_count: int = 0
    file_size_bytes: int = 0
    pdf_version: str = ""
    is_encrypted: bool = False
    permissions: int = 0
    fonts: list[dict[str, Any]] = field(default_factory=list)


class PDFDocumentSession:
    """Sessão de um documento PDF aberto com pilha completa de Desfazer/Refazer."""

    def __init__(
        self,
        doc: fitz.Document,
        file_path: str | None = None,
        max_undo: int = 25,
        password: str | None = None,
    ) -> None:
        self.doc: fitz.Document = doc
        self.file_path: str | None = str(Path(file_path).resolve()) if file_path else None
        self.password: str | None = password
        self.modified: bool = False
        self.max_undo: int = max(5, max_undo)
        self._undo_stack: list[bytes] = []
        self._redo_stack: list[bytes] = []
        self._display_name: str = Path(file_path).name if file_path else "Sem Título.pdf"

    @property
    def display_name(self) -> str:
        return Path(self.file_path).name if self.file_path else self._display_name

    @property
    def page_count(self) -> int:
        return len(self.doc)

    @property
    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    @classmethod
    def open(cls, path: str, password: str | None = None, max_undo: int = 25) -> "PDFDocumentSession":
        doc = fitz.open(path)
        if doc.needs_pass:
            if not password:
                doc.close()
                raise PasswordRequiredError(f"O documento '{Path(path).name}' requer senha de abertura.")
            if not doc.authenticate(password):
                doc.close()
                raise InvalidPasswordError("A senha informada está incorreta.")
        return cls(doc=doc, file_path=path, max_undo=max_undo, password=password)

    @classmethod
    def create_blank(
        cls,
        width: float = 595.28,
        height: float = 841.89,
        pages: int = 1,
        landscape: bool = False,
        title: str = "Sem Título.pdf",
    ) -> "PDFDocumentSession":
        doc = fitz.open()
        w, h = (height, width) if landscape else (width, height)
        for _ in range(max(1, pages)):
            doc.new_page(width=w, height=h)
        doc.set_metadata({"creator": f"{APP_NAME} {APP_VERSION}", "producer": f"{APP_NAME} {APP_VERSION}"})
        session = cls(doc=doc, file_path=None)
        session._display_name = title
        session.modified = True
        return session

    def close(self) -> None:
        if self.doc is not None and not self.doc.is_closed:
            self.doc.close()

    # ------------------------------------------------------------------
    # Undo / Redo via snapshots em memória (compatível com toda operação)
    # ------------------------------------------------------------------
    def _serialize_bytes(self) -> bytes:
        return self.doc.tobytes(garbage=0, deflate=False)

    def push_undo_state(self) -> None:
        """Captura um snapshot antes de qualquer modificação no documento."""
        try:
            snap = self._serialize_bytes()
            self._undo_stack.append(snap)
            if len(self._undo_stack) > self.max_undo:
                self._undo_stack.pop(0)
            self._redo_stack.clear()
            self.modified = True
        except Exception:
            self.modified = True

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        current = self._serialize_bytes()
        self._redo_stack.append(current)
        prev = self._undo_stack.pop()
        self._restore_bytes(prev)
        self.modified = True
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        current = self._serialize_bytes()
        self._undo_stack.append(current)
        nxt = self._redo_stack.pop()
        self._restore_bytes(nxt)
        self.modified = True
        return True

    def _restore_bytes(self, data: bytes) -> None:
        old = self.doc
        self.doc = fitz.open(stream=data, filetype="pdf")
        if old is not None and not old.is_closed:
            old.close()

    # ------------------------------------------------------------------
    # Salvar (100% limpo, sem marca d'água, sem bloqueios)
    # ------------------------------------------------------------------
    def save(self, target_path: str | None = None, garbage: int = 3, deflate: bool = True) -> str:
        dest = str(Path(target_path).resolve()) if target_path else self.file_path
        if not dest:
            raise ValueError("Informe um caminho de arquivo para salvar o documento.")
        dest_path = Path(dest)
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        # Sempre grava em arquivo temporário e substitui atomicamente para evitar corromper arquivo aberto
        same_file = self.file_path and os.path.normcase(self.file_path) == os.path.normcase(dest)
        if same_file:
            tmp_path = dest_path.with_suffix(".tmp_diego_save.pdf")
            self.doc.save(str(tmp_path), garbage=garbage, deflate=deflate)
            self.doc.close()
            os.replace(tmp_path, dest_path)
            self.doc = fitz.open(str(dest_path))
            if self.doc.needs_pass and self.password:
                self.doc.authenticate(self.password)
        else:
            self.doc.save(str(dest_path), garbage=garbage, deflate=deflate)
            self.file_path = str(dest_path)
        self.modified = False
        return str(dest_path)

    # ------------------------------------------------------------------
    # Renderização de páginas e miniaturas
    # ------------------------------------------------------------------
    def render_page(
        self,
        page_index: int,
        zoom: float = 1.0,
        dpi: int = 96,
        invert_night: bool = False,
        show_annots: bool = True,
    ) -> RenderedPage:
        page = self.doc[page_index]
        scale = (dpi / 72.0) * max(0.15, min(6.0, zoom))
        mat = fitz.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=mat, alpha=False, annots=show_annots)
        if invert_night:
            pix.invert_irect(pix.irect)
        rect = page.rect
        return RenderedPage(
            page_index=page_index,
            width=pix.width,
            height=pix.height,
            stride=pix.stride,
            samples=bytes(pix.samples),
            scale=scale,
            pdf_width=rect.width,
            pdf_height=rect.height,
        )

    def render_thumbnail(self, page_index: int, max_width: int = 160) -> RenderedPage:
        page = self.doc[page_index]
        rect = page.rect
        scale = max_width / max(rect.width, 1.0)
        mat = fitz.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        return RenderedPage(
            page_index=page_index,
            width=pix.width,
            height=pix.height,
            stride=pix.stride,
            samples=bytes(pix.samples),
            scale=scale,
            pdf_width=rect.width,
            pdf_height=rect.height,
        )

    # ------------------------------------------------------------------
    # Metadados, fontes e segurança
    # ------------------------------------------------------------------
    def get_metadata(self) -> DocumentMetadata:
        md = self.doc.metadata or {}
        file_size = 0
        if self.file_path and Path(self.file_path).exists():
            file_size = Path(self.file_path).stat().st_size
        fonts_seen: dict[str, dict[str, Any]] = {}
        for i in range(min(self.page_count, 50)):
            for f in self.doc[i].get_fonts(full=True):
                # (xref, ext, type, basefont, name, encoding, ...)
                basefont = f[3] or f[4] or "Desconhecida"
                if basefont not in fonts_seen:
                    fonts_seen[basefont] = {
                        "name": basefont,
                        "type": f[2],
                        "encoding": f[5],
                        "embedded": bool(f[1] and f[1] != "n/a"),
                    }
        return DocumentMetadata(
            title=md.get("title") or "",
            author=md.get("author") or "",
            subject=md.get("subject") or "",
            keywords=md.get("keywords") or "",
            creator=md.get("creator") or "",
            producer=md.get("producer") or "",
            creation_date=md.get("creationDate") or "",
            mod_date=md.get("modDate") or "",
            page_count=self.page_count,
            file_size_bytes=file_size,
            pdf_version=md.get("format") or "PDF 1.7",
            is_encrypted=bool(self.doc.is_encrypted),
            permissions=int(self.doc.permissions),
            fonts=list(fonts_seen.values()),
        )

    def set_metadata(
        self,
        title: str | None = None,
        author: str | None = None,
        subject: str | None = None,
        keywords: str | None = None,
        creator: str | None = None,
    ) -> None:
        self.push_undo_state()
        md = dict(self.doc.metadata or {})
        if title is not None:
            md["title"] = title
        if author is not None:
            md["author"] = author
        if subject is not None:
            md["subject"] = subject
        if keywords is not None:
            md["keywords"] = keywords
        if creator is not None:
            md["creator"] = creator
        md["producer"] = f"{APP_NAME} {APP_VERSION}"
        self.doc.set_metadata(md)

    # ------------------------------------------------------------------
    # Marcadores (Bookmarks / TOC)
    # ------------------------------------------------------------------
    def get_bookmarks(self) -> list[BookmarkItem]:
        toc = self.doc.get_toc(simple=True)
        return [BookmarkItem(level=item[0], title=item[1], page_number=item[2]) for item in toc]

    def set_bookmarks(self, items: list[BookmarkItem]) -> None:
        self.push_undo_state()
        toc = [[max(1, it.level), it.title, max(1, min(self.page_count, it.page_number))] for it in items]
        self.doc.set_toc(toc)

    def add_bookmark(self, title: str, page_number: int, level: int = 1) -> list[BookmarkItem]:
        items = self.get_bookmarks()
        items.append(BookmarkItem(level=level, title=title, page_number=page_number))
        self.set_bookmarks(items)
        return items

    def delete_bookmark(self, index: int) -> list[BookmarkItem]:
        items = self.get_bookmarks()
        if 0 <= index < len(items):
            items.pop(index)
            self.set_bookmarks(items)
        return items

    def rename_bookmark(self, index: int, new_title: str, new_page: int | None = None) -> list[BookmarkItem]:
        items = self.get_bookmarks()
        if 0 <= index < len(items):
            items[index].title = new_title
            if new_page is not None:
                items[index].page_number = max(1, min(self.page_count, new_page))
            self.set_bookmarks(items)
        return items

    # ------------------------------------------------------------------
    # Pesquisa de Texto (Simples e Avançada)
    # ------------------------------------------------------------------
    def search_text(
        self,
        query: str,
        case_sensitive: bool = False,
        whole_word: bool = False,
    ) -> list[SearchMatch]:
        if not query or not query.strip():
            return []
        matches: list[SearchMatch] = []
        pattern = re.compile(
            (r"\b" + re.escape(query) + r"\b") if whole_word else re.escape(query),
            0 if case_sensitive else re.IGNORECASE,
        )
        for pno in range(self.page_count):
            page = self.doc[pno]
            page_text = page.get_text("text")
            if not pattern.search(page_text):
                continue
            rects = page.search_for(query)
            if not rects:
                continue
            lines = [ln.strip() for ln in page_text.splitlines() if pattern.search(ln)]
            for idx, r in enumerate(rects):
                # Valida filtro exato quando case_sensitive ou whole_word estiver ativo
                if case_sensitive or whole_word:
                    clip_txt = page.get_text("text", clip=r + (-2, -2, 2, 2)).strip()
                    if clip_txt and not pattern.search(clip_txt):
                        continue
                snippet = lines[min(idx, len(lines) - 1)][:110] if lines else query
                matches.append(
                    SearchMatch(
                        page_index=pno,
                        rect=(r.x0, r.y0, r.x1, r.y1),
                        snippet=snippet,
                        file_path=self.file_path or self.display_name,
                    )
                )
        return matches

    @staticmethod
    def search_in_folder(
        folder: str,
        query: str,
        case_sensitive: bool = False,
        whole_word: bool = False,
        recursive: bool = True,
    ) -> list[SearchMatch]:
        results: list[SearchMatch] = []
        root = Path(folder)
        glob_pattern = "**/*.pdf" if recursive else "*.pdf"
        for pdf_file in sorted(root.glob(glob_pattern)):
            try:
                sess = PDFDocumentSession.open(str(pdf_file))
                try:
                    results.extend(sess.search_text(query, case_sensitive=case_sensitive, whole_word=whole_word))
                finally:
                    sess.close()
            except Exception:
                continue
        return results

    # ------------------------------------------------------------------
    # Anexos embutidos e Portfólio de PDF
    # ------------------------------------------------------------------
    def list_attachments(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for name in self.doc.embfile_names():
            info = self.doc.embfile_info(name)
            items.append(
                {
                    "name": name,
                    "filename": info.get("filename", name),
                    "size": info.get("size", 0),
                    "desc": info.get("desc", ""),
                }
            )
        return items

    def add_attachment(self, file_path: str, desc: str = "") -> str:
        p = Path(file_path)
        data = p.read_bytes()
        self.push_undo_state()
        name = p.name
        existing = set(self.doc.embfile_names())
        counter = 1
        while name in existing:
            name = f"{p.stem}_{counter}{p.suffix}"
            counter += 1
        self.doc.embfile_add(name, data, filename=p.name, desc=desc or f"Anexo adicionado via {APP_NAME}")
        return name

    def extract_attachment(self, name: str, output_path: str) -> str:
        data = self.doc.embfile_get(name)
        Path(output_path).write_bytes(data)
        return output_path

    def delete_attachment(self, name: str) -> None:
        if name in self.doc.embfile_names():
            self.push_undo_state()
            self.doc.embfile_del(name)

    @staticmethod
    def create_portfolio(file_paths: list[str], output_path: str, title: str = "Portfólio de PDFs") -> str:
        doc = fitz.open()
        page = doc.new_page(width=595.28, height=841.89)
        page.insert_text((50, 70), title, fontsize=22, fontname="helv", color=(0.12, 0.25, 0.45))
        page.insert_text(
            (50, 100),
            f"Criado com {APP_NAME} — Contém {len(file_paths)} arquivo(s) anexado(s):",
            fontsize=11,
            fontname="helv",
            color=(0.3, 0.3, 0.3),
        )
        y = 135
        for idx, fp in enumerate(file_paths, start=1):
            p = Path(fp)
            if not p.exists():
                continue
            data = p.read_bytes()
            doc.embfile_add(p.name, data, filename=p.name, desc=f"Item {idx} do portfólio")
            size_kb = len(data) / 1024.0
            page.insert_text((60, y), f"{idx}. {p.name} ({size_kb:.1f} KB)", fontsize=10.5, fontname="helv")
            y += 20
            if y > 780:
                page = doc.new_page(width=595.28, height=841.89)
                y = 60
        doc.set_metadata({"title": title, "creator": f"{APP_NAME} {APP_VERSION}", "producer": f"{APP_NAME} {APP_VERSION}"})
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        doc.save(output_path, garbage=3, deflate=True)
        doc.close()
        return output_path

    # ------------------------------------------------------------------
    # Camadas (OCG - Optional Content Groups)
    # ------------------------------------------------------------------
    def list_layers(self) -> list[LayerInfo]:
        ocgs = self.doc.get_ocgs()
        layers: list[LayerInfo] = []
        for xref, info in ocgs.items():
            layers.append(
                LayerInfo(
                    xref=int(xref),
                    name=str(info.get("name", f"Camada {xref}")),
                    on=bool(info.get("on", True)),
                    intent=str(info.get("intent", "")),
                )
            )
        return layers

    def set_layer_visibility(self, xref: int, visible: bool) -> None:
        self.push_undo_state()
        if visible:
            self.doc.set_layer(-1, on=[xref])
        else:
            self.doc.set_layer(-1, off=[xref])

    # ------------------------------------------------------------------
    # Detecção de PDF digitalizado & extração de texto (TTS/Busca)
    # ------------------------------------------------------------------
    def is_scanned_document(self) -> bool:
        """Retorna True se o documento possuir páginas com imagens mas praticamente sem texto extraível."""
        if self.page_count == 0:
            return False
        sample_pages = min(self.page_count, 5)
        image_only_pages = 0
        for i in range(sample_pages):
            page = self.doc[i]
            text = page.get_text("text").strip()
            images = page.get_images(full=False)
            if len(text) < 20 and len(images) >= 1:
                image_only_pages += 1
        return image_only_pages >= max(1, sample_pages // 2 + (sample_pages % 2))

    def extract_page_text(self, page_index: int) -> str:
        return self.doc[page_index].get_text("text").replace("\xa0", " ").replace("\xad", "-")

    def extract_all_text(self) -> str:
        return "\n\n".join(self.extract_page_text(i) for i in range(self.page_count))
