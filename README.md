# trading-with-news

Filtro de noticias con alertas por Telegram. La decisión de operar es siempre tuya.
Diseño completo: documento "trading-with-news: diseño v1" (Claude Docs).

## Estado
- ✅ Fase 0: estructura, config YAML, SQLite, reglas de riesgo, prioridad, formato, envío Telegram.
- 🟡 Fase 1: ingesta SEC EDGAR (8-K, 6-K) y noticias de Finnhub, con reintentos de red y límite de ritmo. Probada con datos de ejemplo. **Falta probarla con red real.**
- 🟡 Fase 2: prefiltro por código y clasificador LLM listos en modo prueba (`--dry-run --llm`). Faltan modo sombra (guardar clasificaciones) y precios intradía.
- ⬜ Fases 3-6: evaluador, operar en pequeño, servidor, IBKR.

## Puesta en marcha (Windows)
    conda create -n twn python=3.12 -y && conda activate twn
    pip install -r requirements.txt
    copy .env.example .env      # rellena token, chat id, SEC_USER_AGENT y FINNHUB_API_KEY
    pytest -q                   # debe dar 118 passed
    python send_test.py         # mensaje de prueba a Telegram
    python run_ingest.py --dry-run
    python diag_finnhub.py      # si Finnhub no responde: dónde se corta (no muestra la clave)

## Filtro de noticias (Fase 2)
    python run_ingest.py --dry-run --fixture tests/fixtures/finnhub_nvda_2026-12-06.json   # sin red
    python run_ingest.py --dry-run --llm    # clasifica con Claude lo que pasa el prefiltro (gasta API)
1. **Prefiltro** (`twn/filter/prefilter.py`, gratis): descarta listas de "N acciones", consejos de
   compra, opinión, cripto, resúmenes semanales y artículos que no nombran a la empresa.
2. **Clasificador** (`twn/filter/llm.py`): Claude devuelve relevancia, ticker, tipo, dirección,
   confianza y motivo, en JSON validado en código. No decide precios, tamaños ni stops.
   Después, en un paso aparte (`twn/filter/events.py`), agrupa los titulares relevantes de cada
   empresa que cuentan el mismo hecho: se muestran juntos como un solo evento.
   Al final imprime los tokens usados y el coste estimado (la factura real, en la consola de Anthropic).
3. **Ahorro:** una primera pasada con Haiku (`llm.first_pass_model`) clasifica todo lo nuevo y
   solo lo que puede importar pasa al modelo final. Lo ya clasificado se guarda en
   `data/llm_cache.db` (fuera de Git) y no se vuelve a pagar; `--no-cache` lo ignora.
   Antes del LLM se quitan gratis las copias casi literales del mismo titular.
4. **Medir calidad frente a coste** sobre los mismos titulares:
       python run_ingest.py --dry-run --save-fixture data/eval/hoy.json
       python run_eval.py data/eval/hoy.json      # opus, haiku_opus, haiku_opus_07, haiku, haiku_titulos
   Toma Opus como referencia y da precisión, cobertura, acuerdo en la dirección y coste de cada
   configuración, con la lista de titulares que gana o pierde. Repetirlo es gratis (caché).
   Necesita `ANTHROPIC_API_KEY` en `.env` (o `ant auth login`). Modelo y esfuerzo en la sección
   `llm` de `settings.yaml`. Por ahora solo actúa en `--dry-run`; a Telegram va lo que pasa el
   prefiltro y tiene palabras clave.

## Backtest: reacción del precio a las 8-K/6-K
    python run_backtest.py            # último año (--days N para más); descarga SEC + precios diarios (Yahoo) y cachea en data/backtest/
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
