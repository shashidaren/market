# Telegram channels per module

The token comes from **@BotFather** (a *bot*). The **channel** is created in
the Telegram app. BotFather cannot create channels — it only issues tokens.

## 1. Create the channel(s) and add the bot

For each channel you want:

1. Telegram → ☰ → **New Channel** → name it. Public (with a `t.me/...`
   username) or private both work.
2. Channel → **Administrators** → **Add Administrator** → your bot's
   `@username` → enable **Post Messages**.
3. **Post one message in the channel.** Posts made before the bot joined are
   never delivered, so this is what makes the chat visible to the API.

Reusing one bot for several channels is fine — add it as admin in each. Use
separate bots only if you want different names or avatars.

## 2. Get `TELEGRAM_CHAT_ID`

```bash
python3 telegram_chat_id.py                      # every chat the bot can see
python3 telegram_chat_id.py @my_channel          # public channel, no getUpdates
python3 telegram_chat_id.py --drop-webhook        # if getUpdates comes back empty
```

It prints a ready-to-paste `TELEGRAM_CHAT_ID=...` line.

- Public channel: the `@username` **is** a valid chat id — no number needed.
- Private channel / group: the id is negative and starts with `-100`.
- `{"ok":true,"result":[]}` means the bot cannot see the chat yet: not an
  admin, or nothing has been posted since it was added.
- No browser page is required. `getUpdates` in a browser works but puts the
  token in the URL bar — the script avoids that.

## 3. Put it in `/opt/market/.env`

One channel for everything (current behaviour):

```bash
TELEGRAM_BOT_TOKEN=123456789:AAA...
TELEGRAM_CHAT_ID=@my_signal_channel     # or -1002345678901
```

A channel per module — the module-specific value wins, and falling back to
`TELEGRAM_CHAT_ID` keeps a single-channel setup working:

```bash
TELEGRAM_BOT_TOKEN=123456789:AAA...     # default for every module
TELEGRAM_CHAT_ID=@my_signal_channel

ANNOUNCEMENTS_TELEGRAM_CHAT_ID=@bursa_insider   # announcements_signal
FX_TELEGRAM_CHAT_ID=@fx_signals                 # fx_signal
INDICES_TELEGRAM_CHAT_ID=@index_signals         # indices_signal
```

Optional per-module **tokens** (if you made separate bots):

```bash
ANNOUNCEMENTS_TELEGRAM_BOT_TOKEN=...
FX_TELEGRAM_BOT_TOKEN=...
INDICES_TELEGRAM_BOT_TOKEN=...
```

Never commit `.env`; only `.env.example` templates are tracked.

## 4. Don't put it on the cron line

`fx_signal/run_pipeline.sh` and `indices_signal/run_pipeline.sh` `source`
`/opt/market/.env`, which **overwrites** any value set inline on the cron
line. Use the per-module variables above instead:

```
*/5 * * * * BASH_ENV=/opt/market/.env /opt/market/fx_signal/run_pipeline.sh
```

## 5. Verify

```bash
cd /opt/market/fx_signal        && python3 preflight_check.py --send-test
cd /opt/market/indices_signal   && python3 preflight_check.py --send-test
cd /opt/market/announcements_signal && python3 preflight_check.py --send-test
./check_all.sh --send-test      # all three in one go
```

Each preflight prints which channel it resolved to, so a wrong mapping is
visible before a real signal goes out.
