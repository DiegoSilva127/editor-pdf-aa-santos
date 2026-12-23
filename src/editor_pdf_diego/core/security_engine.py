"""Motor de Segurança, Redação Definitiva, Sanitização, Compressão e Assinatura Digital Criptográfica (PKCS#12)."""

from __future__ import annotations

import datetime as dt
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import fitz  # PyMuPDF
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from PIL import Image

from editor_pdf_diego import APP_NAME, APP_VERSION
from editor_pdf_diego.config import get_data_dir
from editor_pdf_diego.core.document_engine import PDFDocumentSession


SMART_REDACT_PRESETS: dict[str, str] = {
    "CPF": r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b",
    "CNPJ": r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b",
    "E-mail": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
    "Telefone (BR)": r"(?:\+55\s?)?(?:\(?\d{2}\)?\s?)(?:9?\d{4}-?\d{4})\b",
    "CEP": r"\b\d{5}-?\d{3}\b",
    "Cartão de Crédito": r"\b(?:\d{4}[\s-]?){3}\d{4}\b",
}


@dataclass
class CompressionResult:
    original_bytes: int
    compressed_bytes: int
    saved_percent: float
    output_path: str


@dataclass
class SignatureValidationInfo:
    field_name: str
    signer_name: str
    intact: bool
    valid_crypto: bool
    reason: str
    location: str
    signing_time: str
    summary: str


# ======================================================================
# 1. CRIPTOGRAFIA AES-256 E PERMISSÕES GRANULARES
# ======================================================================
def build_permissions_flags(
    allow_print_high: bool = True,
    allow_print_low: bool = True,
    allow_copy: bool = True,
    allow_modify: bool = False,
    allow_annotate: bool = True,
    allow_forms: bool = True,
    allow_assemble: bool = False,
) -> int:
    perms = fitz.PDF_PERM_ACCESSIBILITY
    if allow_print_high:
        perms |= fitz.PDF_PERM_PRINT | fitz.PDF_PERM_PRINT_HQ
    elif allow_print_low:
        perms |= fitz.PDF_PERM_PRINT
    if allow_copy:
        perms |= fitz.PDF_PERM_COPY
    if allow_modify:
        perms |= fitz.PDF_PERM_MODIFY
    if allow_annotate:
        perms |= fitz.PDF_PERM_ANNOTATE
    if allow_forms:
        perms |= fitz.PDF_PERM_FORM
    if allow_assemble:
        perms |= fitz.PDF_PERM_ASSEMBLE
    return int(perms)


def encrypt_pdf(
    input_pdf: str,
    output_pdf: str,
    user_password: str = "",
    owner_password: str = "",
    permissions: int | None = None,
    open_password_if_needed: str | None = None,
) -> str:
    """Protege o PDF com criptografia AES-256 e permissões granulares."""
    if not user_password and not owner_password:
        raise ValueError("Defina pelo menos uma senha de abertura ou uma senha de permissões.")
    doc = fitz.open(input_pdf)
    try:
        if doc.needs_pass and open_password_if_needed:
            doc.authenticate(open_password_if_needed)
        perms = permissions if permissions is not None else build_permissions_flags()
        eff_owner = owner_password or user_password
        Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)
        doc.save(
            output_pdf,
            encryption=fitz.PDF_ENCRYPT_AES_256,
            user_pw=user_password,
            owner_pw=eff_owner,
            permissions=perms,
            garbage=3,
            deflate=True,
        )
        return output_pdf
    finally:
        doc.close()


def remove_pdf_security(input_pdf: str, output_pdf: str, password: str) -> str:
    """Remove criptografia/restrições de um PDF fornecendo a senha válida."""
    doc = fitz.open(input_pdf)
    try:
        if doc.needs_pass:
            if not doc.authenticate(password):
                raise PermissionError("Senha incorreta para remover a segurança do PDF.")
        elif password:
            doc.authenticate(password)
        Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)
        doc.save(output_pdf, encryption=fitz.PDF_ENCRYPT_NONE, garbage=3, deflate=True)
        return output_pdf
    finally:
        doc.close()


# ======================================================================
# 2. REDAÇÃO / TARJA PRETA IRREVERSÍVEL (REAL STREAM REMOVAL)
# ======================================================================
def mark_redaction(
    session: PDFDocumentSession,
    page_index: int,
    rect: tuple[float, float, float, float],
    overlay_text: str = "",
    fill_color: tuple[float, float, float] = (0.0, 0.0, 0.0),
    text_color: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> int:
    """Marca uma área no documento para posterior redação definitiva."""
    session.push_undo_state()
    page = session.doc[page_index]
    annot = page.add_redact_annot(
        fitz.Rect(rect),
        text=overlay_text,
        fontsize=9,
        fill=fill_color,
        text_color=text_color,
        align=fitz.TEXT_ALIGN_CENTER,
    )
    annot.update()
    return int(annot.xref)


def search_and_mark_redactions(
    session: PDFDocumentSession,
    query: str = "",
    regex_pattern: str | None = None,
    preset_names: list[str] | None = None,
    overlay_text: str = "",
    fill_color: tuple[float, float, float] = (0.0, 0.0, 0.0),
    page_indices: Iterable[int] | None = None,
) -> int:
    """Pesquisa termos exatos, regex customizada ou padrões sensíveis (CPF, CNPJ, E-mail...) e marca todas as ocorrências."""
    patterns: list[re.Pattern[str]] = []
    if query.strip():
        patterns.append(re.compile(re.escape(query.strip()), re.IGNORECASE))
    if regex_pattern and regex_pattern.strip():
        patterns.append(re.compile(regex_pattern.strip(), re.IGNORECASE))
    for pname in preset_names or []:
        if pname in SMART_REDACT_PRESETS:
            patterns.append(re.compile(SMART_REDACT_PRESETS[pname], re.IGNORECASE))
    if not patterns:
        return 0

    pages = list(page_indices) if page_indices is not None else list(range(session.page_count))
    found_rects: list[tuple[int, fitz.Rect]] = []

    for pno in pages:
        page = session.doc[pno]
        full_text = page.get_text("text")
        matched_strings: set[str] = set()
        for pat in patterns:
            for m in pat.finditer(full_text):
                token = m.group(0).strip()
                if token:
                    matched_strings.add(token)
        for token in matched_strings:
            for r in page.search_for(token):
                found_rects.append((pno, r))

    if not found_rects:
        return 0

    session.push_undo_state()
    for pno, r in found_rects:
        page = session.doc[pno]
        annot = page.add_redact_annot(
            r + (-0.5, -0.5, 0.5, 0.5),
            text=overlay_text,
            fontsize=8,
            fill=fill_color,
            text_color=(1, 1, 1),
            align=fitz.TEXT_ALIGN_CENTER,
        )
        annot.update()
    return len(found_rects)


def apply_redactions(session: PDFDocumentSession, page_indices: Iterable[int] | None = None) -> int:
    """Aplica definitivamente todas as marcas de redação removendo texto e pixels subjacentes do stream PDF."""
    pages = list(page_indices) if page_indices is not None else list(range(session.page_count))
    applied_pages = 0
    # Conta se há redações pendentes antes de gravar snapshot Undo
    has_any = any(
        any(a.type[0] == fitz.PDF_ANNOT_REDACT for a in (session.doc[p].annots() or []))
        for p in pages
    )
    if not has_any:
        return 0

    session.push_undo_state()
    for pno in pages:
        page = session.doc[pno]
        if any(a.type[0] == fitz.PDF_ANNOT_REDACT for a in (page.annots() or [])):
            page.apply_redactions(
                images=fitz.PDF_REDACT_IMAGE_PIXELS,
                graphics=getattr(fitz, "PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED", 2),
            )
            applied_pages += 1
    return applied_pages


# ======================================================================
# 3. REMOVER DADOS OCULTOS (SANITIZAÇÃO)
# ======================================================================
def remove_hidden_data(
    session: PDFDocumentSession,
    remove_metadata: bool = True,
    remove_annotations: bool = False,
    remove_attachments: bool = True,
    remove_bookmarks: bool = False,
    remove_form_fields: bool = False,
) -> dict[str, int]:
    """Sanitiza metadados, XMP, anexos, anotações e dados ocultos do documento."""
    session.push_undo_state()
    stats = {"metadata": 0, "annotations": 0, "attachments": 0, "bookmarks": 0, "forms": 0}

    if remove_metadata:
        session.doc.set_metadata({})
        try:
            session.doc.del_xml_metadata()
        except Exception:
            pass
        stats["metadata"] = 1

    if remove_attachments:
        for name in list(session.doc.embfile_names()):
            session.doc.embfile_del(name)
            stats["attachments"] += 1

    if remove_bookmarks:
        toc = session.doc.get_toc()
        if toc:
            session.doc.set_toc([])
            stats["bookmarks"] = len(toc)

    if remove_annotations or remove_form_fields:
        for pno in range(session.page_count):
            page = session.doc[pno]
            if remove_annotations:
                for a in list(page.annots() or []):
                    page.delete_annot(a)
                    stats["annotations"] += 1
            if remove_form_fields:
                for w in list(page.widgets() or []):
                    page.delete_widget(w)
                    stats["forms"] += 1

    return stats


# ======================================================================
# 4. COMPRESSÃO / OTIMIZAÇÃO DE PDF
# ======================================================================
COMPRESSION_PROFILES: dict[str, dict[str, int]] = {
    "low": {"max_dim": 2200, "jpeg_quality": 85},
    "medium": {"max_dim": 1600, "jpeg_quality": 70},
    "high": {"max_dim": 1200, "jpeg_quality": 52},
    "ultra": {"max_dim": 900, "jpeg_quality": 38},
}


def compress_pdf(
    input_pdf: str,
    output_pdf: str,
    profile: str = "medium",  # "low" | "medium" | "high" | "ultra"
) -> CompressionResult:
    """Comprime PDF reamostrando imagens grandes, deduplicando objetos e limpando streams."""
    cfg = COMPRESSION_PROFILES.get(profile, COMPRESSION_PROFILES["medium"])
    max_dim = cfg["max_dim"]
    jpeg_quality = cfg["jpeg_quality"]

    orig_size = Path(input_pdf).stat().st_size
    doc = fitz.open(input_pdf)
    try:
        processed_xrefs: set[int] = set()
        for page in doc:
            for img_info in page.get_images(full=True):
                xref = int(img_info[0])
                if xref in processed_xrefs:
                    continue
                processed_xrefs.add(xref)
                try:
                    extracted = doc.extract_image(xref)
                    raw_bytes = extracted.get("image")
                    if not raw_bytes or len(raw_bytes) < 12_000:
                        continue
                    im = Image.open(io.BytesIO(raw_bytes))
                    # Mantém transparência se houver canal alfa real
                    has_alpha = im.mode in ("RGBA", "LA") or ("transparency" in im.info)
                    if max(im.width, im.height) > max_dim:
                        im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    if has_alpha:
                        im.save(buf, format="PNG", optimize=True)
                    else:
                        im.convert("RGB").save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
                    new_bytes = buf.getvalue()
                    if len(new_bytes) < len(raw_bytes):
                        page.replace_image(xref, stream=new_bytes)
                except Exception:
                    continue

        try:
            doc.scrub(
                attached_files=False,
                clean_pages=True,
                embedded_files=False,
                hidden_text=False,
                javascript=False,
                metadata=False,
                redactions=False,
                remove_links=False,
                reset_fields=False,
                reset_responses=False,
                thumbnails=True,
                xml_metadata=False,
            )
        except Exception:
            pass

        Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)
        doc.save(output_pdf, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)
    finally:
        doc.close()

    comp_size = Path(output_pdf).stat().st_size
    saved_pct = max(0.0, ((orig_size - comp_size) / max(1, orig_size)) * 100.0)
    return CompressionResult(
        original_bytes=orig_size,
        compressed_bytes=comp_size,
        saved_percent=round(saved_pct, 2),
        output_path=output_pdf,
    )


# ======================================================================
# 5. ASSINATURA DIGITAL CRIPTOGRÁFICA (CERTIFICADO PKCS#12 .PFX / .P12)
# ======================================================================
def generate_self_signed_pkcs12(
    common_name: str,
    password: str,
    output_pfx_path: str | None = None,
    organization: str = "Editor PDF AA Santos",
    email: str = "",
    valid_days: int = 1825,
) -> str:
    """Gera um certificado digital RSA-2048 autoassinado em formato PKCS#12 (.pfx) para assinatura local imediata."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    attrs = [
        x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, organization),
        x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
    ]
    if email:
        attrs.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, email))
    subject = issuer = x509.Name(attrs)
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=valid_days))
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=True,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    enc = (
        serialization.BestAvailableEncryption(password.encode("utf-8"))
        if password
        else serialization.NoEncryption()
    )
    pfx_bytes = pkcs12.serialize_key_and_certificates(
        name=common_name.encode("utf-8"),
        key=key,
        cert=cert,
        cas=None,
        encryption_algorithm=enc,
    )
    if not output_pfx_path:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in common_name).strip() or "certificado"
        output_pfx_path = str(get_data_dir() / "certs" / f"{safe}.pfx")
    out = Path(output_pfx_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(pfx_bytes)
    return str(out)


def compute_signature_box(
    page_w: float,
    page_h: float,
    position: str = "bottom_right",  # "bottom_right" | "bottom_left" | "top_right" | "top_left"
    width: float = 210.0,
    height: float = 68.0,
    margin: float = 28.0,
) -> tuple[float, float, float, float]:
    """Calcula a caixa do selo visual de assinatura em coordenadas PDF (origem base-esquerda)."""
    w = min(width, max(80.0, page_w - 2 * margin))
    h = min(height, max(40.0, page_h - 2 * margin))
    if position == "bottom_left":
        return (margin, margin, margin + w, margin + h)
    if position == "top_right":
        return (max(margin, page_w - margin - w), max(margin, page_h - margin - h), page_w - margin, page_h - margin)
    if position == "top_left":
        return (margin, max(margin, page_h - margin - h), margin + w, page_h - margin)
    # bottom_right padrão
    return (max(margin, page_w - margin - w), margin, page_w - margin, margin + h)


def sign_pdf_pkcs12(
    input_pdf: str,
    output_pdf: str,
    pfx_path: str,
    pfx_password: str,
    field_name: str = "AssinaturaDigital",
    reason: str = "Documento assinado digitalmente",
    location: str = "Brasil",
    visible: bool = True,
    page_index: int = 0,
    box_pdf: tuple[float, float, float, float] | None = None,
    stamp_position: str = "bottom_right",
) -> str:
    """Assina criptograficamente um PDF com certificado PKCS#12 (.pfx/.p12) usando pyHanko."""
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers
    from pyhanko.stamp import TextStampStyle

    signer = signers.SimpleSigner.load_pkcs12(
        pfx_file=pfx_path,
        passphrase=pfx_password.encode("utf-8") if pfx_password else None,
    )
    if signer is None:
        raise ValueError("Não foi possível carregar o certificado PKCS#12. Verifique o arquivo e a senha.")

    # Garante nome de campo único se o PDF já tiver assinaturas
    existing_count = 0
    page_w, page_h = 595.0, 842.0
    try:
        d = fitz.open(input_pdf)
        if len(d):
            pg_ref = d[min(page_index, len(d) - 1)]
            page_w, page_h = float(pg_ref.rect.width), float(pg_ref.rect.height)
        for pg in d:
            for w in pg.widgets() or []:
                if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE:
                    existing_count += 1
        d.close()
    except Exception:
        pass

    sig_field_name = f"{field_name}_{existing_count + 1}" if existing_count > 0 else field_name
    Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)

    with open(input_pdf, "rb") as inf:
        writer = IncrementalPdfFileWriter(inf, strict=False)
        sig_meta = signers.PdfSignatureMetadata(
            field_name=sig_field_name,
            reason=reason,
            location=location,
            app_build_props=None,
        )

        if visible:
            # Converte coordenadas PyMuPDF (origem topo-esquerda) para PDF padrão (origem base-esquerda)
            if box_pdf:
                x0, y0, x1, y1 = box_pdf
                pdf_box = (x0, max(10.0, page_h - y1), x1, max(30.0, page_h - y0))
            else:
                pdf_box = compute_signature_box(page_w, page_h, position=stamp_position)

            sig_spec = fields.SigFieldSpec(
                sig_field_name=sig_field_name,
                on_page=page_index,
                box=pdf_box,
            )
            stamp_style = TextStampStyle(
                stamp_text=(
                    "Assinado digitalmente por:\n%(signer)s\n"
                    f"Motivo: {reason[:32]}\nData: %(ts)s"
                ),
                border_width=1,
            )
            pdf_signer = signers.PdfSigner(
                signature_meta=sig_meta,
                signer=signer,
                new_field_spec=sig_spec,
                stamp_style=stamp_style,
            )
        else:
            pdf_signer = signers.PdfSigner(
                signature_meta=sig_meta,
                signer=signer,
                new_field_spec=fields.SigFieldSpec(sig_field_name=sig_field_name),
            )

        with open(output_pdf, "wb") as outf:
            pdf_signer.sign_pdf(writer, output=outf)

    return output_pdf


def validate_pdf_signatures(pdf_path: str) -> list[SignatureValidationInfo]:
    """Lista e valida criptograficamente todas as assinaturas digitais incorporadas no PDF."""
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature

    results: list[SignatureValidationInfo] = []
    with open(pdf_path, "rb") as f:
        reader = PdfFileReader(f, strict=False)
        for sig in reader.embedded_signatures:
            field_name = str(sig.field_name or "Assinatura")
            sig_obj = sig.sig_object
            reason = str(sig_obj.get("/Reason", "") or "")
            location = str(sig_obj.get("/Location", "") or "")
            signing_time = str(sig_obj.get("/M", "") or "")
            signer_name = "Signatário desconhecido"
            try:
                cert = sig.signer_cert
                if cert is not None:
                    signer_name = cert.subject.human_friendly
            except Exception:
                pass

            intact = False
            valid_crypto = False
            summary = ""
            try:
                status = validate_pdf_signature(sig)
                intact = bool(status.intact)
                valid_crypto = bool(status.valid)
                summary = status.pretty_print_details()
            except Exception as exc:
                summary = f"Assinatura detectada (aviso de validação: {exc})"

            results.append(
                SignatureValidationInfo(
                    field_name=field_name,
                    signer_name=signer_name,
                    intact=intact,
                    valid_crypto=valid_crypto,
                    reason=reason,
                    location=location,
                    signing_time=signing_time,
                    summary=summary,
                )
            )
    return results
