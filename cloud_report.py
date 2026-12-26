"""GitHub Actions-e chole: panel pore report Telegram-e pathay. Panel-e kichu bodlay na."""
import json
import os
import sys
from datetime import datetime, time
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

import steadfast_report as r
import whatsapp


def telegram(method, **kw):
    token = os.environ["TELEGRAM_TOKEN"].strip()
    try:
        res = requests.post(f"https://api.telegram.org/bot{token}/{method}", timeout=60, **kw)
    except requests.RequestException as e:  # log-e token jeno na jay
        sys.exit(f"Telegram: {type(e).__name__}")
    if not res.ok:
        sys.exit(f"Telegram error {res.status_code}: TELEGRAM_TOKEN / TELEGRAM_CHAT_ID check korun")


def send(text, copy=True):
    chat = os.environ["TELEGRAM_CHAT_ID"].strip()

    def deliver(part):
        telegram("sendMessage", data={"chat_id": chat, "text": part})
        if copy:
            whatsapp.copy(part)

    chunk = ""
    for line in text.split("\n"):  # Telegram-er limit 4096 okkhor
        if len(chunk) + len(line) > 3800:
            deliver(chunk)
            chunk = ""
        chunk += line + "\n"
    deliver(chunk)


def sign_in(page):
    password = page.locator("input[type=password]")
    if not password.count():
        return
    user = page.locator("input:visible:not([type=password]):not([type=hidden])"
                        ":not([type=checkbox]):not([type=submit])").first
    user.fill(os.environ["STEADFAST_USER"].strip())
    password.first.fill(os.environ["STEADFAST_PASSWORD"].strip())
    password.first.press("Enter")  # ekbar-i chesta, account lock edate
    page.wait_for_timeout(8000)


# report.yml-er cron (UTC) -> ki pathabe. Bangladesh time comment-e.
PLAN = {
    "53 3 * * *": ("summary", "delivery", "problem"),     # 10:00
    "55 4 * * *": ("waiting",),                 # 10:55
    "0 5 * * *": ("whatsapp",),                 # 11:00 customer/rider
    "53 5 * * *": ("delivery", "problem"),            # 12:00 dupur
    "55 7 * * *": ("summary", "waiting"),       # 1:55
    "0 8 * * *": ("whatsapp",),                 # 2:00 customer/rider
    "0 9 * * *": ("delivery", "problem"),                 # 3:00
    "53 9 * * *": ("delivery", "problem"),            # 4:00
    "53 10 * * *": ("delivery", "problem"),            # 5:00
    "53 11 * * *": ("delivery", "problem"),            # 6:00
    "53 12 * * *": ("delivery", "problem"),            # 7:00
    "53 15 * * *": ("delivery", "problem"),     # raat 10:00
}
ALL = ("summary", "waiting", "delivery", "problem", "whatsapp")  # "Run workflow" button


ASSIGNED = Path(__file__).resolve().parent / "assigned.json"
CUTOFF = time(14, 15)  # 2:00-er run ektu deri holeo eta-i 2tar hishab


def new_assigned(parcels, total, now):
    """2ta porjonto ja assign chhilo ta joma rakhe; pore notun assign howa ID ferot dey (hishab na thakle None)."""
    today = f"{now:%Y-%m-%d}"
    current = {pid for pid, p in parcels.items() if p["status"] == "Assigned"}
    try:
        saved = json.loads(ASSIGNED.read_text())
        before = set(saved["ids"]) if saved["date"] == today else None
    except (OSError, ValueError, KeyError, TypeError):
        before = None
    if now.time() < CUTOFF:
        if total != len(parcels):  # sob pora na gele ager-ta muchbe na
            current |= before or set()
        ASSIGNED.write_text(json.dumps({"date": today, "ids": sorted(current)}))
        return set()
    return None if before is None else current - before


def main():
    parts = PLAN.get(os.environ.get("SCHEDULE", ""), ALL)
    started = datetime.now()  # note porte somoy lage, tai shurur somoy dhora hoy
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)  # xvfb-er bhitore chole
        page = browser.new_page(viewport={"width": 800, "height": 900},
                                locale="en-US", timezone_id="Asia/Dhaka")
        try:
            page.goto(r.URL, timeout=60000)
            page.wait_for_timeout(5000)
            if not r.parse(page.inner_text("body")):
                sign_in(page)
                page.goto(r.URL, timeout=60000)
                page.wait_for_timeout(5000)
            parcels, total = r.collect(page)
            if not parcels and total != 0:
                send("Steadfast bot: parcel list porte pareni (login ba page somossa). Chobi dekhun.")
                telegram("sendPhoto", data={"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip()},
                         files={"photo": ("page.png", page.screenshot())})
                sys.exit("Parcel list paoa jayni")
            if parts != ("waiting",):  # assign na howa list-e note pora lage na
                r.details(page, parcels)
        except Exception as e:  # password jeno log-e na jay, tai shudhu error-er dhoron
            send(f"Steadfast bot cholte pareni: {type(e).__name__}")
            sys.exit(type(e).__name__)
        finally:
            browser.close()
    new = new_assigned(parcels, total, started)
    no_wp = set()
    if "delivery" in parts or "problem" in parts:
        try:
            no_wp = whatsapp.no_whatsapp(parcels)
        except Exception as e:  # jachai fail korleo list jabe
            print(f"WhatsApp jachai: {type(e).__name__}")
    messages = [] if parts == ("whatsapp",) else r.report(parcels, total, datetime.now(), parts, no_wp, new or ())
    if new is None and "delivery" in parts:
        messages = [m + "\n\n⚠️ আজ ২টার হিসাব নেই, তাই নতুন অ্যাসাইন আলাদা করা যায়নি।"
                    if m.startswith("আজকের ডেলিভারি") else m for m in messages]
    for message in messages:
        send(message)
    if "whatsapp" in parts:
        try:
            whatsapp.run(parcels, datetime.now(), lambda t: send(t, copy=False))  # eta shudhu Telegram-e
        except Exception as e:  # WhatsApp fail korleo report age-i chole geche
            send(f"WhatsApp অংশ চলেনি: {type(e).__name__}")
    if whatsapp.lost:
        telegram("sendMessage", data={"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(),
                                      "text": f"WhatsApp গ্রুপে {whatsapp.lost}টি মেসেজ যায়নি। "
                                              "নতুন নম্বর হলে সেটা গ্রুপে অ্যাড আছে কিনা দেখুন, তারপর Wapio সেশন আর key। "
                                              f"{whatsapp.last_error}"})
    print(f"Pathano hoyeche: {len(parcels)} / {total}")


if __name__ == "__main__":
    main()
