"""Interface base e registro modular de parsers bancários de extrato PDF -> OFXStatement."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
import re

import fitz  # PyMuPDF

from editor_pdf_diego.core.ofx.models import (
    OFXStatement,
    PDFParseError,
    PDFScannedError,
)


@dataclass(frozen=True)
class WordToken:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    @property
    def y_mid(self) -> float:
        return (self.y0 + self.y1) * 0.5

    @property
    def x_mid(self) -> float:
        return (self.x0 + self.x1) * 0.5


@dataclass
class VisualRow:
    page_index: int
    page_width: float
    words: list[WordToken]

    @property
    def y0(self) -> float:
        return min(w.y0 for w in self.words)

    @property
    def y1(self) -> float:
        return max(w.y1 for w in self.words)

    @property
    def y_mid(self) -> float:
        return sum(w.y_mid for w in self.words) / max(1, len(self.words))

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words).strip()

    def text_in_x_range(self, x_min: float, x_max: float) -> str:
        selected = [w.text for w in self.words if x_min <= w.x_mid < x_max]
        return " ".join(selected).strip()

    def words_in_x_range(self, x_min: float, x_max: float) -> list[WordToken]:
        return [w for w in self.words if x_min <= w.x_mid < x_max]


def extract_visual_rows(page: fitz.Page, y_tolerance: float = 3.2) -> list[VisualRow]:
    """Agrupa palavras do PDF em linhas visuais ordenadas por Y e depois por X."""
    raw_words = page.get_text("words") or []
    tokens = [
        WordToken(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]).strip())
        for w in raw_words
        if str(w[4]).strip()
    ]
    if not tokens:
        return []

    tokens.sort(key=lambda t: (t.y_mid, t.x0))
    rows: list[list[WordToken]] = []
    row_ys: list[float] = []

    for tok in tokens:
        if rows and abs(tok.y_mid - row_ys[-1]) <= y_tolerance:
            rows[-1].append(tok)
            row_ys[-1] = sum(t.y_mid for t in rows[-1]) / len(rows[-1])
        else:
            rows.append([tok])
            row_ys.append(tok.y_mid)

    pw = float(page.rect.width)
    result: list[VisualRow] = []
    for grp in rows:
        grp.sort(key=lambda t: t.x0)
        result.append(VisualRow(page_index=page.number, page_width=pw, words=grp))
    return result


def open_pdf_for_ofx(pdf_path: str, password: str = "") -> tuple[fitz.Document, list[str], str]:
    """Abre um PDF bancário, valida senha e verifica se possui camada de texto pesquisável."""
    p = Path(pdf_path)
    if not p.exists():
        raise PDFParseError(f"Arquivo PDF não encontrado: {pdf_path}")

    try:
        doc = fitz.open(str(p))
    except Exception as exc:
        raise PDFParseError(f"Não foi possível abrir o arquivo PDF '{p.name}': {exc}") from exc

    if doc.needs_pass:
        if not password:
            doc.close()
            raise PDFParseError(
                f"O arquivo '{p.name}' é protegido por senha. Informe a senha no campo acima e tente novamente."
            )
        if doc.authenticate(password) == 0:
            doc.close()
            raise PDFParseError(f"A senha informada para '{p.name}' está incorreta.")

    if len(doc) == 0:
        doc.close()
        raise PDFParseError(f"O arquivo '{p.name}' não possui páginas.")

    page_texts: list[str] = []
    for page in doc:
        txt = (page.get_text("text") or "").replace("\u00a0", " ")
        page_texts.append(txt)
    full_text = "\n".join(page_texts)

    alnum_count = len(re.findall(r"[A-Za-z0-9]", full_text))
    if alnum_count < 25:
        doc.close()
        raise PDFScannedError(
            f"O arquivo '{p.name}' não possui camada de texto pesquisável (PDF digitalizado / imagem).\n"
            "Use primeiro a ferramenta OCR do Editor PDF AA Santos para reconhecer o texto antes de converter para OFX."
        )

    return (doc, page_texts, full_text)


class BaseBankParser(ABC):
    """Classe base para parsers específicos de cada banco/layout."""

    parser_id: str = "base"
    display_name: str = "Base"
    bank_id: str = "000"
    bank_name: str = "Banco"

    @abstractmethod
    def detect_score(self, full_text: str, page_texts: list[str]) -> float:
        """Retorna pontuação de confiança entre 0.0 e 1.0 indicando se o PDF corresponde a este banco."""

    @abstractmethod
    def parse(self, doc: fitz.Document, full_text: str, source_file: str) -> OFXStatement:
        """Extrai cabeçalho de conta, saldos e lista de transações do documento PDF."""


class BankParserRegistry:
    """Registro extensível de parsers bancários com detecção automática e seleção manual."""

    def __init__(self) -> None:
        self._parsers: list[BaseBankParser] = []
        self._by_id: dict[str, BaseBankParser] = {}

    def register(self, parser: BaseBankParser) -> None:
        if parser.parser_id in self._by_id:
            self._parsers = [p for p in self._parsers if p.parser_id != parser.parser_id]
        self._parsers.append(parser)
        self._by_id[parser.parser_id] = parser

    def list_parsers(self) -> list[tuple[str, str]]:
        """Retorna pares (parser_id, rótulo amigável) começando por Detecção Automática."""
        items = [("auto", "Detecção Automática (Recomendado)")]
        for p in self._parsers:
            items.append((p.parser_id, p.display_name))
        return items

    def get(self, parser_id: str) -> BaseBankParser | None:
        return self._by_id.get(parser_id)

    def detect_best(self, full_text: str, page_texts: list[str]) -> tuple[BaseBankParser, float]:
        best_parser: BaseBankParser | None = None
        best_score = -1.0
        for p in self._parsers:
            score = p.detect_score(full_text, page_texts)
            if score > best_score:
                best_score = score
                best_parser = p
        if best_parser is None:
            raise PDFParseError("Nenhum parser bancário registrado.")
        return (best_parser, best_score)

    def parse_pdf(
        self,
        pdf_path: str,
        parser_id: str = "auto",
        password: str = "",
    ) -> OFXStatement:
        """Executa validação, detecção automática/manual e extração completa do PDF para OFXStatement."""
        doc, page_texts, full_text = open_pdf_for_ofx(pdf_path, password=password)
        try:
            if parser_id and parser_id != "auto":
                chosen = self.get(parser_id)
                if chosen is None:
                    raise PDFParseError(f"Layout de banco desconhecido: {parser_id}")
                score = chosen.detect_score(full_text, page_texts)
            else:
                chosen, score = self.detect_best(full_text, page_texts)

            stmt = chosen.parse(doc, full_text, source_file=str(pdf_path))
            # Se na detecção automática um parser específico não encontrou nada, tenta o fallback genérico automaticamente
            if (
                (not parser_id or parser_id == "auto")
                and not stmt.transactions
                and chosen.parser_id != "generic"
            ):
                generic = self.get("generic")
                if generic is not None:
                    alt = generic.parse(doc, full_text, source_file=str(pdf_path))
                    if alt.transactions:
                        chosen = generic
                        score = 0.15
                        stmt = alt

            stmt.parser_id = chosen.parser_id
            stmt.parser_label = chosen.display_name
            stmt.source_file = str(pdf_path)

            if parser_id == "auto" and chosen.parser_id == "generic" and score < 0.5:
                stmt.warnings.insert(
                    0,
                    "Layout de banco não reconhecido automaticamente; utilizado leitor genérico. "
                    "Revise os lançamentos na tabela antes de exportar.",
                )

            if not stmt.transactions:
                stmt.warnings.append(
                    "Nenhum lançamento financeiro encontrado no período deste PDF. "
                    "Verifique se o extrato possui movimentações ou selecione manualmente o banco correto."
                )
            else:
                stmt.assign_unique_fitids(force=True)
            return stmt
        finally:
            doc.close()
