# ASU open-seat watcher

Watches specific ASU **section (class) numbers** and alerts you the moment one has an open seat.
It checks the same data source the ASU Class Search page uses.

## Setup (about 10 minutes, free)

1. Create a new GitHub repo (public = unlimited free runs) and upload `watch_seats.py` and `.github/workflows/watch.yml`.
2. In the repo go to **Settings → Secrets and variables → Actions**.
   Put **everything** on the **Secrets** tab (secrets are never shown publicly, even in a public repo):
     - `ASU_TERM` = term code (Spring 2027 = `2271`, Summer 2027 = `2274`, Fall 2027 = `2277`)
     - `ASU_CLASSES` = your section numbers, comma separated, e.g. `12345,23456`
     - Email: `ALERT_EMAIL` (where to send), `SMTP_USER` (a Gmail address), `SMTP_PASS`
       (a Gmail **App Password**: myaccount.google.com → Security → 2-Step Verification → App passwords)
     - Phone push (fastest): install the free **ntfy** app, subscribe to a hard-to-guess topic name
       like `asu-seats-k39fq2`, and save that name as `NTFY_TOPIC`.
3. Go to the **Actions** tab, enable workflows, open "Watch ASU seats" and click **Run workflow** to test.
   The log only says how many classes were checked and how many are open. It never shows your
   section numbers, email or topic, because logs on a public repo are visible to anyone.

It then checks every 30 seconds, around the clock. Each GitHub run lasts about 5h40m and the next one
takes over automatically. You get one alert each time a section goes from full to open.

## Running it on your own computer instead


    VERBOSE=1 ASU_TERM=2271 ASU_CLASSES=12345,23456 NTFY_TOPIC=asu-seats-k39fq2 python3 watch_seats.py --loop 30
