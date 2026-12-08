#!/usr/bin/env bash
# Instala trading-with-news en un servidor Ubuntu 24.04 (Python 3.12) en modo sombra.
# Uso (como root, en el servidor):  bash setup.sh <url-git-del-repo> [rama]
# Ejemplo: bash setup.sh git@github.com:davidvilla10/trading-with-news.git development
# Modelo local gratis (opcional): TWN_OLLAMA_MODEL=qwen3:8b bash setup.sh ...
#   instala Ollama (https://ollama.com), descarga el modelo y lo activa en /etc/twn/twn.env.
# Es idempotente: volver a ejecutarlo actualiza el código y las dependencias.
set -euo pipefail

REPO="${1:?Falta la URL del repositorio}"
BRANCH="${2:-development}"
BASE=/opt/twn
APP="$BASE/app"

[ "$(id -u)" -eq 0 ] || { echo "Ejecuta como root (sudo)"; exit 1; }

apt-get update -qq
apt-get install -y -qq python3 python3-venv git tzdata >/dev/null

id twn >/dev/null 2>&1 || useradd --system --create-home --home-dir "$BASE" --shell /usr/sbin/nologin twn
install -d -o twn -g twn "$BASE"

# Clave de solo lectura para clonar el repo privado (Deploy key en GitHub).
if [ ! -f "$BASE/.ssh/id_ed25519" ]; then
    install -d -m 700 -o twn -g twn "$BASE/.ssh"
    sudo -u twn ssh-keygen -q -t ed25519 -N "" -C "twn-servidor" -f "$BASE/.ssh/id_ed25519"
    ssh-keyscan -t ed25519 github.com 2>/dev/null | sudo -u twn tee "$BASE/.ssh/known_hosts" >/dev/null
fi
if [ ! -d "$APP/.git" ] && ! sudo -u twn git ls-remote --quiet "$REPO" >/dev/null 2>&1; then
    echo ">> Añade esta clave en GitHub > repo > Settings > Deploy keys (SIN permiso de escritura)"
    echo ">> y vuelve a ejecutar este script:"
    cat "$BASE/.ssh/id_ed25519.pub"
    exit 0
fi

if [ -d "$APP/.git" ]; then
    sudo -u twn git -C "$APP" fetch --quiet origin "$BRANCH"
    sudo -u twn git -C "$APP" checkout --quiet "$BRANCH"
    sudo -u twn git -C "$APP" merge --ff-only --quiet "origin/$BRANCH"
else
    sudo -u twn git clone --quiet --branch "$BRANCH" "$REPO" "$APP"
fi

[ -d "$BASE/venv" ] || sudo -u twn python3 -m venv "$BASE/venv"
sudo -u twn "$BASE/venv/bin/pip" install --quiet --upgrade pip
sudo -u twn "$BASE/venv/bin/pip" install --quiet -r "$APP/requirements.txt"

# Claves: se crea la plantilla, pero el contenido lo pones tú (nunca va en Git).
install -d -m 700 /etc/twn
if [ ! -f /etc/twn/twn.env ]; then
    install -m 600 "$APP/deploy/twn.env.example" /etc/twn/twn.env
    echo ">> Rellena /etc/twn/twn.env (sudo nano /etc/twn/twn.env) y vuelve a ejecutar este script."
fi

# Ollama (opcional): solo si se pide con TWN_OLLAMA_MODEL. Escucha solo en localhost.
if [ -n "${TWN_OLLAMA_MODEL:-}" ]; then
    command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
    systemctl enable --now ollama
    for _ in $(seq 30); do ollama list >/dev/null 2>&1 && break; sleep 2; done
    ollama pull "$TWN_OLLAMA_MODEL"
    if grep -q '^TWN_LLM_MODEL=' /etc/twn/twn.env; then
        sed -i "s|^TWN_LLM_MODEL=.*|TWN_LLM_MODEL=ollama:$TWN_OLLAMA_MODEL|" /etc/twn/twn.env
    else
        echo "TWN_LLM_MODEL=ollama:$TWN_OLLAMA_MODEL" >> /etc/twn/twn.env
    fi
    echo ">> Clasificador local: ollama:$TWN_OLLAMA_MODEL (quita TWN_LLM_MODEL de /etc/twn/twn.env para volver a Claude)"
fi

install -m 644 "$APP"/deploy/systemd/twn-*.service "$APP"/deploy/systemd/twn-*.timer /etc/systemd/system/
systemctl daemon-reload

if grep -qE '^FINNHUB_API_KEY=.+' /etc/twn/twn.env && grep -qE '^SEC_USER_AGENT=.+@' /etc/twn/twn.env; then
    grep -qE '^(ANTHROPIC_API_KEY=.+|TWN_LLM_MODEL=ollama:)' /etc/twn/twn.env \
        || echo ">> Aviso: sin ANTHROPIC_API_KEY ni modelo Ollama, el ciclo solo usará el prefiltro."
    systemctl enable --now twn-ingest.timer twn-evaluate.timer twn-backtest.timer twn-summary.timer
    grep -qE '^TELEGRAM_BOT_TOKEN=.+' /etc/twn/twn.env && grep -qE '^TELEGRAM_CHAT_ID=.+' /etc/twn/twn.env \
        || echo ">> Aviso: sin TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID no llegará el resumen diario del cierre."
    # Primer backtest (rangos de precio) si aún no existe.
    [ -f "$APP/data/backtest/events.csv" ] || systemctl start --no-block twn-backtest.service
    echo ">> Listo. Estado: systemctl list-timers 'twn-*'   Registro: journalctl -u twn-ingest -f"
else
    echo ">> Temporizadores sin activar: faltan FINNHUB_API_KEY o SEC_USER_AGENT (con email) en /etc/twn/twn.env."
fi
