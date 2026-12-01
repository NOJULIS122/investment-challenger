"""Explicit CPI conversion; no built-in or invented CPI observations."""
from .calculations import _calculate

def real_revenue(nominal_revenue, cpi_year, cpi_base):
    """Nominal revenue * CPI(base year) / CPI(financial year)."""
    return _calculate(lambda: nominal_revenue*cpi_base/cpi_year if cpi_year > 0 and cpi_base > 0 else float('nan'), nominal_revenue=nominal_revenue, cpi_year=cpi_year, cpi_base=cpi_base)
