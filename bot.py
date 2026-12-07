"""
Steadfast pending-parcel report bot.

Modes:
  python bot.py check   -> looks for a "hi" message on Telegram (cheap, no browser)
  python bot.py report  -> logs in to Steadfast panel, builds the list, sends to Telegram

Secrets needed (GitHub Settings -> Secrets and variables -> Actions):
  STEADFAST_EMAIL, STEADFAST_PASSWORD, TG_TOKEN, TG_CHAT_ID

IMPORTANT: never print customer data (names/phones) to the logs.
"""
import os
import re
import sys
import json
from datetime import datetime, timedelta, timezone

import requests

# ----------------------------------------------------------------- settings
LOGIN_URL = "https://steadfast.com.bd/login"
# TODO: put the exact URL of your PENDING parcel list page here
PENDING_URL = "https://steadfast.com.bd/user/consignment/status/pending"
MIN_AGE_DAYS = 2          # pending on 8th -> skip 9th -> list from 10th
MAX_PAGES = 30
TRIGGER_WORDS = {"hi", "hello", "hey", "হাই", "হ্যালো"}

# TODO: adjust these if the login form uses other field names
# Steadfast's field is labelled "Email or phone", so it may be type=text
EMAIL_SELECTOR = (
    "input[type=email], input[name=email], input[name=login], "
    "input[name=identifier], input[name=phone], input[type=text]"
)
PASSWORD_SELECTOR = "input[type=password]"
SUBMIT_SELECTOR = "button[type=submit], input[type=submit]"
NEXT_SELECTOR = (
    "a[rel=next], li.next:not(.disabled) a, "
    ".paginate_button.next:not(.disabled), a.page-link:has-text('Next')"
)

# header keywords used to find the columns automatically
COLUMN_KEYS = {
    "id": ["consignment", "invoice", "tracking", "id"],
    "date": ["date", "created"],
    "status": ["status"],
    "name": ["name", "customer", "recipient"],
    "phone": ["phone", "mobile"],
}

TG_TOKEN = os.environ.get("TG_TOKEN", "")
TG_CHAT_ID = str(os.environ.get("TG_CHAT_ID", ""))
API = f"https://api.telegram.org/bot{TG_TOKEN}"
BD_TZ = timezone(timedelta(hours=6))


# ----------------------------------------------------------------- telegram
def get_updates():
    r = requests.get(
        f"{API}/getUpdates",
        params={"timeout": 0, "allowed_updates": json.dumps(["message"])},
        timeout=30,
    )
    return r.json().get("result", [])


def has_trigger(updates):
    for u in updates:
        m = u.get("message") or {}
        if str(m.get("chat", {}).get("id")) != TG_CHAT_ID:
            continue  # ignore everyone except the owner
        if (m.get("text") or "").strip().lower() in TRIGGER_WORDS:
            return True
    return False


def confirm(updates):
    """Mark messages as handled so they are not processed again."""
    if updates:
        last = max(u["update_id"] for u in updates)
        requests.get(f"{API}/getUpdates", params={"offset": last + 1, "timeout": 0}, timeout=30)


def send(text):
    for i in range(0, len(text), 3800):
        requests.post(
            f"{API}/sendMessage",
            data={"chat_id": TG_CHAT_ID, "text": text[i : i + 3800]},
            timeout=30,
        )


# ----------------------------------------------------------------- helpers
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(text):
    t = text.strip().lower()
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        return datetime(int(m[1]), int(m[2]), int(m[3])).date()
    m = re.search(r"(\d{1,2})[ /-]([a-z]{3})[a-z]*[ ,/-]+(\d{4})", t)
    if m and m[2] in MONTHS:
        return datetime(int(m[3]), MONTHS[m[2]], int(m[1])).date()
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", t)
    if m:
        return datetime(int(m[3]), int(m[2]), int(m[1])).date()
    return None


def find_columns(headers):
    cols = {}
    low = [h.strip().lower() for h in headers]
    for key, words in COLUMN_KEYS.items():
        for idx, h in enumerate(low):
            if any(w in h for w in words) and idx not in cols.values():
                cols[key] = idx
                break
    return cols


# ----------------------------------------------------------------- login
def send_photo(png_bytes, caption=""):
    requests.post(
        f"{API}/sendPhoto",
        data={"chat_id": TG_CHAT_ID, "caption": caption[:900]},
        files={"photo": ("screen.png", png_bytes, "image/png")},
        timeout=60,
    )


def login(page):
    """Log in to the Steadfast panel. On failure, tell Telegram exactly why."""
    email = os.environ["STEADFAST_EMAIL"].strip()
    password = os.environ["STEADFAST_PASSWORD"].strip()

    page.goto(LOGIN_URL, wait_until="domcontentloaded")
    page.wait_for_selector(PASSWORD_SELECTOR, state="visible")

    # work only inside the form that holds the password box
    form = page.locator(f"form:has({PASSWORD_SELECTOR})").first
    user_box = form.locator(
        "input:not([type=password]):not([type=hidden]):not([type=checkbox])"
        ":not([type=radio]):not([type=submit]):not([type=button])"
    ).first
    user_box.click()
    user_box.fill(email)
    pw_box = form.locator(PASSWORD_SELECTOR).first
    pw_box.click()
    pw_box.fill(password)

    form.locator(
        "button[type=submit], input[type=submit], button:has-text('Sign in')"
    ).first.click()

    try:
        page.wait_for_function(
            "() => !location.pathname.startsWith('/login')", timeout=25000
        )
        page.wait_for_load_state("domcontentloaded")
        return
    except Exception:
        pass

    # ---- failed: collect a reason and a screenshot (login page only, no customer data)
    msgs = page.locator(
        ".alert, .error, .invalid-feedback, [role=alert], .text-danger, "
        ".text-red-500, .text-red-600, .toast, .swal2-popup"
    ).all_inner_texts()
    reason = " | ".join(m.strip() for m in msgs if m.strip())[:400]
    body = page.inner_text("body")[:300].replace("\n", " ")
    try:
        send_photo(page.screenshot(), "লগইনের পর পেজের অবস্থা")
    except Exception:
        pass
    raise RuntimeError(
        "লগইন হয়নি। সাইটের বার্তা: "
        + (reason or "কিছু পাওয়া যায়নি")
        + f" || URL: {page.url} || পেজ: {body}"
    )


# ----------------------------------------------------------------- scraping
def scrape():
    from playwright.sync_api import sync_playwright

    today = datetime.now(BD_TZ).date()
    found = []
    seen_first_rows = set()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1366, "height": 900},
            locale="en-US",
        )
        page = context.new_page()
        page.set_default_timeout(30000)

        login(page)

        page.goto(PENDING_URL)
        page.wait_for_load_state("networkidle")

        for _ in range(MAX_PAGES):
            headers = page.locator("table thead th").all_inner_texts()
            cols = find_columns(headers)
            if "date" not in cols:
                raise RuntimeError(
                    "তারিখের কলাম পাওয়া যায়নি। টেবিলের হেডার: " + " | ".join(h.strip() for h in headers)
                )
            rows = page.locator("table tbody tr")
            n = rows.count()
            if n == 0:
                break
            first = rows.nth(0).inner_text()
            if first in seen_first_rows:
                break
            seen_first_rows.add(first)

            for i in range(n):
                cells = rows.nth(i).locator("td").all_inner_texts()
                if len(cells) <= max(cols.values()):
                    continue
                get = lambda k: cells[cols[k]].strip() if k in cols else ""
                if "status" in cols and "pending" not in get("status").lower():
                    continue
                d = parse_date(get("date"))
                if not d:
                    continue
                age = (today - d).days
                if age >= MIN_AGE_DAYS:
                    found.append((age, get("id"), get("name"), get("phone")))

            nxt = page.locator(NEXT_SELECTOR)
            if nxt.count() == 0:
                break
            nxt.first.click()
            page.wait_for_load_state("networkidle")

        browser.close()

    found.sort(reverse=True)
    return found


def build_message(items):
    today = datetime.now(BD_TZ).strftime("%d %b %Y")
    if not items:
        return f"✅ {today}: অ্যাসাইন হয়নি এমন কোনো পার্সেল নেই।"
    lines = [f"📦 অ্যাসাইন হয়নি: {len(items)} টি ({today})", ""]
    for n, (age, cid, name, phone) in enumerate(items, 1):
        lines.append(f"{n}. {cid} | {name} | {phone} | {age} দিন")
    return "\n".join(lines)


# ----------------------------------------------------------------- main
def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    updates = get_updates()

    if mode == "check":
        hit = has_trigger(updates) or os.environ.get("FORCE") == "1"
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a") as f:
                f.write(f"has_request={'true' if hit else 'false'}\n")
        print("request found" if hit else "no request")
        return

    # report mode
    try:
        send("⏳ চেক করছি, একটু অপেক্ষা করো...")
        send(build_message(scrape()))
    except Exception as e:  # never print customer data here
        send(f"❌ ত্রুটি: {e}")
    finally:
        confirm(updates)


if __name__ == "__main__":
    main()
