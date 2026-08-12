#!/usr/bin/env python3
"""Telegram bot for on-demand RSPON JKN/BPJS checks.

Runs alongside the 5-minute watcher and shares its code. Uses long polling
(getUpdates), so the CasaOS box needs no public IP, no port forwarding and no
webhook TLS -- it only makes outbound calls to api.telegram.org.

Commands:
  /cek [YYYY-MM-DD]  check JKN/BPJS now, for the watched date or a given one
  /status            last result recorded by the watcher
  /help              usage

Checks are JKN/BPJS only, against the single patient configured in .env.
Access is restricted to TELEGRAM_ALLOWED_IDS.
"""

import html as html_mod
import json
import os
import re
import sys
import time
from datetime import datetime

import requests

import rspon_check as rc

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
API = f"https://api.telegram.org/bot{TOKEN}"

# Fall back to the notification recipients: whoever gets alerts may also ask.
ALLOWED = {c.strip() for c in os.environ.get(
    "TELEGRAM_ALLOWED_IDS", os.environ.get("TELEGRAM_CHAT_IDS", "")).split(",") if c.strip()}

COOLDOWN = int(os.environ.get("BOT_COOLDOWN_SECONDS", "60"))
OFFSET_FILE = os.environ.get("RSPON_BOT_OFFSET_FILE", "/app/state/bot_offset.json")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_last_used = {}  # chat_id -> monotonic timestamp of last accepted /cek


def log(msg):
    print(f"[{datetime.now(rc.WIB):%Y-%m-%d %H:%M:%S} WIB] {msg}", flush=True)


def esc(s):
    return html_mod.escape(str(s), quote=False)


def send(chat_id, text, reply_to=None):
    data = {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
            "disable_web_page_preview": "true"}
    if reply_to:
        data["reply_to_message_id"] = reply_to
    try:
        r = requests.post(API + "/sendMessage", data=data, timeout=30)
        if not r.ok:
            log(f"sendMessage to {chat_id} failed: HTTP {r.status_code} {r.text[:150]}")
    except requests.RequestException as e:
        log(f"sendMessage to {chat_id} failed: {e}")


def read_offset():
    try:
        with open(OFFSET_FILE) as f:
            return json.load(f).get("offset")
    except (OSError, ValueError):
        return None


def write_offset(offset):
    os.makedirs(os.path.dirname(OFFSET_FILE), exist_ok=True)
    tmp = OFFSET_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"offset": offset}, f)
    os.replace(tmp, OFFSET_FILE)


HELP = (
    "<b>RSPON JKN/BPJS Watcher</b>\n\n"
    "/cek — cek status JKN/BPJS untuk tanggal yang dipantau\n"
    "/cek 2026-08-26 — cek tanggal tertentu (harus dalam H+1 s/d H+14)\n"
    "/status — hasil pemantauan terakhir\n"
    "/help — bantuan ini\n\n"
    "<i>Pemeriksaan hanya untuk jaminan JKN/BPJS. Selama server BPJS RSPON "
    "bermasalah, jawabannya akan tetap error — bot akan mengabari otomatis "
    "begitu BPJS pulih.</i>"
)


def do_cek(chat_id, visit_date, reply_to):
    """Run the real check, JKN/BPJS only, and report back."""
    try:
        s = rc.new_session()
        key = rc.get_key(s)
        pat = rc.lookup_patient(s, key)
    except (rc.RsponError, requests.RequestException) as e:
        log(f"/cek failed during lookup: {e}")
        send(chat_id, f"❌ Gagal menghubungi RSPON:\n<code>{esc(e)[:300]}</code>", reply_to)
        return

    if pat["window"]:
        lo, hi = pat["window"]
        if not (lo <= visit_date <= hi):
            send(chat_id,
                 f"⚠️ Tanggal <b>{esc(visit_date)}</b> di luar rentang pendaftaran.\n"
                 f"Rentang yang diizinkan saat ini: <b>{lo}</b> s/d <b>{hi}</b> (H+1 s/d H+14).",
                 reply_to)
            return

    try:
        up, clinics, message = rc.check_jkn(s, key, pat, visit_date)
    except (rc.RsponError, requests.RequestException) as e:
        log(f"/cek failed during check: {e}")
        send(chat_id, f"❌ Gagal memeriksa jaminan:\n<code>{esc(e)[:300]}</code>", reply_to)
        return

    log(f"/cek {visit_date} from {chat_id}: up={up} clinics={len(clinics)}")
    if up:
        listing = "\n".join(f"{i}. {esc(c)}" for i, c in enumerate(clinics, 1))
        send(chat_id,
             f"🟢 <b>JKN/BPJS AKTIF</b> untuk <b>{esc(visit_date)}</b>\n\n"
             f"<b>{len(clinics)} poliklinik tersedia:</b>\n{listing}\n\n"
             f"👉 Segera daftar di {rc.BASE}/", reply_to)
    else:
        send(chat_id,
             f"🔴 <b>JKN/BPJS belum bisa</b> untuk <b>{esc(visit_date)}</b>\n"
             f"Pesan server: <i>{esc(message)}</i>\n\n"
             f"Pemantauan otomatis tetap berjalan setiap 5 menit.", reply_to)


def do_status(chat_id, reply_to):
    state = rc.read_state()
    if not state:
        send(chat_id, "ℹ️ Belum ada hasil pemantauan tersimpan. "
                      "Coba /cek untuk memeriksa sekarang.", reply_to)
        return
    if state.get("out_of_window"):
        send(chat_id, f"⚠️ Tanggal pantauan <b>{esc(state['out_of_window'])}</b> "
                      f"sudah di luar rentang H+1 s/d H+14.", reply_to)
        return
    icon = "🟢 AKTIF" if state.get("up") else "🔴 belum bisa"
    body = (f"<b>Status pemantauan</b>\n"
            f"Tanggal kunjungan: <b>{esc(state.get('visit_date'))}</b>\n"
            f"JKN/BPJS: <b>{icon}</b>\n"
            f"Pesan server: <i>{esc(state.get('message'))}</i>\n"
            f"Terakhir dicek: {esc(state.get('checked_at'))}")
    if state.get("clinics"):
        body += f"\n\n<b>{len(state['clinics'])} poliklinik:</b>\n" + "\n".join(
            f"{i}. {esc(c)}" for i, c in enumerate(state["clinics"], 1))
    send(chat_id, body, reply_to)


def handle(msg):
    chat_id = str(msg.get("chat", {}).get("id", ""))
    text = (msg.get("text") or "").strip()
    reply_to = msg.get("message_id")
    if not text.startswith("/"):
        return

    # Strip the @botname suffix Telegram appends in group chats.
    parts = text.split()
    cmd = parts[0].split("@")[0].lower()
    args = parts[1:]

    if ALLOWED and chat_id not in ALLOWED:
        user = msg.get("from", {})
        log(f"ignored {cmd} from unauthorized chat {chat_id} "
            f"(@{user.get('username')}, {user.get('first_name')})")
        return

    if cmd in ("/start", "/help"):
        send(chat_id, HELP, reply_to)
    elif cmd == "/status":
        do_status(chat_id, reply_to)
    elif cmd == "/cek":
        visit_date = args[0] if args else rc.VISIT_DATE
        if not DATE_RE.match(visit_date):
            send(chat_id, f"⚠️ Format tanggal salah: <code>{esc(visit_date)}</code>\n"
                          f"Gunakan YYYY-MM-DD, contoh: <code>/cek 2026-08-26</code>", reply_to)
            return
        # Cooldown keeps a chatty group from hammering the hospital's server.
        waited = time.monotonic() - _last_used.get(chat_id, -1e9)
        if waited < COOLDOWN:
            send(chat_id, f"⏳ Tunggu {int(COOLDOWN - waited)} detik lagi sebelum cek ulang.",
                 reply_to)
            return
        _last_used[chat_id] = time.monotonic()
        do_cek(chat_id, visit_date, reply_to)
    else:
        send(chat_id, f"❓ Perintah tidak dikenal: <code>{esc(cmd)}</code>\nCoba /help", reply_to)


def main():
    if not TOKEN:
        log("TELEGRAM_BOT_TOKEN is not set; the bot cannot start")
        return 2
    if not ALLOWED:
        log("WARNING: no TELEGRAM_ALLOWED_IDS/TELEGRAM_CHAT_IDS set — "
            "every Telegram user who finds this bot can trigger checks")

    offset = read_offset()
    if offset is None:
        # Fresh start: skip any backlog so a restart doesn't replay old commands.
        try:
            r = requests.get(API + "/getUpdates", params={"offset": -1, "timeout": 0}, timeout=30)
            res = r.json().get("result", [])
            offset = (res[-1]["update_id"] + 1) if res else 0
        except (requests.RequestException, ValueError, KeyError):
            offset = 0
    log(f"bot started; allowed chats: {sorted(ALLOWED) or 'ANY (open)'}; offset={offset}")

    while True:
        try:
            r = requests.get(API + "/getUpdates",
                             params={"offset": offset, "timeout": 30,
                                     "allowed_updates": json.dumps(["message"])},
                             timeout=45)
            if r.status_code == 409:
                log("409 conflict: another getUpdates consumer is running for this token")
                time.sleep(15)
                continue
            r.raise_for_status()
            updates = r.json().get("result", [])
        except (requests.RequestException, ValueError) as e:
            log(f"getUpdates failed, retrying in 10s: {e}")
            time.sleep(10)
            continue

        for u in updates:
            offset = u["update_id"] + 1
            msg = u.get("message")
            if msg:
                try:
                    handle(msg)
                except Exception as e:  # one bad message must not kill the bot
                    log(f"handler error: {type(e).__name__}: {e}")
        if updates:
            write_offset(offset)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
