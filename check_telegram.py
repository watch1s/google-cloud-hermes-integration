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
        raise ValueError("Invalid token format")
    client = build_opener(ProxyHandler({}), NoRedirect())

    def call(method):
        url = f"https://api.telegram.org/bot{token}/{method}"
        with client.open(Request(url, data=b""), timeout=12) as reply:
            data = json.load(reply)
        if data.get("ok") is not True:
            raise ValueError("Telegram API error")
        return data["result"]

    bot = call("getMe")
    status = call("getWebhookInfo")
    if not bot.get("is_bot") or status.get("url") or status.get("pending_update_count"):
        raise ValueError("Active webhook or pending updates found")
    return bot["username"]


def main():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return "Interactive terminal required."
    token = getpass("BotFather token (hidden): ").strip()
    try:
        username = check_bot(token)
    except Exception:
        return "Bot could not be verified, has an active webhook, or has pending updates. No settings were changed."
    print(f"Verified: @{username}. Note: Telegram does not definitively report other polling clients.")
    if input("Type YES if this bot is dedicated to Hermes and not running elsewhere: ") != "YES":
        return "No changes made."
    user = input("Your numeric Telegram user ID: ").strip()
    if not re.fullmatch(r"[1-9][0-9]{0,18}", user):
        return "Invalid user ID. Nothing was saved."
    directory = Path.home() / ".config" / "hermes-cloud"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "telegram.env"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600)
    except FileExistsError:
        return "Existing settings were kept."
    with os.fdopen(fd, "w") as stream:
        stream.write(f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_ALLOWED_USERS={user}\n")
    print("Credentials saved. The bot has not been enabled yet.")


if __name__ == "__main__":
    sys.exit(main())
