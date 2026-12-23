"""Registro padrão dos parsers bancários suportados pelo módulo OFX."""

from __future__ import annotations

from editor_pdf_diego.core.ofx.parsers.asaas import AsaasParser
from editor_pdf_diego.core.ofx.parsers.banco_inter import BancoInterParser
from editor_pdf_diego.core.ofx.parsers.base import BankParserRegistry, BaseBankParser
from editor_pdf_diego.core.ofx.parsers.generic import GenericStatementParser
from editor_pdf_diego.core.ofx.parsers.itau_consolidado import ItauConsolidadoParser
from editor_pdf_diego.core.ofx.parsers.itau_periodo import ItauExtratoPeriodoParser
from editor_pdf_diego.core.ofx.parsers.nubank import NubankParser
from editor_pdf_diego.core.ofx.parsers.wise import WiseParser


def build_default_registry() -> BankParserRegistry:
    """Cria e registra todos os parsers bancários na ordem de prioridade."""
    reg = BankParserRegistry()
    reg.register(ItauConsolidadoParser())
    reg.register(ItauExtratoPeriodoParser())
    reg.register(BancoInterParser())
    reg.register(AsaasParser())
    reg.register(NubankParser())
    reg.register(WiseParser())
    reg.register(GenericStatementParser())
    return reg


DEFAULT_BANK_REGISTRY = build_default_registry()

__all__ = [
    "BaseBankParser",
    "BankParserRegistry",
    "ItauConsolidadoParser",
    "ItauExtratoPeriodoParser",
    "BancoInterParser",
    "AsaasParser",
    "NubankParser",
    "WiseParser",
    "GenericStatementParser",
    "DEFAULT_BANK_REGISTRY",
    "build_default_registry",
]
