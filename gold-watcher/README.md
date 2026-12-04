# gold-watcher — RETIRED, do not run

**Disabled on 2026-09-25.** The gold Telegram alerts are no longer used,
and the service never worked with the central secrets setup anyway (it
reads `TELEGRAM_TOKEN` from `gold-watcher/.env`, which does not exist, so
every alert failed — see HANDOFF.md §4.2 of that date).

`check_all.sh` no longer runs this module's preflight and expects the
systemd unit to be **inactive**.

**2026-12-04: code-level kill switch.** `config.TELEGRAM_ENABLED` now
defaults to **False** (it was `True`, so a stray restart of the daemon
could alert again once a token existed). `send_telegram()` returns before
any HTTP call and logs `Telegram disabled (gold-watcher retired)`. No
alert state is consumed while it is off.

> The separate **`indices_signal`** pipeline also had gold alerts
> (`GOLD` = `GC=F`). Those are muted too — see
> `indices_signal/indices_config.py` (`NOTIFY_OFF`, default `GOLD`).
> That was the live source of gold Telegram messages.

## Keeping it disabled on the server

```bash
systemctl disable --now gold-watcher
rm -f /etc/systemd/system/gold-watcher.service   # optional, removes it entirely
systemctl daemon-reload
```

## If you ever want it back

1. Create `gold-watcher/.env` with `TELEGRAM_TOKEN` / `TELEGRAM_CHAT_ID`
   **and `GOLD_WATCHER_TELEGRAM_ENABLED=1`** — or better, extend
   `config.py` to call `env_loader.load_env()` and fall back to the
   central `TELEGRAM_BOT_TOKEN`.
2. Reinstall the unit:
   `cp gold-watcher.service /etc/systemd/system/ && systemctl daemon-reload`
3. `systemctl enable --now gold-watcher`
4. Re-add `run_preflight "gold-watcher" "gold-watcher" ...` to `check_all.sh`.

The code in this folder is kept for reference only.
