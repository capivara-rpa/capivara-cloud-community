"""Erro e log das funções Capivara no Cloud.

``ErroRPA`` é um ``ValueError``, como os demais erros de nó. O ``logger`` imita a
interface do loguru usada na biblioteca (``success`` vira ``info``).
"""

from __future__ import annotations

import logging

_log = logging.getLogger("capivara.funcoes")


class _Logger:
    def debug(self, mensagem: str) -> None:
        _log.debug(mensagem)

    def info(self, mensagem: str) -> None:
        _log.info(mensagem)

    def success(self, mensagem: str) -> None:
        _log.info(mensagem)

    def warning(self, mensagem: str) -> None:
        _log.warning(mensagem)

    def error(self, mensagem: str) -> None:
        _log.error(mensagem)


logger = _Logger()


class ErroRPA(ValueError):
    """Erro de negócio/entrada inválida."""
