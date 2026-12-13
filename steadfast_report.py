"""Steadfast pending parcel report. Shudhu pore, panel-e kichu bodlay na."""
import os
import re
from datetime import datetime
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


def report(parcels, total, now):
    groups = {"2 din ba beshi (assign hoyni)": [], "1 din (assign hoyni)": [],
              "24 ghontar kom (assign hoyni)": [], "Rider-er kache (Assigned)": []}
    for pid, p in sorted(parcels.items(), key=lambda kv: kv[1]["date"]):
        hours = (now - p["date"]).total_seconds() / 3600
        if p["status"] == "Assigned":
            key = "Rider-er kache (Assigned)"
        elif hours >= 48:
            key = "2 din ba beshi (assign hoyni)"
        elif hours >= 24:
            key = "1 din (assign hoyni)"
        else:
            key = "24 ghontar kom (assign hoyni)"
        groups[key].append(f"  #{pid}  {p['name']}  ({p['date']:%d %b, %I:%M %p})")

    out = [f"Steadfast report: {now:%d %b %Y, %I:%M %p}",
           f"Pora hoyeche: {len(parcels)} / panel-e: {total or '?'}"]
    if total != len(parcels):
        out.append("SOTORKO: sob parcel pora hoyni, list osompurno hote pare!")
    for title, rows in groups.items():
        out += ["", f"== {title}: {len(rows)} ti =="] + rows
    return "\n".join(out)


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
        ctx.close()

    path = HERE / "report.txt"
    path.write_text(report(parcels, total, datetime.now()), encoding="utf-8-sig")
    print(f"Hoye geche: {len(parcels)} ti parcel. File: {path}")
    if hasattr(os, "startfile"):
        os.startfile(path)  # Notepad-e khulbe


if __name__ == "__main__":
    main()
