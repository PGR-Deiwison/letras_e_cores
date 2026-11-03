"""Calendário escolar: feriados nacionais e dias úteis."""

from datetime import datetime, timedelta
from functools import lru_cache


@lru_cache(maxsize=None)
def feriados_nacionais(ano):
    """Feriados nacionais (fixos e móveis, calculados a partir da Páscoa)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    pascoa = datetime(ano, mes, dia + 1).date()
    moveis = [pascoa + timedelta(days=n) for n in (-47, -46, -2, 60)]  # Carnaval, Cinzas, Sexta Santa, Corpus Christi
    fixos = [datetime(ano, m_, d_).date() for m_, d_ in
             ((1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25))]
    return frozenset(moveis + fixos)


def eh_dia_util(data_str):
    data = datetime.strptime(data_str[:10], '%Y-%m-%d').date()
    return data.weekday() < 5 and data not in feriados_nacionais(data.year)
