"""Motor completo de Formulários Interativos PDF (AcroForm): criação, edição, preenchimento, alinhamento, reconhecimento e dados."""

from __future__ import annotations

import csv
import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF
import openpyxl

from editor_pdf_diego.core.document_engine import PDFDocumentSession


FIELD_TYPE_MAP = {
    "text": fitz.PDF_WIDGET_TYPE_TEXT,
    "date": fitz.PDF_WIDGET_TYPE_TEXT,
    "checkbox": fitz.PDF_WIDGET_TYPE_CHECKBOX,
    "radio": fitz.PDF_WIDGET_TYPE_RADIOBUTTON,
    "combobox": fitz.PDF_WIDGET_TYPE_COMBOBOX,
    "listbox": fitz.PDF_WIDGET_TYPE_LISTBOX,
    "button": fitz.PDF_WIDGET_TYPE_BUTTON,
    "image": fitz.PDF_WIDGET_TYPE_BUTTON,
    "signature": fitz.PDF_WIDGET_TYPE_SIGNATURE,
}

REVERSE_TYPE_MAP = {
    fitz.PDF_WIDGET_TYPE_TEXT: "text",
    fitz.PDF_WIDGET_TYPE_CHECKBOX: "checkbox",
    fitz.PDF_WIDGET_TYPE_RADIOBUTTON: "radio",
    fitz.PDF_WIDGET_TYPE_COMBOBOX: "combobox",
    fitz.PDF_WIDGET_TYPE_LISTBOX: "listbox",
    fitz.PDF_WIDGET_TYPE_BUTTON: "button",
    fitz.PDF_WIDGET_TYPE_SIGNATURE: "signature",
}


@dataclass
class FormFieldInfo:
    page_index: int
    xref: int
    name: str
    field_type: str
    rect: tuple[float, float, float, float]
    value: Any
    label: str = ""
    choices: list[str] = field(default_factory=list)
    read_only: bool = False
    required: bool = False
    multiline: bool = False
    font_size: float = 10.0


def list_form_fields(session: PDFDocumentSession, page_index: int | None = None) -> list[FormFieldInfo]:
    pages = [page_index] if page_index is not None else list(range(session.page_count))
    items: list[FormFieldInfo] = []
    for pno in pages:
        page = session.doc[pno]
        for w in page.widgets() or []:
            ftype = REVERSE_TYPE_MAP.get(w.field_type, "text")
            choices: list[str] = []
            if w.choice_values:
                for ch in w.choice_values:
                    choices.append(ch[0] if isinstance(ch, (list, tuple)) else str(ch))
            flags = int(w.field_flags or 0)
            items.append(
                FormFieldInfo(
                    page_index=pno,
                    xref=int(w.xref),
                    name=str(w.field_name or ""),
                    field_type=ftype,
                    rect=tuple(w.rect),
                    value=w.field_value,
                    label=str(w.field_label or ""),
                    choices=choices,
                    read_only=bool(flags & fitz.PDF_FIELD_IS_READ_ONLY),
                    required=bool(flags & fitz.PDF_FIELD_IS_REQUIRED),
                    multiline=bool(flags & fitz.PDF_TX_FIELD_IS_MULTILINE),
                    font_size=float(w.text_fontsize or 10.0),
                )
            )
    return items


def add_form_field(
    session: PDFDocumentSession,
    page_index: int,
    field_type: str,
    name: str,
    rect: tuple[float, float, float, float],
    default_value: Any = "",
    choices: list[str] | None = None,
    label: str = "",
    font_size: float = 11.0,
    text_color: tuple[float, float, float] = (0.05, 0.05, 0.05),
    fill_color: tuple[float, float, float] = (0.94, 0.97, 1.0),
    border_color: tuple[float, float, float] = (0.25, 0.45, 0.78),
    required: bool = False,
    read_only: bool = False,
    multiline: bool = False,
    button_caption: str = "",
) -> FormFieldInfo:
    """Adiciona um campo interativo AcroForm (texto, checkbox, radio, combobox, listbox, botão, assinatura, imagem ou data)."""
    if field_type not in FIELD_TYPE_MAP:
        raise ValueError(f"Tipo de campo inválido: {field_type}")

    session.push_undo_state()
    page = session.doc[page_index]
    widget = fitz.Widget()
    widget.rect = fitz.Rect(rect)
    widget.field_name = name
    widget.field_type = FIELD_TYPE_MAP[field_type]
    widget.field_label = label or (
        "Data (DD/MM/AAAA)" if field_type == "date" else ("Clique para inserir imagem" if field_type == "image" else name)
    )
    widget.text_fontsize = font_size
    widget.text_color = list(text_color)
    widget.fill_color = list(fill_color)
    widget.border_color = list(border_color)
    widget.border_width = 1.0

    flags = 0
    if required:
        flags |= fitz.PDF_FIELD_IS_REQUIRED
    if read_only:
        flags |= fitz.PDF_FIELD_IS_READ_ONLY
    if multiline and field_type in ("text", "date"):
        flags |= fitz.PDF_TX_FIELD_IS_MULTILINE
    if field_type == "button" or field_type == "image":
        flags |= fitz.PDF_BTN_FIELD_IS_PUSHBUTTON
        widget.button_caption = button_caption or ("Selecionar Imagem" if field_type == "image" else "Enviar")
    widget.field_flags = flags

    if field_type in ("combobox", "listbox"):
        opts = choices or ["Opção 1", "Opção 2", "Opção 3"]
        widget.choice_values = opts
        widget.field_value = default_value or opts[0]
    elif field_type == "checkbox":
        widget.field_value = bool(default_value)
    elif field_type == "radio":
        widget.field_value = bool(default_value)
    elif field_type == "date":
        widget.field_value = str(default_value or "")
    elif field_type in ("text",):
        widget.field_value = str(default_value or "")

    annot = page.add_widget(widget)
    xref = int(annot.xref) if annot is not None else 0
    return FormFieldInfo(
        page_index=page_index,
        xref=xref,
        name=name,
        field_type=field_type,
        rect=tuple(widget.rect),
        value=widget.field_value,
        label=widget.field_label,
        choices=choices or [],
        read_only=read_only,
        required=required,
        multiline=multiline,
        font_size=font_size,
    )


def _recreate_widget_with_value(page: fitz.Page, w: fitz.Widget, new_value: Any) -> None:
    """Recria widget preservando todas as propriedades com novo valor (garante limpeza real para string vazia)."""
    nw = fitz.Widget()
    nw.rect = fitz.Rect(w.rect)
    nw.field_name = w.field_name
    nw.field_type = w.field_type
    nw.field_label = w.field_label or ""
    nw.field_flags = int(w.field_flags or 0)
    nw.text_fontsize = float(w.text_fontsize or 10.0)
    if w.text_color:
        nw.text_color = list(w.text_color)
    if w.fill_color:
        nw.fill_color = list(w.fill_color)
    if w.border_color:
        nw.border_color = list(w.border_color)
    nw.border_width = float(w.border_width or 1.0)
    if w.choice_values:
        nw.choice_values = [ch[0] if isinstance(ch, (list, tuple)) else str(ch) for ch in w.choice_values]
    nw.field_value = new_value
    page.delete_widget(w)
    page.add_widget(nw)


def update_form_field_value(
    session: PDFDocumentSession,
    field_name: str,
    value: Any,
    page_index: int | None = None,
) -> bool:
    pages = [page_index] if page_index is not None else list(range(session.page_count))
    updated = False
    for pno in pages:
        page = session.doc[pno]
        for w in list(page.widgets() or []):
            if w.field_name == field_name:
                if not updated:
                    session.push_undo_state()
                if w.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                    w.field_value = bool(value) if not isinstance(value, str) else value.lower() in ("true", "1", "yes", "sim", "on")
                    w.update()
                else:
                    val_str = "" if value is None else str(value)
                    if not val_str:
                        _recreate_widget_with_value(page, w, "")
                    else:
                        w.field_value = val_str
                        w.update()
                updated = True
    return updated


def update_form_field_properties(
    session: PDFDocumentSession,
    page_index: int,
    field_name: str,
    new_name: str | None = None,
    new_rect: tuple[float, float, float, float] | None = None,
    label: str | None = None,
    font_size: float | None = None,
    required: bool | None = None,
    read_only: bool | None = None,
    choices: list[str] | None = None,
) -> bool:
    page = session.doc[page_index]
    for w in page.widgets() or []:
        if w.field_name == field_name:
            session.push_undo_state()
            if new_name:
                w.field_name = new_name
            if new_rect:
                w.rect = fitz.Rect(new_rect)
            if label is not None:
                w.field_label = label
            if font_size is not None:
                w.text_fontsize = font_size
            flags = int(w.field_flags or 0)
            if required is not None:
                flags = (flags | fitz.PDF_FIELD_IS_REQUIRED) if required else (flags & ~fitz.PDF_FIELD_IS_REQUIRED)
            if read_only is not None:
                flags = (flags | fitz.PDF_FIELD_IS_READ_ONLY) if read_only else (flags & ~fitz.PDF_FIELD_IS_READ_ONLY)
            w.field_flags = flags
            if choices is not None and w.field_type in (fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
                w.choice_values = choices
            w.update()
            return True
    return False


def delete_form_field(session: PDFDocumentSession, page_index: int, field_name: str) -> bool:
    page = session.doc[page_index]
    for w in page.widgets() or []:
        if w.field_name == field_name:
            session.push_undo_state()
            page.delete_widget(w)
            return True
    return False


def reset_form_fields(session: PDFDocumentSession) -> int:
    """Limpa todos os campos do formulário restaurando valores vazios/desmarcados."""
    fields = list_form_fields(session)
    if not fields:
        return 0
    session.push_undo_state()
    count = 0
    for pno in range(session.page_count):
        page = session.doc[pno]
        for w in list(page.widgets() or []):
            if w.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                w.field_value = False
                w.update()
            elif w.field_type in (fitz.PDF_WIDGET_TYPE_TEXT, fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
                _recreate_widget_with_value(page, w, "")
            count += 1
    return count


def align_form_fields(
    session: PDFDocumentSession,
    page_index: int,
    field_names: list[str],
    alignment: str,  # "left" | "right" | "top" | "bottom" | "hcenter" | "vcenter"
) -> int:
    page = session.doc[page_index]
    widgets = [w for w in (page.widgets() or []) if w.field_name in set(field_names)]
    if len(widgets) < 2:
        return 0
    session.push_undo_state()
    rects = [w.rect for w in widgets]
    if alignment == "left":
        ref = min(r.x0 for r in rects)
        for w in widgets:
            dx = ref - w.rect.x0
            w.rect = fitz.Rect(w.rect.x0 + dx, w.rect.y0, w.rect.x1 + dx, w.rect.y1)
            w.update()
    elif alignment == "right":
        ref = max(r.x1 for r in rects)
        for w in widgets:
            dx = ref - w.rect.x1
            w.rect = fitz.Rect(w.rect.x0 + dx, w.rect.y0, w.rect.x1 + dx, w.rect.y1)
            w.update()
    elif alignment == "top":
        ref = min(r.y0 for r in rects)
        for w in widgets:
            dy = ref - w.rect.y0
            w.rect = fitz.Rect(w.rect.x0, w.rect.y0 + dy, w.rect.x1, w.rect.y1 + dy)
            w.update()
    elif alignment == "bottom":
        ref = max(r.y1 for r in rects)
        for w in widgets:
            dy = ref - w.rect.y1
            w.rect = fitz.Rect(w.rect.x0, w.rect.y0 + dy, w.rect.x1, w.rect.y1 + dy)
            w.update()
    elif alignment == "hcenter":
        ref = sum((r.x0 + r.x1) / 2.0 for r in rects) / len(rects)
        for w in widgets:
            dx = ref - (w.rect.x0 + w.rect.x1) / 2.0
            w.rect = fitz.Rect(w.rect.x0 + dx, w.rect.y0, w.rect.x1 + dx, w.rect.y1)
            w.update()
    elif alignment == "vcenter":
        ref = sum((r.y0 + r.y1) / 2.0 for r in rects) / len(rects)
        for w in widgets:
            dy = ref - (w.rect.y0 + w.rect.y1) / 2.0
            w.rect = fitz.Rect(w.rect.x0, w.rect.y0 + dy, w.rect.x1, w.rect.y1 + dy)
            w.update()
    return len(widgets)


def auto_recognize_form_fields(session: PDFDocumentSession, page_index: int) -> list[FormFieldInfo]:
    """Reconhecimento heurístico automático de campos (linhas sublinhadas, caixas vazias e quadrados de checkbox)."""
    page = session.doc[page_index]
    existing_rects = [w.rect for w in (page.widgets() or [])]
    candidates: list[tuple[str, fitz.Rect]] = []

    # 1) Procura retângulos pequenos (checkbox) e caixas/linhas horizontais (campos de texto) nos vetores da página
    for drawing in page.get_drawings():
        r = drawing.get("rect")
        if not r:
            continue
        rect = fitz.Rect(r)
        w, h = rect.width, rect.height
        if 8 <= w <= 22 and 8 <= h <= 22 and abs(w - h) <= 4:
            candidates.append(("checkbox", rect))
        elif 55 <= w <= 450 and 12 <= h <= 36:
            # Evita caixas que já possuem texto preenchido dentro
            if not page.get_text("text", clip=rect).strip():
                candidates.append(("text", rect))
        elif 55 <= w <= 450 and h <= 2.5:
            # Linha horizontal de preenchimento -> cria campo imediatamente acima
            field_r = fitz.Rect(rect.x0, max(4.0, rect.y0 - 18.0), rect.x1, rect.y0 - 1.0)
            if not page.get_text("text", clip=field_r).strip():
                candidates.append(("text", field_r))

    # 2) Procura sequências de underlines (_____) no texto
    for r in page.search_for("____"):
        field_r = fitz.Rect(r.x0, max(4.0, r.y0 - 4.0), r.x1, r.y1 + 2.0)
        candidates.append(("text", field_r))

    # Filtra duplicados/sobreposições e cria os campos
    created: list[FormFieldInfo] = []
    used_rects = list(existing_rects)
    counter = len(existing_rects) + 1
    for ftype, rect in candidates:
        if any(rect.intersects(ur) for ur in used_rects):
            continue
        name = f"campo_{ftype}_{page_index + 1}_{counter}"
        info = add_form_field(session, page_index, ftype, name, (rect.x0, rect.y0, rect.x1, rect.y1))
        created.append(info)
        used_rects.append(rect)
        counter += 1
    return created


def export_form_data(session: PDFDocumentSession, output_path: str) -> int:
    """Exporta valores dos campos do formulário para JSON, CSV, XLSX ou XFDF."""
    fields = list_form_fields(session)
    data = {f.name: f.value for f in fields if f.name}
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ext = out.suffix.lower()

    if ext == ".json":
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    elif ext == ".csv":
        with open(out, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, delimiter=";")
            writer.writerow(["Campo", "Tipo", "Página", "Valor"])
            for fld in fields:
                writer.writerow([fld.name, fld.field_type, fld.page_index + 1, fld.value])
    elif ext == ".xlsx":
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Formulario"
        ws.append(["Campo", "Tipo", "Página", "Valor"])
        for fld in fields:
            ws.append([fld.name, fld.field_type, fld.page_index + 1, str(fld.value or "")])
        wb.save(str(out))
    elif ext == ".xfdf":
        root = ET.Element("xfdf", xmlns="http://ns.adobe.com/xfdf/")
        fields_el = ET.SubElement(root, "fields")
        for k, v in data.items():
            fel = ET.SubElement(fields_el, "field", name=k)
            vel = ET.SubElement(fel, "value")
            vel.text = "" if v is None else str(v)
        ET.ElementTree(root).write(str(out), encoding="utf-8", xml_declaration=True)
    else:
        raise ValueError(f"Formato de exportação de formulário não suportado: {ext}")
    return len(fields)


def import_form_data(session: PDFDocumentSession, input_path: str) -> int:
    """Importa valores de formulário de arquivos JSON, CSV ou XFDF."""
    p = Path(input_path)
    ext = p.suffix.lower()
    mapping: dict[str, Any] = {}

    if ext == ".json":
        mapping = json.loads(p.read_text(encoding="utf-8"))
    elif ext == ".csv":
        with open(p, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f, delimiter=";")
            for row in reader:
                if row.get("Campo"):
                    mapping[row["Campo"]] = row.get("Valor", "")
    elif ext == ".xfdf":
        tree = ET.parse(str(p))
        root = tree.getroot()
        for fel in root.iter():
            if fel.tag.endswith("field") and fel.attrib.get("name"):
                val_el = next((c for c in fel if c.tag.endswith("value")), None)
                mapping[fel.attrib["name"]] = (val_el.text or "") if val_el is not None else ""
    else:
        raise ValueError(f"Formato de importação não suportado: {ext}")

    updated = 0
    for k, v in mapping.items():
        if update_form_field_value(session, k, v):
            updated += 1
    return updated
