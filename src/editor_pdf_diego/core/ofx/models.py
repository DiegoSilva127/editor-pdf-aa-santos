"""Modelos financeiros, validações e utilitários de data/moeda/higienização para o módulo OFX."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
import unicodedata


class PDFParseError(RuntimeError):
    """Erro amigável durante leitura ou extração de extrato bancário em PDF."""


class PDFScannedError(PDFParseError):
    """Indica que o PDF é baseado em imagem (escaneado) e não possui camada de texto pesquisável."""


MONTHS_PT: dict[str, int] = {
    "JAN": 1,
    "JANEIRO": 1,
    "FEV": 2,
    "FEVEREIRO": 2,
    "MAR": 3,
    "MARCO": 3,
    "MARÇO": 3,
    "ABR": 4,
    "ABRIL": 4,
    "MAI": 5,
    "MAIO": 5,
    "JUN": 6,
    "JUNHO": 6,
    "JUL": 7,
    "JULHO": 7,
    "AGO": 8,
    "AGOSTO": 8,
    "SET": 9,
    "SETEMBRO": 9,
    "OUT": 10,
    "OUTUBRO": 10,
    "NOV": 11,
    "NOVEMBRO": 11,
    "DEZ": 12,
    "DEZEMBRO": 12,
}


def quantize_brl(value: Decimal | float | int | str) -> Decimal:
    """Arredonda um valor monetário com precisão exata de 2 casas decimais."""
    if isinstance(value, Decimal):
        dec = value
    else:
        dec = Decimal(str(value))
    return dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_br_amount(raw: str | float | int | Decimal | None) -> Decimal | None:
    """Converte strings monetárias brasileiras/internacionais em Decimal exato com sinal.

    Suporta:
      - '1.351,31', 'R$ -1.300,00', '+ 1.900,00', '1.700,00-', '(250,00)'
      - '1.234,56 D', '1.234,56 C'
      - '-1700.00', '1800.00' (formato OFX/internacional)
    """
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        return quantize_brl(raw)
    if isinstance(raw, (int, float)):
        return quantize_brl(Decimal(str(raw)))

    s = str(raw).strip()
    if not s:
        return None

    # Normaliza espaços especiais e símbolos de menos Unicode
    s = s.replace("\u00a0", " ").replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    s = re.sub(r"R\s*\$", "", s, flags=re.IGNORECASE).strip()

    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()

    # Sufixo D/C ou sinal à direita (padrão Itaú: 1.700,00-)
    if re.search(r"-\s*$", s):
        negative = True
        s = re.sub(r"-\s*$", "", s).strip()
    elif re.search(r"\+\s*$", s):
        s = re.sub(r"\+\s*$", "", s).strip()
    elif re.search(r"\bD\s*$", s, flags=re.IGNORECASE):
        negative = True
        s = re.sub(r"\bD\s*$", "", s, flags=re.IGNORECASE).strip()
    elif re.search(r"\bC\s*$", s, flags=re.IGNORECASE):
        s = re.sub(r"\bC\s*$", "", s, flags=re.IGNORECASE).strip()

    # Sinal à esquerda
    if s.startswith("-"):
        negative = True
        s = s[1:].strip()
    elif s.startswith("+"):
        s = s[1:].strip()

    s = s.replace(" ", "")
    if not s:
        return None

    # Decide separador decimal: vírgula vs ponto
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            # Brasileiro: 1.234,56
            s = s.replace(".", "").replace(",", ".")
        else:
            # Americano: 1,234.56
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    else:
        # Só ponto(s): se houver vários pontos ou 3 dígitos após ponto, são milhares
        parts = s.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 3):
            s = s.replace(".", "")

    try:
        dec = Decimal(s)
    except InvalidOperation:
        return None

    if negative and dec > 0:
        dec = -dec
    return quantize_brl(dec)


def parse_br_date(raw: str | dt.date | dt.datetime | None, default_year: int | None = None) -> dt.date | None:
    """Converte datas brasileiras/OFX/ISO para datetime.date."""
    if raw is None:
        return None
    if isinstance(raw, dt.datetime):
        return raw.date()
    if isinstance(raw, dt.date):
        return raw

    s = str(raw).strip()
    if not s:
        return None

    # OFX YYYYMMDD ou YYYYMMDDHHMMSS[...]
    m_ofx = re.match(r"^(\d{4})(\d{2})(\d{2})(?:\d{2,6})?(?:\[.*\])?$", s)
    if m_ofx:
        try:
            return dt.date(int(m_ofx.group(1)), int(m_ofx.group(2)), int(m_ofx.group(3)))
        except ValueError:
            return None

    # ISO YYYY-MM-DD (com ou sem hora)
    m_iso = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m_iso:
        try:
            return dt.date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None

    # Brasileiro DD/MM/YYYY ou DD/MM/YY
    m_dmy = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})", s)
    if m_dmy:
        day, mon, yr = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if yr < 100:
            yr += 2000
        try:
            return dt.date(yr, mon, day)
        except ValueError:
            return None

    # Brasileiro sem ano DD/MM (ex.: Itaú "01/06")
    m_dm = re.match(r"^(\d{1,2})[/.-](\d{1,2})$", s)
    if m_dm and default_year is not None:
        try:
            return dt.date(default_year, int(m_dm.group(2)), int(m_dm.group(1)))
        except ValueError:
            return None

    # Extenso / Abreviado em PT-BR: "03 JUN 2026" ou "01 de Junho de 2026"
    m_pt = re.match(
        r"^(\d{1,2})\s+(?:de\s+)?([A-Za-zÀ-ÿ]+)\s+(?:de\s+)?(\d{4})$",
        s,
        flags=re.IGNORECASE,
    )
    if m_pt:
        mon = MONTHS_PT.get(m_pt.group(2).strip().upper())
        if mon:
            try:
                return dt.date(int(m_pt.group(3)), mon, int(m_pt.group(1)))
            except ValueError:
                return None

    return None


def sanitize_ofx_memo(text: str, max_len: int = 200) -> str:
    """Higieniza texto de MEMO/ORG para compatibilidade total com OFX 102 SGML (cp1252 / Domínio Sistemas)."""
    if not text:
        return "LANCAMENTO"
    s = str(text)
    replacements = {
        "\u00a0": " ",
        "\u00ad": "-",
        "\u2010": "-",
        "\u2011": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2022": "*",
        "•": "*",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "<": " ",
        ">": " ",
        "&": " E ",
    }
    for src_ch, dst_ch in replacements.items():
        s = s.replace(src_ch, dst_ch)
    # Remove caracteres de controle e colapsa espaços/quebras de linha
    s = re.sub(r"[\r\n\t]+", " ", s)
    s = "".join(ch for ch in s if ord(ch) >= 32)
    s = re.sub(r"\s{2,}", " ", s).strip()
    # Garante representabilidade limpa em Windows-1252 (usado no cabeçalho CHARSET:1252)
    safe_chars: list[str] = []
    for ch in s:
        try:
            ch.encode("cp1252")
            safe_chars.append(ch)
        except UnicodeEncodeError:
            safe_chars.append(" ")
    s = re.sub(r"\s{2,}", " ", "".join(safe_chars)).strip()
    if max_len > 0 and len(s) > max_len:
        s = s[:max_len].rstrip()
    return s or "LANCAMENTO"


@dataclass
class OFXTransaction:
    """Representa um único lançamento financeiro no extrato."""

    date: dt.date
    amount: Decimal
    memo: str
    trntype: str = ""
    fitid: str = ""
    checknum: str = ""
    name: str = ""

    def __post_init__(self) -> None:
        self.amount = quantize_brl(self.amount)
        self.memo = sanitize_ofx_memo(self.memo)
        if self.name:
            self.name = sanitize_ofx_memo(self.name, max_len=64)
        tt = (self.trntype or "").strip().upper()
        if tt not in ("CREDIT", "DEBIT"):
            self.trntype = "DEBIT" if self.amount < 0 else "CREDIT"
        else:
            self.trntype = tt
            if self.trntype == "DEBIT" and self.amount > 0:
                self.amount = -self.amount
            elif self.trntype == "CREDIT" and self.amount < 0:
                self.amount = -self.amount

    @property
    def is_credit(self) -> bool:
        return self.amount >= 0 and self.trntype == "CREDIT"

    @property
    def type_code(self) -> str:
        return "C" if self.is_credit else "D"


@dataclass
class OFXStatement:
    """Representa um extrato bancário completo pronto para revisão, edição e exportação OFX/Excel/CSV."""

    bank_id: str = "000"
    bank_name: str = "Banco"
    branch_id: str = ""
    acct_id: str = ""
    acct_type: str = "CHECKING"
    currency: str = "BRL"
    dt_start: dt.date | None = None
    dt_end: dt.date | None = None
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    declared_credits: Decimal | None = None
    declared_debits: Decimal | None = None
    transactions: list[OFXTransaction] = field(default_factory=list)
    parser_id: str = ""
    parser_label: str = ""
    source_file: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.transactions)

    @property
    def total_credits(self) -> Decimal:
        total = Decimal("0.00")
        for tx in self.transactions:
            if tx.amount > 0:
                total += tx.amount
        return quantize_brl(total)

    @property
    def total_debits(self) -> Decimal:
        """Retorna a magnitude positiva total dos débitos (saídas)."""
        total = Decimal("0.00")
        for tx in self.transactions:
            if tx.amount < 0:
                total += -tx.amount
        return quantize_brl(total)

    @property
    def net_amount(self) -> Decimal:
        return quantize_brl(self.total_credits - self.total_debits)

    @property
    def effective_dt_start(self) -> dt.date:
        if self.dt_start is not None:
            return self.dt_start
        if self.transactions:
            return min(tx.date for tx in self.transactions)
        return dt.date.today()

    @property
    def effective_dt_end(self) -> dt.date:
        if self.dt_end is not None:
            return self.dt_end
        if self.transactions:
            return max(tx.date for tx in self.transactions)
        return dt.date.today()

    def balance_reconciliation(self) -> tuple[bool | None, str]:
        """Verifica se Saldo Inicial + Créditos - Débitos bate com Saldo Final (ou totais declarados)."""
        cur_sym = "R$" if (self.currency or "BRL").upper() == "BRL" else (self.currency or "BRL").upper()
        if self.opening_balance is not None and self.closing_balance is not None:
            expected = quantize_brl(self.opening_balance + self.net_amount)
            diff = abs(expected - self.closing_balance)
            if diff <= Decimal("0.02"):
                return (True, f"Saldo conferido (Final: {cur_sym} {format_brl(self.closing_balance)})")
            return (
                False,
                f"Diferença de {cur_sym} {format_brl(diff)} entre calculado ({cur_sym} {format_brl(expected)}) "
                f"e saldo final do extrato ({cur_sym} {format_brl(self.closing_balance)})",
            )
        if self.declared_credits is not None and self.declared_debits is not None:
            dc = abs(self.total_credits - self.declared_credits)
            dd = abs(self.total_debits - abs(self.declared_debits))
            if dc <= Decimal("0.02") and dd <= Decimal("0.02"):
                return (True, "Totais de entradas e saídas conferidos com o extrato")
        return (None, "Conferência visual disponível na grade")

    def assign_unique_fitids(self, force: bool = False) -> None:
        """Gera FITID e CHECKNUM únicos por data (formato YYYYMMDDNN) evitando duplicidade no sistema contábil."""
        day_counters: dict[str, int] = {}
        seen_fitids: set[str] = set()
        for tx in self.transactions:
            day_key = tx.date.strftime("%Y%m%d")
            day_counters[day_key] = day_counters.get(day_key, 0) + 1
            seq = day_counters[day_key]
            candidate = f"{day_key}{seq:02d}" if seq < 100 else f"{day_key}{seq:03d}"
            if force or not tx.fitid or tx.fitid in seen_fitids:
                while candidate in seen_fitids:
                    seq += 1
                    day_counters[day_key] = seq
                    candidate = f"{day_key}{seq:02d}" if seq < 100 else f"{day_key}{seq:03d}"
                tx.fitid = candidate
            seen_fitids.add(tx.fitid)
            if force or not tx.checknum:
                tx.checknum = tx.fitid


def format_brl(value: Decimal | float) -> str:
    """Formata um número Decimal no padrão brasileiro 1.234,56."""
    dec = quantize_brl(value)
    neg = dec < 0
    s = f"{abs(dec):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"-{s}" if neg else s


_REDUNDANT_BANK_PREFIX_RE = re.compile(
    r"^(?:"
    r"PIX\s+(?:ENVIADO|RECEBIDO|TRANSF|TRANSFERENCIA)\s*[-:|]?\s*"
    r"|PAGAMENTO\s+(?:EFETUADO|DE\s+BOLETO|BOLETO|TITULO)\s*[-:|]?\s*"
    r"|TRANSFERENCIA\s+(?:ENVIADA|RECEBIDA|BANCARIA|TED|DOC)\s*[-:|]?\s*"
    r"|DEBITO\s+AUTOMATICO\s*[-:|]?\s*"
    r"|COMPRA\s+NO\s+DEBITO\s*[-:|]?\s*"
    r")+",
    flags=re.IGNORECASE,
)


def standardize_ofx_memo(
    text: str,
    uppercase: bool = True,
    strip_accents: bool = True,
    remove_redundant_prefixes: bool = False,
) -> str:
    """Padroniza histórico (MEMO) para importação limpa em sistemas contábeis (ex.: Domínio Sistemas)."""
    s = sanitize_ofx_memo(text)
    if strip_accents:
        nfd = unicodedata.normalize("NFD", s)
        s = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    if uppercase:
        s = s.upper()
    if remove_redundant_prefixes:
        trimmed = _REDUNDANT_BANK_PREFIX_RE.sub("", s).strip(" -:|")
        if len(trimmed) >= 3:
            s = trimmed
    s = re.sub(r"\s{2,}", " ", s).strip()
    return sanitize_ofx_memo(s)


def merge_ofx_statements(statements: list[OFXStatement]) -> OFXStatement:
    """Unifica múltiplos extratos (ex.: 12 meses de um ano) em 1 único OFX consolidado em ordem cronológica e com FITIDs únicos."""
    valid = [st for st in statements if st is not None and st.count > 0]
    if not valid:
        raise ValueError("Nenhum extrato válido com lançamentos para unificar.")

    ordered = sorted(valid, key=lambda st: (st.effective_dt_start, st.effective_dt_end))
    first = ordered[0]
    last = ordered[-1]

    merged_txs: list[OFXTransaction] = []
    for st in ordered:
        for tx in st.transactions:
            merged_txs.append(
                OFXTransaction(
                    date=tx.date,
                    amount=tx.amount,
                    memo=tx.memo,
                    trntype=tx.trntype,
                    fitid="",
                    checknum="",
                    name=tx.name,
                )
            )
    merged_txs.sort(key=lambda t: t.date)

    merged = OFXStatement(
        bank_id=first.bank_id,
        bank_name=first.bank_name,
        branch_id=first.branch_id,
        acct_id=first.acct_id,
        acct_type=first.acct_type,
        currency=first.currency,
        dt_start=min(st.effective_dt_start for st in ordered),
        dt_end=max(st.effective_dt_end for st in ordered),
        opening_balance=first.opening_balance,
        closing_balance=last.closing_balance,
        transactions=merged_txs,
        parser_id="merged",
        parser_label=f"Consolidado ({len(ordered)} extratos)",
        source_file=first.source_file,
    )
    merged.assign_unique_fitids(force=True)
    return merged


def _normalize_dup_key(text: str) -> str:
    s = standardize_ofx_memo(text, uppercase=True, strip_accents=True, remove_redundant_prefixes=False)
    return re.sub(r"[^A-Z0-9]+", " ", s).strip()


def find_duplicate_transactions(transactions: list[OFXTransaction]) -> dict[str, Any]:
    """Identifica lançamentos duplicados (mesma data + mesmo valor + histórico normalizado idêntico)."""
    buckets: dict[tuple[dt.date, Decimal, str], list[int]] = {}
    for idx, tx in enumerate(transactions):
        key = (tx.date, quantize_brl(tx.amount), _normalize_dup_key(tx.memo))
        buckets.setdefault(key, []).append(idx)

    groups: list[list[int]] = []
    duplicate_indices: list[int] = []
    all_involved: list[int] = []
    for idxs in buckets.values():
        if len(idxs) >= 2:
            groups.append(idxs)
            all_involved.extend(idxs)
            duplicate_indices.extend(idxs[1:])
    duplicate_indices.sort()
    all_involved.sort()
    return {
        "groups": groups,
        "duplicate_indices": duplicate_indices,
        "all_involved_indices": all_involved,
    }


def apply_memo_replacement_rules(
    text: str,
    rules: list[dict[str, Any]],
) -> str:
    """Aplica regras personalizadas De -> Para (texto simples ou regex, case-insensitive) sobre o MEMO."""
    s = str(text or "")
    for rule in rules:
        src = str(rule.get("find") or "")
        dst = str(rule.get("replace") or "")
        if not src:
            continue
        use_regex = bool(rule.get("regex", False))
        try:
            if use_regex:
                s = re.sub(src, dst, s, flags=re.IGNORECASE)
            else:
                s = re.sub(re.escape(src), lambda _m, r=dst: r, s, flags=re.IGNORECASE)
        except re.error:
            continue
    s = re.sub(r"\s{2,}", " ", s).strip()
    return sanitize_ofx_memo(s)
