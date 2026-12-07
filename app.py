import os
import re
import sqlite3
from secrets import compare_digest, token_urlsafe
from contextlib import closing
from datetime import date, datetime, timezone
from functools import wraps
from urllib.parse import quote

from flask import Flask, render_template, request, redirect, url_for, abort, session
from werkzeug.security import check_password_hash

app = Flask(__name__)
# Without the environment variable, a random key is made at startup, so no key is ever stored in the code.
# Owners just log in again after the app restarts.
app.secret_key = os.environ.get("QUOTETRACK_SECRET_KEY") or token_urlsafe(32)
DATABASE = "quotetrack.db"
SERVICE_TYPES = ["Cleaning", "Handyman", "Maintenance", "Other"]
STATUSES = ["New", "Contacted", "Estimate Sent", "Won", "Lost"]
CLOSED_STATUSES = ["Won", "Lost"]
BUSINESS_NAME = os.environ.get("QUOTETRACK_BUSINESS_NAME", "QuoteTrack Services")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "owner_id" not in session:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def safe_next(target):
    # Only allow redirects to pages on this site
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("dashboard")


def validate_request(form):
    errors = []
    name = form.get("name", "").strip()
    email = form.get("email", "").strip()
    service_type = form.get("service_type", "")
    description = form.get("description", "").strip()

    if not name:
        errors.append("Name is required.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        errors.append("A valid email is required.")
    if service_type not in SERVICE_TYPES:
        errors.append("Please choose a service type.")
    if len(description) < 10:
        errors.append("Please describe the job in at least 10 characters.")
    return errors


def today():
    # Wrapped in a function so tests can set a fixed date
    return date.today()


def valid_follow_up_date(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


@app.route("/")
def home():
    return redirect(url_for("request_form"))


@app.route("/request", methods=["GET", "POST"])
def request_form():
    if request.method == "GET":
        return render_template("request_form.html", services=SERVICE_TYPES, errors=[], form={})

    errors = validate_request(request.form)
    if errors:
        return render_template("request_form.html", services=SERVICE_TYPES, errors=errors, form=request.form), 400

    name = request.form["name"].strip()
    email = request.form["email"].strip().lower()
    phone = request.form.get("phone", "").strip()

    conn = get_db()
    customer = conn.execute("SELECT id FROM customers WHERE email = ?", (email,)).fetchone()
    if customer:
        customer_id = customer["id"]
    else:
        cursor = conn.execute(
            "INSERT INTO customers (name, email, phone) VALUES (?, ?, ?)",
            (name, email, phone),
        )
        customer_id = cursor.lastrowid

    conn.execute(
        "INSERT INTO requests (customer_id, service_type, description) VALUES (?, ?, ?)",
        (customer_id, request.form["service_type"], request.form["description"].strip()),
    )
    conn.commit()
    conn.close()

    return redirect(url_for("confirmation"))


@app.route("/confirmation")
def confirmation():
    return render_template("confirmation.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "owner_id" in session:
        return redirect(url_for("dashboard"))

    next_page = request.values.get("next", "")
    if request.method == "GET":
        return render_template("login.html", error=None, username="", next_page=next_page)

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    with closing(get_db()) as conn:
        owner = conn.execute(
            "SELECT id, password_hash FROM owners WHERE username = ?", (username,)
        ).fetchone()

    if owner is None or not check_password_hash(owner["password_hash"], password):
        error = "Invalid username or password."
        return render_template("login.html", error=error, username=username, next_page=next_page), 401

    session.clear()
    session["owner_id"] = owner["id"]
    session["username"] = username
    return redirect(safe_next(next_page))


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "")

    query = """
        SELECT requests.id, requests.service_type, requests.status, requests.created_at,
               requests.follow_up_date, customers.name, customers.email
        FROM requests
        JOIN customers ON customers.id = requests.customer_id
        WHERE 1 = 1
    """
    params = []
    if search:
        query += " AND (customers.name LIKE ? OR customers.email LIKE ?)"
        params += [f"%{search}%", f"%{search}%"]
    if status in STATUSES:
        query += " AND requests.status = ?"
        params.append(status)
    query += " ORDER BY requests.created_at DESC"

    today_str = today().isoformat()
    with closing(get_db()) as conn:
        rows = conn.execute(query, params).fetchall()
        # Open requests whose follow-up date is today or already passed
        due = conn.execute(
            """
            SELECT requests.id, requests.service_type, requests.status, requests.follow_up_date,
                   customers.name, customers.email, customers.phone
            FROM requests
            JOIN customers ON customers.id = requests.customer_id
            WHERE requests.follow_up_date IS NOT NULL
              AND requests.follow_up_date <= ?
              AND requests.status NOT IN (?, ?)
            ORDER BY requests.follow_up_date ASC, requests.id ASC
            """,
            (today_str, *CLOSED_STATUSES),
        ).fetchall()

    return render_template(
        "dashboard.html",
        rows=rows,
        due=due,
        today=today_str,
        statuses=STATUSES,
        search=search,
        status=status,
    )


def estimate_csrf_token():
    if "estimate_csrf" not in session:
        session["estimate_csrf"] = token_urlsafe(32)
    return session["estimate_csrf"]


def estimate_amount_in_cents(value):
    # Work in integer cents rather than rounding binary floating-point values.
    if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", value):
        raise ValueError
    dollars, _, cents = value.partition(".")
    amount = int(dollars) * 100 + int(cents.ljust(2, "0"))
    if amount <= 0:
        raise ValueError
    return amount


@app.template_filter("money")
def money(cents):
    return f"${cents // 100:,}.{cents % 100:02d}"


def cents_to_input(cents):
    return f"{cents // 100}.{cents % 100:02d}"


def parse_estimate_items(form):
    """Turn the item, quantity, and price columns into a list of line items."""
    names = form.getlist("item")
    quantities = form.getlist("quantity")
    prices = form.getlist("unit_price")
    items, errors, typed_rows = [], [], []

    for number, (name, quantity, price) in enumerate(zip(names, quantities, prices), start=1):
        name, quantity, price = name.strip(), quantity.strip(), price.strip()
        typed_rows.append({"item": name, "quantity": quantity, "unit_price": price})
        if not (name or quantity or price):
            continue  # Blank rows are ignored
        if not name:
            errors.append(f"Row {number}: enter an item name.")
        elif len(name) > 100:
            errors.append(f"Row {number}: keep the item name under 100 characters.")
        if not re.fullmatch(r"[0-9]{1,4}", quantity) or int(quantity) == 0:
            errors.append(f"Row {number}: quantity must be a whole number from 1 to 9999.")
        try:
            price_cents = estimate_amount_in_cents(price)
        except ValueError:
            errors.append(f"Row {number}: enter a positive price with up to two decimal places.")
            price_cents = None
        if name and len(name) <= 100 and quantity.isdigit() and int(quantity) > 0 and price_cents:
            items.append({
                "item": name,
                "quantity": int(quantity),
                "unit_price_cents": price_cents,
                "line_total_cents": int(quantity) * price_cents,
            })

    if not errors and not items:
        errors.append("Add at least one item with a quantity and price.")
    total = sum(i["line_total_cents"] for i in items)
    if not errors and total > 999999999:
        errors.append("The estimate total is too large.")
    return items, total, errors, typed_rows


@app.post("/requests/<int:request_id>/estimate")
@login_required
def save_estimate(request_id):
    expected = session.get("estimate_csrf")
    submitted = request.form.get("csrf_token", "")
    if not expected or not compare_digest(expected.encode("ascii"), submitted.encode("utf-8")):
        abort(400)

    with closing(get_db()) as conn:
        row = conn.execute("SELECT id FROM requests WHERE id = ?", (request_id,)).fetchone()
        if row is None:
            abort(404)
        items, total, errors, typed_rows = parse_estimate_items(request.form)
        if errors:
            return render_request_detail(request_id, estimate_errors=errors, typed_rows=typed_rows)
        with conn:
            conn.execute(
                """
                INSERT INTO estimates (request_id, amount_cents) VALUES (?, ?)
                ON CONFLICT(request_id) DO UPDATE SET
                    amount_cents = excluded.amount_cents, updated_at = CURRENT_TIMESTAMP
                """,
                (request_id, total),
            )
            # Saving replaces the whole list, so removed rows disappear
            conn.execute("DELETE FROM estimate_items WHERE request_id = ?", (request_id,))
            conn.executemany(
                """
                INSERT INTO estimate_items (request_id, position, item, quantity, unit_price_cents)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (request_id, position, i["item"], i["quantity"], i["unit_price_cents"])
                    for position, i in enumerate(items, start=1)
                ],
            )
            # Move early-stage requests forward, but never undo Won or Lost
            conn.execute(
                "UPDATE requests SET status = 'Estimate Sent' WHERE id = ? AND status IN ('New', 'Contacted')",
                (request_id,),
            )
    return redirect(url_for("request_detail", request_id=request_id, estimate_saved=1))


@app.route("/requests/<int:request_id>", methods=["GET", "POST"])
@login_required
def request_detail(request_id):
    error = None
    with closing(get_db()) as conn:
        if request.method == "POST":
            new_status = request.form.get("status", "")
            notes = request.form.get("notes", "").strip()
            follow_up_date = request.form.get("follow_up_date")
            if new_status not in STATUSES:
                abort(400)
            if follow_up_date and not valid_follow_up_date(follow_up_date):
                error = "Enter a valid follow-up date in YYYY-MM-DD format."
            else:
                with conn:
                    # Older forms omit the date. An empty date field clears it.
                    updated = conn.execute(
                        """
                        UPDATE requests
                        SET status = :status, notes = :notes,
                            follow_up_date = CASE
                                WHEN :follow_up_date IS NULL THEN follow_up_date
                                ELSE NULLIF(:follow_up_date, '')
                            END
                        WHERE id = :request_id
                        """,
                        {
                            "status": new_status,
                            "notes": notes,
                            "follow_up_date": follow_up_date,
                            "request_id": request_id,
                        },
                    )
                    if updated.rowcount == 0:
                        abort(404)
                return redirect(url_for("request_detail", request_id=request_id, saved=1))

    return render_request_detail(request_id, error=error)


def render_request_detail(request_id, error=None, estimate_errors=None, typed_rows=None):
    with closing(get_db()) as conn:
        row = conn.execute(
            """
            SELECT requests.*, customers.name, customers.email, customers.phone,
                   estimates.amount_cents AS estimate_cents
            FROM requests
            JOIN customers ON customers.id = requests.customer_id
            LEFT JOIN estimates ON estimates.request_id = requests.id
            WHERE requests.id = ?
            """,
            (request_id,),
        ).fetchone()
        if row is None:
            abort(404)
        items = conn.execute(
            """
            SELECT item, quantity, unit_price_cents, quantity * unit_price_cents AS line_total_cents
            FROM estimate_items
            WHERE request_id = ?
            ORDER BY position
            """,
            (request_id,),
        ).fetchall()

    if typed_rows is None:
        typed_rows = [
            {"item": i["item"], "quantity": str(i["quantity"]), "unit_price": cents_to_input(i["unit_price_cents"])}
            for i in items
        ]
    # Always leave a few empty rows for new items
    blank_rows = max(5 - len(typed_rows), 2)
    form_rows = typed_rows + [{"item": "", "quantity": "", "unit_price": ""}] * blank_rows

    return render_template(
        "request_detail.html",
        r=row,
        statuses=STATUSES,
        form=request.form if not estimate_errors else {},
        error=error,
        saved=request.method == "GET" and request.args.get("saved"),
        items=items,
        estimate_total=row["estimate_cents"],
        form_rows=form_rows,
        estimate_csrf=estimate_csrf_token(),
        estimate_errors=estimate_errors or [],
        estimate_saved=request.method == "GET" and request.args.get("estimate_saved"),
    ), 400 if error or estimate_errors else 200


def load_estimate(request_id):
    """Return the request row and its line items, or abort if there is no estimate."""
    with closing(get_db()) as conn:
        row = conn.execute(
            """
            SELECT requests.id, requests.service_type, requests.description,
                   customers.name, customers.email, customers.phone,
                   estimates.amount_cents AS total_cents, estimates.updated_at
            FROM requests
            JOIN customers ON customers.id = requests.customer_id
            LEFT JOIN estimates ON estimates.request_id = requests.id
            WHERE requests.id = ?
            """,
            (request_id,),
        ).fetchone()
        if row is None or row["total_cents"] is None:
            abort(404)
        items = conn.execute(
            """
            SELECT item, quantity, unit_price_cents, quantity * unit_price_cents AS line_total_cents
            FROM estimate_items
            WHERE request_id = ?
            ORDER BY position
            """,
            (request_id,),
        ).fetchall()
    return row, items


def local_date(utc_timestamp):
    # SQLite stores CURRENT_TIMESTAMP in UTC, so convert it to this computer's time zone
    moment = datetime.fromisoformat(utc_timestamp).replace(tzinfo=timezone.utc)
    return moment.astimezone().date().isoformat()


def gmail_compose_link(row, items):
    """Build a link that opens a Gmail draft with the estimate filled in."""
    lines = [f"Hi {row['name']},", "", f"Here is your estimate for {row['service_type'].lower()} work:", ""]
    for i in items:
        lines.append(f"- {i['item']}: {i['quantity']} x {money(i['unit_price_cents'])} = {money(i['line_total_cents'])}")
    if items:
        lines.append("")
    lines += [f"Total: {money(row['total_cents'])}", "", "Reply to this email if you have any questions.", "", BUSINESS_NAME]
    subject = f"Your estimate from {BUSINESS_NAME} (#{row['id']})"
    to, subject, body = quote(row["email"]), quote(subject), quote(chr(10).join(lines))
    # Opens Gmail's compose page in any browser. The owner reviews the draft and clicks Send.
    return f"https://mail.google.com/mail/?view=cm&fs=1&to={to}&su={subject}&body={body}"


@app.route("/requests/<int:request_id>/estimate/print")
@login_required
def print_estimate(request_id):
    row, items = load_estimate(request_id)
    return render_template(
        "estimate_print.html",
        r=row,
        items=items,
        business_name=BUSINESS_NAME,
        issued=local_date(row["updated_at"]),
        gmail_link=gmail_compose_link(row, items),
    )


if __name__ == "__main__":
    app.run(debug=True)
