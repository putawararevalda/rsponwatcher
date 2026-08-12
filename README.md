# RSPON JKN/BPJS Watcher

Polls the RSPON online registration system every 5 minutes for **one fixed visit
date** under **JKN/BPJS only**, and sends a Telegram message the moment BPJS
starts working. It never falls back to Umum or Asuransi — a clinic list under a
different jaminan tells you nothing about whether BPJS is usable.

No browser is involved. The RSPON front end is jQuery + PHP where every step is
a plain form POST returning JSON, so this is ~200 lines of `requests`.

## How it talks to RSPON

| Step | Call | Purpose |
|---|---|---|
| 1 | `GET /` | `PHPSESSID` cookie + per-session `var key` |
| 2 | `POST /ajax/form-pasien-lama.html` | NO.RM + DOB → session-signed `pasien_id`, `no_rm`, `noka`, jaminan options, and the allowed H+1..H+14 date window |
| 3 | `POST /ajax/pilih-jaminan-tanggal.html` | JKN token + target date → JSON with `span_poli` (the clinic dropdown) or `Server BPJS Error` |

Every token (`34|17b09001`) is signed against the session, so all three steps
run fresh on each poll. Roughly 40 KB of traffic per check.

## Expected behavior right now

As of 2026-08-12 step 3 answers `{"status":"error","message":"Server BPJS Error."}`
on every attempt. **Logging "BPJS down" on every run is the normal state**, not a
malfunction. The script is a watcher for the moment that changes.

Notifications fire only on a state change:

- **down → up**: 🟢 full clinic list + a link to register. This is the one you're waiting for.
- **up → down**: 🔴 heads-up that the window closed again.
- **clinic list changes while up**: updated list.
- **first run ever, BPJS down**: silent, just records the baseline.
- **visit date falls outside H+1..H+14**: ⚠️ once, then exit code 1 each run.

## Configure

```bash
cp .env.example .env
$EDITOR .env          # NO.RM, DOB, visit date, Telegram token + chat IDs
```

Telegram: create a bot with [@BotFather](https://t.me/BotFather) for
`TELEGRAM_BOT_TOKEN`, and get your numeric ID from
[@userinfobot](https://t.me/userinfobot) for `TELEGRAM_CHAT_IDS`
(comma-separated for several recipients). **Message the bot once yourself** —
Telegram blocks bots from opening a conversation.

Leave both blank plus `RSPON_DRY_RUN=1` to log the messages instead of sending.

## Telegram bot (on-demand checks)

A second container runs a bot so anyone on the whitelist can check without SSH:

| Command | Does |
|---|---|
| `/cek` | Check JKN/BPJS now for the watched date |
| `/cek 2026-08-26` | Check a specific date (must be inside H+1..H+14) |
| `/status` | Last result the watcher recorded, from `state/last.json` |
| `/help` | Usage |

It uses **long polling**, so the CasaOS box needs no public IP, no port
forwarding and no webhook TLS — only outbound calls to `api.telegram.org`.

Checks are JKN/BPJS only against the single patient in `.env`; nobody types a
medical record number into a chat. `TELEGRAM_ALLOWED_IDS` gates access (falling
back to `TELEGRAM_CHAT_IDS`), unlisted chats are ignored silently, and
`BOT_COOLDOWN_SECONDS` throttles each chat to one check per minute.

Every recipient must message the bot once before it can reply to them. In
groups, add the bot and use the group's negative ID.

## Deploy on CasaOS

CasaOS has no cron UI, and edits to the host crontab do not reliably survive
CasaOS updates — so the container schedules itself with
[supercronic](https://github.com/aptible/supercronic), which logs to stdout and
passes the environment through to the job.

SSH into the CasaOS box:

```bash
git clone <this repo> ~/rspon-check && cd ~/rspon-check
cp .env.example .env && nano .env
docker compose up -d --build
docker compose logs -f          # confirm a tick within 5 minutes
```

Build on the CasaOS box rather than pushing an image from a Mac — an Apple
Silicon build is arm64 and most CasaOS boxes are x86_64. The Dockerfile detects
the architecture and pulls the matching supercronic, so it builds on either.

The container then appears in the CasaOS dashboard. To install through the UI
instead: **App Store → Custom Install → Import** the `docker-compose.yml`, then
add the environment variables by hand (the UI does not read `.env`).

### Verify

```bash
docker compose exec rspon-check python /app/rspon_check.py   # force one check now
cat state/last.json                                          # last observed state
```

### Change the target date

Edit `RSPON_VISIT_DATE` in `.env`, then `docker compose up -d` and
`rm state/last.json` so the new date starts from a clean baseline.

### Stop when you're done

```bash
docker compose down
```

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Ran fine — BPJS either up or down |
| 1 | Visit date is outside the H+1..H+14 window; watching it is pointless |
| 2 | The run itself failed (network, patient not found, site layout changed) |

## Notes

- `TZ=Asia/Jakarta` matters — the H+1..H+14 window is evaluated in WIB. The
  script reads the allowed range straight off the form rather than computing it,
  so it can't drift from what the hospital actually accepts.
- The clinic roster **does** vary by date (18 clinics for 14 Aug vs 27 for 26 Aug
  under Umum), contrary to the older "always 28" note in
  `rspon-check-poliklinik.md`.
- Notify-only by design. It never submits a registration; when the alert lands,
  you book by hand.
- 5-minute polling is ~288 requests/day against a public hospital endpoint —
  polite. Don't tighten it much further.
