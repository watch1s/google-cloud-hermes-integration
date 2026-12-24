"""Validate a dedicated bot interactively. Never reset webhooks or consume updates."""
from getpass import getpass
import json
import os
from pathlib import Path
import re
import sys
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def check_bot(token):
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{25,}", token):
        raise ValueError("Biçim hatası")
    client = build_opener(ProxyHandler({}), NoRedirect())

    def call(method):
        url = f"https://api.telegram.org/bot{token}/{method}"
        with client.open(Request(url, data=b""), timeout=12) as reply:
            data = json.load(reply)
        if data.get("ok") is not True:
            raise ValueError("Telegram API hatası")
        return data["result"]

    bot = call("getMe")
    status = call("getWebhookInfo")
    if not bot.get("is_bot") or status.get("url") or status.get("pending_update_count"):
        raise ValueError("Etkin bağlantı veya bekleyen mesaj")
    return bot["username"]


def main():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return "Etkileşimli terminal gerekiyor."
    token = getpass("BotFather anahtarı (görünmez): ").strip()
    try:
        username = check_bot(token)
    except Exception:
        return "Bot doğrulanamadı, webhook bağlı veya bekleyen mesaj var. Hiçbir ayar değiştirilmedi."
    print(f"Doğrulandı: @{username}. Telegram başka bir polling istemcisini kesin olarak bildirmez.")
    if input("Yalnız Hermes'e ayrılmış, başka yerde çalışmayan botsa EVET yaz: ") != "EVET":
        return "Değişiklik yok."
    user = input("Kendi sayısal Telegram kullanıcı kimliğin: ").strip()
    if not re.fullmatch(r"[1-9][0-9]{0,18}", user):
        return "Geçersiz kimlik. Kaydedilmedi."
    directory = Path.home() / ".config" / "hermes-cloud"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "telegram.env"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600)
    except FileExistsError:
        return "Önceki ayarlar korundu."
    with os.fdopen(fd, "w") as stream:
        stream.write(f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_ALLOWED_USERS={user}\n")
    print("Erişim bilgileri hazır. Bot henüz etkinleştirilmedi.")


if __name__ == "__main__":
    sys.exit(main())
