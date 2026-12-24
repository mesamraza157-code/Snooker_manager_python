import csv
import glob
import html
import json
import math
import os
import sqlite3
import sys
import threading
from datetime import date, datetime, timedelta
from typing import Callable, List, Optional

try:
    from PyQt5.QtCore import QObject, QThread, Qt, QTimer, pyqtSignal
    from PyQt5.QtGui import QBrush, QColor, QFont
    from PyQt5.QtWidgets import (
        QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
        QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
        QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QMainWindow,
        QMessageBox, QPushButton, QRadioButton, QSpinBox, QTabWidget, QTextEdit,
        QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
    )
except ImportError:
    print("PyQt5 is not installed.\nrun this comand in terminal first: pip install PyQt5")
    sys.exit(1)

APP_NAME = "Snooker Manager made by Mesam Raza"
CURRENCY = "Rs"

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "snooker_data.db")
BACKUP_DIR = os.path.join(BASE_DIR, "backups")
DEFAULT_MODEL = "gemini-3.5-flash-lite"
# AI model + API key yahan save hoti hain (database mein nahi, taake backup files mein key na jaye)
AI_CONFIG_PATH = os.path.join(BASE_DIR, "ai_settings.json")
AI_MODEL_PRESETS = [DEFAULT_MODEL, "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro"]

# (points, naam, background, text colour) - snooker ki balls
BALLS = [
    (1, "Red", "#d32f2f", "white"),
    (2, "Yellow", "#fdd835", "black"),
    (3, "Green", "#2e7d32", "white"),
    (4, "Brown", "#6d4c41", "white"),
    (5, "Blue", "#1565c0", "white"),
    (6, "Pink", "#f06292", "black"),
    (7, "Black", "#212121", "white"),
]

DEFAULT_SETTINGS = {"club_name": "Snooker Club", "century_target": "100", "century_hourly_rate": "400"}
DEFAULT_GAME_TYPES = [("Snooker Frame", 200), ("Pool Frame", 150)]  # Settings se badal lena

RED = "#b71c1c"
GREEN = "#2e7d32"
GREY = "#555555"


# --------------------------------------------------------------------------------------
# Chhote helper functions
# --------------------------------------------------------------------------------------
def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def fmt_num(x, grouping=False):
    """1200.0 -> '1200' (ya '1,200'), 33.333 -> '33.33'"""
    x = float(x)
    if abs(x - round(x)) < 0.005:
        return f"{int(round(x)):,}" if grouping else str(int(round(x)))
    return f"{x:,.2f}" if grouping else f"{x:.2f}"


def money(x):
    return f"{CURRENCY} {fmt_num(x, True)}"


def fmt_dt(s):
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").strftime("%d-%m-%Y %I:%M %p")
    except (TypeError, ValueError):
        return s or ""


def clean_name(name):
    return " ".join(str(name).split())


def time_charge(started_at, hourly_rate, end=None):
    """Charge = time taken (rate per hour), as close as possible."""
    try:
        start = datetime.strptime(started_at, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return 0.0
    secs = ((end or datetime.now()) - start).total_seconds()
    rate = float(hourly_rate or 0)
    if secs <= 0 or rate <= 0:
        return 0.0
    return float(math.floor(rate * secs / 3600 + 0.5))


def fmt_duration(seconds):
    """5400 -> '1 hour 30 min', 1200 -> '20 min'"""
    mins = max(0, int(seconds // 60))
    h, m = divmod(mins, 60)
    return f"{m} min" if h == 0 else f"{h} hour {m} min"


def parse_amount(text, allow_zero=False):
    t = str(text).replace(",", "").strip()
    if not t:
        raise ValueError("Please enter price.")
    try:
        v = float(t)
    except ValueError:
        raise ValueError("Enter Correct Amount (Only numbers).") from None
    if not math.isfinite(v) or v < 0 or (v == 0 and not allow_zero):
        raise ValueError("Amount should be greater than zero." if not allow_zero else "Amount entered incorrect.")
    return v


def period_range(label, today=None):
    """Today / Yesterday / This Week / This Month / All  (capital small koi bhi chalega)."""
    today = today or date.today()
    key = str(label).strip().lower()
    if key == "today":
        start = end = today
    elif key in ("yesterday", "tomorrow"):  # purana label "Tomorrow" bhi kal (guzra din) hi maana jata hai
        start = end = today - timedelta(days=1)
    elif key == "this week":
        start, end = today - timedelta(days=today.weekday()), today
    elif key == "this month":
        start, end = today.replace(day=1), today
    else:  # "All"
        return "0001-01-01", "9999-12-31"
    return start.isoformat(), end.isoformat()


# --------------------------------------------------------------------------------------
# DATABASE (GUI se alag)
# --------------------------------------------------------------------------------------
class Database:
    def __init__(self, path=DB_PATH):
        self.path = path
        self.conn = sqlite3.connect(path, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def close(self):
        self.conn.close()

    def _init_schema(self):
        with self.conn:
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS customers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    phone TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL DEFAULT 'game',
                    description TEXT NOT NULL DEFAULT '',
                    amount REAL NOT NULL,          -- + = udhaar/charge, - = payment wasool
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ledger_customer ON ledger(customer_id);
                CREATE TABLE IF NOT EXISTS game_types (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    rate REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS century_games (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    table_no TEXT NOT NULL DEFAULT '',
                    target INTEGER NOT NULL DEFAULT 100,
                    table_charge REAL NOT NULL DEFAULT 0,   -- finish par jo charge bana
                    hourly_rate REAL NOT NULL DEFAULT 0,    -- rate per ghanta
                    status TEXT NOT NULL DEFAULT 'active',
                    started_at TEXT NOT NULL,
                    finished_at TEXT
                );
                CREATE TABLE IF NOT EXISTS century_players (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    game_id INTEGER NOT NULL REFERENCES century_games(id) ON DELETE CASCADE,
                    customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
                    name TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS century_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    game_id INTEGER NOT NULL REFERENCES century_games(id) ON DELETE CASCADE,
                    player_id INTEGER NOT NULL REFERENCES century_players(id) ON DELETE CASCADE,
                    points INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)
            cols = [r["name"] for r in self.conn.execute("PRAGMA table_info(century_games)")]
            if "hourly_rate" not in cols:  # purani database ko naye format mein badlo
                self.conn.execute("ALTER TABLE century_games ADD COLUMN hourly_rate REAL NOT NULL DEFAULT 0")
            for key, value in DEFAULT_SETTINGS.items():
                self.conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value))
            if self.conn.execute("SELECT 1 FROM settings WHERE key = 'seeded_game_types'").fetchone() is None:
                for name, rate in DEFAULT_GAME_TYPES:
                    self.conn.execute("INSERT OR IGNORE INTO game_types(name, rate) VALUES (?, ?)", (name, rate))
                self.conn.execute("INSERT INTO settings(key, value) VALUES ('seeded_game_types', '1')")

    # ---------------- settings ----------------
    def get_setting(self, key, default=None):
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key, value):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (key, str(value)))

    # ---------------- customers ----------------
    def add_customer(self, name, phone=""):
        name = clean_name(name)
        if not name:
            raise ValueError("Naam cannot be null.")
        try:
            with self.conn:
                cur = self.conn.execute(
                    "INSERT INTO customers(name, phone, created_at) VALUES (?, ?, ?)",
                    (name, str(phone).strip(), now_str()))
        except sqlite3.IntegrityError:
            raise ValueError(f"'{name}' is already present in the ledger.") from None
        return cur.lastrowid

    def get_or_create_customer(self, name):
        name = clean_name(name)
        if not name:
            raise ValueError("Naam cannot be null.")
        row = self.conn.execute("SELECT id FROM customers WHERE name = ?", (name,)).fetchone()
        return row["id"] if row else self.add_customer(name)

    def get_customer(self, cid):
        return self.conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone()

    def update_customer(self, cid, name, phone=""):
        name = clean_name(name)
        if not name:
            raise ValueError("Naam cannot be null.")
        try:
            with self.conn:
                self.conn.execute("UPDATE customers SET name = ?, phone = ? WHERE id = ?",
                                  (name, str(phone).strip(), cid))
        except sqlite3.IntegrityError:
            raise ValueError(f"'{name}' There is another player having this name is present.") from None

    def delete_customer(self, cid):
        with self.conn:
            self.conn.execute("DELETE FROM customers WHERE id = ?", (cid,))

    def list_customers(self, search="", order="name"):
        like = "%" + str(search).strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        order_sql = "balance DESC, c.name" if order == "balance" else "c.name"
        return self.conn.execute(f"""
            SELECT c.id, c.name, c.phone, COALESCE(SUM(l.amount), 0) AS balance
            FROM customers c LEFT JOIN ledger l ON l.customer_id = c.id
            WHERE c.name LIKE ? ESCAPE '\\' OR c.phone LIKE ? ESCAPE '\\'
            GROUP BY c.id ORDER BY {order_sql}
        """, (like, like)).fetchall()

    def balance(self, cid):
        row = self.conn.execute("SELECT COALESCE(SUM(amount), 0) AS b FROM ledger WHERE customer_id = ?",
                                (cid,)).fetchone()
        return row["b"]

    # ---------------- ledger (khata) ----------------
    def add_charge(self, cid, kind, description, amount, when=None):
        amount = float(amount)
        if amount <= 0:
            raise ValueError("Charge should be greater than zero.")
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO ledger(customer_id, kind, description, amount, created_at) VALUES (?, ?, ?, ?, ?)",
                (cid, kind, description, amount, when or now_str()))
        return cur.lastrowid

    def add_payment(self, cid, amount, description="Payment received", when=None):
        amount = float(amount)
        if amount <= 0:
            raise ValueError("Payment should be greater than zero.")
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO ledger(customer_id, kind, description, amount, created_at) VALUES (?, 'payment', ?, ?, ?)",
                (cid, description, -amount, when or now_str()))
        return cur.lastrowid

    def get_entry(self, entry_id):
        return self.conn.execute("SELECT * FROM ledger WHERE id = ?", (entry_id,)).fetchone()

    def update_entry(self, entry_id, description, amount):
        amount = float(amount)
        if amount <= 0:
            raise ValueError("Amount should be greater than zero.")
        row = self.get_entry(entry_id)
        if row is None:
            raise ValueError("Entry not found.")
        signed = amount if row["amount"] > 0 else -amount
        with self.conn:
            self.conn.execute("UPDATE ledger SET description = ?, amount = ? WHERE id = ?",
                              (description, signed, entry_id))

    def delete_entry(self, entry_id):
        with self.conn:
            self.conn.execute("DELETE FROM ledger WHERE id = ?", (entry_id,))

    def list_ledger(self, cid):
        return self.conn.execute(
            "SELECT * FROM ledger WHERE customer_id = ? ORDER BY created_at, id", (cid,)).fetchall()

    # ---------------- game types / rates ----------------
    def list_game_types(self):
        return self.conn.execute("SELECT id, name, rate FROM game_types ORDER BY name").fetchall()

    def save_game_type(self, name, rate, type_id=None):
        name = clean_name(name)
        rate = float(rate)
        if not name:
            raise ValueError("Enter Game Name.")
        if rate < 0:
            raise ValueError("Price cannot be in negative.")
        try:
            with self.conn:
                if type_id is None:
                    self.conn.execute("INSERT INTO game_types(name, rate) VALUES (?, ?)", (name, rate))
                else:
                    self.conn.execute("UPDATE game_types SET name = ?, rate = ? WHERE id = ?",
                                      (name, rate, type_id))
        except sqlite3.IntegrityError:
            raise ValueError(f"'{name}' the game having this name is already exists.") from None

    def delete_game_type(self, type_id):
        with self.conn:
            self.conn.execute("DELETE FROM game_types WHERE id = ?", (type_id,))

    # ---------------- century ----------------
    def create_century(self, table_no, target, hourly_rate, names):
        clean, seen = [], set()
        for n in names:
            n = clean_name(n)
            if n and n.lower() not in seen:
                seen.add(n.lower())
                clean.append(n)
        if len(clean) < 2:
            raise ValueError("Minimum 2 player required for century.")
        target = int(target)
        if target <= 0:
            raise ValueError("Target score should be greater than zero.")
        hourly_rate = float(hourly_rate)
        if hourly_rate < 0:
            raise ValueError("Price cannot be in negative.")
        ids = [self.get_or_create_customer(n) for n in clean]
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO century_games(table_no, target, table_charge, hourly_rate, status, started_at) "
                "VALUES (?, ?, 0, ?, 'active', ?)",
                (clean_name(table_no) or "-", target, hourly_rate, now_str()))
            gid = cur.lastrowid
            for cid in ids:
                real_name = self.get_customer(cid)["name"]
                self.conn.execute("INSERT INTO century_players(game_id, customer_id, name) VALUES (?, ?, ?)",
                                  (gid, cid, real_name))
        return gid

    def get_game(self, gid):
        return self.conn.execute("SELECT * FROM century_games WHERE id = ?", (gid,)).fetchone()

    def list_active_games(self):
        return self.conn.execute("""
            SELECT g.*, (SELECT COUNT(*) FROM century_players p WHERE p.game_id = g.id) AS n_players
            FROM century_games g WHERE g.status = 'active' ORDER BY g.id
        """).fetchall()

    def players_with_scores(self, gid):
        rows = self.conn.execute("""
            SELECT p.id, p.name, p.customer_id, COALESCE(SUM(e.points), 0) AS score
            FROM century_players p LEFT JOIN century_events e ON e.player_id = p.id
            WHERE p.game_id = ? GROUP BY p.id ORDER BY p.id
        """, (gid,)).fetchall()
        return [dict(r) for r in rows]

    def add_player(self, gid, name):
        game = self.get_game(gid)
        if game is None or game["status"] != "active":
            raise ValueError("This game is not running.")
        name = clean_name(name)
        if not name:
            raise ValueError("Name cannot be null.")
        if any(p["name"].lower() == name.lower() for p in self.players_with_scores(gid)):
            raise ValueError(f"'{name}' is already in the game.")
        cid = self.get_or_create_customer(name)
        real_name = self.get_customer(cid)["name"]
        with self.conn:
            cur = self.conn.execute("INSERT INTO century_players(game_id, customer_id, name) VALUES (?, ?, ?)",
                                    (gid, cid, real_name))
        return cur.lastrowid

    def add_score(self, player_id, points):
        points = int(points)
        if points == 0:
            raise ValueError("Points cannot be equal to zero.")
        row = self.conn.execute("""
            SELECT p.game_id, g.status FROM century_players p JOIN century_games g ON g.id = p.game_id
            WHERE p.id = ?""", (player_id,)).fetchone()
        if row is None:
            raise ValueError("Player not found.")
        if row["status"] != "active":
            raise ValueError("This game is finished.")
        with self.conn:
            self.conn.execute("INSERT INTO century_events(game_id, player_id, points, created_at) VALUES (?, ?, ?, ?)",
                              (row["game_id"], player_id, points, now_str()))
        return self.conn.execute("SELECT COALESCE(SUM(points), 0) AS s FROM century_events WHERE player_id = ?",
                                 (player_id,)).fetchone()["s"]

    def undo_last(self, gid):
        row = self.conn.execute("""
            SELECT e.id, e.points, p.name FROM century_events e JOIN century_players p ON p.id = e.player_id
            WHERE e.game_id = ? ORDER BY e.id DESC LIMIT 1""", (gid,)).fetchone()
        if row is None:
            return None
        with self.conn:
            self.conn.execute("DELETE FROM century_events WHERE id = ?", (row["id"],))
        return {"name": row["name"], "points": row["points"]}

    def recent_events(self, gid, limit=15):
        return self.conn.execute("""
            SELECT e.id, e.points, e.created_at, p.name FROM century_events e
            JOIN century_players p ON p.id = e.player_id
            WHERE e.game_id = ? ORDER BY e.id DESC LIMIT ?""", (gid, limit)).fetchall()

    def finish_century(self, gid, mode="loser", amount=None):
        """mode: 'loser' = Loser will pay,
                 'all'   = Every player will pay in equal,  'none' = Don't write in ledger."""
        if mode not in ("loser", "all", "none"):
            raise ValueError("Wrong mode.")
        game = self.get_game(gid)
        if game is None or game["status"] != "active":
            raise ValueError("This game is not runing.")
        players = self.players_with_scores(gid)
        if not players:
            raise ValueError("There is no player in the game.")
        amount = time_charge(game["started_at"], game["hourly_rate"]) if amount is None else float(amount)
        if amount < 0:
            raise ValueError("Amount cannot be in negative.")
        top = max(p["score"] for p in players)
        low = min(p["score"] for p in players)
        winners = [p["name"] for p in players if p["score"] == top]
        if mode == "loser":
            payers = [p for p in players if p["score"] == low]
        elif mode == "all":
            payers = players
        else:
            payers = []
        share = round(amount / len(payers), 2) if payers and amount > 0 else 0.0
        if share > 0:
            for p in payers:  # customer delete ho gaya ho to naam se dobara bana lo
                if p["customer_id"] is None or self.get_customer(p["customer_id"]) is None:
                    p["customer_id"] = self.get_or_create_customer(p["name"])
        when = now_str()
        with self.conn:
            if share > 0:
                desc = f"Century (Table {game['table_no']}, Game #{gid})"
                for p in payers:
                    self.conn.execute(
                        "INSERT INTO ledger(customer_id, kind, description, amount, created_at) "
                        "VALUES (?, 'century', ?, ?, ?)", (p["customer_id"], desc, share, when))
            self.conn.execute(
                "UPDATE century_games SET status = 'finished', finished_at = ?, table_charge = ? WHERE id = ?",
                (when, amount, gid))
        return {"winners": winners, "top": top, "payers": [p["name"] for p in payers], "share": share}

    def cancel_century(self, gid):
        with self.conn:
            self.conn.execute("DELETE FROM century_games WHERE id = ? AND status = 'active'", (gid,))

    def history_games(self, limit=100):
        out = []
        games = self.conn.execute(
            "SELECT * FROM century_games WHERE status = 'finished' ORDER BY finished_at DESC, id DESC LIMIT ?",
            (limit,)).fetchall()
        for g in games:
            players = sorted(((p["name"], p["score"]) for p in self.players_with_scores(g["id"])),
                             key=lambda x: -x[1])
            top = players[0][1] if players else 0
            out.append({"id": g["id"], "table_no": g["table_no"], "started_at": g["started_at"],
                        "finished_at": g["finished_at"],
                        "target": g["target"], "table_charge": g["table_charge"], "players": players,
                        "winners": [n for n, s in players if s == top]})
        return out

    # ---------------- reports ----------------
    def summary(self, start, end):
        row = self.conn.execute("""
            SELECT COALESCE(SUM(CASE WHEN amount > 0 THEN amount END), 0) AS charges,
                   COALESCE(SUM(CASE WHEN amount < 0 THEN -amount END), 0) AS payments,
                   COUNT(*) AS entries
            FROM ledger WHERE date(created_at) BETWEEN ? AND ?""", (start, end)).fetchone()
        kinds = {r["kind"]: r["total"] for r in self.conn.execute(
            "SELECT kind, SUM(amount) AS total FROM ledger WHERE amount > 0 AND date(created_at) BETWEEN ? AND ? "
            "GROUP BY kind", (start, end))}
        return {"charges": row["charges"], "payments": row["payments"], "entries": row["entries"], "by_kind": kinds}

    def ledger_between(self, start, end):
        return self.conn.execute("""
            SELECT l.id, l.created_at, c.name, l.kind, l.description, l.amount
            FROM ledger l JOIN customers c ON c.id = l.customer_id
            WHERE date(l.created_at) BETWEEN ? AND ? ORDER BY l.created_at DESC, l.id DESC""",
            (start, end)).fetchall()

    def outstanding_total(self):
        row = self.conn.execute("""
            SELECT COALESCE(SUM(b), 0) FROM (
                SELECT SUM(amount) AS b FROM ledger GROUP BY customer_id HAVING SUM(amount) > 0.005)""").fetchone()
        return row[0]

    def top_debtors(self, limit=10):
        return self.conn.execute("""
            SELECT c.id, c.name, c.phone, SUM(l.amount) AS balance
            FROM customers c JOIN ledger l ON l.customer_id = c.id
            GROUP BY c.id HAVING SUM(l.amount) > 0.005
            ORDER BY balance DESC LIMIT ?""", (limit,)).fetchall()

    def export_balances_csv(self, path):
        rows = self.list_customers(order="balance")
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["Naam", "Phone", "Baqaya (Rs)"])
            for r in rows:
                w.writerow([r["name"], r["phone"], fmt_num(r["balance"])])
        return len(rows)

    # ---------------- backup ----------------
    def backup_to(self, dest):
        dest_conn = sqlite3.connect(dest)
        try:
            self.conn.backup(dest_conn)
        finally:
            dest_conn.close()

    def auto_backup(self, folder, keep=30):
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, f"snooker_{date.today().isoformat()}.db")
        if not os.path.exists(dest):
            self.backup_to(dest)
        for old in sorted(glob.glob(os.path.join(folder, "snooker_*.db")))[:-keep]:
            try:
                os.remove(old)
            except OSError:
                pass


# --------------------------------------------------------------------------------------
# AI AGENT  (LangChain + Gemini)  -  tools seedha upar wali Database class use karte hain
# --------------------------------------------------------------------------------------
SYSTEM_PROMPT = """You are an AI Operations & Database Assistant for a Snooker Club Manager application.
You have tools connected directly to the live SQLite database (`snooker_data.db`) used by the Snooker Manager GUI.

Rules for managing the database:
1. Always inspect existing customers, IDs, or active games before modifying or deleting records when ambiguity exists.
2. Any write, update, delete, cancel, export, or backup tool may trigger a user permission prompt—if denied by the user, clearly report that the action was not approved and do not retry unless asked again.
3. Format monetary values clearly (e.g., Rs 1,200) and give concise, accurate summaries in the same language the user speaks (Roman Urdu / English).
4. Never fabricate database IDs, balances, or timestamps—always rely on tool outputs.
"""


def load_env_file():
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(BASE_DIR, ".env"))
        load_dotenv()
    except ImportError:
        pass


def read_ai_config() -> dict:
    try:
        with open(AI_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_ai_config(data: dict):
    tmp = AI_CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    try:
        os.chmod(tmp, 0o600)  # sirf aap ka user file parh sake (Linux/Mac)
    except OSError:
        pass
    os.replace(tmp, AI_CONFIG_PATH)


def get_ai_model() -> str:
    """Settings mein save kiya hua model, warna .env ka GEMINI_MODEL, warna default."""
    saved = str(read_ai_config().get("model", "")).strip()
    if saved:
        return saved
    load_env_file()
    return os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def get_ai_api_key():
    """(key, source) wapas karta hai. source: 'saved' / '.env' / 'none'."""
    saved = str(read_ai_config().get("api_key", "")).strip()
    if saved:
        return saved, "saved"
    load_env_file()
    key = (os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()
    return (key, ".env") if key else ("", "none")


def load_agent_libs():
    """LangChain sirf tab import hota hai jab AI tab use ho, taake baqi software bina uske bhi chale."""
    load_env_file()
    try:
        from langchain.agents import create_agent
        from langchain.tools import tool
        from langchain_google_genai import ChatGoogleGenerativeAI
    except ImportError as exc:
        raise RuntimeError(
            "AI Assistant ke liye ye install karo:\n"
            "pip install langchain langchain-google-genai python-dotenv\n\n"
            f"(Detail: {exc})"
        ) from exc
    return create_agent, tool, ChatGoogleGenerativeAI


def _default_cli_permission(action_title: str, details: str) -> bool:
    print("\n" + "=" * 60)
    print(f"[PERMISSION REQUIRED] {action_title}")
    print(details)
    print("=" * 60)
    return input("Allow this change? (y/n): ").strip().lower() in ("y", "yes", "haan", "ha")


class SnookerAgentToolkit:
    """Database class ko LangChain tools mein wrap karta hai, har write se pehle permission maangta hai."""

    def __init__(self, db_path: str = DB_PATH, backup_dir: str = BACKUP_DIR,
                 permission_callback: Optional[Callable[[str, str], bool]] = None):
        self.db_path = db_path
        self.backup_dir = backup_dir
        self.permission_callback = permission_callback or _default_cli_permission

    def _with_db(self, fn):
        # Har tool call apni alag connection kholta hai (worker thread mein GUI wali connection use nahi hoti)
        db = Database(self.db_path)
        try:
            return fn(db)
        except (ValueError, sqlite3.Error, OSError) as exc:
            return f"Error: {exc}"
        finally:
            db.close()

    def _ask_permission(self, action_title: str, details: str) -> bool:
        return bool(self.permission_callback(action_title, details))

    def _resolve_csv_path(self, filename: str, default_prefix: str) -> str:
        name = (filename or "").strip()
        if not name:
            name = f"{default_prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        if not name.lower().endswith(".csv"):
            name += ".csv"
        if os.path.isabs(name):
            return name
        return os.path.join(self.backup_dir, name)

    def get_tools(self):
        _create_agent, tool, _llm = load_agent_libs()
        toolkit = self

        @tool
        def list_customers_and_balances(search: str = "", sort_by: str = "name") -> str:
            """List customers with their ID, phone, and current remaining balance (+ means debt/udhaar, - means advance)."""
            order = "balance" if sort_by.lower() in ("balance", "debt", "more debt") else "name"

            def _run(db: Database):
                rows = db.list_customers(search=search, order=order)
                if not rows:
                    return "No matching customers found."
                return "\n".join(
                    f"ID={r['id']} | Name={r['name']} | Phone={r['phone'] or '-'} | Balance={money(r['balance'])}"
                    for r in rows
                )

            return toolkit._with_db(_run)

        @tool
        def add_customer(name: str, phone: str = "") -> str:
            """Add a new customer to the ledger database (requires user permission)."""
            if not toolkit._ask_permission("Add New Customer", f"Name: {name}\nPhone: {phone or '-'}"):
                return "Action cancelled: User denied permission to add customer."

            def _run(db: Database):
                cid = db.add_customer(name=name, phone=phone)
                cust = db.get_customer(cid)
                return f"Customer created: ID={cust['id']}, Name='{cust['name']}', Phone='{cust['phone'] or '-'}'."

            return toolkit._with_db(_run)

        @tool
        def update_customer(customer_id: int, name: str, phone: str = "") -> str:
            """Update an existing customer's name and phone number by customer_id (requires user permission)."""
            if not toolkit._ask_permission(
                "Update Customer",
                f"Customer ID: {customer_id}\nNew Name: {name}\nNew Phone: {phone or '-'}",
            ):
                return "Action cancelled: User denied permission to update customer."

            def _run(db: Database):
                if db.get_customer(customer_id) is None:
                    return f"Customer ID {customer_id} not found."
                db.update_customer(cid=customer_id, name=name, phone=phone)
                cust = db.get_customer(customer_id)
                return f"Updated customer ID={cust['id']} -> Name='{cust['name']}', Phone='{cust['phone'] or '-'}'."

            return toolkit._with_db(_run)

        @tool
        def delete_customer(customer_id: int) -> str:
            """Delete a customer and their ledger entries by customer_id (requires user permission)."""
            def _inspect(db: Database):
                cust = db.get_customer(customer_id)
                if cust is None:
                    return None
                return cust["name"], db.balance(customer_id)

            found = toolkit._with_db(_inspect)
            if found is None:
                return f"Customer ID {customer_id} not found."
            if isinstance(found, str):  # _with_db ne error string wapas ki
                return found
            cname, bal = found

            if not toolkit._ask_permission(
                "Delete Customer (Destructive)",
                f"Customer: {cname} (ID={customer_id})\nCurrent Balance: {money(bal)}\n"
                "All ledger entries for this customer will also be deleted.",
            ):
                return "Action cancelled: User denied permission to delete customer."

            def _run(db: Database):
                if db.get_customer(customer_id) is None:
                    return f"Customer ID {customer_id} not found."
                db.delete_customer(customer_id)
                return f"Deleted customer '{cname}' (ID={customer_id}, previous balance={money(bal)})."

            return toolkit._with_db(_run)

        @tool
        def get_customer_ledger(customer_id: int) -> str:
            """View full ledger entries and running balance for a specific customer_id."""
            def _run(db: Database):
                cust = db.get_customer(customer_id)
                if cust is None:
                    return f"Customer ID {customer_id} not found."
                entries = db.list_ledger(customer_id)
                if not entries:
                    return f"Customer '{cust['name']}' (ID={customer_id}) has no ledger entries. Balance: {money(0)}."
                running = 0.0
                out = [f"Ledger for {cust['name']} (ID={customer_id}):"]
                for e in entries:
                    running += e["amount"]
                    direction = "CHARGE (+)" if e["amount"] > 0 else "PAYMENT (-)"
                    out.append(
                        f"  EntryID={e['id']} | {e['created_at']} | {direction} {money(abs(e['amount']))} | "
                        f"{e['description']} | Running={money(running)}"
                    )
                return "\n".join(out)

            return toolkit._with_db(_run)

        @tool
        def add_ledger_charge(customer_id: int, amount: float, description: str, kind: str = "other") -> str:
            """Add a positive charge/debt (udhaar) to a customer's ledger (requires user permission)."""
            if not toolkit._ask_permission(
                "Add Ledger Charge",
                f"Customer ID: {customer_id}\nKind: {kind}\nAmount: {money(amount)}\nDescription: {description}",
            ):
                return "Action cancelled: User denied permission to add ledger charge."

            def _run(db: Database):
                cust = db.get_customer(customer_id)
                if cust is None:
                    return f"Customer ID {customer_id} not found."
                eid = db.add_charge(cid=customer_id, kind=kind, description=description, amount=amount)
                new_bal = db.balance(customer_id)
                return (f"Added charge EntryID={eid} of {money(amount)} ('{description}') to '{cust['name']}'. "
                        f"New balance: {money(new_bal)}.")

            return toolkit._with_db(_run)

        @tool
        def record_ledger_payment(customer_id: int, amount: float, description: str = "Payment received") -> str:
            """Record a payment received from a customer (requires user permission)."""
            if not toolkit._ask_permission(
                "Record Payment Received",
                f"Customer ID: {customer_id}\nAmount: {money(amount)}\nDescription: {description}",
            ):
                return "Action cancelled: User denied permission to record payment."

            def _run(db: Database):
                cust = db.get_customer(customer_id)
                if cust is None:
                    return f"Customer ID {customer_id} not found."
                eid = db.add_payment(cid=customer_id, amount=amount, description=description)
                new_bal = db.balance(customer_id)
                return (f"Recorded payment EntryID={eid} of {money(amount)} ('{description}') for '{cust['name']}'. "
                        f"New balance: {money(new_bal)}.")

            return toolkit._with_db(_run)

        @tool
        def update_or_delete_ledger_entry(
            entry_id: int,
            action: str,
            description: Optional[str] = None,
            amount: Optional[float] = None,
        ) -> str:
            """Update ('update') or delete ('delete') a ledger entry by entry_id (requires user permission)."""
            act = action.strip().lower()
            if act not in ("update", "delete"):
                return "Invalid action. Use 'update' or 'delete'."

            if not toolkit._ask_permission(
                f"{act.capitalize()} Ledger Entry",
                f"Entry ID: {entry_id}\nAction: {act}\n"
                f"Description: {description if description is not None else '(unchanged)'}\n"
                f"Amount: {money(amount) if amount is not None else '(unchanged)'}",
            ):
                return f"Action cancelled: User denied permission to {act} ledger entry #{entry_id}."

            def _run(db: Database):
                row = db.get_entry(entry_id)
                if row is None:
                    return f"Ledger EntryID {entry_id} not found."
                if act == "delete":
                    db.delete_entry(entry_id)
                    new_bal = db.balance(row["customer_id"])
                    return f"Deleted EntryID={entry_id} ('{row['description']}'). Updated customer balance: {money(new_bal)}."
                new_desc = description if description is not None else row["description"]
                new_amt = amount if amount is not None else abs(row["amount"])
                db.update_entry(entry_id=entry_id, description=new_desc, amount=new_amt)
                new_bal = db.balance(row["customer_id"])
                return (f"Updated EntryID={entry_id} -> '{new_desc}', magnitude={money(new_amt)}. "
                        f"Updated customer balance: {money(new_bal)}.")

            return toolkit._with_db(_run)

        @tool
        def list_active_century_games() -> str:
            """List currently active century games along with player IDs and scores."""
            def _run(db: Database):
                games = db.list_active_games()
                if not games:
                    return "No active century games running."
                blocks = []
                for g in games:
                    players = db.players_with_scores(g["id"])
                    p_str = ", ".join(f"{p['name']} (PlayerID={p['id']}, Score={p['score']})" for p in players)
                    blocks.append(
                        f"GameID={g['id']} | Table={g['table_no']} | Target={g['target']} | "
                        f"Rate={money(g['hourly_rate'])}/hr | Started={g['started_at']} | Players: [{p_str}]"
                    )
                return "\n".join(blocks)

            return toolkit._with_db(_run)

        @tool
        def start_century_game(table_no: str, target: int, hourly_rate: float, player_names: List[str]) -> str:
            """Start a new century game with at least 2 player names (requires user permission)."""
            if not toolkit._ask_permission(
                "Start New Century Game",
                f"Table: {table_no}\nTarget: {target}\nRate: {money(hourly_rate)}/hr\nPlayers: {', '.join(player_names)}",
            ):
                return "Action cancelled: User denied permission to start century game."

            def _run(db: Database):
                gid = db.create_century(table_no=table_no, target=target, hourly_rate=hourly_rate, names=player_names)
                players = db.players_with_scores(gid)
                p_list = ", ".join(f"{p['name']} (PlayerID={p['id']})" for p in players)
                return (f"Started Century GameID={gid} on Table {table_no} "
                        f"(Target={target}, Rate={money(hourly_rate)}/hr). Players: {p_list}")

            return toolkit._with_db(_run)

        @tool
        def add_player_to_century_game(game_id: int, player_name: str) -> str:
            """Add an additional player to an active century game (requires user permission)."""
            if not toolkit._ask_permission("Add Player to Century Game",
                                           f"Game ID: {game_id}\nPlayer Name: {player_name}"):
                return "Action cancelled: User denied permission to add player to century game."

            def _run(db: Database):
                pid = db.add_player(gid=game_id, name=player_name)
                return f"Added player '{player_name}' (PlayerID={pid}) to Century GameID={game_id}."

            return toolkit._with_db(_run)

        @tool
        def add_century_score(player_id: int, points: int) -> str:
            """Add points (positive for ball pots or negative for fouls) to a player in an active century game (requires user permission)."""
            if not toolkit._ask_permission("Record Century Score", f"Player ID: {player_id}\nPoints: {points:+d}"):
                return "Action cancelled: User denied permission to record century score."

            def _run(db: Database):
                new_score = db.add_score(player_id=player_id, points=points)
                return f"Added {points:+d} points to PlayerID={player_id}. New score: {new_score}."

            return toolkit._with_db(_run)

        @tool
        def undo_last_century_event(game_id: int) -> str:
            """Undo the most recent score event in an active century game (requires user permission)."""
            if not toolkit._ask_permission("Undo Last Century Score Event", f"Game ID: {game_id}"):
                return "Action cancelled: User denied permission to undo last score event."

            def _run(db: Database):
                removed = db.undo_last(game_id)
                if removed is None:
                    return f"No score events to undo for GameID={game_id}."
                return f"Undid last event in GameID={game_id}: {removed['name']} ({removed['points']:+d})."

            return toolkit._with_db(_run)

        @tool
        def finish_century_game(game_id: int, mode: str = "loser", custom_amount: Optional[float] = None) -> str:
            """Finish an active century game. mode is 'loser', 'all', or 'none' (requires user permission)."""
            amt_str = money(custom_amount) if custom_amount is not None else "Auto (time-based)"
            if not toolkit._ask_permission(
                "Finish Century Game & Bill",
                f"Game ID: {game_id}\nBilling Mode: {mode}\nCharge: {amt_str}",
            ):
                return "Action cancelled: User denied permission to finish century game."

            def _run(db: Database):
                res = db.finish_century(gid=game_id, mode=mode, amount=custom_amount)
                winners = ", ".join(res["winners"])
                payers = ", ".join(res["payers"]) if res["payers"] else "None"
                return (f"Finished GameID={game_id}. Winner(s): {winners} (Top score={res['top']}). "
                        f"Payers: {payers} | Share each: {money(res['share'])}.")

            return toolkit._with_db(_run)

        @tool
        def cancel_century_game(game_id: int) -> str:
            """Cancel and delete an active century game without billing (requires user permission)."""
            if not toolkit._ask_permission(
                "Cancel Active Century Game (Destructive)",
                f"Game ID: {game_id}\nThis will remove the active game and will not post any charges.",
            ):
                return "Action cancelled: User denied permission to cancel century game."

            def _run(db: Database):
                game = db.get_game(game_id)
                if game is None or game["status"] != "active":
                    return f"No active Century GameID {game_id} found."
                db.cancel_century(game_id)
                return f"Cancelled Century GameID={game_id}."

            return toolkit._with_db(_run)

        @tool
        def get_century_history(limit: int = 20) -> str:
            """View completed century games history, winners, scores, and charges."""
            def _run(db: Database):
                games = db.history_games(limit=limit)
                if not games:
                    return "No finished century games in history."
                lines = []
                for g in games:
                    scores = ", ".join(f"{n}: {s}" for n, s in g["players"])
                    winners = ", ".join(g["winners"]) if g["winners"] else "-"
                    lines.append(
                        f"GameID={g['id']} | Finished={fmt_dt(g['finished_at'])} | Table={g['table_no']} | "
                        f"Winners={winners} | Charge={money(g['table_charge'])} | Scores=[{scores}]"
                    )
                return "\n".join(lines)

            return toolkit._with_db(_run)

        @tool
        def manage_game_types_and_settings(
            operation: str,
            name: Optional[str] = None,
            rate: Optional[float] = None,
            type_id: Optional[int] = None,
            club_name: Optional[str] = None,
            century_target: Optional[int] = None,
            century_hourly_rate: Optional[float] = None,
        ) -> str:
            """
            List or manage game types ('list_games', 'save_game', 'delete_game') or club settings ('get_settings', 'update_settings').
            Write operations require user permission.
            """
            op = operation.strip().lower()
            if op in ("save_game", "delete_game", "update_settings"):
                if not toolkit._ask_permission(
                    f"Modify Config ({op})",
                    f"Operation: {op}\nGame Name: {name or '-'}\nRate: {rate if rate is not None else '-'}\n"
                    f"Type ID: {type_id if type_id is not None else '-'}\nClub Name: {club_name or '-'}\n"
                    f"Century Target: {century_target if century_target is not None else '-'}\n"
                    f"Century Hourly Rate: {century_hourly_rate if century_hourly_rate is not None else '-'}",
                ):
                    return f"Action cancelled: User denied permission for '{op}'."

            def _run(db: Database):
                if op == "list_games":
                    types = db.list_game_types()
                    if not types:
                        return "No game types configured."
                    return "\n".join(f"TypeID={t['id']} | Name={t['name']} | Rate={money(t['rate'])}" for t in types)
                if op == "save_game":
                    if not name or rate is None:
                        return "Provide both 'name' and 'rate' to save a game type."
                    db.save_game_type(name=name, rate=rate, type_id=type_id)
                    return f"Saved game type '{name}' at {money(rate)}."
                if op == "delete_game":
                    if type_id is None:
                        return "Provide 'type_id' to delete a game type."
                    db.delete_game_type(type_id)
                    return f"Deleted game type ID={type_id}."
                if op == "get_settings":
                    return (
                        f"Club Name: {db.get_setting('club_name', 'Snooker Club')} | "
                        f"Century Target: {db.get_setting('century_target', '100')} | "
                        f"Century Hourly Rate: {money(float(db.get_setting('century_hourly_rate', '400')))}"
                    )
                if op == "update_settings":
                    if club_name is not None and club_name.strip():
                        db.set_setting("club_name", club_name.strip())
                    if century_target is not None:
                        db.set_setting("century_target", int(century_target))
                    if century_hourly_rate is not None:
                        db.set_setting("century_hourly_rate", fmt_num(float(century_hourly_rate)))
                    return "Updated settings successfully."
                return "Unknown operation. Use 'list_games', 'save_game', 'delete_game', 'get_settings', or 'update_settings'."

            return toolkit._with_db(_run)

        @tool
        def get_financial_report_and_backup(period: str = "Today", create_backup: bool = False) -> str:
            """
            Get financial summary, total outstanding debt, top debtors, and optionally create a DB backup.
            period can be 'Today', 'Yesterday', 'This Week', 'This Month', or 'All'.
            """
            if create_backup and not toolkit._ask_permission(
                "Create Database Backup", f"Backup Folder: {toolkit.backup_dir}\nPeriod Context: {period}",
            ):
                return "Action cancelled: User denied permission to create database backup."

            def _run(db: Database):
                start, end = period_range(period)
                s = db.summary(start, end)
                out_total = db.outstanding_total()
                debtors = db.top_debtors(10)
                by_kind = ", ".join(f"{k}: {money(v)}" for k, v in sorted(s["by_kind"].items())) or "None"
                lines = [
                    f"Period: {period} ({start} to {end})",
                    f"Charges: {money(s['charges'])} | Payments: {money(s['payments'])} | Entries: {s['entries']}",
                    f"Charges by Kind: {by_kind}",
                    f"Total Outstanding Debt (All Customers): {money(out_total)}",
                ]
                if debtors:
                    lines.append("Top Debtors: " + ", ".join(f"{d['name']} ({money(d['balance'])})" for d in debtors))
                if create_backup:
                    os.makedirs(toolkit.backup_dir, exist_ok=True)
                    dest = os.path.join(toolkit.backup_dir,
                                        f"snooker_agent_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")
                    db.backup_to(dest)
                    lines.append(f"Backup created at: {dest}")
                return "\n".join(lines)

            return toolkit._with_db(_run)

        @tool
        def export_records_to_csv(report_type: str = "balances", period: str = "All", filename: str = "") -> str:
            """
            Export records to a CSV file (requires user permission).
            report_type: 'balances' (customer balances) or 'ledger' (transactions for a period).
            period (for 'ledger'): 'Today', 'Yesterday', 'This Week', 'This Month', or 'All'.
            """
            rtype = (report_type or "balances").strip().lower()
            if rtype not in ("balances", "ledger"):
                return "Invalid report_type. Use 'balances' or 'ledger'."

            target_path = toolkit._resolve_csv_path(
                filename,
                "snooker_balances" if rtype == "balances" else f"snooker_ledger_{period.lower().replace(' ', '_')}",
            )
            if not toolkit._ask_permission(
                "Export Records to CSV",
                f"Report Type: {rtype}\nPeriod: {period if rtype == 'ledger' else 'Current All'}\nOutput File: {target_path}",
            ):
                return "Action cancelled: User denied permission to export CSV."

            def _run(db: Database):
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                if rtype == "balances":
                    count = db.export_balances_csv(target_path)
                    return f"Exported {count} customer balance records to CSV: {target_path}"
                start, end = period_range(period)
                rows = db.ledger_between(start, end)
                with open(target_path, "w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.writer(f)
                    writer.writerow(["Entry ID", "When", "Customer", "Kind", "Description", "Debt (Rs)", "Received (Rs)"])
                    for r in rows:
                        writer.writerow([
                            r["id"], fmt_dt(r["created_at"]), r["name"], r["kind"], r["description"],
                            fmt_num(r["amount"]) if r["amount"] > 0 else "",
                            fmt_num(-r["amount"]) if r["amount"] < 0 else "",
                        ])
                return f"Exported {len(rows)} ledger entries ({period}) to CSV: {target_path}"

            return toolkit._with_db(_run)

        return [
            list_customers_and_balances, add_customer, update_customer, delete_customer,
            get_customer_ledger, add_ledger_charge, record_ledger_payment, update_or_delete_ledger_entry,
            list_active_century_games, start_century_game, add_player_to_century_game, add_century_score,
            undo_last_century_event, finish_century_game, cancel_century_game, get_century_history,
            manage_game_types_and_settings, get_financial_report_and_backup, export_records_to_csv,
        ]


def build_snooker_agent(model: Optional[str] = None, db_path: str = DB_PATH, backup_dir: str = BACKUP_DIR,
                        permission_callback: Optional[Callable[[str, str], bool]] = None,
                        api_key: Optional[str] = None):
    create_agent, _tool, ChatGoogleGenerativeAI = load_agent_libs()
    model = model or get_ai_model()
    api_key = api_key or get_ai_api_key()[0]
    if not api_key:
        raise RuntimeError(
            "API key nahi mili.\n"
            "Settings tab mein 'AI Agent (Gemini)' mein API key paste karke Save karo.\n"
            f"(Ya is folder mein .env file banao:\n{BASE_DIR}\nAur us mein likho: GOOGLE_API_KEY=your_key_here)"
        )
    llm = ChatGoogleGenerativeAI(model=model, api_key=api_key, temperature=0)
    tools = SnookerAgentToolkit(db_path, backup_dir, permission_callback).get_tools()
    return create_agent(model=llm, tools=tools, system_prompt=SYSTEM_PROMPT)


def extract_agent_text(result: dict) -> str:
    messages = result.get("messages", [])
    final_text = messages[-1].content if messages else ""
    if isinstance(final_text, list):
        return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in final_text)
    return str(final_text)


# --------------------------------------------------------------------------------------
# GUI helpers (PyQt5)
# --------------------------------------------------------------------------------------
STYLE = """
QWidget { font-size: 13px; }
QTabBar::tab { padding: 10px 30px; min-width: 70px; font-size: 14px; font-weight: bold; }
QPushButton { padding: 6px 14px; border: 1px solid #b0b0b0; border-radius: 5px; background: #f4f4f4; }
QPushButton:hover { background: #e6efff; border-color: #5b8def; }
QPushButton:pressed { background: #d3e2ff; }
QPushButton:disabled { color: #999999; background: #ececec; }
QPushButton#primary { background: #1565c0; color: white; border-color: #0d47a1; font-weight: bold; }
QPushButton#primary:hover { background: #1976d2; }
QPushButton#primary:disabled { background: #9db7d8; border-color: #9db7d8; }
QPushButton#danger { color: #b71c1c; }
QGroupBox { font-weight: bold; border: 1px solid #c8c8c8; border-radius: 6px; margin-top: 12px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }
QTreeWidget { border: 1px solid #c8c8c8; alternate-background-color: #f7f9fc; }
QTreeWidget::item { padding: 5px 2px; }
QHeaderView::section { background: #eceff4; padding: 6px; border: none; border-right: 1px solid #d0d0d0; font-weight: bold; }
QLineEdit, QComboBox, QSpinBox { padding: 5px; border: 1px solid #b8b8b8; border-radius: 4px; }
QTextEdit#chat { background: #ffffff; border: 1px solid #c8c8c8; border-radius: 6px; padding: 8px; font-size: 14px; }
"""


def big_font(size, bold=True):
    f = QFont()
    f.setPointSize(size)
    f.setBold(bold)
    return f


def _label_css(lab):
    css = ""
    if lab._size:
        css += f"font-size: {lab._size}pt;"
    if lab._bold:
        css += "font-weight: bold;"
    if lab._color:
        css += f"color: {lab._color};"
    lab.setStyleSheet(css)


def make_label(text="", size=None, bold=False, color=None):
    # Global stylesheet font-size ko setFont() override kar deti hai, isliye font bhi stylesheet se set hota hai
    lab = QLabel(text)
    lab._size, lab._bold, lab._color = size, bold, color
    _label_css(lab)
    return lab


def set_label_color(lab, color):
    lab._color = color
    _label_css(lab)


def make_tree(headers, widths=(), right_cols=(), stretch_col=None):
    tree = QTreeWidget()
    tree.setHeaderLabels(headers)
    tree.setRootIsDecorated(False)
    tree.setAlternatingRowColors(True)
    tree.setUniformRowHeights(True)
    tree.setSelectionMode(QAbstractItemView.SingleSelection)
    tree.setSelectionBehavior(QAbstractItemView.SelectRows)
    tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
    for i, w in enumerate(widths):
        tree.setColumnWidth(i, w)
    if stretch_col is not None:
        tree.header().setSectionResizeMode(stretch_col, QHeaderView.Stretch)
    tree.right_cols = set(right_cols)
    return tree


def add_row(tree, values, data=None, color=None):
    item = QTreeWidgetItem([str(v) for v in values])
    for c in tree.right_cols:
        item.setTextAlignment(c, Qt.AlignRight | Qt.AlignVCenter)
    if data is not None:
        item.setData(0, Qt.UserRole, data)
    if color:
        for c in range(len(values)):
            item.setForeground(c, QBrush(QColor(color)))
    tree.addTopLevelItem(item)
    return item


def clear_layout(layout):
    while layout.count():
        it = layout.takeAt(0)
        w = it.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            clear_layout(it.layout())


def error(parent, title, text):
    QMessageBox.critical(parent, title, text)


def info(parent, title, text):
    QMessageBox.information(parent, title, text)


def ask_yes(parent, title, text):
    return QMessageBox.question(parent, title, text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes


def ask_text(parent, title, label, text=""):
    value, ok = QInputDialog.getText(parent, title, label, QLineEdit.Normal, text)
    return value if ok else None


def ask_float(parent, title, label, value=0.0, minimum=0.0):
    v, ok = QInputDialog.getDouble(parent, title, label, max(value, minimum), minimum, 1e9, 2)
    return v if ok else None


def button_box(dialog, ok_text="OK", on_ok=None):
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    ok = box.button(QDialogButtonBox.Ok)
    ok.setText(ok_text)
    ok.setObjectName("primary")
    box.button(QDialogButtonBox.Cancel).setText("Cancel")
    box.accepted.connect(on_ok or dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


# --------------------------------------------------------------------------------------
# DIALOGS
# --------------------------------------------------------------------------------------
class GameDialog(QDialog):
    """Customer ke khata mein game ka charge likhne ke liye."""

    def __init__(self, parent, game_types):
        super().__init__(parent)
        self.setWindowTitle("Add Game")
        self.setMinimumWidth(380)
        self.result = None
        self.rates = {t["name"]: t["rate"] for t in game_types}
        names = list(self.rates)

        self.type_combo = QComboBox()
        self.type_combo.addItems(names)
        self.qty = QSpinBox()
        self.qty.setRange(1, 100)
        self.rate = QLineEdit(fmt_num(self.rates[names[0]]) if names else "0")
        self.note = QLineEdit()
        self.total = make_label("", 14, True)

        form = QFormLayout()
        form.addRow("Game Type:", self.type_combo)
        form.addRow("No of games:", self.qty)
        form.addRow(f"Rate ({CURRENCY} per game):", self.rate)
        form.addRow("Note (optional):", self.note)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.total)
        lay.addWidget(button_box(self, "Enter in ledger", self.on_ok))

        self.type_combo.currentTextChanged.connect(self.on_type)
        self.qty.valueChanged.connect(self.update_total)
        self.rate.textChanged.connect(self.update_total)
        self.update_total()

    def on_type(self, name):
        self.rate.setText(fmt_num(self.rates.get(name, 0)))

    def update_total(self, *_):
        try:
            rate = float(self.rate.text().replace(",", ""))
            self.total.setText("Total: " + money(self.qty.value() * rate))
        except ValueError:
            self.total.setText("Total: -")

    def on_ok(self):
        try:
            rate = parse_amount(self.rate.text())
        except ValueError as e:
            error(self, "Wrong entry", str(e))
            return
        qty = self.qty.value()
        desc = f"{self.type_combo.currentText() or 'Game'} x {qty} @ {fmt_num(rate)}"
        note = self.note.text().strip()
        if note:
            desc += f" ({note})"
        self.result = (desc, qty * rate)
        self.accept()


class CenturyStartDialog(QDialog):
    """Naya century game: table, target, rate aur players chunna."""

    def __init__(self, parent, existing_names, default_target, default_rate):
        super().__init__(parent)
        self.setWindowTitle("New Century")
        self.setMinimumWidth(640)
        self.result = None

        self.table = QLineEdit("1")
        self.target = QSpinBox()
        self.target.setRange(10, 1000)
        self.target.setSingleStep(10)
        self.target.setValue(int(default_target))
        self.rate = QLineEdit(fmt_num(default_rate))
        self.new_name = QLineEdit()
        self.new_name.setPlaceholderText("Enter New Name")
        self.count = make_label("Selected players: 0", bold=True)

        self.listbox = QListWidget()
        self.listbox.setSelectionMode(QAbstractItemView.MultiSelection)
        self.listbox.addItems(existing_names)
        self.listbox.itemSelectionChanged.connect(self.update_count)

        form = QFormLayout()
        form.addRow("Table number:", self.table)
        form.addRow("Target score:", self.target)
        form.addRow(f"Rate per hour ({CURRENCY}):", self.rate)

        add_row_lay = QHBoxLayout()
        add_row_lay.addWidget(self.new_name)
        add_btn = QPushButton("+ Add")
        add_btn.clicked.connect(self.add_name)
        add_row_lay.addWidget(add_btn)
        self.new_name.returnPressed.connect(self.add_name)

        left = QVBoxLayout()
        left.addLayout(form)
        left.addSpacing(10)
        left.addWidget(QLabel("New player (if not in ledger):"))
        left.addLayout(add_row_lay)
        left.addStretch()
        left.addWidget(self.count)

        box = QGroupBox("Select Players (click to select / unselect)")
        bl = QVBoxLayout(box)
        bl.addWidget(self.listbox)

        top = QHBoxLayout()
        top.addLayout(left, 1)
        top.addWidget(box, 1)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(button_box(self, "Start Game", self.on_ok))

    def update_count(self):
        self.count.setText(f"Selected players: {len(self.listbox.selectedItems())}")

    def add_name(self):
        name = clean_name(self.new_name.text())
        if not name:
            return
        match = None
        for i in range(self.listbox.count()):
            if self.listbox.item(i).text().lower() == name.lower():
                match = self.listbox.item(i)
                break
        if match is None:
            self.listbox.addItem(name)
            match = self.listbox.item(self.listbox.count() - 1)
        match.setSelected(True)
        self.listbox.scrollToItem(match)
        self.new_name.clear()
        self.update_count()

    def on_ok(self):
        names = [i.text() for i in self.listbox.selectedItems()]
        if len(names) < 2:
            error(self, "Not Enough player", "minimum 2 players required.")
            return
        try:
            rate = parse_amount(self.rate.text(), allow_zero=True)
        except ValueError as e:
            error(self, "wrong entry", str(e))
            return
        self.result = {"table_no": self.table.text().strip() or "-", "target": self.target.value(),
                       "charge": rate, "names": names}
        self.accept()


class FinishDialog(QDialog):
    """Century khatam karte waqt: waqt ke hisaab se charge kis ke khata mein likhna hai."""

    def __init__(self, parent, game, players):
        super().__init__(parent)
        self.setWindowTitle("Finish Century")
        self.setMinimumWidth(440)
        self.result = None

        ranked = sorted(players, key=lambda p: -p["score"])
        lines = [f"{i}.  {p['name']}  -  {p['score']}" for i, p in enumerate(ranked, 1)]
        started = game["started_at"]
        calc = time_charge(started, game["hourly_rate"])
        try:
            secs = (datetime.now() - datetime.strptime(started, "%Y-%m-%d %H:%M:%S")).total_seconds()
        except (TypeError, ValueError):
            secs = 0
        text = ("\n".join(lines) + "\n\n"
                f"Started at: {fmt_dt(started)[11:]}   |   time passed: {fmt_duration(secs)}\n"
                f"Rate: {money(game['hourly_rate'])} per hour  =  {money(calc)}")

        self.amount = QLineEdit(fmt_num(calc))
        self.r_loser = QRadioButton("Loser wil pay (who have less scores than all)")
        self.r_all = QRadioButton("Divide in equal to all")
        self.r_none = QRadioButton("Don't enter in ledger (record only)")
        self.r_loser.setChecked(True)

        lay = QVBoxLayout(self)
        lay.addWidget(make_label(f"Table {game['table_no']}  -  Final scores", 13, True))
        scores = make_label(text, 12)
        lay.addWidget(scores)
        form = QFormLayout()
        form.addRow(f"Century charge ({CURRENCY}), could be changed:", self.amount)
        lay.addLayout(form)
        lay.addSpacing(6)
        for r in (self.r_loser, self.r_all, self.r_none):
            lay.addWidget(r)
        lay.addWidget(button_box(self, "Finish", self.on_ok))

    def on_ok(self):
        try:
            amount = parse_amount(self.amount.text(), allow_zero=True)
        except ValueError as e:
            error(self, "Wrong entry", str(e))
            return
        mode = "loser" if self.r_loser.isChecked() else ("all" if self.r_all.isChecked() else "none")
        self.result = (mode, amount)
        self.accept()


class HistoryDialog(QDialog):
    def __init__(self, parent, db):
        super().__init__(parent)
        self.setWindowTitle("Century History")
        self.resize(940, 480)
        tree = make_tree(["Finish time", "Table", "Winner", "Scores", "Charge (waqt)"],
                         widths=(160, 60, 140, 380, 200))
        tree.header().setStretchLastSection(True)
        for g in db.history_games(100):
            scores = "   |   ".join(f"{n} {s}" for n, s in g["players"])
            try:
                secs = (datetime.strptime(g["finished_at"], "%Y-%m-%d %H:%M:%S")
                        - datetime.strptime(g["started_at"], "%Y-%m-%d %H:%M:%S")).total_seconds()
                dur = f" ({fmt_duration(secs)})"
            except (TypeError, ValueError):
                dur = ""
            add_row(tree, (fmt_dt(g["finished_at"]), g["table_no"], ", ".join(g["winners"]),
                           scores, money(g["table_charge"]) + dur))
        lay = QVBoxLayout(self)
        lay.addWidget(tree)


# --------------------------------------------------------------------------------------
# TAB 1: KHATA
# --------------------------------------------------------------------------------------
class KhataTab(QWidget):
    def __init__(self, db, main):
        super().__init__()
        self.db = db
        self.main = main
        self.selected_cid = None
        self.build()
        self.refresh()

    def build(self):
        # ---- left: customers ----
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find name or Phone...")
        self.search.textChanged.connect(lambda _t: self.refresh_customers())
        self.sort = QComboBox()
        self.sort.addItems(["Name", "More Debt"])
        self.sort.currentIndexChanged.connect(lambda _i: self.refresh_customers())

        self.cust_tree = make_tree(["Naam", "Remaining"], widths=(190, 110), right_cols=(1,), stretch_col=0)
        self.cust_tree.itemSelectionChanged.connect(self.on_select)

        b_new = QPushButton("+ New Customer")
        b_new.setObjectName("primary")
        b_new.clicked.connect(self.new_customer)
        b_edit = QPushButton("Edit Naam / Phone")
        b_edit.clicked.connect(self.edit_customer)
        b_del = QPushButton("Delete Customer")
        b_del.setObjectName("danger")
        b_del.clicked.connect(self.delete_customer)

        left = QVBoxLayout()
        left.addWidget(make_label("Customers", 15, True))
        left.addWidget(self.search)
        sort_row = QHBoxLayout()
        sort_row.addWidget(QLabel("Sequence:"))
        sort_row.addWidget(self.sort, 1)
        left.addLayout(sort_row)
        left.addWidget(self.cust_tree, 1)
        left.addWidget(b_new)
        left.addWidget(b_edit)
        left.addWidget(b_del)
        left_w = QWidget()
        left_w.setLayout(left)
        left_w.setFixedWidth(340)

        # ---- right: ledger ----
        self.header = make_label("Select Customer from left", 17, True)
        self.balance_lab = make_label("", 15, True)
        self.totals_lab = make_label("", color=GREY)
        self.ledger_tree = make_tree(
            ["When", "Detail", f"Debt ({CURRENCY})", f"Received ({CURRENCY})", f"Remaining ({CURRENCY})"],
            widths=(150, 300, 105, 105, 115), right_cols=(2, 3, 4), stretch_col=1)

        b_game = QPushButton("Add Game")
        b_game.setObjectName("primary")
        b_game.clicked.connect(self.add_game)
        b_pay = QPushButton("Receive Payment")
        b_pay.clicked.connect(self.add_payment)
        b_other = QPushButton("Other Charges (chai / drink)")
        b_other.clicked.connect(self.add_other)
        b_eedit = QPushButton("Edit Entry")
        b_eedit.clicked.connect(self.edit_entry)
        b_edel = QPushButton("Delete Entry")
        b_edel.setObjectName("danger")
        b_edel.clicked.connect(self.delete_entry)

        actions = QHBoxLayout()
        for b in (b_game, b_pay, b_other):
            actions.addWidget(b)
        actions.addStretch()
        actions.addWidget(b_eedit)
        actions.addWidget(b_edel)

        right = QVBoxLayout()
        right.addWidget(self.header)
        right.addWidget(self.balance_lab)
        right.addWidget(self.totals_lab)
        right.addWidget(self.ledger_tree, 1)
        right.addLayout(actions)

        root = QHBoxLayout(self)
        root.addWidget(left_w)
        root.addLayout(right, 1)

    # ---- refresh ----
    def refresh(self):
        self.refresh_customers()
        self.show_ledger()

    def refresh_customers(self):
        self.cust_tree.blockSignals(True)
        self.cust_tree.clear()
        order = "balance" if self.sort.currentText() == "More Debt" else "name"
        select_item = None
        for r in self.db.list_customers(self.search.text(), order):
            color = RED if r["balance"] > 0.005 else (GREEN if r["balance"] < -0.005 else None)
            item = add_row(self.cust_tree, (r["name"], money(r["balance"])), data=r["id"], color=color)
            if r["id"] == self.selected_cid:
                select_item = item
        if select_item is not None:
            self.cust_tree.setCurrentItem(select_item)
            self.cust_tree.scrollToItem(select_item)
        self.cust_tree.blockSignals(False)

    def on_select(self):
        sel = self.cust_tree.selectedItems()
        self.selected_cid = sel[0].data(0, Qt.UserRole) if sel else None
        self.show_ledger()

    def show_ledger(self):
        self.ledger_tree.clear()
        cust = self.db.get_customer(self.selected_cid) if self.selected_cid is not None else None
        if cust is None:
            self.header.setText("Select Customers from left")
            self.balance_lab.setText("")
            self.totals_lab.setText("")
            return
        running = charges = payments = 0.0
        last = None
        for r in self.db.list_ledger(cust["id"]):
            running += r["amount"]
            if r["amount"] > 0:
                charges += r["amount"]
            else:
                payments += -r["amount"]
            last = add_row(self.ledger_tree, (
                fmt_dt(r["created_at"]), r["description"],
                fmt_num(r["amount"], True) if r["amount"] > 0 else "",
                fmt_num(-r["amount"], True) if r["amount"] < 0 else "",
                fmt_num(running, True)), data=r["id"])
        if last is not None:
            self.ledger_tree.scrollToItem(last)
        self.header.setText(cust["name"] + (f"   ({cust['phone']})" if cust["phone"] else ""))
        if running > 0.005:
            self.balance_lab.setText(f"Remaining (Debt): {money(running)}")
            set_label_color(self.balance_lab, RED)
        elif running < -0.005:
            self.balance_lab.setText(f"Receive Advance: {money(-running)}")
            set_label_color(self.balance_lab, GREEN)
        else:
            self.balance_lab.setText("Bill cleared")
            set_label_color(self.balance_lab, GREY)
        self.totals_lab.setText(f"Total debt Entered: {money(charges)}     Total Payment received: {money(payments)}")

    # ---- helpers ----
    def need_customer(self):
        if self.selected_cid is None or self.db.get_customer(self.selected_cid) is None:
            info(self, "Select customer", "Select Customer first from the left side.")
            return None
        return self.selected_cid

    def need_entry(self):
        sel = self.ledger_tree.selectedItems()
        if not sel:
            info(self, "Select Entry", "First select entry from the list below.")
            return None
        return sel[0].data(0, Qt.UserRole)

    # ---- customers ----
    def new_customer(self):
        name = ask_text(self, "New Customer", "Name of a customer:")
        if not name or not name.strip():
            return
        phone = ask_text(self, "New Customer", "Phone number (optional):") or ""
        try:
            self.selected_cid = self.db.add_customer(name, phone)
        except ValueError as e:
            error(self, "Cannot be done", str(e))
            return
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.refresh()

    def edit_customer(self):
        cid = self.need_customer()
        if cid is None:
            return
        cust = self.db.get_customer(cid)
        name = ask_text(self, "Customer Edit", "Name:", cust["name"])
        if not name or not name.strip():
            return
        phone = ask_text(self, "Customer Edit", "Phone:", cust["phone"])
        if phone is None:
            phone = cust["phone"]
        try:
            self.db.update_customer(cid, name, phone)
        except ValueError as e:
            error(self, "Cannot be done", str(e))
            return
        self.refresh()

    def delete_customer(self):
        cid = self.need_customer()
        if cid is None:
            return
        cust = self.db.get_customer(cid)
        bal = self.db.balance(cid)
        extra = f"\n\nRemaining {money(bal)}." if abs(bal) > 0.005 else ""
        if ask_yes(self, "Delete Customer",
                   f"'{cust['name']}' and its all details will be deleted permanently.{extra}\n\nconfirm?"):
            self.db.delete_customer(cid)
            self.selected_cid = None
            self.refresh()

    # ---- ledger actions ----
    def add_game(self):
        cid = self.need_customer()
        if cid is None:
            return
        dlg = GameDialog(self.window(), self.db.list_game_types())
        if dlg.exec_() == QDialog.Accepted and dlg.result:
            desc, total = dlg.result
            self.db.add_charge(cid, "game", desc, total)
            self.refresh()

    def add_payment(self):
        cid = self.need_customer()
        if cid is None:
            return
        bal = self.db.balance(cid)
        amount = ask_float(self, "Payment Received", f"Total payment received? ({CURRENCY})",
                           bal if bal > 0.005 else 0.0, 0.01)
        if amount is None:
            return
        self.db.add_payment(cid, amount)
        self.refresh()

    def add_other(self):
        cid = self.need_customer()
        if cid is None:
            return
        desc = ask_text(self, "Other Charges", "(jaise Chai, Cold drink, Cigarette):")
        if not desc or not desc.strip():
            return
        amount = ask_float(self, "More Charges", f"'{desc.strip()}' charges ({CURRENCY}):", 0.0, 0.01)
        if amount is None:
            return
        self.db.add_charge(cid, "other", desc.strip(), amount)
        self.refresh()

    def edit_entry(self):
        eid = self.need_entry()
        if eid is None:
            return
        entry = self.db.get_entry(eid)
        if entry is None:
            return
        desc = ask_text(self, "Edit Entry", "Detail:", entry["description"])
        if desc is None:
            return
        amount = ask_float(self, "Edit Entry", f"price ({CURRENCY}):", abs(entry["amount"]), 0.01)
        if amount is None:
            return
        self.db.update_entry(eid, desc.strip(), amount)
        self.refresh()

    def delete_entry(self):
        eid = self.need_entry()
        if eid is None:
            return
        if ask_yes(self, "Delete Entry", "Delete this Entry?"):
            self.db.delete_entry(eid)
            self.refresh()


# --------------------------------------------------------------------------------------
# TAB 2: CENTURY
# --------------------------------------------------------------------------------------
class CenturyTab(QWidget):
    def __init__(self, db, main):
        super().__init__()
        self.db = db
        self.main = main
        self.game_ids = {}
        self.announced = set()
        self.build()
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(30000)

    def build(self):
        self.game_combo = QComboBox()
        self.game_combo.setMinimumWidth(300)
        self.game_combo.activated.connect(lambda _i: self.refresh_board())

        b_new = QPushButton("New Century")
        b_new.setObjectName("primary")
        b_new.clicked.connect(self.start_game)
        b_add = QPushButton("Add Player")
        b_add.clicked.connect(self.add_player)
        b_fin = QPushButton("Finish")
        b_fin.clicked.connect(self.finish_game)
        b_can = QPushButton("Cancel Game")
        b_can.setObjectName("danger")
        b_can.clicked.connect(self.cancel_game)
        b_his = QPushButton("History")
        b_his.clicked.connect(self.show_history)

        top = QHBoxLayout()
        top.addWidget(make_label("Running game:", 12, True))
        top.addWidget(self.game_combo)
        for b in (b_new, b_add, b_fin, b_can):
            top.addWidget(b)
        top.addStretch()
        top.addWidget(b_his)

        self.info_lab = make_label("", 11, True)

        self.board_box = QGroupBox("Scoreboard  (Click on ball Number = Score add)")
        self.board_lay = QVBoxLayout(self.board_box)

        self.events_tree = make_tree(["Time", "Player", "Points"], widths=(80, 120, 60), right_cols=(2,))
        side = QGroupBox("Recent Scores")
        side.setFixedWidth(300)
        sl = QVBoxLayout(side)
        sl.addWidget(self.events_tree)

        middle = QHBoxLayout()
        middle.addWidget(self.board_box, 1)
        middle.addWidget(side)

        b_undo = QPushButton("Undo (will return recent scores)")
        b_undo.clicked.connect(self.undo)
        self.status_lab = make_label("", 12, True)
        bottom = QHBoxLayout()
        bottom.addWidget(b_undo)
        bottom.addSpacing(16)
        bottom.addWidget(self.status_lab, 1)

        root = QVBoxLayout(self)
        root.addLayout(top)
        root.addWidget(self.info_lab)
        root.addLayout(middle, 1)
        root.addLayout(bottom)

    # ---- refresh ----
    def info_text(self, game, n_players):
        try:
            secs = (datetime.now() - datetime.strptime(game["started_at"], "%Y-%m-%d %H:%M:%S")).total_seconds()
        except (TypeError, ValueError):
            secs = 0
        due = time_charge(game["started_at"], game["hourly_rate"])
        return (f"Table {game['table_no']}   |   Target: {game['target']}   |   Players: {n_players}\n"
                f"Started at: {fmt_dt(game['started_at'])[11:]}   |   Passed time: {fmt_duration(secs)}   |   "
                f"Rate: {money(game['hourly_rate'])} per hour   |   Total price: {money(due)}")

    def tick(self):  # har 30 second baad guzra waqt aur charge taaza karo
        gid = self.current_gid()
        game = self.db.get_game(gid) if gid is not None else None
        if game is not None:
            self.info_lab.setText(self.info_text(game, len(self.db.players_with_scores(gid))))

    def refresh(self, select_id=None):
        self.refresh_games(select_id)
        self.refresh_board()

    def current_gid(self):
        return self.game_ids.get(self.game_combo.currentText())

    def refresh_games(self, select_id=None):
        keep = select_id if select_id is not None else self.current_gid()
        self.game_ids = {}
        labels = []
        for g in self.db.list_active_games():
            label = f"Table {g['table_no']}  -  Game #{g['id']}  ({g['n_players']} players)"
            self.game_ids[label] = g["id"]
            labels.append(label)
        self.game_combo.clear()
        self.game_combo.addItems(labels)
        for i, label in enumerate(labels):
            if self.game_ids[label] == keep:
                self.game_combo.setCurrentIndex(i)

    def refresh_board(self, note=""):
        clear_layout(self.board_lay)
        self.events_tree.clear()
        gid = self.current_gid()
        game = self.db.get_game(gid) if gid is not None else None
        if game is None:
            lab = make_label("There is no century game running.\n\n"
                             "Click on 'New Century' and select players.", 13)
            lab.setAlignment(Qt.AlignCenter)
            self.board_lay.addWidget(lab)
            self.info_lab.setText("")
            self.status_lab.setText("")
            return
        players = self.db.players_with_scores(gid)
        top = max((p["score"] for p in players), default=0)
        self.info_lab.setText(self.info_text(game, len(players)))

        for p in players:
            row = QHBoxLayout()
            lead = p["score"] == top and top > 0
            name = make_label(p["name"], 15, True)
            name.setFixedWidth(170)
            score = make_label(str(p["score"]), 24, True, GREEN if lead else "#222222")
            score.setFixedWidth(80)
            score.setAlignment(Qt.AlignCenter)
            row.addWidget(name)
            row.addWidget(score)
            for pts, ball, bg, fg in BALLS:
                b = QPushButton(str(pts))
                b.setFixedSize(46, 40)
                b.setToolTip(ball)
                b.setStyleSheet(
                    f"QPushButton {{ background: {bg}; color: {fg}; font-size: 16px; font-weight: bold;"
                    f" border: 2px solid rgba(0,0,0,70); border-radius: 20px; padding: 0; }}"
                    f"QPushButton:hover {{ border: 2px solid #ffffff; }}"
                    f"QPushButton:pressed {{ border: 2px solid #000000; }}")
                b.clicked.connect(lambda _c=False, pid=p["id"], v=pts: self.add_points(pid, v))
                row.addWidget(b)
            custom = QPushButton("Custom")
            custom.clicked.connect(lambda _c=False, pid=p["id"], n=p["name"]: self.custom_points(pid, n))
            row.addSpacing(8)
            row.addWidget(custom)
            if p["score"] >= game["target"]:
                row.addWidget(make_label("TARGET COMPLETED", 12, True, GREEN))
            row.addStretch()
            holder = QFrame()
            holder.setLayout(row)
            holder.setFrameShape(QFrame.NoFrame)
            self.board_lay.addWidget(holder)
        self.board_lay.addStretch()

        for e in self.db.recent_events(gid, 15):
            add_row(self.events_tree, (fmt_dt(e["created_at"])[11:], e["name"], f"{e['points']:+d}"))

        if top > 0:
            leaders = ", ".join(p["name"] for p in players if p["score"] == top)
            left = game["target"] - top
            msg = f"Next: {leaders} ({top})"
            msg += (f"  -  in target {left} remaining" if left > 0
                    else "  -  TARGET COMPLETED! Click on 'Finish' button to close century.")
        else:
            msg = "Till no score."
        self.status_lab.setText(msg + (f"      [{note}]" if note else ""))

    # ---- scoring ----
    def add_points(self, player_id, points):
        try:
            self.db.add_score(player_id, points)
        except ValueError as e:
            error(self, "Cannot be done", str(e))
            return
        self.refresh_board()
        self.check_target(player_id)

    def custom_points(self, player_id, name):
        pts, ok = QInputDialog.getInt(self, "Custom score",
                                      f"Enter the points of {name} \n(Minus scores will be acceptable, example foul of -4.):",
                                      0, -500, 500)
        if not ok or pts == 0:
            return
        self.add_points(player_id, pts)

    def check_target(self, player_id):
        gid = self.current_gid()
        game = self.db.get_game(gid) if gid is not None else None
        if game is None:
            return
        for p in self.db.players_with_scores(gid):
            if p["id"] == player_id and p["score"] >= game["target"] and (gid, player_id) not in self.announced:
                self.announced.add((gid, player_id))
                info(self, "Target Completed!",
                     f"{p['name']} has completed the target = {game['target']} and scored = ({p['score']}).\n\n"
                     "Want to close the game click on 'Finish' button.")

    def undo(self):
        gid = self.current_gid()
        if gid is None:
            return
        removed = self.db.undo_last(gid)
        if removed is None:
            self.refresh_board("Nothing to return")
        else:
            self.refresh_board(f"return: {removed['name']} {removed['points']:+d}")

    # ---- game actions ----
    def start_game(self):
        names = [c["name"] for c in self.db.list_customers()]
        dlg = CenturyStartDialog(self.window(), names,
                                 int(self.db.get_setting("century_target", DEFAULT_SETTINGS["century_target"])),
                                 float(self.db.get_setting("century_hourly_rate",
                                                           DEFAULT_SETTINGS["century_hourly_rate"])))
        if dlg.exec_() != QDialog.Accepted or not dlg.result:
            return
        res = dlg.result
        try:
            gid = self.db.create_century(res["table_no"], res["target"], res["charge"], res["names"])
        except ValueError as e:
            error(self, "Cannot be done", str(e))
            return
        self.refresh(select_id=gid)
        self.main.refresh_khata()

    def add_player(self):
        gid = self.current_gid()
        if gid is None:
            info(self, "Select Game", "First select a century game or start.")
            return
        name = ask_text(self, "Add Player", "New player name:")
        if not name or not name.strip():
            return
        try:
            self.db.add_player(gid, name)
        except ValueError as e:
            error(self, "Cannot be done", str(e))
            return
        self.refresh(select_id=gid)
        self.main.refresh_khata()

    def finish_game(self):
        gid = self.current_gid()
        if gid is None:
            info(self, "Select Game", "First Select Century game.")
            return
        game = self.db.get_game(gid)
        dlg = FinishDialog(self.window(), game, self.db.players_with_scores(gid))
        if dlg.exec_() != QDialog.Accepted or not dlg.result:
            return
        mode, amount = dlg.result
        try:
            summary = self.db.finish_century(gid, mode, amount)
        except ValueError as e:
            error(self, "Cannot be done", str(e))
            return
        msg = f"Winner: {', '.join(summary['winners'])} ({summary['top']})"
        if summary["payers"]:
            msg += (f"\n\nEntered in ledger: {', '.join(summary['payers'])}"
                    f"\nEvery players {money(summary['share'])}")
        info(self, "Century Finished!", msg)
        self.refresh()
        self.main.refresh_khata()

    def cancel_game(self):
        gid = self.current_gid()
        if gid is None:
            return
        if ask_yes(self, "Cancel Game",
                   "This game will be canceled and no record will be entered in ledger.\n\nConfirm it?"):
            self.db.cancel_century(gid)
            self.refresh()

    def show_history(self):
        HistoryDialog(self.window(), self.db).exec_()


# --------------------------------------------------------------------------------------
# TAB 3: REPORT
# --------------------------------------------------------------------------------------
class ReportTab(QWidget):
    PERIODS = ["Today", "Yesterday", "This Week", "This Month", "All"]
    KIND_NAMES = {"game": "Games", "century": "Century", "other": "Other"}

    def __init__(self, db, main):
        super().__init__()
        self.db = db
        self.main = main
        self.build()
        self.refresh()

    def build(self):
        self.period = QComboBox()
        self.period.addItems(self.PERIODS)
        self.period.currentIndexChanged.connect(lambda _i: self.refresh())
        b_csv = QPushButton("Export to CSV")
        b_csv.clicked.connect(self.export_csv)
        b_bak = QPushButton("Take Backup")
        b_bak.clicked.connect(self.backup)

        top = QHBoxLayout()
        top.addWidget(make_label("Duration:", 12, True))
        top.addWidget(self.period)
        top.addStretch()
        top.addWidget(b_bak)
        top.addWidget(b_csv)

        self.charges_lab = make_label("", 18, True)
        self.payments_lab = make_label("", 18, True)
        self.outstanding_lab = make_label("", 18, True)
        cards = QHBoxLayout()
        for title, lab in (("Debt in this duration / charges", self.charges_lab),
                           ("Payment received in this duration", self.payments_lab),
                           ("Total Debt till now (All customers)", self.outstanding_lab)):
            box = QGroupBox(title)
            bl = QVBoxLayout(box)
            bl.addWidget(lab)
            cards.addWidget(box, 1)

        self.kinds_lab = make_label("")

        self.entries_tree = make_tree(["When", "Customer", "Detail", "Debt", "Received"],
                                      widths=(150, 130, 240, 85, 85), right_cols=(3, 4), stretch_col=2)
        left = QGroupBox("Entries")
        ll = QVBoxLayout(left)
        ll.addWidget(self.entries_tree)

        self.debt_tree = make_tree(["Name", "Remaining"], widths=(150, 100), right_cols=(1,), stretch_col=0)
        right = QGroupBox("Top 10 Borrowers")
        right.setFixedWidth(300)
        rl = QVBoxLayout(right)
        rl.addWidget(self.debt_tree)

        body = QHBoxLayout()
        body.addWidget(left, 1)
        body.addWidget(right)

        root = QVBoxLayout(self)
        root.addLayout(top)
        root.addLayout(cards)
        root.addWidget(self.kinds_lab)
        root.addLayout(body, 1)

    def refresh(self):
        start, end = period_range(self.period.currentText())
        s = self.db.summary(start, end)
        self.charges_lab.setText(money(s["charges"]))
        self.payments_lab.setText(money(s["payments"]))
        self.outstanding_lab.setText(money(self.db.outstanding_total()))
        parts = [f"{self.KIND_NAMES.get(k, k)}: {money(v)}" for k, v in sorted(s["by_kind"].items())]
        self.kinds_lab.setText("Charges detail -  " + ("   |   ".join(parts) if parts else "No Entry")
                               + f"      ({s['entries']} entries)")
        self.entries_tree.clear()
        for r in self.db.ledger_between(start, end):
            add_row(self.entries_tree, (
                fmt_dt(r["created_at"]), r["name"], r["description"],
                fmt_num(r["amount"], True) if r["amount"] > 0 else "",
                fmt_num(-r["amount"], True) if r["amount"] < 0 else ""))
        self.debt_tree.clear()
        for r in self.db.top_debtors(10):
            add_row(self.debt_tree, (r["name"], money(r["balance"])), color=RED)

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Balances CSV", "snooker_records.csv", "CSV file (*.csv)")
        if not path:
            return
        try:
            n = self.db.export_balances_csv(path)
        except OSError as e:
            error(self, "Not Exported", str(e))
            return
        info(self, "Exported Successfuly", f"{n} Customers Record saved successfuly:\n{path}")

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Backup", f"snooker_backup_{date.today().isoformat()}.db", "Database file (*.db)")
        if not path:
            return
        try:
            self.db.backup_to(path)
        except (OSError, sqlite3.Error) as e:
            error(self, "Backup failed", str(e))
            return
        info(self, "Backup successful", f"Backup is saved:\n{path}")


# --------------------------------------------------------------------------------------
# TAB 4: AI ASSISTANT
# --------------------------------------------------------------------------------------
class PermissionBridge(QObject):
    """Worker thread se GUI thread par permission dialog dikhata hai (thread-safe, busy-loop nahi)."""
    ask_signal = pyqtSignal(str, str, object)

    def __init__(self, parent_widget):
        super().__init__(parent_widget)  # GUI thread mein banta hai, isliye slot bhi GUI thread mein chalta hai
        self.parent_widget = parent_widget
        self.pending = []
        self.closed = False
        self.ask_signal.connect(self._show_dialog)

    def _show_dialog(self, title, details, holder):
        try:
            if self.closed:
                holder["ok"] = False
                return
            reply = QMessageBox.question(
                self.parent_widget.window(),
                f"Permission Required - {title}",
                f"The AI agent wants to perform the following action:\n\n{details}\n\nDo you allow this?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            holder["ok"] = (reply == QMessageBox.Yes)
        finally:
            holder["event"].set()

    def ask(self, title: str, details: str) -> bool:  # worker thread se call hota hai
        if self.closed:
            return False
        holder = {"ok": False, "event": threading.Event()}
        self.pending.append(holder)
        try:
            self.ask_signal.emit(title, details, holder)
            holder["event"].wait()
        finally:
            if holder in self.pending:
                self.pending.remove(holder)
        return holder["ok"]

    def shutdown(self):
        self.closed = True
        for h in list(self.pending):
            h["ok"] = False
            h["event"].set()


class AgentWorkerThread(QThread):
    finished_reply = pyqtSignal(object, str)   # (poori history, aakhri text)
    failed_reply = pyqtSignal(str)

    def __init__(self, agent, messages):
        super().__init__()
        self.agent = agent
        self.messages = messages

    def run(self):
        try:
            result = self.agent.invoke({"messages": self.messages})
            self.finished_reply.emit(result.get("messages", self.messages), extract_agent_text(result))
        except Exception as exc:  # network / API / model errors
            self.failed_reply.emit(str(exc))


class AgentTab(QWidget):
    EXAMPLES = ("Add Customers, Delete Customers  |  Change Records  |  "
                "Export to csv | And ask anything you want")

    def __init__(self, db, main):
        super().__init__()
        self.db = db
        self.main = main
        self.agent = None
        self.worker = None
        self.history = []
        self.model_name = get_ai_model()
        self.bridge = PermissionBridge(self)
        self.build()
        self.add_system("Ready. You can ask questions about Ledger, century, report, CSV export or backup. "
                        "I ask your permission before doing anything.")

    def build(self):
        head = QGroupBox("AI Database Assistant (permission-protected)")
        hl = QVBoxLayout(head)
        self.model_lab = make_label("", 9, color=GREY)
        self.update_model_label()
        hl.addWidget(self.model_lab)
        hl.addWidget(make_label(self.EXAMPLES, 9, color=GREY))

        self.chat = QTextEdit()
        self.chat.setObjectName("chat")
        self.chat.setReadOnly(True)

        self.input = QLineEdit()
        self.input.setPlaceholderText("e.g., Add 300 Payment in bilals record...")
        self.input.returnPressed.connect(self.send_prompt)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("primary")
        self.send_btn.clicked.connect(self.send_prompt)
        self.new_btn = QPushButton("New Chat")
        self.new_btn.clicked.connect(self.new_chat)
        self.status = make_label("", 10, color=GREY)

        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(self.send_btn)
        row.addWidget(self.new_btn)

        root = QVBoxLayout(self)
        root.addWidget(head)
        root.addWidget(self.chat, 1)
        root.addWidget(self.status)
        root.addLayout(row)

    # ---- chat helpers ----
    def _append(self, who, color, text):
        safe = html.escape(text).replace("\n", "<br>")
        self.chat.append(f"<b style='color:{color};'>{who}:</b> {safe}<br>")

    def add_system(self, text):
        self._append("System", GREY, text)

    def set_busy(self, busy):
        self.send_btn.setEnabled(not busy)
        self.input.setEnabled(not busy)
        self.new_btn.setEnabled(not busy)
        self.status.setText("AI is thinking... (Reply if permission is asked)" if busy else "")
        if not busy:
            self.input.setFocus()

    def new_chat(self):
        if self.worker and self.worker.isRunning():
            return
        self.history = []
        self.chat.clear()
        self.add_system("New Chat Started. Old Chat is deleted.")

    # ---- sending ----
    def send_prompt(self):
        prompt = self.input.text().strip()
        if not prompt or (self.worker and self.worker.isRunning()):
            return
        if self.agent is None:
            try:
                self.agent = build_snooker_agent(model=self.model_name, db_path=self.db.path,
                                                 backup_dir=BACKUP_DIR, permission_callback=self.bridge.ask)
            except Exception as exc:
                self._append("Init Error", RED, str(exc))
                return
        self.input.clear()
        self._append("You", GREEN, prompt)
        self.set_busy(True)
        messages = list(self.history) + [{"role": "user", "content": prompt}]
        self.worker = AgentWorkerThread(self.agent, messages)
        self.worker.finished_reply.connect(self.on_reply)
        self.worker.failed_reply.connect(self.on_error)
        self.worker.start()

    def on_reply(self, messages, text):
        self.history = list(messages)
        self._append("Agent", "#1e293b", text or "(khali jawab)")
        self.set_busy(False)
        self.main.refresh_all()  # agent ne database badla ho sakta hai, saare tabs taaza karo

    def on_error(self, err):
        self._append("Error", RED, err)
        self.set_busy(False)
        self.main.refresh_all()

    def update_model_label(self):
        _key, source = get_ai_api_key()
        key_txt = {"saved": "key: saved in Settings", ".env": "key: from .env", "none": "key: NOT SET"}[source]
        self.model_lab.setText(f"Model: {self.model_name}     |     {key_txt}     |     DB: {self.db.path}")

    def reload_config(self):
        """Settings mein model / key badli to agent agli baar naye config se banega (chat history bachi rehti hai)."""
        self.agent = None
        self.model_name = get_ai_model()
        self.update_model_label()

    def shutdown(self):
        self.bridge.shutdown()
        if self.worker and self.worker.isRunning():
            self.worker.wait(5000)


# --------------------------------------------------------------------------------------
# TAB 5: SETTINGS
# --------------------------------------------------------------------------------------
class SettingsTab(QWidget):
    def __init__(self, db, main):
        super().__init__()
        self.db = db
        self.main = main
        self.build()
        self.refresh()

    def build(self):
        self.types_tree = make_tree(["Game", f"Rate ({CURRENCY} per game)"], widths=(240, 150),
                                    right_cols=(1,), stretch_col=0)
        b_add = QPushButton("+ New Game")
        b_add.setObjectName("primary")
        b_add.clicked.connect(self.add_type)
        b_edit = QPushButton("Edit")
        b_edit.clicked.connect(self.edit_type)
        b_del = QPushButton("Delete")
        b_del.setObjectName("danger")
        b_del.clicked.connect(self.delete_type)
        row = QHBoxLayout()
        for b in (b_add, b_edit, b_del):
            row.addWidget(b)
        row.addStretch()

        left = QGroupBox("Rate of Game")
        ll = QVBoxLayout(left)
        ll.addWidget(self.types_tree)
        ll.addLayout(row)

        self.club = QLineEdit()
        self.target = QSpinBox()
        self.target.setRange(1, 10000)
        self.rate = QLineEdit()
        form = QFormLayout()
        form.addRow("Name of Club:", self.club)
        form.addRow("Century default target:", self.target)
        form.addRow(f"Century rate per hour ({CURRENCY}):", self.rate)
        b_save = QPushButton("Save")
        b_save.setObjectName("primary")
        b_save.clicked.connect(self.save)
        note = QLabel(f"Data file:\n{self.db.path}\n\n Backup of everyday records is made automaticaly in the 'backups' folder\n"
                      "of (recent 30 days).")
        note.setStyleSheet(f"color: {GREY};")
        note.setWordWrap(True)

        right = QGroupBox("Century and club")
        right.setFixedWidth(430)
        rl = QVBoxLayout(right)
        rl.addLayout(form)
        rl.addWidget(b_save, 0, Qt.AlignLeft)
        rl.addSpacing(20)
        rl.addWidget(note)

        # ---- AI Agent (Gemini): model + API key ----
        ai_box = QGroupBox("AI Agent (Gemini)")
        ai_box.setFixedWidth(430)
        self.ai_model = QComboBox()
        self.ai_model.setEditable(True)           # preset chuno ya apna model naam khud likho
        self.ai_model.addItems(AI_MODEL_PRESETS)
        self.ai_key = QLineEdit()
        self.ai_key.setEchoMode(QLineEdit.Password)
        self.ai_key.setPlaceholderText("Paste new API key here")
        self.ai_show = QCheckBox("Show key")
        self.ai_show.toggled.connect(
            lambda on: self.ai_key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        self.ai_status = QLabel()
        self.ai_status.setWordWrap(True)
        self.ai_status.setStyleSheet(f"color: {GREY};")
        b_ai_save = QPushButton("Save AI Settings")
        b_ai_save.setObjectName("primary")
        b_ai_save.clicked.connect(self.save_ai)
        b_ai_clear = QPushButton("Remove Saved Key")
        b_ai_clear.setObjectName("danger")
        b_ai_clear.clicked.connect(self.clear_ai_key)

        ai_form = QFormLayout()
        ai_form.addRow("Model:", self.ai_model)
        ai_form.addRow("New API key:", self.ai_key)
        ai_form.addRow("", self.ai_show)
        ai_btns = QHBoxLayout()
        ai_btns.addWidget(b_ai_save)
        ai_btns.addWidget(b_ai_clear)
        ai_btns.addStretch()
        al = QVBoxLayout(ai_box)
        al.addLayout(ai_form)
        al.addLayout(ai_btns)
        al.addWidget(self.ai_status)

        right_col = QVBoxLayout()
        right_col.addWidget(right)
        right_col.addWidget(ai_box)
        right_col.addStretch()

        root = QHBoxLayout(self)
        root.addWidget(left, 1)
        root.addLayout(right_col)
        self.load_ai_fields()

    # ---- AI settings (alag file mein save hoti hain, jab tak aap na badlo wahi rehti hain) ----
    @staticmethod
    def _mask(key):
        return ("*" * 8 + key[-4:]) if len(key) > 8 else "****"

    def load_ai_fields(self):
        self.ai_model.setCurrentText(get_ai_model())
        self.ai_key.clear()
        key, source = get_ai_api_key()
        if source == "saved":
            line = f"API key: saved ({self._mask(key)}). Naya paste karoge to purani badal jayegi."
        elif source == ".env":
            line = "API key: .env / environment se aa rahi hai (app mein save nahi). Yahan save karoge to wo use hogi."
        else:
            line = "API key: abhi set nahi hai."
        self.ai_status.setText(line + f"\nSaved in: {AI_CONFIG_PATH}\n"
                               "(Ye database mein nahi, is liye backup files mein key nahi jati.)")

    def save_ai(self):
        model = clean_name(self.ai_model.currentText())
        if not model:
            error(self, "Wrong entry", "Model ka naam likho.")
            return
        cfg = read_ai_config()
        cfg["model"] = model
        new_key = "".join(self.ai_key.text().split())  # paste ke saath aayi spaces / new line hata do
        if new_key:  # khali chhora to purani saved key waisi hi rehti hai
            cfg["api_key"] = new_key
        try:
            write_ai_config(cfg)
        except OSError as e:
            error(self, "Not saved", str(e))
            return
        self.main.agent_tab.reload_config()
        self.load_ai_fields()
        info(self, "Saved Successfuly", "AI settings saved. Ye ab tak wahi rahengi jab tak aap na badlo.")

    def clear_ai_key(self):
        cfg = read_ai_config()
        if not cfg.get("api_key"):
            info(self, "Remove Key", "Koi saved key nahi hai.")
            return
        if not ask_yes(self, "Remove Saved Key", "Saved API key delete kar den?"):
            return
        cfg.pop("api_key", None)
        try:
            write_ai_config(cfg)
        except OSError as e:
            error(self, "Not saved", str(e))
            return
        self.main.agent_tab.reload_config()
        self.load_ai_fields()

    def refresh(self):
        self.club.setText(self.db.get_setting("club_name", DEFAULT_SETTINGS["club_name"]))
        self.target.setValue(int(self.db.get_setting("century_target", DEFAULT_SETTINGS["century_target"])))
        self.rate.setText(fmt_num(float(self.db.get_setting("century_hourly_rate",
                                                            DEFAULT_SETTINGS["century_hourly_rate"]))))
        self.types_tree.clear()
        for t in self.db.list_game_types():
            add_row(self.types_tree, (t["name"], fmt_num(t["rate"], True)), data=t["id"])
        self.main.update_title()

    def selected_type(self):
        sel = self.types_tree.selectedItems()
        if not sel:
            info(self, "Select Game", "First select game from the list.")
            return None
        return sel[0].data(0, Qt.UserRole)

    def add_type(self):
        name = ask_text(self, "New Game", "Name of Game (e.g. Snooker Frame):")
        if not name or not name.strip():
            return
        rate = ask_float(self, "Rate", f"'{name.strip()}' rate of ({CURRENCY} per game):")
        if rate is None:
            return
        try:
            self.db.save_game_type(name, rate)
        except ValueError as e:
            error(self, "Cannot be done", str(e))
            return
        self.refresh()

    def edit_type(self):
        tid = self.selected_type()
        if tid is None:
            return
        cur = next((t for t in self.db.list_game_types() if t["id"] == tid), None)
        if cur is None:
            return
        name = ask_text(self, "Game Edit", "Name:", cur["name"])
        if not name or not name.strip():
            return
        rate = ask_float(self, "Game Edit", f"Rate ({CURRENCY}):", cur["rate"])
        if rate is None:
            return
        try:
            self.db.save_game_type(name, rate, tid)
        except ValueError as e:
            error(self, "Cannot be done", str(e))
            return
        self.refresh()

    def delete_type(self):
        tid = self.selected_type()
        if tid is None:
            return
        if ask_yes(self, "Delete Game", "Remove this game from the list?\n(Cannot reflects in the old entries.)"):
            self.db.delete_game_type(tid)
            self.refresh()

    def save(self):
        try:
            rate = parse_amount(self.rate.text(), allow_zero=True)
        except ValueError as e:
            error(self, "Wrong entry", str(e))
            return
        self.db.set_setting("century_target", self.target.value())
        self.db.set_setting("century_hourly_rate", fmt_num(rate))
        self.db.set_setting("club_name", clean_name(self.club.text()) or DEFAULT_SETTINGS["club_name"])
        self.main.update_title()
        info(self, "Saved Successfuly", "Settings saved.")


# --------------------------------------------------------------------------------------
# MAIN WINDOW
# --------------------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self, db_path=DB_PATH, backup_dir=BACKUP_DIR):
        super().__init__()
        self.db = Database(db_path)
        try:
            self.db.auto_backup(backup_dir)
        except (OSError, sqlite3.Error):
            pass
        self.resize(1250, 780)
        self.setMinimumSize(1050, 660)
        self.update_title()

        self.tabs = QTabWidget()
        self.khata_tab = KhataTab(self.db, self)
        self.century_tab = CenturyTab(self.db, self)
        self.report_tab = ReportTab(self.db, self)
        self.agent_tab = AgentTab(self.db, self)
        self.settings_tab = SettingsTab(self.db, self)
        self.tabs.addTab(self.khata_tab, "Ledger")
        self.tabs.addTab(self.century_tab, "Century")
        self.tabs.addTab(self.report_tab, "Reports")
        self.tabs.addTab(self.agent_tab, "AI Agent")
        self.tabs.addTab(self.settings_tab, "Settings")
        self.tabs.currentChanged.connect(self.on_tab_change)
        self.setCentralWidget(self.tabs)

    def update_title(self):
        self.setWindowTitle(f"{self.db.get_setting('club_name', 'Snooker Club')}  -  {APP_NAME}")

    def refresh_khata(self):
        self.khata_tab.refresh()

    def refresh_all(self):
        """AI agent ke database badalne ke baad har tab dobara load karo."""
        self.khata_tab.refresh()
        self.century_tab.refresh()
        self.report_tab.refresh()
        self.settings_tab.refresh()

    def on_tab_change(self, _index):
        tab = self.tabs.currentWidget()
        if hasattr(tab, "refresh"):
            tab.refresh()

    def closeEvent(self, event):
        try:
            self.agent_tab.shutdown()
            self.db.close()
        finally:
            event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    win = MainWindow()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
