"""Steadfast pending parcel report. Shudhu pore, panel-e kichu bodlay na."""
import os
import re
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
PROFILE = HERE / "browser_profile"
LOGIN = HERE / "login.txt"
URL = "https://steadfast.com.bd/user/consignment/status/pending"
DATE = re.compile(r"\d{1,2} [A-Z][a-z]{2} \d{4}, \d{1,2}:\d{2} [AP]M")


def parse(text):
    """Page-er lekha theke {id: parcel} ber kore."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    starts = [i for i, l in enumerate(lines) if re.fullmatch(r"#\d{6,}", l)]
    parcels = {}
    for n, i in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        block = lines[i + 1:min(end, i + 12)]
        joined = "\n".join(block)
        status = re.search(r"\b(Unassigned|Assigned)\b", joined)
        date = DATE.search(joined)
        if not (status and date):
            continue
        rest = [l for l in block if not re.search(r"Unassigned|Assigned|^•|^●", l)]
        parcels[lines[i][1:]] = {
            "status": status.group(1),
            "name": rest[0] if rest else "",
            "date": datetime.strptime(date.group(0), "%d %b %Y, %I:%M %p"),
        }
    return parcels


def total_on_page(text):
    m = re.search(r"([\d,]+) parcels\b", text)
    return int(m.group(1).replace(",", "")) if m else None


def open_page(page, n):
    """n number page-e jawar ekekta upay chesta kore."""
    def number():
        for role in ("button", "link"):
            b = page.get_by_role(role, name=str(n), exact=True)
            if b.count() and b.first.is_visible():
                b.first.click()
                return True
        return False

    def go_box():
        go = page.get_by_role("button", name="Go", exact=True)
        if not (go.count() and go.first.is_visible()):
            return False
        go.first.locator("xpath=preceding::input[1]").fill(str(n))
        go.first.click()
        return True

    def address():
        page.goto(f"{URL}?page={n}")
        return True

    for way in (number, go_box, address):
        yield way


def collect(page):
    """Sob page ghure sob parcel joma kore."""
    text = page.inner_text("body")
    found, total = parse(text), total_on_page(text)
    n = 2
    while found and total and len(found) < total:
        before = len(found)
        for way in open_page(page, n):
            try:
                if not way():
                    continue
            except Exception as e:  # ek upay fail korle porer-ta
                print(f"Page {n}: {type(e).__name__}")
                continue
            for _ in range(20):  # notun parcel asha porjonto opekkha
                page.wait_for_timeout(500)
                found.update(parse(page.inner_text("body")))
                if len(found) > before:
                    break
            if len(found) > before:
                page.wait_for_timeout(1000)
                found.update(parse(page.inner_text("body")))
                break
        if len(found) == before:
            break
        print(f"Page {n}: mot {len(found)} / {total}")
        n += 1
    return found, total


def login(page):
    """login.txt theke ekbar-i login chesta kore (vul hole barbar na, account lock hote pare)."""
    password = page.locator("input[type=password]")
    if not (LOGIN.exists() and password.count()):
        return
    lines = [l.strip() for l in LOGIN.read_text(encoding="utf-8-sig").splitlines() if l.strip()]
    if len(lines) < 2:
        print("login.txt-e 2 line lagbe: prothome email/phone, tarpor password")
        return
    user = page.locator("input:visible:not([type=password]):not([type=hidden])"
                        ":not([type=checkbox]):not([type=submit])").first
    user.fill(lines[0])
    password.first.fill(lines[1])
    remember = page.locator("input[type=checkbox]:visible")
    if remember.count():
        remember.first.check()
    password.first.press("Enter")
    page.wait_for_timeout(6000)


# ---------- note / update bishleshon ----------
STAMP = re.compile(r"(\d{1,2} [A-Z][a-z]{2} \d{4}, \d{1,2}:\d{2} [AP]M)$")
BN = "ঀ-৿"
TOMORROW = re.compile(rf"আগাম[ীি]\s?কাল|কালকে|(?<![{BN}])কাল(?![{BN}])|ag[ao]?m[ie]\s?kal|\bkal(k|ke)?\b|tomorrow", re.I)
DAY_NO = re.compile(r"(\d{1,2})\s*(?:তারিখ|তারিক|tari[kq]h?)", re.I)
AFTER = re.compile(r"(\d)\s*(?:দিন|din)\s*(?:পর|por)", re.I)
TODAY = re.compile(rf"আজ|\bajk?e?\b|today", re.I)
PROBLEMS = [  # (nam, shobdo)
    ("রিটার্ন / বাতিল", r"রিটার্ন|return|বাতিল|ক্যান্সেল|cancel|নিবে\s?না|নেবে\s?না|ni[bv]e\s?na"),
    ("পার্শিয়াল", r"পার্শিয়াল|partial|parsial"),
    ("ফোন ধরছে না / বন্ধ", r"(রিসিভ|রিছিভ|রিচিভ|r[ei](?:c|s|ch|ss)(?:ei|ie|e|i)?v\w*|rcv)\s*(করে\s?না|করেনি|করেন\s?নি|কর[ছচ]ে\s?না|করতে[ঀ-৿]*\s?না|kor[a-z]*\s?na|koreni)"
     r"|ধর[ঀ-৿]{0,6}\s?না|ধরেনি|\bdh?or[a-z]*\s?na|কেটে\s?দে|kete\s?de|বন্ধ|bondh?o|switch\w* off|not be reached"
     r"|(কল|ফোন)\s*(ঢুক|যা[চয]|লাগ)[ঀ-৿]*\s?না|\b(call|phone)\s*(dhuk|duk|jac|jay|lag)[a-z]*\s?na"),
    ("ভুল নাম্বার", r"ভুল\s?(নাম্বার|নম্বর)|(নাম্বার|নম্বর)[^\"]{0,10}ভুল|wrong\s?num|(vul|bhul)\s?n[au]mb|number[^\"]{0,8}(vul|bhul|wrong)"),
    ("যোগাযোগ হয়নি", r"যোগাযোগ[^\"]{0,10}(না|হয়নি)|contact\s*(ho[a-z]*\s*)?(nai|nay|na\b|hoyni)"),
    ("মার্চেন্টের আপডেট দরকার", r"(মার্চেন্ট|m[ae]r?ch[ae]nt)[^\"]{0,15}(আপডেট|update)"),
    ("টাকা নেই", r"(টাকা|tk|taka)\s*(নাই|নেই|nai|ney)"),
    ("লোকেশনে নেই", r"(লোকেশন|location|বাসায়|basa\w*)[^\"]{0,15}(নাই|নেই|বাহির|বাইর|nai|bahir|baire)"),
]


def updates(text):
    """'Tracking updates' onsho theke [(shomoy, lekha)], notun age."""
    body = text.split("Tracking updates", 1)[-1].split("©")[0]
    events, buf = [], []
    for line in (l.strip() for l in body.splitlines()):
        m = STAMP.search(line)
        if m:
            events.append((datetime.strptime(m.group(1), "%d %b %Y, %I:%M %p"), " ".join(buf)))
            buf = []
        elif line:
            buf.append(line)
    return sorted(events, key=lambda e: e[0], reverse=True)


def promised(when, note):
    """Note onujayi kon din delivery hobar kotha (na thakle None)."""
    day = when.date()
    m = re.search(r"Rescheduled to (\d{1,2} [A-Z][a-z]{2} \d{4})", note)
    if m:
        return datetime.strptime(m.group(1), "%d %b %Y").date()
    m = DAY_NO.search(note)
    if m:
        d = int(m.group(1))
        year, month = day.year, day.month
        if d < day.day:  # porer mash
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        try:
            return day.replace(year=year, month=month, day=d)
        except ValueError:
            return None
    m = AFTER.search(note)
    if m:
        return day + timedelta(days=int(m.group(1)))
    if TOMORROW.search(note):
        return day + timedelta(days=1)
    return day if TODAY.search(note) else None


# "নিতে চাচ্ছে না" dhoroner lekha (shudhu list-er jonno)
REFUSE = (rf"(নিতে|নিবে|নেবে|নিবেন|নেবেন|রিসিভ\s?করবে)[^।,\"]{{0,15}}?না(?![{BN}])"
          r"|\b(nite|nib[ae]n?|niv[ae]|receive\s?korb[ae]n?)\b[^,\"]{0,12}?\bna\b")
# somadhan hoyeche bojhay emon lekha
SOLVED = (r"(নিবে|নেবে|নিবেন|নেবেন|নিতে\s?চা|রিসিভ\s?করবে|কথা\s?(হয়েছে|হইছে|হলো|হল)|সমাধান|সলভ"
          r"|ডেলিভারি\s?(দিন|দেন|দিবেন|করুন|করেন|করবেন|হবে)|\b(nib[ae]n?|niv[ae]|solved?)\b|kotha\s?ho[a-z]*(se|che)"
          r"|delivery\s?(din|den|diben|hobe|koren))(?!\s?(না|হয়নি|হয়\s?নি|na\b|hoyni))")


HOLD = r"হোল্ড|\bhold\b"
LAST_TRY = (r"(লাস্ট|শেষ)\s?(বার\s?)?(ট্রাই|ট্রায়|চেষ্টা)|\blast\s?(try|tri|chesta)"
            r"|ডিলিট|\bdelete\b")
EXTRA = [("রিটার্ন / বাতিল", REFUSE), ("হোল্ড", HOLD), ("শেষ চেষ্টা / বাতিল হতে পারে", LAST_TRY)]


def understand(note):
    """Note theke (somossar list, somadhan hoyeche ki na). Je kotha pore lekha, seta-i dhora hoy."""
    def nfc(x):
        return unicodedata.normalize("NFC", x)

    note = nfc(note)
    bad = [(m.start(), name) for name, words in PROBLEMS + EXTRA
           for m in re.finditer(nfc(words), note, re.I)]
    good = [m.start() for m in re.finditer(nfc(SOLVED), note, re.I)]
    solved = bool(good) and (not bad or max(good) > max(i for i, _ in bad))
    if re.search(nfc(LAST_TRY), note, re.I) or re.search(nfc(HOLD), note, re.I):
        solved = False  # shesh chesta / hold mane ekhono somossa
    labels = list(dict.fromkeys(name for _, name in bad))
    return labels, solved


def new_note(raw):
    """"Changes: Note 'purono' to 'notun'" theke shudhu notun note."""
    m = re.search(r"Note (?:'(?:(?!' to ').)*' to |from .*? to |to )?'(.*)", raw)
    if not m:
        return ""
    said = re.split(r"'(?=\s*(?:$|[,;.]|\w[\w ]{0,30} (?:'|from )))", m.group(1))[0]
    return said.strip(" '")


def timeline(text, today):
    """(dhorar moto sob note notun age [(shomoy, lekha, amader?)], rider-er event, amader event).
    List ar WhatsApp message duto-i eta theke chole."""
    events = updates(text)
    rider = [e for e in events if re.search(r"Rider [Nn]ote|Delivery attempt failed", e[1])]
    mine = [e for e in events if e[1].startswith("Changes:") and "Note '" in e[1]]
    notes = [(when, raw, False) for when, raw in rider]
    for when, raw in mine:  # amader note-e kichu bojha gele seta-o dhora hobe
        said = new_note(raw)
        labels, solved = understand(said)
        target = promised(when, said)
        if labels or solved or (target and target > today):
            notes.append((when, said, True))
    notes.sort(key=lambda n: n[0], reverse=True)  # shobcheye notun note-i shesh kotha
    return notes, rider, mine


def verdict(notes):
    """(shomoy, lekha, amader?, somossa, somadhan). Shesh note porishkar na hole ager 1-2 ta dekhe."""
    for when, said, ours in notes[:3]:
        labels, solved = understand(said)
        if labels or solved or promised(when, said):
            return when, said, ours, [] if solved else labels, solved
    return (*notes[0], [], False)


def noted_today(text, today):
    """Aj amra (rider-er shesh note-er pore) note diyechi ki na."""
    _, rider, mine = timeline(text, today)
    return bool(mine) and (not rider or mine[0][0] >= rider[0][0]) and mine[0][0].date() == today


def judge(text, now):
    """('due', 'warn', 'updated' ba 'problem', bekkha) ferot dey."""
    today = now.date()
    notes, rider, mine = timeline(text, today)
    if not notes:
        return "due", "কোনো আপডেট নেই"
    def plain(x):
        quoted = re.search(r'Rider [Nn]ote:\s*"(.*)"', x)
        return quoted.group(1).strip(' "') if quoted else x

    when, raw, used_ours, labels, solved = verdict(notes)
    ours_latest = notes[0][2]
    note = plain(notes[0][1])
    if notes[0][1] != raw:  # shesh note porishkar chhilo na
        note += f"\n   আগের নোট: {plain(raw)}"
    noted = bool(mine) and (not rider or mine[0][0] >= rider[0][0]) and mine[0][0].date() == today
    target = promised(when, raw)
    later = target is not None and target > today
    broken = bool(labels)  # somadhaner note na asha porjonto somossa
    if not (broken or later):
        if target and target < today:
            note = f"{target:%d %b} দেওয়ার কথা ছিল: {note}"
        if ours_latest:
            note = f"আমাদের নোট: {note}"
        past = list(dict.fromkeys(name for n in notes for name in understand(n[1])[0]))
        if not past and any("Delivery attempt failed" in e[1] for e in rider):
            past = ["ডেলিভারি চেষ্টা ব্যর্থ"]
        if past:
            note += f"\n   আগে সমস্যা: {', '.join(past)}"
        return "warn" if past else "due", note
    reason = ", ".join(labels) or "পিছিয়েছে"
    if later:
        reason += f" (আবার চেষ্টা {target:%d %b})" if labels else f" (নেবে {target:%d %b})"
    ours = "দেওয়া হয়েছে" if noted else "দেওয়া হয়নি"
    who = "শেষ নোট (আমাদের)" if ours_latest else "রাইডার"
    return "updated" if noted else "problem", f"সমস্যা: {reason}\n   {who}: {note}\n   আমাদের নোট: {ours}"


def details(page, parcels):
    """Protita Assigned parcel-er page khule lekha joma kore."""
    ids = [i for i, p in parcels.items() if p["status"] == "Assigned"]
    for n, pid in enumerate(ids, 1):
        try:
            page.goto(f"https://steadfast.com.bd/user/consignment/{pid}", timeout=45000)
            page.get_by_text("Tracking updates").first.wait_for(timeout=20000)
            page.wait_for_timeout(1000)
            parcels[pid]["page"] = page.inner_text("body")
        except Exception as e:
            print(f"Porte pareni: {type(e).__name__}")
        print(f"Note pora: {n}/{len(ids)}")


NO_WP = "  ❌WP"  # customer-er number-e WhatsApp nei


def report(parcels, total, now, parts=("summary", "waiting", "delivery", "problem"), no_wp=(), new=()):
    """Message-er list: assign na howa (din onujayi), ajker delivery, somossa."""
    keys = ["📦 আজ ডেলিভারি হওয়ার কথা, এখনও হয়নি", "⚠️ বিশেষ নজর দিন",
            "❌ আপডেট দেওয়া হয়নি", "✅ আপডেট দেওয়া হয়েছে",
            "নোট পড়া যায়নি (নিজে দেখুন)"]
    merged = [  # ek message-e jabe: (shirshok, group)
        ("আজকের ডেলিভারি", keys[0:2]),
        ("সমস্যা লিস্ট", keys[2:4]),
    ]
    groups = {k: [] for k in keys}
    waiting = {}  # koto din -> assign na howa parcel
    delivery_note = {True: [], False: []}  # delivery parcel-e amader note ache / nei
    added = []  # 2tar por notun assign: ajker delivery-te gona hobe na
    for pid, p in sorted(parcels.items(), key=lambda kv: kv[1]["date"]):
        head = f"{p['name']}  #{pid}"
        if p["status"] != "Assigned":
            days = int((now - p["date"]).total_seconds() // 86400)
            if days >= 1:  # 24 ghontar kom hole janano hobe na
                waiting.setdefault(days, []).append(head)
        elif pid in new and ("page" not in p or judge(p["page"], now)[0] in ("due", "warn")):
            added.append(head)
        elif "page" not in p:
            groups[keys[4]].append(head)
        else:
            kind, why = judge(p["page"], now)
            if kind in ("due", "warn"):
                delivery_note[noted_today(p["page"], now.date())].append(head)
            if pid in no_wp:
                head += NO_WP
            groups[keys[{"due": 0, "warn": 1, "problem": 2, "updated": 3}[kind]]].append(f"{head}\n   {why}")

    out = []
    if total != len(parcels):
        out.append(f"সতর্কতা: সব পার্সেল পড়া হয়নি ({len(parcels)} / {total or '?'})")

    def block(title):
        rows = groups[title]
        gap = "\n\n" if title in keys[0:4] else "\n"
        return f"{title}: {len(rows)}টি\n\n" + gap.join(f"{i}. {row}" for i, row in enumerate(rows, 1))

    for days, rows in sorted(waiting.items() if "waiting" in parts else []):  # proti diner alada message
        lines = "\n".join(f"{i}. {row}" for i, row in enumerate(rows, 1))
        out.append(f"{days} দিন (অ্যাসাইন হয়নি): {len(rows)}টি\n\n{lines}")
    def by_problem():
        """Somossa list: dhoron onujayi vag, protita parcel ekbar-i. Note na dewa gula age."""
        titles = ("📵 নাম্বার বন্ধ / কল ধরে না", "📍 লোকেশনে নেই", "📋 অন্যান্য")
        sorted_rows = {t: [] for t in titles}
        for row in groups[keys[2]] + groups[keys[3]]:
            reason = row.split("\n")[1]  # 'সমস্যা: ...' line
            title = titles[0] if "ফোন ধরছে না" in reason else titles[1] if "লোকেশনে নেই" in reason else titles[2]
            sorted_rows[title].append(row)
        return [f"{t}: {len(rows)}টি\n\n" + "\n\n".join(f"{i}. {row}" for i, row in enumerate(rows, 1))
                for t, rows in sorted_rows.items() if rows]

    for (head, names), part in zip(merged, ("delivery", "problem")):
        blocks = [block(k) for k in names if groups[k]] if part in parts else []
        after = []  # somossa list-er update ache/nei alada porer message-e jabe
        if blocks and names == keys[2:4]:
            blocks = by_problem()
            for title, key in (("✅ আপডেট আছে", keys[3]), ("❌ আপডেট নেই", keys[2])):
                short = [f"{i}. {row.split(chr(10))[0].replace(NO_WP, '')}" for i, row in enumerate(groups[key], 1)]
                if short:  # shudhu nam ar ID
                    after.append(f"{title}: {len(short)}টি\n" + "\n".join(short))
        if blocks and names == keys[0:2]:  # delivery list-er nicheo update-er vag
            for title, done in (("✅ আপডেট আছে", True), ("❌ আপডেট নেই", False)):
                rows = delivery_note[done]
                if rows:
                    blocks.append(f"{title}: {len(rows)}টি\n" + "\n".join(f"{i}. {r}" for i, r in enumerate(rows, 1)))
        if added and part == "delivery" and part in parts:  # shobar sheshe
            blocks.append(f"🆕 নতুন অ্যাসাইন (২টার পরে): {len(added)}টি\n"
                          + "\n".join(f"{i}. {r}" for i, r in enumerate(added, 1)))
        if blocks:
            count = sum(len(groups[k]) for k in names)
            top = f"{head}: মোট {count}টি"
            if names == keys[2:4]:  # upore-i hishab
                top += f"\n✅ আপডেট দেওয়া হয়েছে: {len(groups[keys[3]])}টি\n❌ আপডেট দেওয়া হয়নি: {len(groups[keys[2]])}টি"
            out.append(top + "\n\n" + "\n\n──────────\n\n".join(blocks))
            if after:
                out.append("\n\n──────────\n\n".join(after))
    if groups[keys[4]] and ("delivery" in parts or "problem" in parts):
        out.append(block(keys[4]))
    if parcels and "summary" in parts:  # mot hishab shudhu 10ta ar 2ta-y
        assigned = sum(p["status"] == "Assigned" for p in parcels.values())
        unassigned = len(parcels) - assigned
        fresh = unassigned - sum(len(rows) for rows in waiting.values())
        lines = [f"📊 মোট হিসাব: {len(parcels)}টি", "",
                 f"⏳ অ্যাসাইন হয়নি: {unassigned}টি" + (f" (২৪ ঘণ্টার কম: {fresh}টি)" if fresh else ""),
                 f"🚴 অ্যাসাইন হয়েছে: {assigned}টি",
                 f"      ❗ সমস্যা: {len(groups[keys[2]]) + len(groups[keys[3]])}টি",
                 f"      📦 ডেলিভারি হওয়ার: {len(groups[keys[0]]) + len(groups[keys[1]])}টি"]
        if added:
            lines.append(f"      🆕 নতুন অ্যাসাইন: {len(added)}টি")
        if groups[keys[4]]:
            lines.append(f"      ❓ পড়া যায়নি: {len(groups[keys[4]])}টি")
        lines += ["", f"✅ প্যানেলের মোটের সাথে মিলেছে ({total}টি)" if total == len(parcels)
                  else f"⚠️ প্যানেলে {total or '?'}টি, পড়া হয়েছে {len(parcels)}টি"]
        out.insert(0, "\n".join(lines))
    if not parcels:
        return out or ["কোনো পেন্ডিং পার্সেল নেই"]
    return out or ["জানানোর মতো কোনো পার্সেল নেই"]


def main():
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE), headless=False, viewport={"width": 800, "height": 900})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(URL)
        page.wait_for_timeout(4000)
        if not parse(page.inner_text("body")):
            login(page)
            page.goto(URL)
            page.wait_for_timeout(4000)
        if not parse(page.inner_text("body")):
            input("Login korun (language EN rakhun), tarpor ekhane Enter chapun... ")
            page.goto(URL)
            page.wait_for_timeout(4000)
        parcels, total = collect(page)
        details(page, parcels)
        ctx.close()

    path = HERE / "report.txt"
    path.write_text("\n\n".join(report(parcels, total, datetime.now())), encoding="utf-8-sig")
    print(f"Hoye geche: {len(parcels)} ti parcel. File: {path}")
    if hasattr(os, "startfile"):
        os.startfile(path)  # Notepad-e khulbe


if __name__ == "__main__":
    main()
