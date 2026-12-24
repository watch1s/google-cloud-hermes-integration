"""Pair a dedicated, idle bot with the sender of a fresh private challenge."""
from getpass import getpass
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def owner(updates, phrase, start):
    for update in updates:
        msg = update.get("message", {})
        sender = msg.get("from", {})
        chat = msg.get("chat", {})
        uid = sender.get("id")
        if (type(uid) is int and uid > 0 and not sender.get("is_bot", True)
                and chat.get("type") == "private" and chat.get("id") == uid
                and msg.get("date", 0) >= start and "forward_origin" not in msg
                and msg.get("text") == phrase):
            return uid


def main():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return "Etkileşimli terminal gerekiyor."
    folder = Path.home() / ".config" / "hermes-cloud"
    dest = folder / "telegram.env"
    if dest.exists():
        return "Kayıtlı bot korunuyor."
    token = getpass("BotFather anahtarı (görünmez): ").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{25,}", token):
        return "Geçersiz anahtar biçimi."
    client = build_opener(ProxyHandler({}), NoRedirect())

    def call(method, data=b""):
        req = Request("https://api.telegram.org/bot" + token + "/" + method, data=data)
        with client.open(req, timeout=20) as reply:
            result = json.load(reply)
        if result.get("ok") is not True:
            raise ValueError()
        return result["result"]

    bot = call("getMe")
    status = call("getWebhookInfo")
    if not bot.get("is_bot") or status.get("url") or status.get("pending_update_count"):
        return "Webhook veya bekleyen mesaj var. Botu değiştirmedim. Ayrı bir bot gerekli."
    print("Doğrulandı: @" + bot["username"])
    if input("Bot yalnızca Hermes içinse ve başka yerde çalışmıyorsa EVET yaz: ") != "EVET":
        return "İşlem iptal edildi."
    start = int(time.time())
    phrase = "/start " + secrets.token_hex(12)
    print("Telegram'da bu bota özel mesaj olarak gönder:\n" + phrase, flush=True)
    while time.time() - start < 240:
        uid = owner(call("getUpdates", b"timeout=8"), phrase, start)
        if uid:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as stream:
                stream.write(f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_ALLOWED_USERS={uid}\n")
            print("Eşleşme tamamlandı. Bot henüz etkinleştirilmedi.")
            return
        time.sleep(1)
    return "Eşleştirme süresi doldu."


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Exception, KeyboardInterrupt):
        sys.exit("Bağlantı kesildi veya Telegram isteği reddetti. Gizli bilgiler gösterilmedi.")
