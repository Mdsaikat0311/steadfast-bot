"""Wapio diye customer o rider-ke WhatsApp message. WHATSAPP_LIVE=yes na hole shudhu Telegram-e preview."""
import hashlib
import json
import os
import random
import re
import time
from pathlib import Path

import requests

import steadfast_report as r

API = "https://api.wapio.io/api/send-message"
SENT = Path(__file__).resolve().parent / "sent.json"
PHONE = re.compile(r"(?<!\d)(?:\+?88)?[\s-]?(01[3-9]\d{2})[\s-]?(\d{6})(?!\d)")
MERCHANT = "মার্চেন্টের আপডেট দরকার"
NO_ANSWER = "ফোন ধরছে না / বন্ধ"


def phones(line):
    return ["88" + a + b for a, b in PHONE.findall(line)]


def contacts(text, name):
    """Parcel page theke (customer number, rider nam, rider number). Nishchit na hole None."""
    top = re.split(r"Tracking (?:updates|history)", text, flags=re.I)[0]
    lines = [l.strip() for l in top.splitlines() if l.strip()]
    rider_name = rider_phone = None
    for i, line in enumerate(lines):
        if line.lower() == "rider":
            near = lines[i + 1:i + 7]
            rider_phone = next((n for l in near for n in phones(l)), None)
            rider_name = next((l for l in near if not phones(l) and l.lower() != "rate rider"), None)
            break
    clean = re.sub(r"\[.*?\]", "", name).strip().lower()
    found = set()
    for i, line in enumerate(lines):
        if clean and clean in line.lower():
            for near in lines[i:i + 5]:
                if near.lower() == "rider":
                    break
                found.update(phones(near))
    found.discard(rider_phone)
    customer = found.pop() if len(found) == 1 else None  # ekadhik hole vul jaygay jete pare
    return customer, rider_name, rider_phone


def classify(text, today):
    """(dhoron, shesh rider note-er tarikh, koto din note, problem list)."""
    rider = [e for e in r.updates(text) if re.search(r"Rider [Nn]ote|Delivery attempt failed", e[1])]
    if not rider:
        return "clear", None, 0, []
    when, raw = rider[0]
    days = len({e[0].date() for e in rider})
    labels = [name for name, words in r.PROBLEMS if re.search(words, raw, re.I)]
    if labels == [MERCHANT]:
        return "merchant", when, days, labels
    if labels:
        return "problem", when, days, labels
    target = r.promised(when, raw)
    if target is None:
        return "unclear", when, days, labels
    return ("later" if target > today else "clear"), when, days, labels


def customer_message(kind, pid, rider, number, when, days, labels):
    who = f"রাইডার: {rider}\nনাম্বার: {number[2:]}"
    end = "কোনো সমস্যা থাকলে এই মেসেজের রিপ্লাই দিয়ে আমাদের জানান।"
    if kind == "clear":
        return (f"আসসালামু আলাইকুম স্যার।\nআপনার পার্সেলটি (#{pid}) রাইডারের কাছে অ্যাসাইন হয়েছে।\n\n{who}\n\n"
                "রাইডার আপনাকে কল দিয়ে ডেলিভারি দেবেন। সুবিধার জন্য আপনিও রাইডারের সাথে যোগাযোগ করে "
                f"কখন পার্সেল দিতে পারবেন জেনে নিয়ে রিসিভ করবেন।\n\n{end}")
    if NO_ANSWER in labels:
        first = f"রাইডার {when:%d/%m} তারিখে আপনাকে কল করেছিলেন, কিন্তু আপনাকে পাওয়া যায়নি।"
    else:
        first = f"আপনার পার্সেলটি নিয়ে রাইডার {when:%d/%m} তারিখে নোট দিয়েছেন।"
    if days >= 2:
        first += f" {days} দিন ধরে নোট দেওয়া হচ্ছে।"
    return (f"আসসালামু আলাইকুম স্যার।\nপার্সেল #{pid}\n{first}\n\n"
            f"অনুগ্রহ করে রাইডারের সাথে যোগাযোগ করে পার্সেলটি রিসিভ করে নেবেন।\n\n{who}\n\n{end}")


def rider_message(pid, name, number):
    return (f"ভাই, পার্সেল #{pid} ({name}, {number[2:]}) ডেলিভারির জন্য আপনার হাতে দেওয়া হয়েছে। "
            "আজকের মধ্যেই ডেলিভারি কমপ্লিট করার সর্বোচ্চ চেষ্টা করবেন প্লিজ। ধন্যবাদ ভাই!")


def build(parcels, now):
    """([(key, number, message, label)], [nije dekhar list])."""
    slot = "sokal" if now.hour < 12 else "bikal"
    jobs, check = [], []
    for pid, p in parcels.items():
        if p["status"] != "Assigned":
            continue
        head = f"{p['name']} #{pid}"
        if "page" not in p:
            check.append(f"{head}: পেজ পড়া যায়নি")
            continue
        kind, when, days, labels = classify(p["page"], now.date())
        if kind == "unclear":
            check.append(f"{head}: নোট পরিষ্কার না")
        if kind not in ("clear", "problem"):
            continue
        customer, rider, number = contacts(p["page"], p["name"])
        if not (rider and number):
            check.append(f"{head}: রাইডারের নাম্বার পাওয়া যায়নি")
            continue

        def key(who):
            return hashlib.sha256(f"{now:%Y-%m-%d}|{slot}|{who}|{pid}".encode()).hexdigest()

        if not customer:
            check.append(f"{head}: কাস্টমারের নাম্বার নিশ্চিত না")
            continue
        jobs.append((key("c"), customer, customer_message(kind, pid, rider, number, when, days, labels),
                     f"কাস্টমার: {head}"))
        if kind == "clear":
            name = re.sub(r"\[.*?\]", "", p["name"]).strip()
            jobs.append((key("r"), number, rider_message(pid, name, customer), f"রাইডার {rider}: {head}"))
    return jobs, check


def post(number, message):
    try:
        res = requests.post(API, timeout=30, json={
            "session_id": os.environ["WAPIO_SESSION_ID"].strip(), "to": number, "text": message},
            headers={"Authorization": f"Bearer {os.environ['WAPIO_API_KEY'].strip()}"})
    except requests.RequestException as e:
        print(f"Wapio: {type(e).__name__}")
        return False
    if not res.ok:
        print(f"Wapio error {res.status_code}")  # number log-e jabe na
    return res.ok


failures = 0  # porpor koyta copy fail korlo


def copy(text):
    """Telegram-er protita message WHATSAPP_COPY_NUMBERS-er sob nambare (koma diye)."""
    global failures
    for item in os.environ.get("WHATSAPP_COPY_NUMBERS", "").split(","):
        if not item.strip() or failures >= 3:
            continue
        numbers = phones(item)
        if not numbers:
            print("WHATSAPP_COPY_NUMBERS-e ekta number vul")
            continue
        try:
            ok = post(numbers[0], text)
        except KeyError:  # Wapio secret nei
            ok = False
        failures = 0 if ok else failures + 1
        time.sleep(random.uniform(4, 7))


def run(parcels, now, tell):
    jobs, check = build(parcels, now)
    notes = ("\n\nনিজে দেখুন:\n" + "\n".join(check)) if check else ""
    if os.environ.get("WHATSAPP_LIVE", "").strip().lower() != "yes":
        tell(f"WhatsApp টেস্ট মোড: {len(jobs)}টি মেসেজ তৈরি, কাস্টমার বা রাইডারকে পাঠানো হয়নি।{notes}")
        for _, number, message, label in jobs:
            tell(f"➡️ {label} ({number[2:]})\n\n{message}")
            time.sleep(3)  # Telegram-er limit
        return
    try:
        sent = set(json.loads(SENT.read_text()))
    except (OSError, ValueError):
        sent = set()
    done = failed = row = 0
    delivered = []
    for key, number, message, label in jobs:
        if key in sent:
            continue
        if post(number, message):
            done, row = done + 1, 0
            delivered.append((label, number, message))
            sent.add(key)
            SENT.write_text(json.dumps(sorted(sent)[-5000:] if len(sent) > 5000 else sorted(sent)))
        else:
            failed, row = failed + 1, row + 1
            if row >= 3:  # session off thakle ar chesta na
                break
        time.sleep(random.uniform(6, 12))
    tell(f"WhatsApp: {done}টি পাঠানো হয়েছে, {failed}টি ব্যর্থ।{notes}")
    for label, number, message in delivered:  # ki gelo tar copy
        tell(f"✅ পাঠানো হয়েছে: {label} ({number[2:]})\n\n{message}")
        time.sleep(3)
