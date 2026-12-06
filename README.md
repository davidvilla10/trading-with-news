# trading-with-news

Filtro de noticias con alertas por Telegram. La decisión de operar es siempre tuya.
Diseño completo: documento "trading-with-news: diseño v1" (Claude Docs).

## Estado
- ✅ Fase 0: estructura, config YAML, SQLite, reglas de riesgo, prioridad, formato, envío Telegram.
- 🟡 Fase 1: ingesta SEC EDGAR (8-K, 6-K) y noticias de Finnhub, con reintentos de red y límite de ritmo. Probada con datos de ejemplo. **Falta probarla con red real.**
- ⬜ Fase 2: clasificador LLM + precios intradía (modo sombra).
- ⬜ Fases 3-6: evaluador, operar en pequeño, servidor, IBKR.

## Puesta en marcha (Windows)
    conda create -n twn python=3.12 -y && conda activate twn
    pip install -r requirements.txt
    copy .env.example .env      # rellena token, chat id, SEC_USER_AGENT y FINNHUB_API_KEY
    pytest -q                   # debe dar 81 passed
    python send_test.py         # mensaje de prueba a Telegram
    python run_ingest.py --dry-run
    python diag_finnhub.py      # si Finnhub no responde: dónde se corta (no muestra la clave)

## Backtest: reacción del precio a las 8-K/6-K
    python run_backtest.py            # último año; descarga SEC + precios diarios (Yahoo) y cachea en data/backtest/
    python run_backtest.py --offline  # rehace el informe solo con la caché
Escribe `data/backtest/report.md` (tablas por tipo de item con N, media, mediana, p10/p90,
rentabilidad anormal frente a QQQ en gap, d0, d1 y d5, y train/test cronológico) y
`data/backtest/events.csv`. No envía nada ni toca la base de datos. Si Yahoo falla, deja un CSV
`date,open,close` por ticker en `data/backtest/prices/`.

## Crear el bot
1. En Telegram, habla con @BotFather, /newbot, copia el token a `.env`.
2. Escribe cualquier mensaje a tu bot, abre
   `https://api.telegram.org/bot<TOKEN>/getUpdates` y copia `chat.id` a `.env`.

## Reglas clave (config/settings.yaml)
Freno del 20% sobre el máximo (sin contar aportaciones), tope 20% por posición,
urgente solo con mercado abierto, noticia nueva y edad <= 5 min, máx. 10 urgentes/día.
Cortos y apalancamiento bloqueados.

## Cautelas
- Los CIK de `settings.yaml` están verificados en sec.gov (2026-12-06). Si añades una empresa, comprueba su CIK en https://www.sec.gov/files/company_tickers.json.
- El horario de mercado se calcula en Nueva York (9:30-16:00) y se convierte a Madrid en `twn/market_hours.py`; no se configura en `settings.yaml`.
- El horario tiene festivos y cierres anticipados de NYSE solo para 2026-2027: amplía `twn/market_hours.py` antes de 2028.
- Nunca subas `.env` a Git.
