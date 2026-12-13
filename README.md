# trading-with-news

Filtro de noticias con alertas por Telegram. La decisión de operar es siempre tuya.
Diseño completo: documento "trading-with-news: diseño v1" (Claude Docs).

## Estado
- ✅ Fase 0: estructura, config YAML, SQLite, reglas de riesgo, prioridad, formato, envío Telegram.
- 🟡 Fase 1: ingesta SEC EDGAR (8-K, 6-K) y noticias de Finnhub, con reintentos de red y límite de ritmo. Probada con datos de ejemplo. **Falta probarla con red real.**
- 🟡 Fase 2: prefiltro, clasificador LLM, rangos de precio y modo sombra listos en modo prueba (`--dry-run --llm --shadow`). Falta acumular semanas de avisos sombra y evaluarlos.
- 🟡 Servidor: despliegue del modo sombra listo en `deploy/` (systemd, solo en horario de mercado, sin envíos). Falta contratar el servidor.
- ⬜ Fases 3-6: evaluador, operar en pequeño, IBKR.

## Puesta en marcha (Windows)
    conda create -n twn python=3.12 -y && conda activate twn
    pip install -r requirements.txt
    copy .env.example .env      # rellena token, chat id, SEC_USER_AGENT y FINNHUB_API_KEY
    pytest -q                   # debe dar 254 passed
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
3. **Ahorro:** opcionalmente, una primera pasada con Haiku (`llm.first_pass_model`, hoy desactivada
   porque no ahorraba) clasifica todo lo nuevo y solo lo que puede importar pasa al modelo final.
   El system prompt va con caché de prompts y los descartes no llevan motivo (menos salida). Lo ya clasificado se guarda en
   `data/llm_cache.db` (fuera de Git) y no se vuelve a pagar; `--no-cache` lo ignora.
   Antes del LLM se quitan gratis las copias casi literales del mismo titular.
4. **Medir calidad frente a coste** sobre los mismos titulares:
       python run_ingest.py --dry-run --save-fixture data/eval/hoy.json
       python run_eval.py data/eval/hoy.json      # opus, haiku_opus, haiku_opus_07, sonnet, haiku_sonnet, haiku, haiku_medium, haiku_titulos
       python run_eval.py data/eval/hoy.json --per-day 160   # coste/día y /mes con 160 titulares nuevos al día
   Toma Opus como referencia y da precisión, cobertura, acuerdo en la dirección y coste de cada
   configuración, con la lista de titulares que gana o pierde. Repetirlo es gratis (caché).
   Necesita `ANTHROPIC_API_KEY` en `.env` (o `ant auth login`). Modelo (hoy Haiku 5.5, el más barato medido: ~0,3 $/mes) y esfuerzo en la sección
   `llm` de `settings.yaml`. Por ahora solo actúa en `--dry-run`; a Telegram va lo que pasa el
   prefiltro y tiene palabras clave.
5. **Gratis con un modelo local (Ollama):** `llm.model: "ollama:qwen3:8b"` (o cualquier modelo de
   `ollama pull`) usa `llm.ollama_host` en vez de la API de Claude; coste 0 y sin clave de Anthropic.
   En el servidor, `TWN_LLM_MODEL=ollama:qwen3:8b` en `/etc/twn/twn.env` cambia el modelo sin tocar `settings.yaml` (ver `deploy/README.md`).
   Medirlo antes frente a Opus (Opus sale de la caché, no se vuelve a pagar):
       ollama pull qwen3:8b
       python run_eval.py data/eval/hoy.json --configs opus,haiku,ollama:qwen3:8b,ollama:gemma3:4b --per-day 160
   La columna `s/titular` da la latencia en CPU.
6. **Freno de gasto** (`twn/filter/guard.py`): si Claude responde que no queda crédito o que la
   clave no vale, el ciclo avisa una vez, sigue solo con el prefiltro y no vuelve a llamar a Claude
   en `llm.pause_hours_on_billing_error` horas. Con `llm.max_usd_per_day` (gasto estimado del día,
   UTC) pasa lo mismo hasta el día siguiente. El gasto se guarda en `data/llm_spend.json`.

## Backtest: reacción del precio a las 8-K/6-K
    python run_backtest.py            # último año (--days N para más); descarga SEC + precios diarios (Yahoo) y cachea en data/backtest/
    python run_backtest.py --offline  # rehace el informe solo con la caché
Escribe `data/backtest/report.md` (tablas por tipo de item con N, media, mediana, p10/p90,
rentabilidad anormal frente a QQQ en gap, d0, d1 y d5, y train/test cronológico) y
`data/backtest/events.csv`. No envía nada ni toca la base de datos. Si Yahoo falla, deja un CSV
`date,open,close` por ticker en `data/backtest/prices/`.

## Rangos de precio y modo sombra (Fase 2)
    python run_ingest.py --dry-run --llm --shadow   # avisos de PRUEBA con rango; no se envían
    python run_shadow.py                            # qué hizo el precio después de cada aviso
    python send_shadow_sample.py --last 3           # ensayo: manda a tu Telegram los 3 últimos de hoy, marcados PRUEBA
    python run_daily_summary.py --date 2026-12-07 --print   # resumen del cierre de ese día (sin --print, lo envía)
- **Resumen del cierre** (`twn/daily_summary.py`): cada día con sesión, a las 16:10 de Nueva York
  (22:10 en Madrid casi todo el año), el servidor manda a tu Telegram, marcado 🧪 PRUEBA, cada aviso
  sombra de la sesión regular con su hora, precio, zona de compra y stop, y qué pasó al cierre:
  % frente al precio del aviso y ganancia o pérdida hipotética por cada `daily_summary.notional_usd`
  (cifra ilustrativa, no un tamaño). Con velas de 5 min de Yahoo dice si el precio bajó a la zona
  de compra **después** del aviso. Los negativos no sugieren cortos: solo si acertó la dirección.
  Activo hasta `daily_summary.until` (hoy 2026-12-11); `enabled: false` lo apaga.
- **Tiempo real** (`twn/live.py`): desde `live_alerts.since` (2026-12-14) el servidor lanza el ciclo
  con `--live` y envía cada aviso sombra nuevo con dirección en cuanto sale, también en premercado
  y tras el cierre (ventana de 4:00 a 20:00 en Nueva York: 10:00 a 02:00 en Madrid casi todo el año;
  lo publicado de noche llega a las 10:00, con su antigüedad). Prioridad con `twn/priority.py`: solo
  suena lo urgente (mercado abierto, noticia fresca, tipo urgente y movimiento ≥ `alerts.min_move_pct`,
  máximo `alerts.max_urgent_per_day`); el resto llega en silencio. Tope de `live_alerts.max_per_day`
  avisos al día y sin repetir empresa y dirección en `cooldown_min`. Negativos: nunca cortos.
- **Valores en cartera** (`portfolio.held`, hoy AVGO, AMD y NVDA): sus avisos van siempre como
  URGENTE (con sonido), a cualquier hora, incluidas las presentaciones de la SEC sin dirección
  (resultados), sin tope diario ni espera; solo el tope de urgentes los pasa a silencio. Los negativos
  dan zona para reducir. Ya activos desde `live_alerts.held_since` (2026-12-09); el resumen los marca 📌.
- **Precio** (`twn/prices.py`): último precio, cierre anterior y volatilidad diaria desde Yahoo
  (sin clave). Con el mercado abierto, un precio de hace más de 20 min sale como desfasado.
- **Rango** (`twn/ranges.py`), calculado en código; el LLM solo da la dirección:
  reacción típica del mismo tipo de evento en el backtest (|anormal d0|, solo eventos anteriores,
  con su N), zona orientativa de compra, "no perseguir sobre" y stop de `risk.suggested_stop_pct`.
  Tipos con equivalente en la SEC: resultados → 2.02 (solo si el titular habla de resultados o
  previsiones), acuerdo → 1.01, directivos → 5.02. Para gobierno, regulación, demandas y "otro"
  se usa la volatilidad diaria del valor por cuánto mueve un día con noticia a ese valor (ratio
  del backtest), ajustada por tipo (gobierno y regulación ×1,5, demandas ×1,25, "otro" ×0,75:
  supuestos que el aviso muestra) y por la confianza del clasificador (con menos confianza se
  acerca a un día normal). Un grupo de la SEC solo se usa si tiene N fiable y no da menos que
  esa reacción del propio valor (así una etiqueta del LLM con un grupo estrecho no encoge el
  rango). La zona de compra sale de la reacción típica (−50% / +25% de ella) y el stop va justo
  por debajo del suelo del rango típico, nunca más lejos que `risk.suggested_stop_pct`. Si el stop cae dentro
  del rango típico el aviso lo dice.
  Si ya se movió más que lo típico: "ya descontado". Negativas: nunca cortos; zona para reducir
  solo si tienes posición (todavía no hay cartera en el sistema, así que de momento no sale).
  Sin `data/backtest/events.csv` usa solo la volatilidad y lo marca poco fiable.
- **Modo sombra** (`twn/shadow.py`): imprime el aviso marcado como 🧪 PRUEBA y lo guarda en
  `data/shadow/alerts.jsonl` (fuera de Git), una vez por titular y solo si tiene menos de 24 h.
  `run_shadow.py` mide d0/d1 frente al precio del aviso y la rentabilidad **anormal frente a QQQ**
  (el acierto de dirección se mide con ella, para que una subida general como el rally de
  diciembre no cuente como acierto; diciembre sale aparte), si cerró dentro
  del rango típico y si tocó el stop (con cierres diarios), siempre con N.

## Aprendizaje, exploración del NASDAQ-100 y 8-K con LLM (pedido el 2026-12-13)
    python run_learn.py              # evalúa los avisos ya cerrados y actualiza las lecciones (no envía)
    python run_learn.py --send       # además manda el informe semanal a tu Telegram
- **¿Aprende el LLM?** No se reentrena: aprende por el prompt y por reglas en código
  (`twn/learning.py`). Cada aviso, cuando cierra el día siguiente, se guarda con su predicción
  y su resultado en `data/learning/evaluations.jsonl`. Función de error: acierto de dirección
  frente a QQQ, magnitud real frente a la prevista y Brier score de la confianza, por tipo de
  noticia, momento (premercado / sesión / tras el cierre), tipo de empresa, confianza y origen.
  - **Lecciones:** un resumen de ese historial con fallos y aciertos recientes va en el prompt
    del clasificador (`data/learning/lessons.json`), que ajusta su confianza con él.
  - **Calibración en código:** cada aviso dice "🎯 En noticias así acierta X% (N)". Un tipo de
    noticia que acierta menos de `learning.fail_below` con N fiable deja de sonar.
  - **Informe semanal** (viernes): acierto, Brier, magnitud y "con lecciones / sin lecciones".
  - Sin look-ahead: solo cuenta lo que ya cerró antes de cada momento.
- **Exploración** (`explore`, `twn/universe.py`): cada ciclo consulta también 15 empresas del
  NASDAQ-100 fuera de tu lista, rotando, y avisa (🔭, en silencio, máx. `explore.max_per_day`)
  solo de oportunidades de compra con confianza alta. Nunca cortos.
- **8-K y 6-K con LLM** (`twn/ingest/edgar_text.py`): se lee el comunicado adjunto (EX-99.1)
  y el clasificador da dirección y confianza; si algo falla, sale neutral como antes.
- **Formato del aviso** (`twn/telegram_format.py`, formato "A" elegido por David): semáforo
  arriba, NOTICIA, precio con lo que ya se ha movido, qué hacer ahora, stop, **alertas para tu
  bróker** (compra, stop y objetivo, o reducir si tienes posición) y acierto real del bot.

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
