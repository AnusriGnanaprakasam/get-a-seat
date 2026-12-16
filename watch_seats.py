#!/usr/bin/env python3
"""ASU open-seat watcher.

Checks the same API that https://catalog.apps.asu.edu/catalog/classes uses and
sends an alert (email and/or phone push) when a watched class has open seats.

Configure with environment variables (GitHub Actions secrets work great):
  ASU_TERM        Term code, e.g. 2271 = Spring 2027 (2 + YY + 1 spring / 4 summer / 7 fall)
  ASU_CLASSES     Comma-separated list. Each item is either a 5-digit class
                  number (e.g. 12345) or SUBJECT NUMBER (e.g. "CSE 230").
  ALERT_EMAIL     Address to email (optional)
  SMTP_USER       Gmail address that sends the email (optional)
  SMTP_PASS       Gmail App Password for SMTP_USER (optional)
  NTFY_TOPIC      ntfy.sh topic name for instant phone push (optional)

Run once:      python watch_seats.py
Run forever:   python watch_seats.py --loop 30     (checks every 30 seconds)
"""
import hashlib, json, os, smtplib, ssl, sys, time, urllib.parse, urllib.request
from email.message import EmailMessage

API = "https://eadvs-cscc-catalog-api.apps.asu.edu/catalog-microservices/api/v1/search/classes"
STATE_FILE = os.environ.get("STATE_FILE", "seen_open.json")
# Logs on a public GitHub repo are visible to anyone, so by default nothing that
# identifies your classes, email or topic is printed. Set VERBOSE=1 to see details locally.
VERBOSE = os.environ.get("VERBOSE") == "1"


def log(msg):
    if VERBOSE:
        print(msg)


def tag(nbr):
    """Opaque id so the saved state file never contains real class numbers."""
    return hashlib.sha256(("asu-seat:" + nbr).encode()).hexdigest()[:16]


def fetch(term, item):
    params = {"refine": "Y", "campusOrOnlineSelection": "A", "honors": "F",
              "promod": "F", "searchType": "all", "term": term}
    item = item.strip()
    if item.isdigit():
        params["keywords"] = item           # class number search
    else:
        subj, num = item.replace("-", " ").split()
        params["subject"], params["catalogNbr"] = subj.upper(), num
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(params), headers={
        "Authorization": "Bearer null",       # the public site sends this too
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (seat-watcher)",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get("classes", []), item


def seats(c):
    info = c.get("seatInfo") or {}
    clas = c.get("CLAS") or {}
    cap = info.get("ENRL_CAP", clas.get("ENRLCAP", 0))
    tot = info.get("ENRL_TOT", clas.get("ENRLTOT", 0))
    return int(cap or 0) - int(tot or 0), int(cap or 0)


def notify(subject, body):
    log(f"ALERT: {subject}\n{body}")
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=body.encode(),
                                     headers={"Title": subject, "Priority": "urgent",
                                              "Click": "https://catalog.apps.asu.edu/catalog/classes"})
        try:
            urllib.request.urlopen(req, timeout=30)
        except Exception as e:
            print(f"Phone notification failed ({type(e).__name__})", file=sys.stderr)
    to, user, pw = (os.environ.get(k) for k in ("ALERT_EMAIL", "SMTP_USER", "SMTP_PASS"))
    if to and user and pw:
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, user, to
        msg.set_content(body)
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context()) as s:
                s.login(user, pw)
                s.send_message(msg)
        except Exception as e:
            print(f"Email failed ({type(e).__name__}); check the Gmail App Password", file=sys.stderr)


def check_once():
    term = os.environ["ASU_TERM"]
    wanted = [x for x in os.environ["ASU_CLASSES"].split(",") if x.strip()]
    try:
        seen = set(json.load(open(STATE_FILE)))
    except Exception:
        seen = set()
    now_open = set()
    for item in wanted:
        try:
            classes, item = fetch(term, item)
        except Exception as e:
            print(f"A class check failed ({type(e).__name__})" + (f": {item}: {e}" if VERBOSE else ""), file=sys.stderr)
            continue
        if not classes:
            print("A watched class returned no sections" + (f": {item}" if VERBOSE else ""))
        for c in classes:
            clas = c.get("CLAS") or {}
            nbr = str(clas.get("CLASSNBR", "?"))
            if item.isdigit() and nbr != item:
                continue
            open_seats, cap = seats(c)
            name = f"{clas.get('SUBJECT','')} {clas.get('CATALOGNBR','')} #{nbr}"
            log(f"{name}: {open_seats} open of {cap}")
            if open_seats > 0:
                now_open.add(tag(nbr))
                if tag(nbr) not in seen:   # alert only when it newly opens
                    notify(f"Seat open: {name}",
                           f"{name} ({clas.get('TITLE','')}) has {open_seats} open seat(s) of {cap}.\n"
                           f"Register now: https://go.oasis.asu.edu/addclass/?STRM={term}&ASU_CLASS_NBR={nbr}")
    json.dump(sorted(now_open), open(STATE_FILE, "w"))
    print(f"{time.strftime('%H:%M:%S')} checked {len(wanted)} class(es); {len(now_open)} open.")


if __name__ == "__main__":
    # --loop SECONDS [--for SECONDS]: keep checking every SECONDS, optionally stopping
    # after a total run time (used on GitHub, whose jobs can run at most 6 hours).
    args = sys.argv[1:]
    if "--loop" in args:
        every = int(args[args.index("--loop") + 1])
        stop_at = time.time() + int(args[args.index("--for") + 1]) if "--for" in args else None
        while stop_at is None or time.time() < stop_at:
            try:
                check_once()
            except Exception as e:
                print(f"Check failed ({type(e).__name__}); retrying next round", file=sys.stderr)
            time.sleep(every)
    else:
        check_once()
