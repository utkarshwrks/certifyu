# Certificate Distributor:

A web application for issuing event certificates. Enter the event and the recipients (typed, or an
Excel/CSV sheet), review every certificate, and send each person their own PDF by email.

Built for The Literature Club, GGITS; every name, line of wording and email can be changed in Settings.

## Features

- Four certificate types: **Participation**, **Achievement** (with position), **Finalist** (an achievement certificate with its own design) and **Appreciation**
- Standard designs included, or upload your own background (PNG/JPG/PDF) and place the fields by dragging
- Sender Gmail account, signatures, email subject and message are all edited in the browser
- A permanent register of issued certificates: nobody is emailed the same certificate twice
- Address checks (typos such as `gmial.com`), test email to yourself, pause/resume, undelivered-mail check
- Daily sending limit, sign-in password, CSRF protection, strict content security policy

## Run locally

```bash
./run.sh            # creates .venv, installs requirements, starts http://127.0.0.1:8000
```

Then open **Settings → Sender account** and enter the Gmail address and its
[App Password](https://myaccount.google.com/apppasswords) (2-Step Verification must be on).
The same values can instead be placed in `.env` (`EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD`); see `.env.example`.

`demo/demo_certificates.xlsx` is a sample sheet with a few deliberate mistakes to try the review screen.

### Sheet columns

| Column | Required | Notes |
| --- | --- | --- |
| Name | yes | printed on the certificate |
| Email | yes | |
| Rank | no | `1`, `2`, `3`, `Winner` … makes the row an Achievement certificate; `Finalist` makes it a Finalist certificate |
| Level | no | Participation / Achievement / Finalist / Appreciation, overrides the choice on the form |
| Reason | no | for Appreciation, e.g. `anchoring the event` |
| Competition, Date | no | override the event entered on the form |

### Signatures

Upload them in **Settings → Signatures** (kept in the database), or place `training_head.png` and
`principal.png` in `core/signatures/`. Signature images are deliberately not part of this repository.

## Deploy on Vercel

1. Import this repository in Vercel. No build settings are needed; `app.py` is the entry point.
2. Add a Postgres database (Storage → **Neon**) so that `DATABASE_URL` is set for the project.
3. Add the environment variable `APP_ACCESS_PASSWORD` (the sign-in password). Optional: `SECRET_KEY`,
   `EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD`.
4. Deploy, sign in, then set the sender account and signatures in Settings.

Until steps 2 and 3 are done the site shows a setup page instead of the app.

Differences on Vercel: sending is driven by the open browser tab in short batches (keep the page open
until it completes; if it is closed, press Send again and it continues), uploads are limited to 4 MB,
and generated PDFs are not kept on the server (each can be re-created from the review page).

## Deploy elsewhere

```bash
docker build -t certificate-distributor .
docker run -p 8000:8000 -v certdata:/data --env-file .env certificate-distributor
```

Set `APP_ACCESS_PASSWORD` whenever the app is reachable by others, and `SECURE_COOKIES=1` behind HTTPS.

## Structure

```
app.py, run.py     entry points (WSGI / local server)
distributor/       application: routes, jobs, mail, rendering, storage (SQLite or Postgres)
core/              certificate drawing code and logos
templates/         HTML pages
public/static/     CSS and JavaScript (no external libraries)
demo/              sample sheet and sample template background
```
