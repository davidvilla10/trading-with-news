"""Envía un mensaje de prueba a tu Telegram. Uso: python send_test.py"""
from twn.config import load_env
from twn.telegram_bot import send_message

env = load_env()
token, chat = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
if not token or not chat:
    raise SystemExit("Falta TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en .env")
print(send_message(token, chat, "✅ trading-with-news: conexión OK"))
