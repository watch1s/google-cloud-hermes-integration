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
        return "Interactive terminal required."
    folder = Path.home() / ".config" / "hermes-cloud"
    dest = folder / "telegram.env"
    if dest.exists():
        return "Existing bot configuration was kept."
    token = getpass("BotFather token (hidden): ").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{25,}", token):
        return "Invalid token format."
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
        return "Active webhook or pending updates found. No changes were made. Use a dedicated bot."
    print("Verified: @" + bot["username"])
    if input("Type YES if this bot is dedicated to Hermes and not running elsewhere: ") != "YES":
        return "Operation cancelled."
    start = int(time.time())
    phrase = "/start " + secrets.token_hex(12)
    print("Send this exact private message to the bot in Telegram:\n" + phrase, flush=True)
    while time.time() - start < 240:
        uid = owner(call("getUpdates", b"timeout=8"), phrase, start)
        if uid:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as stream:
                stream.write(f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_ALLOWED_USERS={uid}\n")
            print("Pairing complete. The bot has not been enabled yet.")
            return
        time.sleep(1)
    return "Pairing timed out."


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Exception, KeyboardInterrupt):
        sys.exit("Connection lost or Telegram rejected the request. Secrets were not printed.")
