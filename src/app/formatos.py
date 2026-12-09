import pandas as pd


def formato_cop(valor: float | None) -> str:
    """Pesos colombianos sin decimales; 'N/D' cuando la fuente no publica el dato."""
    if valor is None or pd.isna(valor):
        return "N/D"
    signo = "-" if valor < 0 else ""
    return f"{signo}${abs(valor):,.0f}".replace(",", ".")


def formato_pct(valor: float | None, decimales: int = 1) -> str:
    if valor is None or pd.isna(valor):
        return "N/D"
    return f"{valor:+.{decimales}f}%"
