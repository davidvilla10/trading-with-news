# trading-with-news: instrucciones para Claude

Filtro de noticias con alertas por Telegram para un inversor minorista (David).
**La decisión de operar es siempre del usuario.** Este sistema no ejecuta órdenes.
Diseño completo: documento "trading-with-news: diseño v1". Estado y comandos: README.md.

## Comandos
- Instalar: `pip install -r requirements.txt`
- Tests: `pytest -q` (deben pasar todos antes de abrir un PR)

## Flujo de trabajo
- Rama de trabajo: `development`. Rama oficial: `main`.
- Nunca hacer push directo a `main` ni a `development`: crear una rama (`feat/...`, `fix/...`) y abrir un PR hacia `development`.
- `main` solo recibe PRs desde `development`, fusionados por David.
- Cada cambio de lógica lleva sus tests. Sin tests no hay PR.
- PR pequeños y con descripción clara: qué cambia, por qué y cómo se probó.

## Reglas inviolables (no cambiar sin aprobación explícita de David)
- **Cortos y apalancamiento bloqueados.** No añadir código que los recomiende, ni siquiera "desactivado por defecto".
- **Riesgo en código, nunca en el LLM:** freno del 20% sobre el máximo (sin contar aportaciones), tope por posición, tope de alertas urgentes. El LLM solo clasifica texto; no decide tamaños, stops ni apalancamiento.
- No tocar `config/settings.yaml` (sección `risk` y `alerts`) salvo petición explícita de David. Cualquier cambio ahí va en un PR aparte, claramente marcado.
- **Sin look-ahead** en backtests y evaluación: usar solo información disponible en el momento de la alerta. Separar train y test.
- Mostrar siempre el N de los históricos; con N < `min_n_reliable`, marcar "poco fiable".
- No presentar rankings como "mejores empresas para comprar": solo "actividad y reacción pendiente".

## Seguridad
- **Nunca** escribir secretos en el repo, en logs ni en PR. Token de Telegram y demás van en `.env` (ignorado por Git).
- No ejecutar nada que envíe mensajes reales a Telegram desde tareas automáticas, salvo que el PR lo pida y use un chat de pruebas.
- Solo se atiende al chat ID autorizado (`is_authorized`). No relajar esa comprobación.
- Tareas automáticas: sin acceso a credenciales de broker (no las hay en este proyecto) ni a datos personales.

## Convenciones
- Python 3.12. Dependencias mínimas; antes de añadir una, justificarla en el PR.
- Comentarios y mensajes al usuario en español.
- Fechas internas en UTC ISO; conversión a Madrid solo para mostrar o para el horario de mercado.
- Una fuente que falla no debe parar el ciclo completo: capturar, registrar y seguir.

## Limitaciones conocidas (pendientes)
- `market_hours.py`: festivos NYSE solo para 2026-2027 (fuera de esos años avisa en el log y solo excluye fines de semana). `schedule.market_open/market_close` de `settings.yaml` ya no se usan para el horario.
- CIK de `settings.yaml` por verificar contra sec.gov.
- Fase 2 pendiente: clasificador LLM, capa de precios intradía, modo sombra.
