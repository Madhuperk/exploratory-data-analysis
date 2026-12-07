import os
import re
from contextlib import contextmanager
from decimal import Decimal
from flask_cors import CORS

import psycopg2
import psycopg2.extras
from flask import Flask, jsonify, request, send_from_directory
from psycopg2 import errors as pg_errors
from werkzeug.security import generate_password_hash

app = Flask(__name__, static_folder="static")
CORS(app)

# Local connection settings (environment variables still override these).
DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "port": os.environ.get("DB_PORT", "5432"),
    "dbname": os.environ.get("DB_NAME", "postgres"),   # change if your tables are in another database
    "user": os.environ.get("DB_USER", "madhu"),
    "password": os.environ.get("DB_PASSWORD", "madhuperk"),
}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")

# Product catalog. Prices live on the server so the browser can't change them.
PRODUCTS = [
    {"id": 1, "name": "Pen",                        "price": Decimal("10.00")},
    {"id": 2, "name": "Book",                       "price": Decimal("250.00")},
    {"id": 3, "name": "Notebook",                   "price": Decimal("60.00")},
    {"id": 4, "name": "Paper (A4 ream)",            "price": Decimal("120.00")},
    {"id": 5, "name": "Mechanical Keyboard",        "price": Decimal("89.99")},
    {"id": 6, "name": "Wireless Mouse",             "price": Decimal("24.50")},
    {"id": 7, "name": "USB-C Hub",                  "price": Decimal("39.00")},
    {"id": 8, "name": "Noise-Cancelling Headphones", "price": Decimal("149.00")},
    {"id": 9, "name": "Desk Lamp",                  "price": Decimal("32.75")},
    {"id": 10, "name": "Laptop Stand",               "price": Decimal("45.00")},
    {"id": 11, "name": "HD Webcam",                  "price": Decimal("59.99")},
    {"id": 12, "name": "Portable SSD 1TB",           "price": Decimal("109.00")},
    {"id": 13, "name": "Notebook Pack (3)",          "price": Decimal("12.40")},
    {"id": 14, "name": "Ceramic Coffee Mug",         "price": Decimal("9.99")},
    {"id": 15, "name": "Steel Water Bottle",         "price": Decimal("18.00")},
    {"id": 16, "name": "Everyday Backpack",          "price": Decimal("64.50")},
    {"id": 17, "name": "Yoga Mat",                   "price": Decimal("27.00")},
    {"id": 18, "name": "Bluetooth Speaker",          "price": Decimal("49.90")},
    {"id": 19, "name": "Scented Candle Set",         "price": Decimal("21.25")},
    {"id": 20, "name": "Running Shoes",              "price": Decimal("79.00")},
    {"id": 21, "name": "Houseplant (Monstera)",      "price": Decimal("34.50")},
    {"id": 22, "name": "Board Game Night Bundle",    "price": Decimal("42.00")},
    {"id": 23, "name": "Organic Tea Sampler",        "price": Decimal("15.75")},
    {"id": 24, "name": "Smart Watch",                "price": Decimal("129.99")},
]
PRODUCTS_BY_ID = {p["id"]: p for p in PRODUCTS}


@contextmanager
def db_cursor():
    """Yield a dict cursor; commit on success, roll back on error, always close."""
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def error(message, status=400):
    return jsonify({"error": message}), status


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.post("/api/register")
def register():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    if not USERNAME_RE.match(username):
        return error("Username must be 3-50 characters: letters, numbers, _ . -")
    if len(email) > 255 or not EMAIL_RE.match(email):
        return error("Please enter a valid email address.")
    if not 8 <= len(password) <= 128:
        return error("Password must be 8-128 characters.")

    password_hash = generate_password_hash(password)  # salted hash, never plain text

    try:
        with db_cursor() as cur:
            cur.execute(
                "INSERT INTO login_data (username, email, password_hash) "
                "VALUES (%s, %s, %s) RETURNING id",
                (username, email, password_hash),
            )
            user_id = cur.fetchone()["id"]
    except pg_errors.UniqueViolation:
        return error("That username or email is already registered.", 409)
    except psycopg2.Error:
        app.logger.exception("Database error in /api/register")
        return error("Database error.", 500)

    return jsonify({"message": "User registered.", "id": user_id}), 201


@app.get("/api/users")
def list_users():
    try:
        with db_cursor() as cur:
            cur.execute("SELECT id, username FROM login_data ORDER BY username")
            return jsonify(cur.fetchall())
    except psycopg2.Error:
        app.logger.exception("Database error in /api/users")
        return error("Database error.", 500)


@app.get("/api/products")
def list_products():
    return jsonify([{"id": p["id"], "name": p["name"], "price": str(p["price"])}
                    for p in PRODUCTS])


@app.post("/api/sales")
def record_sale():
    data = request.get_json(silent=True) or {}

    try:
        user_id = int(data.get("user_id"))
        product_id = int(data.get("product_id"))
        quantity = int(data.get("quantity"))
    except (TypeError, ValueError):
        return error("User, product and quantity must be valid.")

    product = PRODUCTS_BY_ID.get(product_id)
    if product is None:
        return error("Please choose a valid product.")
    if not 1 <= quantity <= 1_000_000:
        return error("Quantity must be between 1 and 1,000,000.")

    # Name and price come from the server catalog; the total is calculated here.
    product_name = product["name"]
    unit_price = product["price"]
    total_amount = unit_price * quantity

    try:
        with db_cursor() as cur:
            cur.execute(
                "INSERT INTO sales_data "
                "(user_id, product_name, quantity, unit_price, total_amount) "
                "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (user_id, product_name, quantity, unit_price, total_amount),
            )
            sale_id = cur.fetchone()["id"]
    except pg_errors.ForeignKeyViolation:
        return error("Selected user does not exist.")
    except psycopg2.Error:
        app.logger.exception("Database error in /api/sales")
        return error("Database error.", 500)

    return jsonify({"message": "Sale recorded.", "id": sale_id,
                    "total_amount": str(total_amount)}), 201


@app.get("/api/sales")
def list_sales():
    try:
        with db_cursor() as cur:
            cur.execute(
                "SELECT s.id, l.username, s.product_name, s.quantity, "
                "s.unit_price, s.total_amount, "
                "to_char(s.created_at, 'YYYY-MM-DD HH24:MI') AS created_at "
                "FROM sales_data s JOIN login_data l ON l.id = s.user_id "
                "ORDER BY s.id DESC LIMIT 20"
            )
            return jsonify(cur.fetchall())
    except psycopg2.Error:
        app.logger.exception("Database error in /api/sales")
        return error("Database error.", 500)


if __name__ == "__main__":
    # Quick connection check so problems show up in this terminal at startup.
    try:
        psycopg2.connect(**DB_CONFIG).close()
        print("Connected to PostgreSQL OK")
    except psycopg2.Error as exc:
        print("Could not connect to PostgreSQL:", str(exc).strip())
    # Bound to localhost only, so it is not exposed to your network.
    app.run(host="127.0.0.1", port=5000, debug=False)