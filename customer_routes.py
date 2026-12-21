import os
from datetime import datetime
from functools import wraps

import boto3
from botocore.exceptions import ClientError
from flask import flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

CUSTOMERS_TABLE = os.getenv("CUSTOMERS_TABLE", "capturemomentsCustomers")
REGION = os.getenv("DYNAMODB_REGION", "ap-southeast-2")
_table = None


def table():
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb", region_name=REGION).Table(CUSTOMERS_TABLE)
    return _table


def customer_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("customer_email"):
            return redirect(url_for("customer_login"))
        return view(*args, **kwargs)
    return wrapped


def register_customer_routes(app, get_bookings):
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # set COOKIE_SECURE=true in .env only after HTTPS works
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "false").lower() == "true",
    )

    def start_session(email, name):
        session["customer_email"] = email
        session["customer_name"] = name

    @app.route("/register", methods=["GET", "POST"])
    def customer_register():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            if not name or "@" not in email or len(email) > 254:
                flash("Please enter your name and a valid email.", "error")
            elif len(password) < 8:
                flash("Password must be at least 8 characters.", "error")
            else:
                try:
                    table().put_item(
                        Item={
                            "email": email,
                            "name": name,
                            "password_hash": generate_password_hash(password),
                            "created_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
                        },
                        ConditionExpression="attribute_not_exists(email)",
                    )
                except ClientError as e:
                    if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                        flash("An account with that email already exists.", "error")
                    else:
                        app.logger.exception("Customer registration failed")
                        flash("Something went wrong. Please try again.", "error")
                else:
                    start_session(email, name)
                    return redirect(url_for("my_bookings"))
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def customer_login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            item = None
            try:
                item = table().get_item(Key={"email": email}).get("Item")
            except ClientError:
                app.logger.exception("Customer lookup failed")
            if item and check_password_hash(item["password_hash"], password):
                start_session(item["email"], item.get("name", ""))
                return redirect(url_for("my_bookings"))
            flash("Incorrect email or password.", "error")
        return render_template("login.html")

    @app.route("/logout")
    def customer_logout():
        session.pop("customer_email", None)
        session.pop("customer_name", None)
        return redirect(url_for("index"))

    @app.route("/my-bookings")
    @customer_required
    def my_bookings():
        email = session["customer_email"]
        mine = [b for b in get_bookings() if b.get("customer_email") == email]
        mine.sort(key=lambda b: b.get("created_at", ""), reverse=True)
        return render_template("my_bookings.html", bookings=mine)
