import hashlib, json, os, smtplib, ssl, sys, time, urllib.parse, urllib.request
from email.message import EmailMessage

API = "https://eadvs-cscc-catalog-api.apps.asu.edu/catalog-microservices/api/v1/search/classes"
STATE_FILE = os.environ.get("STATE_FILE", "seen_open.json")
VERBOSE = os.environ.get("VERBOSE") == "1"


def log(msg):
    if VERBOSE:
        print(msg)


def tag(nbr):
    return hashlib.sha256(("asu-seat:" + nbr).encode()).hexdigest()[:16]


def fetch(term, item):
    params = {"refine": "Y", "campusOrOnlineSelection": "A", "honors": "F",
              "promod": "F", "searchType": "all", "term": term}
    item = item.strip()
    if item.isdigit():
        params["keywords"] = item
    else:
        subj, num = item.replace("-", " ").split()
        params["subject"], params["catalogNbr"] = subj.upper(), num
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(params), headers={
        "Authorization": "Bearer null",
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get("classes", []), item


def seats(c):
    info = c.get("seatInfo") or {}
    clas = c.get("CLAS") or {}
    cap = info.get("ENRL_CAP", clas.get("ENRLCAP", 0))
    tot = info.get("ENRL_TOT", clas.get("ENRLTOT", 0))
    return int(cap or 0) - int(tot or 0), int(cap or 0)


def send_ntfy(title, body, priority="urgent"):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        print("No NTFY_TOPIC secret set", file=sys.stderr)
        return
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=body.encode(),
                                 headers={"Title": title, "Priority": priority,
                                          "Click": "https://catalog.apps.asu.edu/catalog/classes"})
    try:
        urllib.request.urlopen(req, timeout=30)
        print("Phone notification sent")
    except Exception as e:
        print(f"Phone notification failed ({type(e).__name__} {getattr(e, 'code', '')})", file=sys.stderr)


def send_email(subject, body):
    to, user, pw = (os.environ.get(k) for k in ("ALERT_EMAIL", "SMTP_USER", "SMTP_PASS"))
    if not (to and user and pw):
        return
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
    wanted = [(x.strip(), "open") for x in os.environ.get("ASU_CLASSES", "").split(",") if x.strip()]
    wanted += [(x.strip(), "low") for x in os.environ.get("ASU_MAYBE_CLASSES", "").split(",") if x.strip()]
    limit = int(os.environ.get("ASU_MAYBE_LIMIT") or 6)
    repeat = float(os.environ.get("ALERT_REPEAT_MINUTES") or 10) * 60
    max_emails = int(os.environ.get("ALERT_EMAIL_MAX") or 3)
    try:
        seen = json.load(open(STATE_FILE))
        if not isinstance(seen, dict):
            seen = {}
    except Exception:
        seen = {}
    state = {}
    lines = []
    for item, mode in wanted:
        try:
            classes, item = fetch(term, item)
        except Exception as e:
            print(f"A class check failed ({type(e).__name__})" + (f": {item}: {e}" if VERBOSE else ""), file=sys.stderr)
            state.update({k: v for k, v in seen.items() if k != "_ntfy"})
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
            title = clas.get("TITLE", "")
            link = f"https://go.oasis.asu.edu/addclass/?STRM={term}&ASU_CLASS_NBR={nbr}"
            log(f"{name}: {open_seats} open of {cap}")
            if mode == "open" and open_seats > 0:
                key, subject = tag(nbr), f"Seat open: {name}"
                text = f"OPEN {name}: {open_seats}/{cap} seats"
                body = f"{name} ({title}) has {open_seats} open seat(s) of {cap}.\nRegister now: {link}"
            elif mode == "low" and open_seats < limit:
                key, subject = tag("low:" + nbr), f"Filling up: {name}"
                text = f"LOW {name}: {open_seats}/{cap} seats left"
                body = f"{name} ({title}) is down to {open_seats} open seat(s) of {cap}.\nAdd it before it fills: {link}"
            else:
                continue
            lines.append(text)
            last = seen.get(key) or {}
            entry = {"n": open_seats, "t": last.get("t", 0), "e": last.get("e", 0)}
            if last.get("n") != open_seats or time.time() - entry["t"] >= repeat:
                if entry["e"] < max_emails:
                    send_email(subject, body)
                    entry["e"] += 1
                entry["t"] = time.time()
            state[key] = entry

    last = seen.get("_ntfy") or {}
    sig = "\n".join(lines)
    if lines and (last.get("sig") != sig or time.time() - last.get("t", 0) >= repeat):
        title = f"{len(lines)} class(es) to act on" if len(lines) > 1 else lines[0].split(":")[0]
        send_ntfy(title, sig + "\n\nOpen: https://catalog.apps.asu.edu/catalog/classes")
        last = {"sig": sig, "t": time.time()}
    if lines:
        state["_ntfy"] = last
    json.dump(state, open(STATE_FILE, "w"))
    print(f"{time.strftime('%H:%M:%S')} checked {len(wanted)} class(es); {len(lines)} flagged.")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--loop" in args:
        every = int(args[args.index("--loop") + 1])
        def heartbeat(title):
            main = ", ".join(x.strip() for x in os.environ.get("ASU_CLASSES", "").split(",") if x.strip()) or "none"
            maybe = ", ".join(x.strip() for x in os.environ.get("ASU_MAYBE_CLASSES", "").split(",") if x.strip()) or "none"
            send_ntfy(title, f"Checking every {every} seconds.\nOpen-seat list: {main}\nMaybe list: {maybe}", "low")
        heartbeat("Watcher started")
        beat_every = float(os.environ.get("HEARTBEAT_HOURS") or 5) * 3600
        next_beat = time.time() + beat_every
        stop_at = time.time() + int(args[args.index("--for") + 1]) if "--for" in args else None
        while stop_at is None or time.time() < stop_at:
            if time.time() >= next_beat:
                heartbeat("Watcher still alive")
                next_beat += beat_every
            try:
                check_once()
            except Exception as e:
                print(f"Check failed ({type(e).__name__}); retrying next round", file=sys.stderr)
            time.sleep(every)
    else:
        check_once()
