"""GitHub Actions-e chole: panel pore report Telegram-e pathay. Panel-e kichu bodlay na."""
import os
import sys
from datetime import datetime

import requests
from playwright.sync_api import sync_playwright

import steadfast_report as r


def telegram(method, **kw):
    token = os.environ["TELEGRAM_TOKEN"].strip()
    try:
        res = requests.post(f"https://api.telegram.org/bot{token}/{method}", timeout=60, **kw)
    except requests.RequestException as e:  # log-e token jeno na jay
        sys.exit(f"Telegram: {type(e).__name__}")
    if not res.ok:
        sys.exit(f"Telegram error {res.status_code}: TELEGRAM_TOKEN / TELEGRAM_CHAT_ID check korun")


def send(text):
    chat = os.environ["TELEGRAM_CHAT_ID"].strip()
    chunk = ""
    for line in text.split("\n"):  # Telegram-er limit 4096 okkhor
        if len(chunk) + len(line) > 3800:
            telegram("sendMessage", data={"chat_id": chat, "text": chunk})
            chunk = ""
        chunk += line + "\n"
    telegram("sendMessage", data={"chat_id": chat, "text": chunk})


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


def main():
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
            r.details(page, parcels)
        except Exception as e:  # password jeno log-e na jay, tai shudhu error-er dhoron
            send(f"Steadfast bot cholte pareni: {type(e).__name__}")
            sys.exit(type(e).__name__)
        finally:
            browser.close()
    for message in r.report(parcels, total, datetime.now()):
        send(message)
    print(f"Pathano hoyeche: {len(parcels)} / {total}")


if __name__ == "__main__":
    main()
