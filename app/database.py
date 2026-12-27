"""SQLite database schema, connection management, and official dataset importer."""
import json
import sqlite3
from pathlib import Path
from typing import Optional

from app.config import DATA_DIR, DB_PATH

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT 'Bengaluru',
    diet TEXT NOT NULL DEFAULT 'nonveg',
    allergens TEXT NOT NULL DEFAULT '[]',
    address TEXT NOT NULL DEFAULT 'MG Road, Central',
    lat REAL,
    lng REAL,
    budget INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS restaurants (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    cuisine TEXT NOT NULL,
    description TEXT NOT NULL,
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    rating REAL NOT NULL,
    open_hours TEXT NOT NULL,
    is_open INTEGER NOT NULL,
    price_band INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_restaurants_city ON restaurants(city);
CREATE INDEX IF NOT EXISTS idx_restaurants_cuisine ON restaurants(cuisine);
CREATE INDEX IF NOT EXISTS idx_restaurants_open ON restaurants(is_open);

CREATE TABLE IF NOT EXISTS dishes (
    id TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    veg_type TEXT NOT NULL,
    jain_friendly INTEGER NOT NULL,
    spice_level INTEGER NOT NULL,
    allergens TEXT NOT NULL DEFAULT '[]',
    price INTEGER NOT NULL,
    prep_minutes INTEGER NOT NULL,
    rating REAL NOT NULL,
    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_dishes_restaurant ON dishes(restaurant_id);
CREATE INDEX IF NOT EXISTS idx_dishes_veg_type ON dishes(veg_type);
CREATE INDEX IF NOT EXISTS idx_dishes_price ON dishes(price);

CREATE TABLE IF NOT EXISTS cart_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL,
    dish_id TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    updated_at TEXT NOT NULL,
    UNIQUE(user_id, dish_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id),
    FOREIGN KEY (dish_id) REFERENCES dishes(id)
);

CREATE INDEX IF NOT EXISTS idx_cart_user ON cart_items(user_id);

CREATE TABLE IF NOT EXISTS order_confirmations (
    confirmation_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL,
    cart_snapshot TEXT NOT NULL,
    subtotal INTEGER NOT NULL,
    delivery_fee INTEGER NOT NULL,
    tax INTEGER NOT NULL,
    total INTEGER NOT NULL,
    eta_minutes INTEGER NOT NULL,
    delivery_address TEXT NOT NULL,
    requires_high_value_confirm INTEGER NOT NULL DEFAULT 0,
    expires_at REAL NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_confirmations_user ON order_confirmations(user_id);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL,
    restaurant_name TEXT NOT NULL,
    items_json TEXT NOT NULL,
    subtotal INTEGER NOT NULL,
    delivery_fee INTEGER NOT NULL,
    tax INTEGER NOT NULL,
    total INTEGER NOT NULL,
    eta_minutes INTEGER NOT NULL,
    delivery_address TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PLACED',
    confirmation_id TEXT NOT NULL,
    created_ts REAL NOT NULL,
    created_at TEXT NOT NULL,
    cancelled_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);

CREATE TABLE IF NOT EXISTS chat_sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    state_json TEXT NOT NULL DEFAULT '{}',
    history_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_chat_user ON chat_sessions(user_id);
"""


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Optional[Path] = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


def import_dataset(data_dir: Optional[Path] = None, db_path: Optional[Path] = None, force: bool = False) -> dict:
    """Import official 120 restaurants and 3,000 dishes preserving exact IDs."""
    src_dir = data_dir or DATA_DIR
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        r_count = conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0]
        d_count = conn.execute("SELECT COUNT(*) FROM dishes").fetchone()[0]
        if r_count == 120 and d_count == 3000 and not force:
            return {"restaurants": r_count, "dishes": d_count, "status": "already_seeded"}

        restaurants_file = src_dir / "restaurants.json"
        dishes_file = src_dir / "dishes.json"
        if not restaurants_file.exists() or not dishes_file.exists():
            raise FileNotFoundError(f"Official dataset files not found in {src_dir}")

        with open(restaurants_file, "r", encoding="utf-8") as f:
            restaurants = json.load(f)
        with open(dishes_file, "r", encoding="utf-8") as f:
            dishes = json.load(f)

        with conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO restaurants
                (id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r["id"],
                        r["name"],
                        r["city"],
                        r["cuisine"],
                        r["description"],
                        float(r["lat"]),
                        float(r["lng"]),
                        float(r["rating"]),
                        r["open_hours"],
                        1 if r["is_open"] else 0,
                        int(r["price_band"]),
                    )
                    for r in restaurants
                ],
            )
            conn.executemany(
                """
                INSERT OR REPLACE INTO dishes
                (id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens, price, prep_minutes, rating)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        d["id"],
                        d["restaurant_id"],
                        d["name"],
                        d["veg_type"],
                        1 if d["jain_friendly"] else 0,
                        int(d["spice_level"]),
                        json.dumps(d.get("allergens", [])),
                        int(d["price"]),
                        int(d["prep_minutes"]),
                        float(d["rating"]),
                    )
                    for d in dishes
                ],
            )

        return {"restaurants": len(restaurants), "dishes": len(dishes), "status": "imported"}
    finally:
        conn.close()
