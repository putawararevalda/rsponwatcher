#!/usr/bin/env python3
"""Watch RSPON online registration for JKN/BPJS availability on a fixed visit date.

The RSPON backend currently answers every JKN/BPJS request with "Server BPJS
Error". This script polls that same path and notifies via Telegram the moment
the answer changes -- it never falls back to Umum/Asuransi, because a clinic
list under a different jaminan says nothing about BPJS being usable.

Exit codes: 0 = ran fine (BPJS up or down), 1 = ran fine but the visit date is
outside the hospital's H+1..H+14 window, 2 = the run itself failed.
"""

import hashlib
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta

import requests

BASE = "https://pendaftaranonline.rspon.go.id"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
WIB = timezone(timedelta(hours=7))

NO_RM = os.environ["RSPON_NO_RM"]
DOB = os.environ["RSPON_DOB"]
VISIT_DATE = os.environ["RSPON_VISIT_DATE"]
STATE_FILE = os.environ.get("RSPON_STATE_FILE", "/app/state/last.json")
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_IDS = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_IDS", "").split(",") if c.strip()]
DRY_RUN = os.environ.get("RSPON_DRY_RUN", "").lower() in ("1", "true", "yes")

OPTION_RE = re.compile(r"<option value=['\"]([^'\"]*)['\"][^>]*>([^<]*)</option>")


def log(msg):
    print(f"[{datetime.now(WIB):%Y-%m-%d %H:%M:%S} WIB] {msg}", flush=True)


def strip_tags(s):
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", s or "", flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


class RsponError(RuntimeError):
    pass


def new_session():
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "X-Requested-With": "XMLHttpRequest"})
    return s


def get_key(s):
    """Fetch the landing page for a PHPSESSID plus the per-session form key."""
    r = s.get(BASE + "/", timeout=30)
    r.raise_for_status()
    m = re.search(r'var key = "(\w+)"', r.text)
    if not m:
        raise RsponError("form key not found on landing page (site layout changed?)")
    return m.group(1)


def lookup_patient(s, key):
    """Step 1: NO.RM + date of birth -> session-signed patient tokens."""
    r = s.post(
        BASE + "/ajax/form-pasien-lama.html",
        data={"key": key, "nik": NO_RM, "tgl": DOB},
        timeout=40,
    )
    r.raise_for_status()
    body = r.text

    def var(name):
        m = re.search(r'var %s = "([^"]+)"' % name, body)
        if not m:
            raise RsponError(f"patient lookup failed: '{name}' missing. Check NO.RM/DOB. "
                             f"Page said: {strip_tags(body)[:200]}")
        return m.group(1)

    # Resolve the patient first: a not-found record yields a page with no tokens
    # *and* no jaminan dropdown, and "patient not found" is the useful message.
    pasien, no_rm = var("pasien_id"), var("no_rm")

    jaminan = {label.strip(): value for value, label in OPTION_RE.findall(body) if "|" in value}
    jkn = next((v for lbl, v in jaminan.items() if "JKN" in lbl.upper() or "BPJS" in lbl.upper()), None)
    if not jkn:
        raise RsponError(f"no JKN/BPJS option in the jaminan dropdown; saw {list(jaminan)}")

    noka = re.search(r'value="([^"]*)" id="noka"', body)
    window = re.search(r'type="date" min="([\d-]+)" max="([\d-]+)"', body)

    return {
        "pasien": pasien,
        "no_rm": no_rm,
        "noka": noka.group(1) if noka else "",
        "jkn": jkn,
        "window": (window.group(1), window.group(2)) if window else None,
    }


def check_jkn(s, key, pat, visit_date=None):
    """Step 2: JKN/BPJS + a target date. Returns (up: bool, clinics, message).

    Defaults to the watched date; the Telegram bot passes an explicit one.
    """
    r = s.post(
        BASE + "/ajax/pilih-jaminan-tanggal.html",
        data={
            "key": key,
            "jaminan": pat["jkn"],
            "tgl": visit_date or VISIT_DATE,
            "pasien": pat["pasien"],
            "noka": pat["noka"],
            "no_rm": pat["no_rm"],
        },
        timeout=60,
    )
    r.raise_for_status()
    try:
        jso = r.json()
    except ValueError:
        raise RsponError(f"non-JSON reply from pilih-jaminan-tanggal: {r.text[:200]}")

    clinics = [label.strip() for value, label in OPTION_RE.findall(jso.get("span_poli", ""))
               if value and label.strip() and label.strip() != "---"]
    message = strip_tags(jso.get("message") or jso.get("message_tgl") or jso.get("message_poli"))
    up = jso.get("status") == "success" and bool(clinics)
    return up, clinics, message or ("(no message)" if up else "unknown error")


def read_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, STATE_FILE)


def notify(text):
    if DRY_RUN or not BOT_TOKEN or not CHAT_IDS:
        log(f"[notify skipped] {text}")
        return
    for chat_id in CHAT_IDS:
        for attempt in range(3):
            try:
                r = requests.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                    data={"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                          "disable_web_page_preview": "true"},
                    timeout=30,
                )
                if r.ok:
                    log(f"notified {chat_id}")
                    break
                log(f"telegram {chat_id} HTTP {r.status_code}: {r.text[:150]}")
            except requests.RequestException as e:
                log(f"telegram {chat_id} attempt {attempt + 1} failed: {e}")
            time.sleep(2 * (attempt + 1))


def main():
    log(f"checking JKN/BPJS for RM {NO_RM}, visit date {VISIT_DATE}")
    s = new_session()
    key = get_key(s)
    pat = lookup_patient(s, key)

    if pat["window"]:
        lo, hi = pat["window"]
        if not (lo <= VISIT_DATE <= hi):
            log(f"visit date {VISIT_DATE} is outside the allowed window {lo}..{hi}")
            prev = read_state() or {}
            if prev.get("out_of_window") != VISIT_DATE:
                notify(
                    f"⚠️ <b>Tanggal di luar jangkauan</b>\n"
                    f"Tanggal {VISIT_DATE} sudah di luar rentang pendaftaran "
                    f"H+1 s/d H+14 ({lo} s/d {hi}).\nPemantauan JKN/BPJS untuk tanggal ini "
                    f"tidak lagi berguna — silakan hentikan atau ubah tanggalnya."
                )
                write_state({"out_of_window": VISIT_DATE})
            return 1

    up, clinics, message = check_jkn(s, key, pat)
    fingerprint = hashlib.sha256(
        json.dumps({"up": up, "clinics": sorted(clinics)}, ensure_ascii=False).encode()
    ).hexdigest()

    prev = read_state()
    state = {
        "checked_at": datetime.now(WIB).isoformat(timespec="seconds"),
        "visit_date": VISIT_DATE,
        "up": up,
        "clinics": clinics,
        "message": message,
        "fingerprint": fingerprint,
    }

    if up:
        log(f"BPJS UP — {len(clinics)} poliklinik: {', '.join(clinics)}")
    else:
        log(f"BPJS down — {message}")

    changed = prev is None or prev.get("fingerprint") != fingerprint
    if not changed:
        log("no change since last run; staying quiet")
        write_state(state)
        return 0

    if up:
        listing = "\n".join(f"{i}. {c}" for i, c in enumerate(clinics, 1))
        notify(
            f"🟢 <b>JKN/BPJS AKTIF!</b>\n"
            f"Pendaftaran BPJS untuk <b>{VISIT_DATE}</b> sudah bisa diproses.\n"
            f"RM: {NO_RM}\n\n"
            f"<b>{len(clinics)} poliklinik tersedia:</b>\n{listing}\n\n"
            f"👉 Segera daftar di {BASE}/"
        )
    elif prev is not None and prev.get("up"):
        notify(
            f"🔴 <b>JKN/BPJS kembali error</b>\n"
            f"Tanggal {VISIT_DATE} tidak lagi bisa diproses via BPJS.\n"
            f"Pesan server: {message}\nPemantauan dilanjutkan."
        )
    else:
        # First ever run and BPJS is down: record the baseline, don't wake anyone.
        log("baseline recorded (BPJS down); no notification on first run")

    write_state(state)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RsponError, requests.RequestException) as e:
        log(f"RUN FAILED: {e}")
        sys.exit(2)
