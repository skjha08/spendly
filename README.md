# Spendly

A lightweight personal expense tracker built with Flask and SQLite.

**Live demo:** https://spendly-rho-fawn.vercel.app
Sign in with `demo@spendly.com` / `demo123`.

> The demo is shared and temporary: anyone can change its data, and changes can disappear at any time. Sign-up is turned off there. Don't enter real information.

## Features

- Register, sign in and sign out
- Add, edit and delete expenses, with a confirmation step before deleting
- Total spent, expense count and top category
- Spending broken down by category
- Date filter with quick ranges (this month, last month, this year, all time)

## Tech stack

- Python 3.10+ and Flask
- SQLite (no ORM)
- Jinja2 templates, plain CSS and vanilla JavaScript

## Run it locally

```bash
git clone https://github.com/skjha08/spendly.git
cd spendly
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open http://localhost:5001. The database is created on first run with the demo account and sample expenses.

`python app.py` runs Flask in debug mode, so use it for development only.

## Run the tests

```bash
pytest
```

## Project layout

```
app.py            Routes
database/db.py    SQLite helpers
templates/        Jinja2 pages
static/           CSS and JavaScript
tests/            pytest suite
```

## Deployment

The demo runs on Vercel. When the `VERCEL` environment variable is set, the app:

- stores the database in the temporary directory, so data does not persist
- turns sign-up off
- refuses to start unless `SECRET_KEY` is set

Real accounts need a host with persistent storage.

## Known limitations

- No CSRF tokens on forms yet
- The profile page lists only the 10 newest expenses in the selected range
