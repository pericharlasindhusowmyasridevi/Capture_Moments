import os
import uuid
import sqlite3
from datetime import date, datetime
from functools import wraps

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, flash, session, abort

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "change-this-secret-before-deployment")

# Demo photographers. Replace with DynamoDB-managed photographer records if required.
PHOTOGRAPHERS = [
    {"name": "Arjun Mehta", "category": "Wedding", "price": 8000},
    {"name": "Priya Nair", "category": "Portrait", "price": 3500},
    {"name": "Rahul Verma", "category": "Events", "price": 5000},
    {"name": "Neha Kapoor", "category": "Travel", "price": 4000},
    {"name": "Kiran Das", "category": "Portrait", "price": 3000},
    {"name": "Sana Thomas", "category": "Wedding", "price": 9000},
]

STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "sqlite").lower()
SQLITE_PATH = os.getenv("SQLITE_PATH", "capturemoments.db")
AWS_REGION = os.getenv("AWS_REGION", "ap-south-1")
DYNAMODB_TABLE = os.getenv("DYNAMODB_TABLE", "capturemomentsBookings")
DYNAMODB_REGION = os.getenv("DYNAMODB_REGION", "ap-southeast-2")
SNS_TOPIC_ARN = os.getenv("SNS_TOPIC_ARN", "")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "change-me-now")

_dynamodb_table = None
_sns = None


def get_dynamodb_table():
    global _dynamodb_table
    if _dynamodb_table is None:
        dynamodb = boto3.resource("dynamodb", region_name=DYNAMODB_REGION)
        _dynamodb_table = dynamodb.Table(DYNAMODB_TABLE)
    return _dynamodb_table


def get_sns():
    global _sns
    if _sns is None:
        _sns = boto3.client("sns", region_name=AWS_REGION)
    return _sns


def init_sqlite():
    with sqlite3.connect(SQLITE_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bookings (
                booking_id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                email TEXT NOT NULL,
                category TEXT NOT NULL,
                photographer TEXT NOT NULL,
                session_date TEXT NOT NULL,
                session_time TEXT NOT NULL,
                location TEXT,
                notes TEXT,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.commit()


def save_booking(booking):
    if STORAGE_BACKEND == "dynamodb":
        get_dynamodb_table().put_item(Item={**booking, "bookings_id": booking["booking_id"]})
    else:
        with sqlite3.connect(SQLITE_PATH) as conn:
            conn.execute("""
                INSERT INTO bookings
                (booking_id, customer_name, email, category, photographer,
                 session_date, session_time, location, notes, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                booking["booking_id"], booking["customer_name"], booking["email"],
                booking["category"], booking["photographer"], booking["session_date"],
                booking["session_time"], booking.get("location", ""), booking.get("notes", ""),
                booking["status"], booking["created_at"]
            ))
            conn.commit()


def booking_slot_taken(photographer, session_date, session_time):
    # Simple scan is suitable for a small student project. For production, add a GSI
    # on photographer + session_date, or use a dedicated slot-locking design.
    if STORAGE_BACKEND == "dynamodb":
        response = get_dynamodb_table().scan(
            FilterExpression="#p = :p AND session_date = :d AND session_time = :t AND #s <> :cancelled",
            ExpressionAttributeNames={"#p": "photographer", "#s": "status"},
            ExpressionAttributeValues={
                ":p": photographer, ":d": session_date, ":t": session_time,
                ":cancelled": "Cancelled"
            }
        )
        return bool(response.get("Items"))
    with sqlite3.connect(SQLITE_PATH) as conn:
        row = conn.execute("""
            SELECT 1 FROM bookings
            WHERE photographer = ? AND session_date = ? AND session_time = ?
              AND status != 'Cancelled' LIMIT 1
        """, (photographer, session_date, session_time)).fetchone()
        return row is not None


def get_bookings():
    if STORAGE_BACKEND == "dynamodb":
        items = []
        response = get_dynamodb_table().scan()
        items.extend(response.get("Items", []))
        while "LastEvaluatedKey" in response:
            response = get_dynamodb_table().scan(ExclusiveStartKey=response["LastEvaluatedKey"])
            items.extend(response.get("Items", []))
        return sorted(items, key=lambda x: x.get("created_at", ""), reverse=True)
    with sqlite3.connect(SQLITE_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM bookings ORDER BY created_at DESC").fetchall()
        return [dict(row) for row in rows]


def update_booking_status(booking_id, status):
    if STORAGE_BACKEND == "dynamodb":
        get_dynamodb_table().update_item(
            Key={"bookings_id": booking_id},
            UpdateExpression="SET #s = :status",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":status": status}
        )
    else:
        with sqlite3.connect(SQLITE_PATH) as conn:
            conn.execute("UPDATE bookings SET status = ? WHERE booking_id = ?", (status, booking_id))
            conn.commit()


def send_booking_notification(booking):
    if not SNS_TOPIC_ARN:
        app.logger.info("SNS_TOPIC_ARN is empty; skipping SNS notification.")
        return
    message = (
        "A new CaptureMoments booking request was received.\\n\\n"
        f"Booking ID: {booking['booking_id']}\\n"
        f"Customer: {booking['customer_name']}\\n"
        f"Email: {booking['email']}\\n"
        f"Photographer: {booking['photographer']}\\n"
        f"Category: {booking['category']}\\n"
        f"Date: {booking['session_date']}\\n"
        f"Time: {booking['session_time']}\\n"
        f"Location: {booking.get('location', '')}\\n"
    )
    get_sns().publish(
        TopicArn=SNS_TOPIC_ARN,
        Subject="New CaptureMoments booking request",
        Message=message
    )


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


from customer_routes import register_customer_routes
register_customer_routes(app, get_bookings)

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/photographers")
def photographers():
    return render_template("photographers.html")


@app.route("/booking")
def booking():
    return render_template("booking.html", photographers=PHOTOGRAPHERS)


@app.route("/book", methods=["POST"])
def create_booking():
    customer_name = request.form.get("customer_name", "").strip()
    email = request.form.get("email", "").strip()
    category = request.form.get("category", "").strip()
    photographer = request.form.get("photographer", "").strip()
    session_date = request.form.get("date", "").strip()
    session_time = request.form.get("time", "").strip()
    location = request.form.get("location", "").strip()
    notes = request.form.get("notes", "").strip()

    if not all([customer_name, email, category, photographer, session_date, session_time]):
        flash("Please complete all required fields.", "error")
        return redirect(url_for("booking"))

    try:
        parsed_date = date.fromisoformat(session_date)
    except ValueError:
        flash("Please choose a valid session date.", "error")
        return redirect(url_for("booking"))

    if parsed_date < date.today():
        flash("Please choose today or a future date.", "error")
        return redirect(url_for("booking"))

    valid_photographers = {p["name"] for p in PHOTOGRAPHERS}
    if photographer not in valid_photographers:
        flash("Please select a valid photographer.", "error")
        return redirect(url_for("booking"))

    try:
        if booking_slot_taken(photographer, session_date, session_time):
            flash("That photographer is already booked for this date and time. Please choose another slot.", "error")
            return redirect(url_for("booking"))

        booking_record = {
            "booking_id": str(uuid.uuid4()),
            "customer_name": customer_name,
            "email": email,
            "category": category,
            "photographer": photographer,
            "session_date": session_date,
            "session_time": session_time,
            "location": location,
            "notes": notes,
            "status": "Pending",
            "created_at": datetime.utcnow().isoformat(timespec="seconds") + "Z"
        }
        if session.get("customer_email"):
            booking_record["customer_email"] = session["customer_email"]
        save_booking(booking_record)

        try:
            send_booking_notification(booking_record)
        except Exception as exc:
            app.logger.exception("Notification failed: %s", exc)

        return redirect(
            url_for(
                "booking_success",
                booking_id=booking_record["booking_id"]
            )
        )
    except Exception as exc:
        app.logger.exception("Unable to create booking: %s", exc)
        flash("We couldn't save your booking right now. Please try again.", "error")
    return redirect(url_for("booking"))


@app.route("/booking-success/<booking_id>")
def booking_success(booking_id):
    bookings = get_bookings()

    booking = next(
        (item for item in bookings
         if item.get("booking_id") == booking_id),
        None
    )

    if booking is None:
        abort(404)

    return render_template(
        "booking.html",
        booking=booking,
        booking_submitted=True
    )
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        if request.form.get("password") == ADMIN_PASSWORD:
            session["is_admin"] = True
            return redirect(url_for("admin"))
        flash("Incorrect admin password.", "error")
    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/admin")
@admin_required
def admin():
    bookings = get_bookings()
    pending = sum(1 for item in bookings if item.get("status") == "Pending")
    return render_template("admin.html", bookings=bookings, total=len(bookings), pending=pending,
                           photographer_count=len(PHOTOGRAPHERS))


@app.route("/admin/booking/<booking_id>/status", methods=["POST"])
@admin_required
def change_booking_status(booking_id):
    status = request.form.get("status")
    if status not in {"Confirmed", "Cancelled"}:
        abort(400)
    try:
        update_booking_status(booking_id, status)
        flash(f"Booking marked as {status.lower()}.", "success")
    except Exception as exc:
        app.logger.exception("Could not update booking: %s", exc)
        flash("Could not update the booking status.", "error")
    return redirect(url_for("admin"))


@app.errorhandler(500)
def internal_error(error):
    return render_template("error.html"), 500


if STORAGE_BACKEND != "dynamodb":
    init_sqlite()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
