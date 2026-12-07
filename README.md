# QuoteTrack

QuoteTrack is a web app for small service businesses. Customers submit service requests through an online form. The business owner logs in to track each request, set follow-up dates, build itemized estimates, and print or email them.

Built with Python, Flask, SQLite, and HTML/CSS for CIS 375 (Software Engineering 1) by Abbas Ankouni and Qasim Shah.

## Features

1. Owner login: only the business owner can see customer data. Passwords are stored as hashes.
2. Customer inquiry form: customers enter their name, email, phone (optional), service, and job description.
3. Customer management: the dashboard lists every request with search and status filters. The owner can update status and notes for each request.
4. Estimate creator: the owner enters line items (item, quantity, price), and the app calculates the totals.
5. Follow-up: the owner sets follow-up dates, and the dashboard highlights requests that are due today or overdue.
6. Print/send: a clean estimate page the owner can print or save as a PDF, or open as a pre-filled Gmail draft.

## Setup (first time)

Run these commands in a terminal (PowerShell on Windows, Terminal on Mac).

1. Download the code

```
git clone https://github.com/aankouni12/QuoteTrack.git
cd QuoteTrack
```

2. Create and activate a virtual environment

Windows:
```
python -m venv venv
venv\Scripts\activate
```

Mac/Linux:
```
python3 -m venv venv
source venv/bin/activate
```

You should see `(venv)` at the start of your terminal line. On Windows, if PowerShell says running scripts is disabled, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, answer `Y`, and try activating again.

3. Install the dependencies

```
pip install -r requirements.txt
```

4. Create the database

```
python init_db.py
```

This creates `quotetrack.db` with empty tables. Only run this once. Running it again deletes all data.

5. Create the owner account

```
python create_owner.py
```

Enter a username and a password of at least 8 characters. The password stays hidden while you type, which is normal.

There is no sign-up page on purpose. The owner can see every customer's information, so owner accounts are created only from the terminal by someone with access to the app's files. Running `create_owner.py` again with the same username resets that owner's password.

## Running the app

With the virtual environment active:

```
python app.py
```

Then open http://127.0.0.1:5000 in your browser. Leave the terminal open while you use the app. Press `Ctrl+C` in the terminal to stop it.

| Page | Address |
|---|---|
| Customer request form | http://127.0.0.1:5000/request |
| Owner login | http://127.0.0.1:5000/login |
| Owner dashboard | http://127.0.0.1:5000/dashboard |

The customer form also has a "Business owner? Log in" link at the bottom.

Next time, you only need to `cd` into the folder, activate the virtual environment (step 2's second command), and run `python app.py`.

## Trying it out

1. Go to http://127.0.0.1:5000 and submit a request as a customer.
2. Click Log in at the bottom of the form and sign in with the owner account.
3. On the dashboard, click View on the request.
4. Change the status, add notes, or pick a follow-up date, then click Save Changes. A follow-up date of today or earlier makes the request appear in the yellow "Due for follow-up" section.
5. Under Create estimate, enter line items (for example "Labor", 3, 40.00) and click Save Estimate. The total is calculated automatically, and a New or Contacted request moves to Estimate Sent.
6. Click View & print estimate:
   - Print or save as PDF opens the browser's print window. Choose "Save as PDF" as the printer for a PDF.
   - Email with Gmail opens a Gmail draft addressed to the customer with the estimate filled in. You need to be signed in to Gmail in that browser. Review the draft and click Send in Gmail.

## Running the tests

With the virtual environment active, from the project folder:

```
python -m unittest
```

Each test uses its own temporary database, so the tests never touch your real data. All tests should pass with `OK` at the end.

## Updating an existing install

If you already have a `quotetrack.db` from before estimates were added, don't run `init_db.py`, because that would delete your data. Instead, pull the latest code and run:

```
git pull
pip install -r requirements.txt
python migrate_estimates.py
```

This adds the estimate tables and keeps your existing requests.

## Troubleshooting

| Problem | Fix |
|---|---|
| `python` is not recognized | Reinstall Python with "Add Python to PATH" checked, or try `py` (Windows) or `python3` (Mac) instead. |
| `No module named flask` | Activate the virtual environment and run `pip install -r requirements.txt`. |
| `no such table` error | You skipped `python init_db.py`. Run it, then `python create_owner.py`. |
| "Invalid username or password" | Run `python create_owner.py` again to reset the password. |
| Port 5000 is already in use | Stop the other program or close the old terminal running the app, then start it again. |
| Email with Gmail opens the wrong account | Gmail uses whichever account is signed in to that browser. Switch accounts in Gmail first. |

## Project structure

```
app.py                  Flask app: routes, validation, login, estimates
schema.sql              Database tables
init_db.py              Creates a fresh database (deletes existing data)
create_owner.py         Creates or resets an owner account
migrate_estimates.py    Adds estimate tables to an older database
requirements.txt        Python packages
templates/              HTML pages
static/style.css        Styles
tests/                  Automated tests (python -m unittest)
```

## Notes and limitations

- The app runs locally on one computer. It is not hosted online.
- Email is not sent by the app. It opens a Gmail draft so the owner can review the estimate before sending it.
- There is one business per installation. Every owner account can see all requests.
