"""Comprueba que la watchlist de settings.yaml está bien formada."""
from twn.config import load_settings

# CIK oficiales según https://www.sec.gov/files/company_tickers.json (consultado 2026-12-06).
CIK_VERIFICADOS = {
    "NVDA": 1045810, "AMD": 2488, "AVGO": 1730168, "TSM": 1046179, "ASML": 937966,
    "INTC": 50863, "MU": 723125, "QCOM": 804328, "MSFT": 789019, "GOOGL": 1652044,
    "META": 1326801, "AMZN": 1018724, "AAPL": 320193, "TSLA": 1318605, "PLTR": 1321655,
}


def test_cik_enteros_positivos_y_unicos():
    wl = load_settings()["watchlist"]
    ciks = [info["cik"] for info in wl.values()]
    assert all(isinstance(c, int) and c > 0 for c in ciks)
    assert len(ciks) == len(set(ciks)), "hay dos empresas con el mismo CIK"


def test_cik_coinciden_con_sec():
    wl = load_settings()["watchlist"]
    for ticker, cik in CIK_VERIFICADOS.items():
        if ticker in wl:
            assert wl[ticker]["cik"] == cik, f"{ticker}: CIK distinto del oficial de la SEC"
