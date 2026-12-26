"""Wapio diye customer o rider-ke WhatsApp message. WHATSAPP_LIVE=yes na hole kauke pathay na, shudhu hishab jay."""
import hashlib
import json
import os
import random
import re
import time
import uuid
from pathlib import Path

import requests

import steadfast_report as r

API = "https://api.wapio.io/api/send-message"
SENT = Path(__file__).resolve().parent / "sent.json"
PHONE = re.compile(r"(?<!\d)(?:\+?88)?[\s-]?(01[3-9]\d{2})[\s-]?(\d{6})(?!\d)")
MERCHANT = "মার্চেন্টের আপডেট দরকার"
NO_ANSWER = "ফোন ধরছে না / বন্ধ"


GAP = (60, 70)  # customer/rider message-er majhe koto second


def modes(value):
    """WHATSAPP_LIVE -> kake pathano hobe: yes = duijon, yes1 = shudhu customer, yes2 = shudhu rider,
    onno kichu (no, khali) = kauke na. Group/Telegram report-er sathe er kono somporko nei."""
    v = re.sub(r"[\s_-]+", "", value.strip().lower())
    return {"yes": ("c", "r"), "yes1": ("c",), "yes2": ("r",)}.get(v, ())


def who(job):
    return "c" if job[3].startswith("কাস্টমার") else "r"


MESSAGE_TIMES = ("0 5 * * *", "0 8 * * *")  # 11:00 ar 2:00 (Bangladesh)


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
    """(dhoron, shesh note-er tarikh, koto din somossa, problem list, shesh note amader?).
    List-er motoi: rider ba amader, je note shobcheye pore seta-i dhora hoy."""
    notes, _, _ = r.timeline(text, today)
    if not notes:
        return "clear", None, 0, [], False
    when, raw, ours, labels, solved = r.verdict(notes)
    bad_days = set()
    for at, said, _ in notes:  # somadhan-er ager somossa gona hobe na
        found, done = r.understand(said)
        if done:
            break
        if found:
            bad_days.add(at.date())
    days = len(bad_days)
    target = r.promised(when, raw)
    if not solved:
        if "হোল্ড" in labels:  # hold-e thakle customer-ke receive korte bola hobe na
            return "unclear", when, days, labels, ours
        known = [name for name, words in r.PROBLEMS if re.search(words, raw, re.I)]
        if labels and not known:  # "নিতে চাচ্ছে না": message na, nije dekhun
            return "unclear", when, days, labels, ours
        if labels == [MERCHANT]:
            return "merchant", when, days, labels, ours
        if labels:
            return "problem", when, days, labels, ours
        if target is None:
            return "unclear", when, days, labels, ours
    return ("later" if target and target > today else "clear"), when, days, [], ours


def customer_message(kind, pid, rider, number, when, days, labels, ours=False):
    who = f"রাইডার: {rider}\nনাম্বার: {number[2:]}"
    end = "কোনো সমস্যা থাকলে এই মেসেজের রিপ্লাই দিয়ে আমাদের জানান।"
    if kind == "clear":
        return (f"আসসালামু আলাইকুম স্যার।\nআপনার পার্সেলটি (#{pid}) রাইডারের কাছে অ্যাসাইন হয়েছে।\n\n{who}\n\n"
                "রাইডার আপনাকে কল দিয়ে ডেলিভারি দেবেন। সুবিধার জন্য আপনিও রাইডারের সাথে যোগাযোগ করে "
                f"কখন পার্সেল দিতে পারবেন জেনে নিয়ে রিসিভ করবেন।\n\n{end}")
    if NO_ANSWER in labels and ours:
        first = f"{when:%d/%m} তারিখে আপনাকে কল করে পাওয়া যায়নি।"
    elif NO_ANSWER in labels:
        first = f"রাইডার {when:%d/%m} তারিখে আপনাকে কল করেছিলেন, কিন্তু আপনাকে পাওয়া যায়নি।"
    elif ours:
        first = f"আপনার পার্সেলটি নিয়ে {when:%d/%m} তারিখে একটি আপডেট আছে।"
    else:
        first = f"আপনার পার্সেলটি নিয়ে রাইডার {when:%d/%m} তারিখে নোট দিয়েছেন।"
    if days >= 2:
        first += f" {days} দিন ধরে নোট দেওয়া হচ্ছে।"
    return (f"আসসালামু আলাইকুম স্যার।\nপার্সেল #{pid}\n{first}\n\n"
            f"অনুগ্রহ করে রাইডারের সাথে যোগাযোগ করে পার্সেলটি রিসিভ করে নেবেন।\n\n{who}\n\n{end}")


def rider_message(pid, name, number):
    return (f"ভাই, পার্সেল #{pid} ({name}, {number[2:]}) ডেলিভারির জন্য আপনার হাতে দেওয়া হয়েছে। "
            "আর্জেন্ট করে পার্সেলটি ডেলিভারির সর্বোচ্চ ব্যবস্থা করবেন প্লিজ। ধন্যবাদ ভাই!")


def build(parcels, now):
    """([(key, number, message, label)], [nije dekhar list])."""
    # run deri holeo 11:00 ar 2:00-er message alada thake
    slot = {"0 5 * * *": "sokal", "0 8 * * *": "bikal"}.get(os.environ.get("SCHEDULE", ""),
                                                             "sokal" if now.hour < 12 else "bikal")
    jobs, check = [], []
    for pid, p in parcels.items():
        if p["status"] != "Assigned":
            continue
        head = f"{p['name']} #{pid}"
        if "page" not in p:
            check.append(f"{head}: পেজ পড়া যায়নি")
            continue
        kind, when, days, labels, ours = classify(p["page"], now.date())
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
        jobs.append((key("c"), customer, customer_message(kind, pid, rider, number, when, days, labels, ours),
                     f"কাস্টমার: {head}"))
        if kind == "clear":
            name = re.sub(r"\[.*?\]", "", p["name"]).strip()
            jobs.append((key("r"), number, rider_message(pid, name, customer), f"রাইডার {rider}: {head}"))
    return jobs, check


HOST = "https://api.wapio.io"
found_session = None  # je session diye message gelo, baki message-o seta diye
last_error = ""  # Telegram-e janano jonno (number/key thake na)


def auth():
    return {"Authorization": f"Bearer {os.environ['WAPIO_API_KEY'].strip()}"}


def find_sessions(data):
    """Uttor theke connected session-er ID khuje ber kore."""
    found = []
    if isinstance(data, list):
        for item in data:
            found += find_sessions(item)
    elif isinstance(data, dict):
        sid = data.get("session_id") or data.get("id")
        if sid and str(data.get("status", "")).lower() == "connected":
            found.append(str(sid))
        for value in data.values():
            found += find_sessions(value)
    return list(dict.fromkeys(found))


def connected_session():
    """Ekhon connected session ekta-i thakle tar ID, na hole ""."""
    try:
        res = requests.get(f"{HOST}/v1/whatsapp-sessions", headers=auth(), timeout=30,
                           params={"status": "connected"})
        found = find_sessions(res.json()) if res.ok else []
        if not res.ok:
            print(f"Wapio session list error {res.status_code}")
    except (KeyError, ValueError, requests.RequestException) as e:
        print(f"Wapio session list: {type(e).__name__}")
        return ""
    return found[0] if len(found) == 1 else ""


def deliver(body):
    """Ek message, 3 bar porjonto chesta. Ferot: (gelo?, error, onno session diye chesta kora jabe?)."""
    headers = {**auth(), "Idempotency-Key": str(uuid.uuid4())}  # abar pathaleo duibar jabe na
    error = ""
    for attempt in range(3):
        try:
            res = requests.post(API, timeout=30, json=body, headers=headers)
        except requests.RequestException as e:
            error = type(e).__name__
        else:
            try:
                refused = res.json().get("success") is False
            except (ValueError, AttributeError):
                refused = False
            if res.ok and not refused:
                return True, "", False
            error = f"error {res.status_code}"
            if res.status_code != 429 and res.status_code < 500:
                return False, error, True
        if attempt < 2:
            time.sleep(10 * (attempt + 1))
    return False, error, False  # hoyto pouche geche, tai onno session diye abar na


def post(number, message):
    """Secret-er session kaj na korle: session chara (key-r nijer session), tarpor connected session."""
    global found_session, last_error
    saved = os.environ.get("WAPIO_SESSION_ID", "").strip()
    tried = []
    for source in (lambda: found_session, lambda: saved, lambda: "", connected_session):
        sid = source()
        if sid is None or sid in tried:
            continue
        tried.append(sid)
        body = {"to": number, "text": message}
        if sid:
            body["session_id"] = sid
        ok, error, try_other = deliver(body)
        if ok:
            found_session = sid
            return True
        last_error = error
        print(f"Wapio {error}")  # number log-e jabe na
        if not try_other:
            break
    return False


failures = 0  # porpor koyta copy fail korlo
lost = 0  # mot koyta copy group-e jayni (janano hobe)


resolved = {}  # secret-er lekha -> group ID


def group_id(value):
    """Secret-e group ID ba invite link, jetai thak, group ID ferot dey (na parle "")."""
    if value.endswith("@g.us"):
        return value
    # puro link ba shudhu invite code (jemon BXp8BTRkm50GlSCQsK9taA), duto-i cholbe
    link = re.search(r"chat\.whatsapp\.com/([A-Za-z0-9_-]+)", value) or re.fullmatch(r"([A-Za-z0-9_-]{18,32})", value)
    if not link:
        return ""
    if value not in resolved:
        try:
            headers = {"Authorization": f"Bearer {os.environ['WAPIO_API_KEY'].strip()}"}
            url = f"https://api.wapio.io/api/groups/invite/{link.group(1)}"
            res = requests.get(url, headers=headers, timeout=30)
            for sid in (lambda: os.environ.get("WAPIO_SESSION_ID", "").strip(), connected_session):
                if res.ok:  # account-er token hole session_id lage
                    break
                session = sid()
                if session:
                    res = requests.get(url, headers=headers, timeout=30, params={"session_id": session})
            found = list(find_groups(res.json())) if res.ok else []
            if not res.ok:
                print(f"Wapio invite error {res.status_code}")
        except (KeyError, TypeError, ValueError, AttributeError, requests.RequestException) as e:
            print(f"Wapio invite: {type(e).__name__}")
            found = []
        if len(found) != 1:  # ei bar holo na, porer message-e abar chesta
            return ""
        resolved[value] = found[0]
    return resolved[value]


def copy(text):
    """Telegram-er message-er copy. WHATSAPP_GROUP_ID thakle shudhu group-e,
    na thakle WHATSAPP_COPY_NUMBERS-er sob nambare (koma diye).
    WHATSAPP_LIVE-er sathe er kono somporko nei: report group-e shobshomoy jabe."""
    global failures, lost
    group = os.environ.get("WHATSAPP_GROUP_ID", "").strip()
    if group:
        targets = [g for g in [group_id(group)] if g]
    else:
        targets = []
        for item in os.environ.get("WHATSAPP_COPY_NUMBERS", "").split(","):
            if not item.strip():
                continue
            numbers = phones(item)
            if not numbers:
                print("WHATSAPP_COPY_NUMBERS-e ekta number vul")
            targets += numbers[:1]
    if not targets:  # group/number paoa jayni: chupchap na giye janabe
        print("WhatsApp copy: group ba number paoa jayni")
        lost += 1
        return
    for target in targets:
        if failures >= 3:
            lost += 1
            continue
        try:
            ok = post(target, text)
        except KeyError:  # Wapio secret nei
            ok = False
        failures = 0 if ok else failures + 1
        lost += 0 if ok else 1
        time.sleep(random.uniform(4, 7))


checked = {}  # number -> True / False (ek run-e ekbar-i jachai)


def on_whatsapp(number):
    """Number-e WhatsApp ache? True / False; jachai na kora gele None."""
    if number in checked:
        return checked[number]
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
        if not isinstance(exists, bool):
            return None
        checked[number] = exists
        return exists
    except (KeyError, TypeError, ValueError, requests.RequestException) as e:
        print(f"Wapio check: {type(e).__name__}")
        return None


def no_whatsapp(parcels):
    """Je parcel-er customer number-e WhatsApp nei tader ID (list-e mark korar jonno)."""
    missing, errors = set(), 0
    for pid, p in parcels.items():
        if p["status"] != "Assigned" or "page" not in p:
            continue
        customer = contacts(p["page"], p["name"])[0]
        if not customer:
            continue
        new = customer not in checked
        exists = on_whatsapp(customer)
        if exists is False:
            missing.add(pid)
        errors = errors + 1 if exists is None else 0
        if errors >= 3:  # Wapio bondho thakle ar chesta na
            break
        if new:
            time.sleep(1)
    return missing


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


def find_groups(data):
    """Uttor je gothon-ei ashuk, @g.us ID ar tar nam khuje ber kore {id: nam}."""
    found = {}
    if isinstance(data, list):
        for item in data:
            found.update(find_groups(item))
    elif isinstance(data, dict):
        gid = next((v for v in (data.get(k) for k in ("id", "jid", "JID", "_serialized"))
                    if isinstance(v, str) and v.endswith("@g.us")), None)
        if gid:
            name = data.get("subject") or data.get("name") or data.get("Name")
            found[gid] = name if isinstance(name, str) else ""
        for key, value in data.items():
            if isinstance(key, str) and key.endswith("@g.us") and isinstance(value, dict):
                found.setdefault(key, str(value.get("subject") or value.get("name") or ""))
            found.update({k: v for k, v in find_groups(value).items() if k not in found})
    return found


def shape(data, depth=0):
    """Uttorer gothon (shudhu field-er nam, kono totho na)."""
    if depth > 3:
        return "..."
    if isinstance(data, dict):
        return "{" + ", ".join(f"{k}: {shape(v, depth + 1)}" for k, v in list(data.items())[:8]
                               if "@" not in str(k)) + "}"
    if isinstance(data, list):
        return f"[{len(data)}: {shape(data[0], depth + 1) if data else ''}]"
    return type(data).__name__


def group_list():
    """Wapio-r sob group-er nam o ID (secret 'list' dile Telegram-e jay)."""
    try:
        headers = {"Authorization": f"Bearer {os.environ['WAPIO_API_KEY'].strip()}"}
        url = "https://api.wapio.io/api/groups"
        extra, params, groups = {}, {"limit": 100}, {}
        for _ in range(20):
            res = requests.get(url, headers=headers, params={**params, **extra}, timeout=30)
            if not res.ok and not extra:  # account-er token hole session_id lage
                extra = {"session_id": os.environ["WAPIO_SESSION_ID"].strip()}
                continue
            if not res.ok:
                return f"গ্রুপের তালিকা আনা যায়নি (Wapio error {res.status_code})"
            body = res.json()
            groups.update(find_groups(body))
            data = body.get("data") if isinstance(body, dict) else None
            cursor = data.get("next_cursor") if isinstance(data, dict) else None
            if not cursor:
                break
            params["cursor"] = cursor
    except (KeyError, TypeError, ValueError, AttributeError, requests.RequestException) as e:
        return f"গ্রুপের তালিকা আনা যায়নি: {type(e).__name__}"
    if not groups:
        return f"কোনো গ্রুপ পাওয়া যায়নি। এই লেখাটা পাঠান:\n{shape(body)[:1000]}"
    return "আপনার গ্রুপগুলো (নাম, নিচে ID):\n\n" + "\n\n".join(f"{n}\n{i}" for i, n in groups.items())


def run(parcels, now, tell):
    group = os.environ.get("WHATSAPP_GROUP_ID", "").strip()
    if group.lower() == "list":
        tell(group_list())
    elif group and not group_id(group):
        tell("WHATSAPP_GROUP_ID থেকে গ্রুপ পাওয়া যায়নি: গ্রুপের invite link বা @g.us সহ ID দিন")
    jobs, check = build(parcels, now)
    # Customer/rider message: shudhu 11:00, 2:00-er run-e. "Run workflow" (SCHEDULE khali) dile jabe na.
    schedule = os.environ.get("SCHEDULE", "")
    allowed = schedule in MESSAGE_TIMES and os.environ.get("GITHUB_RUN_ATTEMPT", "1") == "1"
    mode = modes(os.environ.get("WHATSAPP_LIVE", ""))
    live = allowed and bool(mode)
    if mode:  # yes1 = shudhu customer, yes2 = shudhu rider
        jobs = [job for job in jobs if who(job) in mode]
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
        return
    failed = row = 0
    for key, number, message, _ in jobs:
        if post(number, message):
            row = 0
            sent.add(key)
            SENT.write_text(json.dumps(sorted(sent)[-5000:] if len(sent) > 5000 else sorted(sent)))
        else:
            failed, row = failed + 1, row + 1
            if row >= 3:  # session off thakle ar chesta na
                break
        time.sleep(random.uniform(*GAP))
    report = (f"WhatsApp: {failed}টি মেসেজ যায়নি।" if failed else "") + notes
    if report.strip():  # shob thik-moto gele kichu janano hobe na
        tell(report.strip())
