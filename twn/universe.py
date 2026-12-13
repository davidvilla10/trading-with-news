"""Universo de empresas: la lista de seguimiento de David y la exploración del NASDAQ-100.

- Cada ticker lleva nombre corto (para mostrar), alias (para el prefiltro: la noticia tiene que
  nombrar a la empresa) y sector (para que el aprendizaje mida aciertos por tipo de empresa).
- `EXPLORE`: grandes del NASDAQ-100 fuera de la lista de 15. Lista aproximada a diciembre de
  2026, revisable: no es una recomendación, solo dónde se buscan noticias. Se excluyen a
  propósito las empresas cuyo precio depende sobre todo de cripto (el prefiltro las descarta).
"""
from __future__ import annotations

# ticker: (nombre, sector, alias extra en minúsculas)
WATCHLIST_INFO: dict[str, tuple[str, str, list[str]]] = {
    "NVDA": ("Nvidia", "semiconductores", []), "AMD": ("AMD", "semiconductores", []),
    "AVGO": ("Broadcom", "semiconductores", []), "TSM": ("TSMC", "semiconductores", []),
    "ASML": ("ASML", "semiconductores", []), "INTC": ("Intel", "semiconductores", []),
    "MU": ("Micron", "semiconductores", []), "QCOM": ("Qualcomm", "semiconductores", []),
    "MSFT": ("Microsoft", "gran tecnológica", []), "GOOGL": ("Alphabet (Google)", "gran tecnológica", []),
    "META": ("Meta", "gran tecnológica", []), "AMZN": ("Amazon", "gran tecnológica", []),
    "AAPL": ("Apple", "gran tecnológica", []), "TSLA": ("Tesla", "automóvil y consumo", []),
    "PLTR": ("Palantir", "software", []),
}

EXPLORE: dict[str, tuple[str, str, list[str]]] = {
    # semiconductores y equipos
    "AMAT": ("Applied Materials", "semiconductores", ["applied materials"]),
    "LRCX": ("Lam Research", "semiconductores", ["lam research"]),
    "KLAC": ("KLA", "semiconductores", ["kla corp", "kla-tencor"]),
    "ADI": ("Analog Devices", "semiconductores", ["analog devices"]),
    "TXN": ("Texas Instruments", "semiconductores", ["texas instruments"]),
    "MRVL": ("Marvell", "semiconductores", ["marvell"]),
    "NXPI": ("NXP", "semiconductores", ["nxp"]),
    "MCHP": ("Microchip", "semiconductores", ["microchip technology"]),
    "ON": ("ON Semiconductor", "semiconductores", ["onsemi", "on semiconductor"]),
    "ARM": ("Arm Holdings", "semiconductores", ["arm holdings"]),
    "GFS": ("GlobalFoundries", "semiconductores", ["globalfoundries"]),
    "SNPS": ("Synopsys", "semiconductores", ["synopsys"]),
    "CDNS": ("Cadence Design", "semiconductores", ["cadence design", "cadence"]),
    # software y ciberseguridad
    "ADBE": ("Adobe", "software", ["adobe"]), "INTU": ("Intuit", "software", ["intuit"]),
    "CRWD": ("CrowdStrike", "software", ["crowdstrike"]),
    "PANW": ("Palo Alto Networks", "software", ["palo alto networks"]),
    "FTNT": ("Fortinet", "software", ["fortinet"]), "ZS": ("Zscaler", "software", ["zscaler"]),
    "DDOG": ("Datadog", "software", ["datadog"]), "WDAY": ("Workday", "software", ["workday"]),
    "ADSK": ("Autodesk", "software", ["autodesk"]), "TEAM": ("Atlassian", "software", ["atlassian"]),
    "APP": ("AppLovin", "software", ["applovin"]), "TTD": ("The Trade Desk", "software", ["trade desk"]),
    "SHOP": ("Shopify", "software", ["shopify"]), "ROP": ("Roper", "software", ["roper technologies"]),
    "CTSH": ("Cognizant", "software", ["cognizant"]), "ADP": ("ADP", "software", ["automatic data processing"]),
    "PAYX": ("Paychex", "software", ["paychex"]), "VRSK": ("Verisk", "software", ["verisk"]),
    "CSGP": ("CoStar", "software", ["costar"]), "CDW": ("CDW", "software", ["cdw corp"]),
    # hardware, internet y comunicación
    "CSCO": ("Cisco", "hardware y redes", ["cisco"]),
    "NFLX": ("Netflix", "internet y medios", ["netflix"]),
    "BKNG": ("Booking", "internet y medios", ["booking holdings", "booking.com"]),
    "DASH": ("DoorDash", "internet y medios", ["doordash"]),
    "MELI": ("MercadoLibre", "internet y medios", ["mercadolibre", "mercado libre"]),
    "PDD": ("PDD (Temu)", "internet y medios", ["pdd holdings", "temu", "pinduoduo"]),
    "TTWO": ("Take-Two", "internet y medios", ["take-two", "rockstar games"]),
    "WBD": ("Warner Bros. Discovery", "internet y medios", ["warner bros"]),
    "CMCSA": ("Comcast", "telecomunicaciones", ["comcast"]),
    "TMUS": ("T-Mobile", "telecomunicaciones", ["t-mobile"]),
    "CHTR": ("Charter", "telecomunicaciones", ["charter communications"]),
    "PYPL": ("PayPal", "pagos", ["paypal"]),
    # salud
    "ISRG": ("Intuitive Surgical", "salud", ["intuitive surgical"]),
    "VRTX": ("Vertex", "salud", ["vertex pharmaceuticals"]),
    "REGN": ("Regeneron", "salud", ["regeneron"]), "AMGN": ("Amgen", "salud", ["amgen"]),
    "GILD": ("Gilead", "salud", ["gilead"]), "AZN": ("AstraZeneca", "salud", ["astrazeneca"]),
    "DXCM": ("Dexcom", "salud", ["dexcom"]), "IDXX": ("Idexx", "salud", ["idexx"]),
    "GEHC": ("GE HealthCare", "salud", ["ge healthcare"]),
    # consumo
    "COST": ("Costco", "consumo", ["costco"]), "PEP": ("PepsiCo", "consumo", ["pepsico", "pepsi"]),
    "SBUX": ("Starbucks", "consumo", ["starbucks"]), "MDLZ": ("Mondelez", "consumo", ["mondelez"]),
    "MNST": ("Monster Beverage", "consumo", ["monster beverage"]),
    "KDP": ("Keurig Dr Pepper", "consumo", ["keurig"]), "KHC": ("Kraft Heinz", "consumo", ["kraft heinz"]),
    "LULU": ("Lululemon", "consumo", ["lululemon"]), "ROST": ("Ross Stores", "consumo", ["ross stores"]),
    "ORLY": ("O'Reilly", "consumo", ["o'reilly automotive"]), "MAR": ("Marriott", "consumo", ["marriott"]),
    # industria, energía y servicios públicos
    "HON": ("Honeywell", "industria", ["honeywell"]), "AXON": ("Axon", "industria", ["axon enterprise"]),
    "PCAR": ("Paccar", "industria", ["paccar"]), "CSX": ("CSX", "industria", ["csx"]),
    "ODFL": ("Old Dominion", "industria", ["old dominion"]), "FAST": ("Fastenal", "industria", ["fastenal"]),
    "CTAS": ("Cintas", "industria", ["cintas"]), "CPRT": ("Copart", "industria", ["copart"]),
    "LIN": ("Linde", "industria", ["linde"]),
    "CEG": ("Constellation Energy", "energía", ["constellation energy"]),
    "BKR": ("Baker Hughes", "energía", ["baker hughes"]), "FANG": ("Diamondback", "energía", ["diamondback"]),
    "AEP": ("American Electric Power", "energía", ["american electric power"]),
    "EXC": ("Exelon", "energía", ["exelon"]), "XEL": ("Xcel Energy", "energía", ["xcel"]),
}


def info(ticker: str) -> tuple[str, str, list[str]] | None:
    return WATCHLIST_INFO.get(ticker) or EXPLORE.get(ticker)


def name_of(ticker: str) -> str:
    i = info(ticker)
    return i[0] if i else ticker


def sector_of(ticker: str) -> str:
    i = info(ticker)
    return i[1] if i else "otro"


def explore_aliases() -> dict[str, list[str]]:
    """Alias para el prefiltro de las empresas de exploración (el ticker también cuenta)."""
    return {t: list(a) for t, (_, _, a) in EXPLORE.items()}


def explore_batch(tickers: list[str], offset: int, size: int) -> tuple[list[str], int]:
    """Siguiente tanda de la rotación: `size` tickers desde `offset` (da la vuelta).

    Devuelve (tanda, nuevo offset). Así cada ciclo consulta unas pocas empresas y el
    límite de ritmo de Finnhub (60 llamadas/min en el plan gratis) se respeta.
    """
    if not tickers or size <= 0:
        return [], 0
    offset %= len(tickers)
    size = min(size, len(tickers))
    tanda = [tickers[(offset + i) % len(tickers)] for i in range(size)]
    return tanda, (offset + size) % len(tickers)
