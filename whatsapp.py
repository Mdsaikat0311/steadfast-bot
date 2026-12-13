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
    """Parcel page theke (customer number, rider nam, rider number). Nishchit na hole None.
    Page-e: 'Recipient' onsho-te customer, 'Delivery' onsho-te rider."""
    top = re.split(r"Tracking (?:updates|history)", text, flags=re.I)[0]
    lines = [l.strip() for l in top.splitlines() if l.strip()]
    low = [l.lower() for l in lines]
    start = low.index("recipient") if "recipient" in low else None
    if start is None:
        return None, None, None
    split = next((i for i in range(start + 1, len(lines)) if low[i] == "delivery"), None)

    customer = None
    for i in range(start + 1, split or len(lines)):
        if low[i].startswith("phone"):  # "Phone"-er pashe ba porer line-e number
            found = phones(" ".join(lines[i:i + 2]))
            customer = found[0] if found else None
            break

    rider_name = rider_phone = None
    if split is not None:
        for i in range(split + 1, min(split + 7, len(lines))):
            if low[i].startswith("at ") or low[i] == "parcel details":
                break  # 'At Motijheel 013..' rider-er number na
            found = phones(lines[i])
            if found:
                rider_phone = found[0]
                break
            if rider_name is None and low[i] not in ("call", "copy", "rate rider"):
                rider_name = lines[i]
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
    """Telegram-er message-er copy. WHATSAPP_GROUP_ID thakle shudhu group-e,
    na thakle WHATSAPP_COPY_NUMBERS-er sob nambare (koma diye)."""
    global failures
    group = os.environ.get("WHATSAPP_GROUP_ID", "").strip()
    if group:
        targets = [group] if group.endswith("@g.us") else []
    else:
        targets = []
        for item in os.environ.get("WHATSAPP_COPY_NUMBERS", "").split(","):
            if not item.strip():
                continue
            numbers = phones(item)
            if not numbers:
                print("WHATSAPP_COPY_NUMBERS-e ekta number vul")
            targets += numbers[:1]
    for target in targets:
        if failures >= 3:
            break
        try:
            ok = post(target, text)
        except KeyError:  # Wapio secret nei
            ok = False
        failures = 0 if ok else failures + 1
        time.sleep(random.uniform(4, 7))


def on_whatsapp(number):
    """Number-e WhatsApp ache? True / False; jachai na kora gele None."""
    try:
        headers = {"Authorization": f"Bearer {os.environ['WAPIO_API_KEY'].strip()}"}
        url = f"https://api.wapio.io/api/on-whatsapp/{number}"
        res = requests.get(url, headers=headers, timeout=30)
        if not res.ok:  # account-er token hole session_id lage
            res = requests.get(url, headers=headers, timeout=30,
                               params={"session_id": os.environ["WAPIO_SESSION_ID"].strip()})
        if not res.ok:
            print(f"Wapio check error {res.status_code}")
            return None
        exists = res.json()["data"]["exists"]
        return exists if isinstance(exists, bool) else None
    except (KeyError, TypeError, ValueError, requests.RequestException) as e:
        print(f"Wapio check: {type(e).__name__}")
        return None


def filter_whatsapp(jobs):
    """(pathanor job, WhatsApp nei emon list, koyta number jachai hoyni)."""
    seen, keep, missing = {}, [], {}
    for job in jobs:
        number, label = job[1], job[3]
        if number not in seen:
            seen[number] = on_whatsapp(number)
            time.sleep(1)
        if seen[number] is False:  # jachai na hole (None) ager motoi pathabe
            missing.setdefault(number, f"{label.split(':')[0]} ({number[2:]})"
                               if label.startswith("রাইডার") else f"{label} ({number[2:]})")
        else:
            keep.append(job)
    return keep, list(missing.values()), sum(v is None for v in seen.values())


def group_list():
    """Wapio-r sob group-er nam o ID (secret 'list' dile Telegram-e jay)."""
    try:
        headers = {"Authorization": f"Bearer {os.environ['WAPIO_API_KEY'].strip()}"}
        url = "https://api.wapio.io/api/groups"
        extra, params, rows = {}, {"limit": 100}, []
        while True:
            res = requests.get(url, headers=headers, params={**params, **extra}, timeout=30)
            if not res.ok and not extra:  # account-er token hole session_id lage
                extra = {"session_id": os.environ["WAPIO_SESSION_ID"].strip()}
                continue
            if not res.ok:
                return f"গ্রুপের তালিকা আনা যায়নি (Wapio error {res.status_code})"
            data = res.json()["data"]
            rows += [f"{g.get('subject', '')}\n{g['id']}" for g in data["groups"]]
            if not data.get("next_cursor"):
                break
            params["cursor"] = data["next_cursor"]
    except (KeyError, TypeError, ValueError, requests.RequestException) as e:
        return f"গ্রুপের তালিকা আনা যায়নি: {type(e).__name__}"
    if not rows:
        return "Wapio-র নাম্বারে কোনো গ্রুপ পাওয়া যায়নি"
    return "আপনার গ্রুপগুলো (নাম, নিচে ID):\n\n" + "\n\n".join(rows)


def run(parcels, now, tell):
    group = os.environ.get("WHATSAPP_GROUP_ID", "").strip()
    if group.lower() == "list":
        tell(group_list())
    elif group and not group.endswith("@g.us"):
        tell("WHATSAPP_GROUP_ID ঠিক নেই: ID-র শেষে @g.us থাকতে হবে")
    jobs, check = build(parcels, now)
    live = os.environ.get("WHATSAPP_LIVE", "").strip().lower() == "yes"
    try:
        sent = set(json.loads(SENT.read_text()))
    except (OSError, ValueError):
        sent = set()
    if live:
        jobs = [job for job in jobs if job[0] not in sent]
    jobs, missing, unknown = filter_whatsapp(jobs)
    notes = ("\n\nনিজে দেখুন:\n" + "\n".join(check)) if check else ""
    if missing:
        notes += "\n\nWhatsApp নেই, কল করুন:\n" + "\n".join(missing)
    if unknown:
        notes += f"\n\n{unknown}টি নাম্বারে WhatsApp আছে কিনা যাচাই করা যায়নি।"
    if not live:
        tell(f"WhatsApp টেস্ট মোড: {len(jobs)}টি মেসেজ তৈরি, কাস্টমার বা রাইডারকে পাঠানো হয়নি।{notes}")
        for _, number, message, label in jobs:
            tell(f"➡️ {label} ({number[2:]})\n\n{message}")
            time.sleep(3)  # Telegram-er limit
        return
    done = failed = row = 0
    delivered = []
    for key, number, message, label in jobs:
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
