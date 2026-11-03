"""Utilitários compartilhados pela camada de dados."""

import sqlite3
from datetime import date, datetime, timezone
from typing import Any, Dict

try:
    import psycopg2
    PSYCOPG2_AVAILABLE = True
except ImportError:  # pragma: no cover - depende do ambiente
    PSYCOPG2_AVAILABLE = False

ERROS_INTEGRIDADE = (sqlite3.IntegrityError,)
if PSYCOPG2_AVAILABLE:
    ERROS_INTEGRIDADE += (psycopg2.IntegrityError,)


class ErroNegocio(Exception):
    """Erro de regra de negócio com mensagem segura para exibir ao usuário."""


class ErroPendencias(ErroNegocio):
    """Operação bloqueada por pendências que o usuário pode listar e resolver."""

    def __init__(self, mensagem: str, pendencias: list):
        super().__init__(mensagem)
        self.pendencias = pendencias


def _normalizar(valor: Any) -> Any:
    if isinstance(valor, datetime):
        return valor.isoformat(sep=' ')
    if isinstance(valor, date):
        return valor.isoformat()
    return valor


BOOLEANOS = ('presente', 'ativo', 'promocao_automatica', 'principal', 'financeiro')


def linha(registro: Any) -> Dict[str, Any]:
    dados = {k: _normalizar(v) for k, v in dict(registro).items()}
    for campo in BOOLEANOS:
        if dados.get(campo) is not None:
            dados[campo] = bool(dados[campo])
    return dados


def nulo(valor: Any) -> Any:
    """Converte string vazia em NULL (campos DATE e UNIQUE não aceitam '')."""
    if isinstance(valor, str):
        valor = valor.strip()
    return valor if valor not in ('', None) else None


def agora() -> datetime:
    """Horário UTC (sem fuso) usado em expirações e bloqueios."""
    return datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)


def ts(momento: datetime) -> str:
    return momento.strftime('%Y-%m-%d %H:%M:%S')
