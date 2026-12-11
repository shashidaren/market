#!/usr/bin/env python3
"""
Find the TELEGRAM_CHAT_ID for a channel / group and print a ready-to-paste
.env line.

The Telegram Bot API can only tell you about a chat it can *see*, so the
usual failure is `getUpdates` returning an empty list.  This script checks
the common causes instead of leaving you with a blank page:

    python3 telegram_chat_id.py                    # who am I + chats from updates
    python3 telegram_chat_id.py @my_signal_channel # resolve a PUBLIC channel directly
    python3 telegram_chat_id.py --drop-webhook     # clear a webhook that blocks getUpdates
    python3 telegram_chat_id.py --token 123:abc    # token not in .env yet
    python3 telegram_chat_id.py --send-test        # post a probe to TELEGRAM_CHAT_ID
    python3 telegram_chat_id.py @my_channel --send-test   # ...or to an explicit chat

Token lookup order: --token, TELEGRAM_BOT_TOKEN (process env or /opt/market/.env).

Exit codes: 0 = chat id(s) printed, 1 = bad token / network / API error,
2 = token is fine but no chat is visible yet (follow the checklist it prints).

Never paste a token into a chat, an issue, or a web page.  This script keeps
it in the request URL only — same as the rest of the stack.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API_BASE = "https://api.telegram.org"
TIMEOUT = 15

_REPO_ROOT = Path(__file__).resolve().parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
try:  # root .env is the single source of truth (see env_loader.py)
    from env_loader import load_env

    load_env()
except Exception:  # pragma: no cover - script must also work standalone
    pass


class TelegramError(RuntimeError):
    """A failed Bot API call, carrying Telegram's own description."""

    def __init__(self, method: str, description: str, error_code: int | None = None):
        super().__init__(f"{method}: {description}")
        self.method = method
        self.description = description
        self.error_code = error_code


def api(token: str, method: str, params: dict | None = None,
        timeout: int = TIMEOUT):
    """Call one Bot API method and return `result` (raises TelegramError)."""
    url = f"{API_BASE}/bot{token}/{method}"
    body = urllib.parse.urlencode(params or {}).encode() or None
    req = urllib.request.Request(url, data=body)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:  # 4xx/5xx still carry a JSON body
        try:
            payload = json.loads(exc.read().decode("utf-8", "replace"))
        except Exception:
            raise TelegramError(method, f"HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise TelegramError(method, f"network error: {exc.reason}") from exc
    except (ValueError, OSError) as exc:
        raise TelegramError(method, f"reply not understood: {exc}") from exc

    if not payload.get("ok"):
        raise TelegramError(
            method,
            payload.get("description") or "unknown error",
            payload.get("error_code"),
        )
    return payload.get("result")


def chats_from_updates(updates: list | None) -> list[dict]:
    """Unique chats seen in a getUpdates reply, newest key wins."""
    seen: dict[int, dict] = {}
    for upd in updates or []:
        if not isinstance(upd, dict):
            continue
        msg = (
            upd.get("channel_post")
            or upd.get("message")
            or upd.get("edited_channel_post")
            or upd.get("edited_message")
            or upd.get("my_chat_member")
        )
        if not isinstance(msg, dict):
            continue
        chat = msg.get("chat") or {}
        cid = chat.get("id")
        if cid is None:
            continue
        seen[cid] = chat
    return list(seen.values())


def describe(chat: dict) -> str:
    kind = str(chat.get("type") or "?")
    title = (
        chat.get("title")
        or chat.get("username")
        or chat.get("first_name")
        or "(no title)"
    )
    handle = f"  @{chat['username']}" if chat.get("username") else ""
    return f"{kind:<10} {str(chat.get('id')):>20}  {title}{handle}"


def env_block(chat: dict) -> str:
    """The .env lines for one chat (numeric id, plus @username if public)."""
    lines = [f"TELEGRAM_CHAT_ID={chat.get('id')}"]
    if chat.get("username"):
        lines.append(f"# or: TELEGRAM_CHAT_ID=@{chat['username']}")
    return "\n".join(lines)


def _normalise_target(raw: str) -> str:
    """Accept @name, name, t.me/name, or https://t.me/name."""
    target = raw.strip()
    for prefix in ("https://", "http://"):
        if target.startswith(prefix):
            target = target[len(prefix):]
    if target.startswith("t.me/"):
        target = target[len("t.me/"):]
    target = target.strip("/")
    if not target.startswith("@"):
        target = "@" + target
    return target


SEND_TEST_TEXT = (
    "✅ <b>market stack — Telegram test</b>\n\n"
    "If you can read this in the channel, the bot token and chat id are "
    "correct and the bot has permission to post.\n"
    "No signal was sent; nothing was queued."
)


def send_test(token: str, chat: str, text: str = SEND_TEST_TEXT) -> dict:
    """Post one message to `chat` through the real sendMessage path."""
    return api(token, "sendMessage", {
        "chat_id": chat,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    })


def _explain_send_failure(description: str) -> None:
    low = description.lower()
    if "chat not found" in low:
        print("  → the chat id is wrong, or the bot was never added to that "
              "channel/group.", file=sys.stderr)
    elif "not enough rights" in low or "have no rights" in low:
        print("  → the bot is in the chat but not allowed to post; make it an "
              "administrator with 'Post Messages'.", file=sys.stderr)
    elif "bot was blocked" in low:
        print("  → the user/channel blocked the bot; unblock it first.", file=sys.stderr)
    elif "chat_write_forbidden" in low:
        print("  → posting is forbidden in that channel (read-only / no admin right).",
              file=sys.stderr)
    elif "too many requests" in low:
        print("  → rate limited by Telegram; wait a minute and retry.", file=sys.stderr)


def _print_no_chats(me: dict) -> None:
    bot = me.get("username") or "your bot"
    print("No chat was visible to the bot. That is the usual 'blank page'.")
    print()
    print("Fix it in this order:")
    print(f"  1. Add @{bot} to the channel as an ADMINISTRATOR")
    print("     (channel → Administrators → Add Administrator → 'Post Messages').")
    print("  2. POST A NEW MESSAGE in the channel. Updates for posts made before")
    print("     the bot joined are never delivered — an old post shows nothing.")
    print("  3. Run this script again.")
    print()
    print("Shortcuts:")
    print("  • Public channel (has a t.me/... username) → you do not need the")
    print("    number at all:  python3 telegram_chat_id.py @your_channel")
    print("  • A webhook blocks getUpdates → python3 telegram_chat_id.py --drop-webhook")
    print("  • Still stuck → forward one channel post to @userinfobot.")


def _probe(token: str, chat_id: str) -> int:
    """Send the probe and report clearly; 0 = delivered."""
    print()
    print(f"sending test message to {chat_id} …")
    try:
        msg = send_test(token, chat_id)
    except TelegramError as exc:
        print(f"NOT DELIVERED — {exc.description}", file=sys.stderr)
        _explain_send_failure(exc.description)
        return 1
    print(f"DELIVERED ✅  (message_id {msg.get('message_id')}, "
          f"chat {msg.get('chat', {}).get('title') or chat_id})")
    print("Check the channel — this is the same code path the real alerts use.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Find TELEGRAM_CHAT_ID for a Telegram channel or group.")
    ap.add_argument("target", nargs="?",
                    help="public channel/group: @name, t.me/name or a numeric id")
    ap.add_argument("--token", help="bot token (default: TELEGRAM_BOT_TOKEN)")
    ap.add_argument("--drop-webhook", action="store_true",
                    help="call deleteWebhook first (it blocks getUpdates)")
    ap.add_argument("--send-test", action="store_true",
                    help="post one probe message to the resolved chat")
    ap.add_argument("--updates-limit", type=int, default=100,
                    help="how many pending updates to inspect (default 100)")
    args = ap.parse_args(argv)

    token = (args.token or os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    if not token or token.startswith("123456789:"):
        print("No bot token: pass --token or set TELEGRAM_BOT_TOKEN "
              "(/opt/market/.env).", file=sys.stderr)
        return 1

    try:
        me = api(token, "getMe")
        print(f"bot: @{me.get('username', '?')} "
              f"(id {me.get('id', '?')}, name {me.get('first_name', '')!r})")

        if args.drop_webhook:
            api(token, "deleteWebhook", {"drop_pending_updates": "false"})
            print("webhook: dropped (getUpdates can work again)")
        else:
            info = api(token, "getWebhookInfo") or {}
            if isinstance(info, dict) and info.get("url"):
                print(f"webhook: SET ({info.get('url')}) — getUpdates is blocked; "
                      "rerun with --drop-webhook")

        if args.target:
            chat = api(token, "getChat", {"chat_id": _normalise_target(args.target)})
            print()
            print(describe(chat))
            print()
            print(env_block(chat))
            if args.send_test:
                return _probe(token, str(chat.get("id")))
            return 0

        if args.send_test:
            chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
            if not chat_id:
                print("No TELEGRAM_CHAT_ID to test — pass a chat "
                      "(e.g. @my_channel) or set it in /opt/market/.env.",
                      file=sys.stderr)
                return 1
            return _probe(token, chat_id)

        updates = api(token, "getUpdates", {"limit": args.updates_limit})
        chats = chats_from_updates(updates)
        if not chats:
            print()
            _print_no_chats(me)
            return 2

        print()
        print(f"{'type':<10} {'chat id':>20}  title")
        print("-" * 72)
        for chat in chats:
            print(describe(chat))
        print()
        print("Paste the one you want into /opt/market/.env:")
        print()
        print(env_block(chats[-1]))
        if len(chats) > 1:
            print()
            print(f"({len(chats)} chats above — use the id on the matching line.)")
        return 0

    except TelegramError as exc:
        print(f"Telegram error: {exc.description}", file=sys.stderr)
        if exc.error_code in (401, 404):
            print("  → the token is wrong or was revoked; make a new one in @BotFather.",
                  file=sys.stderr)
        elif "chat not found" in exc.description.lower():
            print("  → add the bot to the channel as admin, then retry.", file=sys.stderr)
        elif "not enough rights" in exc.description.lower():
            print("  → give the bot the 'Post Messages' admin right.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
