"""
Sara Express LLC - Driver Settlement Software
Universal Database Layer supporting:
- Managed Cloud PostgreSQL (Neon / Supabase / Render Postgres via DATABASE_URL)
- Local SQLite (offline & development fallback)
"""

import sqlite3
import os
import sys
import shutil
import re
from decimal import Decimal, ROUND_HALF_UP

DATABASE_URL = os.environ.get("DATABASE_URL")
if DATABASE_URL and (DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")):
    USE_POSTGRES = True
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
else:
    USE_POSTGRES = False

if getattr(sys, 'frozen', False):
    app_dir = os.path.dirname(sys.executable)
    DB_PATH = os.path.join(app_dir, "settlements.db")
    if not os.path.exists(DB_PATH):
        bundled_db = os.path.join(getattr(sys, '_MEIPASS', app_dir), "settlements.db")
        if os.path.exists(bundled_db):
            try:
                shutil.copy2(bundled_db, DB_PATH)
            except Exception:
                pass
else:
    DB_PATH = os.path.join(os.path.dirname(__file__), "settlements.db")


# SmartRow provides identical dual dict-like & tuple-index access like sqlite3.Row
class SmartRow:
    def __init__(self, row_dict):
        self._dict = dict(row_dict) if row_dict else {}
        self._list = list(self._dict.values())

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._list[key]
        return self._dict[key]

    def get(self, key, default=None):
        return self._dict.get(key, default)

    def keys(self):
        return self._dict.keys()

    def values(self):
        return self._dict.values()

    def items(self):
        return self._dict.items()

    def __iter__(self):
        return iter(self._dict)

    def __contains__(self, key):
        return key in self._dict

    def __repr__(self):
        return repr(self._dict)


def _translate_sql_for_pg(sql: str) -> str:
    s = sql.strip()
    if s.upper().startswith("PRAGMA"):
        return "-- IGNORED PRAGMA"

    # Translate SQLite strftime calls to standard SUBSTR
    s = re.sub(r"strftime\s*\(\s*['\"]%Y['\"]\s*,\s*([a-zA-Z0-9_\.]+)\s*\)", r"SUBSTR(\1, 1, 4)", s, flags=re.IGNORECASE)
    s = re.sub(r"strftime\s*\(\s*['\"]%Y-%m['\"]\s*,\s*([a-zA-Z0-9_\.]+)\s*\)", r"SUBSTR(\1, 1, 7)", s, flags=re.IGNORECASE)
    s = re.sub(r"strftime\s*\(\s*['\"]%m['\"]\s*,\s*([a-zA-Z0-9_\.]+)\s*\)", r"SUBSTR(\1, 6, 2)", s, flags=re.IGNORECASE)
    s = re.sub(r"strftime\s*\(\s*['\"]%d['\"]\s*,\s*([a-zA-Z0-9_\.]+)\s*\)", r"SUBSTR(\1, 9, 2)", s, flags=re.IGNORECASE)
    s = re.sub(r"datetime\s*\(\s*['\"]now['\"]\s*\)", "CURRENT_TIMESTAMP", s, flags=re.IGNORECASE)

    # Handle INSERT OR REPLACE INTO settings
    if "INSERT OR REPLACE INTO SETTINGS" in s.upper():
        s = s.replace("INSERT OR REPLACE INTO", "INSERT INTO", 1)
        if "ON CONFLICT" not in s.upper():
            s = s.rstrip("; ") + " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
    elif "INSERT OR REPLACE INTO" in s.upper():
        s = s.replace("INSERT OR REPLACE INTO", "INSERT INTO", 1)
        if "ON CONFLICT" not in s.upper() and "(ID," in s.upper():
            s = s.rstrip("; ") + " ON CONFLICT (id) DO NOTHING"

    # Replace '?' with '%s' outside quotes
    in_quote = False
    quote_char = None
    res = []
    for ch in s:
        if ch in ("'", '"'):
            if not in_quote:
                in_quote = True
                quote_char = ch
            elif quote_char == ch:
                in_quote = False
                quote_char = None
            res.append(ch)
        elif ch == '?' and not in_quote:
            res.append('%s')
        else:
            res.append(ch)
    return "".join(res)


class PostgresCursorWrapper:
    def __init__(self, raw_cursor):
        self._cur = raw_cursor
        self._lastrowid = None

    def execute(self, sql, params=None):
        sql = _translate_sql_for_pg(sql)
        if sql.startswith("-- IGNORED"):
            return self

        # Automatically append RETURNING id for primary table inserts if lastrowid is needed
        is_insert = sql.strip().upper().startswith("INSERT INTO")
        needs_returning = is_insert and ("RETURNING" not in sql.upper()) and any(
            t in sql.upper() for t in ("DRIVERS", "SETTLEMENTS", "SETTLEMENT_LOADS", "SETTLEMENT_DEDUCTIONS", "AUDIT_LOGS", "USERS", "SETTLEMENT_1099_PAYMENTS")
        )
        if needs_returning:
            sql = sql.rstrip("; ") + " RETURNING id"

        if params:
            self._cur.execute(sql, params)
        else:
            self._cur.execute(sql)

        if needs_returning:
            try:
                row = self._cur.fetchone()
                if row:
                    self._lastrowid = row[0] if isinstance(row, tuple) else row.get("id")
            except Exception:
                self._lastrowid = None
        return self

    def executemany(self, sql, seq_of_params):
        sql = _translate_sql_for_pg(sql)
        if not sql.startswith("-- IGNORED"):
            self._cur.executemany(sql, seq_of_params)
        return self

    def fetchone(self):
        r = self._cur.fetchone()
        return SmartRow(r) if r is not None else None

    def fetchall(self):
        rows = self._cur.fetchall()
        return [SmartRow(r) for r in rows] if rows else []

    def fetchmany(self, size=None):
        rows = self._cur.fetchmany(size) if size else self._cur.fetchmany()
        return [SmartRow(r) for r in rows] if rows else []

    @property
    def lastrowid(self):
        return self._lastrowid

    @property
    def description(self):
        return self._cur.description

    @property
    def rowcount(self):
        return self._cur.rowcount

    def close(self):
        self._cur.close()

    def __iter__(self):
        for r in self._cur:
            yield SmartRow(r)


class PostgresConnectionWrapper:
    def __init__(self, raw_conn):
        self._conn = raw_conn

    def cursor(self):
        import psycopg
        raw_cur = self._conn.cursor(row_factory=psycopg.rows.dict_row)
        return PostgresCursorWrapper(raw_cur)

    def execute(self, sql, params=None):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def executescript(self, sql_script):
        statements = sql_script.split(";")
        for stmt in statements:
            s = stmt.strip()
            if s:
                self.execute(s)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        self._conn.__enter__()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return self._conn.__exit__(exc_type, exc_val, exc_tb)


def get_db():
    if USE_POSTGRES:
        import psycopg
        raw_conn = psycopg.connect(DATABASE_URL, autocommit=True)
        return PostgresConnectionWrapper(raw_conn)
    else:
        conn = sqlite3.connect(DB_PATH, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
        except Exception:
            pass
        return conn


def quantize_money(value) -> Decimal:
    if value is None:
        return Decimal("0.00")
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _migrate_sqlite_to_postgres(pg_conn):
    if not os.path.exists(DB_PATH):
        return
    try:
        sqlite_conn = sqlite3.connect(DB_PATH)
        sqlite_conn.row_factory = sqlite3.Row

        # Check if Postgres has drivers
        cur = pg_conn.cursor()
        cur.execute("SELECT COUNT(*) FROM drivers")
        pg_driver_count = cur.fetchone()[0]
        if pg_driver_count > 0:
            sqlite_conn.close()
            return

        sq_cur = sqlite_conn.execute("SELECT COUNT(*) FROM drivers")
        sq_driver_count = sq_cur.fetchone()[0]
        if sq_driver_count == 0:
            sqlite_conn.close()
            return

        print(f"Auto-migrating {sq_driver_count} drivers from local SQLite to Cloud Database...")

        # Copy drivers
        for r in sqlite_conn.execute("SELECT * FROM drivers"):
            d = dict(r)
            pg_conn.execute("""
                INSERT INTO drivers (
                    id, driver_code, full_name, address, city, state, zip_code,
                    phone, email, tractor_number, default_percentage, payment_method,
                    start_date, is_active, operator_type, operator_percentage
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO NOTHING
            """, (
                d.get("id"), d.get("driver_code"), d.get("full_name"), d.get("address"),
                d.get("city"), d.get("state"), d.get("zip_code"), d.get("phone"),
                d.get("email"), d.get("tractor_number"), d.get("default_percentage", 88.0),
                d.get("payment_method", "ACH"), d.get("start_date"), d.get("is_active", 1),
                d.get("operator_type", "Owner Operator"), d.get("operator_percentage", 0.0)
            ))

        # Copy settlements
        for r in sqlite_conn.execute("SELECT * FROM settlements"):
            s = dict(r)
            pg_conn.execute("""
                INSERT INTO settlements (
                    id, settlement_number, driver_id, period_start_date, period_end_date,
                    settlement_date, payment_method, driver_address, driver_city,
                    driver_state, driver_zip, tractor_number, settlement_percentage,
                    status, total_loads, total_miles, gross_freight,
                    gross_driver_earnings, total_deductions, net_settlement,
                    operator_type, operator_percentage,
                    payment_date, payment_reference
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO NOTHING
            """, (
                s.get("id"), s.get("settlement_number"), s.get("driver_id"),
                s.get("period_start_date"), s.get("period_end_date"), s.get("settlement_date"),
                s.get("payment_method", "ACH"), s.get("driver_address"), s.get("driver_city"),
                s.get("driver_state"), s.get("driver_zip"), s.get("tractor_number"),
                s.get("settlement_percentage", 88.0), s.get("status", "Draft"),
                s.get("total_loads", 0), s.get("total_miles", 0), s.get("gross_freight", "0.00"),
                s.get("gross_driver_earnings", "0.00"), s.get("total_deductions", "0.00"),
                s.get("net_settlement", "0.00"),
                s.get("operator_type", "Owner Operator"), s.get("operator_percentage", 0.0),
                s.get("payment_date"), s.get("payment_reference")
            ))

        # Copy loads
        for r in sqlite_conn.execute("SELECT * FROM settlement_loads"):
            l = dict(r)
            pg_conn.execute("""
                INSERT INTO settlement_loads (
                    id, settlement_id, load_number, origin, destination, miles,
                    tractor, ship_date, gross_freight, driver_percentage, driver_earnings
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO NOTHING
            """, (
                l.get("id"), l.get("settlement_id"), l.get("load_number"), l.get("origin"),
                l.get("destination"), l.get("miles", 0), l.get("tractor"), l.get("ship_date"),
                l.get("gross_freight", "0.00"), l.get("driver_percentage", 88.0),
                l.get("driver_earnings", "0.00")
            ))

        # Copy deductions
        for r in sqlite_conn.execute("SELECT * FROM settlement_deductions"):
            ded = dict(r)
            pg_conn.execute("""
                INSERT INTO settlement_deductions (
                    id, settlement_id, description, category, deduction_date, base_amount, amount, note, percentage, deduct_from_driver_income
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO NOTHING
            """, (
                ded.get("id"), ded.get("settlement_id"), ded.get("description"),
                ded.get("category"), ded.get("deduction_date"),
                ded.get("base_amount") or ded.get("amount", "0.00"),
                ded.get("amount", "0.00"),
                ded.get("note"),
                ded.get("percentage", 0.0),
                int(ded.get("deduct_from_driver_income") or 0)
            ))

        # Copy 1099 payments
        for r in sqlite_conn.execute("SELECT * FROM settlement_1099_payments"):
            p = dict(r)
            pg_conn.execute("""
                INSERT INTO settlement_1099_payments (
                    id, driver_id, payment_date, tractor_number, base_payment,
                    bonus, amount_paid, notes, pay_year
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO NOTHING
            """, (
                p.get("id"), p.get("driver_id"), p.get("payment_date"),
                p.get("tractor_number"), p.get("base_payment", "0.00"),
                p.get("bonus", "0.00"), p.get("amount_paid", "0.00"),
                p.get("notes"), p.get("pay_year", 2026)
            ))

        # Copy settings
        for r in sqlite_conn.execute("SELECT * FROM settings"):
            st = dict(r)
            pg_conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (st.get("key"), st.get("value")))

        # Update Postgres serial sequences
        for tbl in ("drivers", "settlements", "settlement_loads", "settlement_deductions", "settlement_1099_payments"):
            try:
                pg_conn.execute(f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), coalesce(max(id), 1)) FROM {tbl};")
            except Exception:
                pass

        sqlite_conn.close()
        print("Auto-migration from SQLite to Cloud Database completed successfully!")
    except Exception as e:
        print("Note: SQLite migration check skipped/completed:", e)


def _migrate_driver_columns(conn):
    driver_cols = [
        ("payment_frequency", "TEXT DEFAULT 'Weekly'"),
        ("recurring_payment_amount", "REAL DEFAULT 0.00"),
        ("recurring_eld_frequency", "TEXT DEFAULT 'None'"),
        ("recurring_eld_amount", "REAL DEFAULT 0.00"),
        ("recurring_ifta_frequency", "TEXT DEFAULT 'None'"),
        ("recurring_ifta_amount", "REAL DEFAULT 0.00"),
        ("recurring_insurance_frequency", "TEXT DEFAULT 'None'"),
        ("recurring_insurance_amount", "REAL DEFAULT 0.00"),
        ("operator_type", "TEXT NOT NULL DEFAULT 'Owner Operator'"),
        ("operator_percentage", "REAL DEFAULT 0.0"),
    ]
    if USE_POSTGRES:
        for col_name, col_def in driver_cols:
            try:
                conn.execute(f"ALTER TABLE drivers ADD COLUMN IF NOT EXISTS {col_name} {col_def};")
            except Exception:
                pass
    else:
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(drivers);")
            existing_cols = [row[1] for row in cur.fetchall()]
            for col_name, col_def in driver_cols:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE drivers ADD COLUMN {col_name} {col_def};")
        except Exception:
            pass


def _migrate_deduction_columns(conn):
    """Adds settlement_deductions.percentage, base_amount, and deduct_from_driver_income if missing, with backfill."""
    try:
        if USE_POSTGRES:
            conn.execute("ALTER TABLE settlement_deductions ADD COLUMN IF NOT EXISTS percentage REAL DEFAULT 0")
            conn.execute("ALTER TABLE settlement_deductions ADD COLUMN IF NOT EXISTS base_amount TEXT NOT NULL DEFAULT '0.00'")
            conn.execute("ALTER TABLE settlement_deductions ADD COLUMN IF NOT EXISTS deduct_from_driver_income INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE settlement_deductions SET base_amount = amount WHERE base_amount = '0.00' OR base_amount IS NULL OR base_amount = ''")
        else:
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(settlement_deductions)")
            cols = [r[1] for r in cur.fetchall()]
            if "percentage" not in cols:
                conn.execute("ALTER TABLE settlement_deductions ADD COLUMN percentage REAL DEFAULT 0")
            if "base_amount" not in cols:
                conn.execute("ALTER TABLE settlement_deductions ADD COLUMN base_amount TEXT NOT NULL DEFAULT '0.00'")
            if "deduct_from_driver_income" not in cols:
                conn.execute("ALTER TABLE settlement_deductions ADD COLUMN deduct_from_driver_income INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE settlement_deductions SET base_amount = amount WHERE base_amount = '0.00' OR base_amount IS NULL OR base_amount = ''")
    except Exception as e:
        print("Note: deduction percentage/base_amount/direct column migration:", e)


def _migrate_settlement_columns(conn):
    """Adds settlements operator_type and operator_percentage if missing."""
    settle_cols = [
        ("operator_type", "TEXT NOT NULL DEFAULT 'Owner Operator'"),
        ("operator_percentage", "REAL DEFAULT 0.0"),
    ]
    if USE_POSTGRES:
        for col_name, col_def in settle_cols:
            try:
                conn.execute(f"ALTER TABLE settlements ADD COLUMN IF NOT EXISTS {col_name} {col_def};")
            except Exception:
                pass
    else:
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(settlements);")
            existing_cols = [row[1] for row in cur.fetchall()]
            for col_name, col_def in settle_cols:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE settlements ADD COLUMN {col_name} {col_def};")
        except Exception:
            pass

    # Ensure any existing settlement for a Percentage Operator driver inherits the driver's operator_type and percentage
    try:
        if USE_POSTGRES:
            conn.execute("""
                UPDATE settlements s
                SET operator_type = 'Percentage Operator',
                    operator_percentage = d.operator_percentage
                FROM drivers d
                WHERE s.driver_id = d.id
                  AND d.operator_type = 'Percentage Operator'
                  AND (s.operator_type != 'Percentage Operator' OR s.operator_percentage = 0.0);
            """)
        else:
            conn.execute("""
                UPDATE settlements
                SET operator_type = 'Percentage Operator',
                    operator_percentage = (SELECT d.operator_percentage FROM drivers d WHERE d.id = settlements.driver_id)
                WHERE driver_id IN (SELECT id FROM drivers WHERE operator_type = 'Percentage Operator')
                  AND (operator_type != 'Percentage Operator' OR operator_percentage = 0.0);
            """)
    except Exception as e:
        print("Note: percentage operator settlement backfill migration:", e)


def init_db():
    conn = get_db()
    with conn:
        if USE_POSTGRES:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS drivers (
                id SERIAL PRIMARY KEY,
                driver_code TEXT UNIQUE,
                full_name TEXT NOT NULL,
                address TEXT,
                city TEXT,
                state TEXT,
                zip_code TEXT,
                phone TEXT,
                email TEXT,
                tractor_number TEXT,
                default_percentage REAL NOT NULL DEFAULT 88.0,
                payment_method TEXT NOT NULL DEFAULT 'ACH',
                payment_frequency TEXT NOT NULL DEFAULT 'Weekly',
                recurring_payment_amount REAL NOT NULL DEFAULT 0.00,
                recurring_eld_frequency TEXT NOT NULL DEFAULT 'None',
                recurring_eld_amount REAL NOT NULL DEFAULT 0.00,
                recurring_ifta_frequency TEXT NOT NULL DEFAULT 'None',
                recurring_ifta_amount REAL NOT NULL DEFAULT 0.00,
                recurring_insurance_frequency TEXT NOT NULL DEFAULT 'None',
                recurring_insurance_amount REAL NOT NULL DEFAULT 0.00,
                operator_type TEXT NOT NULL DEFAULT 'Owner Operator',
                operator_percentage REAL DEFAULT 0.0,
                start_date TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settlements (
                id SERIAL PRIMARY KEY,
                settlement_number TEXT UNIQUE NOT NULL,
                driver_id INTEGER NOT NULL REFERENCES drivers(id),
                period_start_date TEXT NOT NULL,
                period_end_date TEXT NOT NULL,
                settlement_date TEXT NOT NULL,
                payment_method TEXT NOT NULL DEFAULT 'ACH',
                driver_address TEXT,
                driver_city TEXT,
                driver_state TEXT,
                driver_zip TEXT,
                tractor_number TEXT,
                settlement_percentage REAL NOT NULL DEFAULT 88.0,
                status TEXT NOT NULL DEFAULT 'Draft',
                total_loads INTEGER NOT NULL DEFAULT 0,
                total_miles INTEGER NOT NULL DEFAULT 0,
                gross_freight TEXT NOT NULL DEFAULT '0.00',
                gross_driver_earnings TEXT NOT NULL DEFAULT '0.00',
                total_deductions TEXT NOT NULL DEFAULT '0.00',
                net_settlement TEXT NOT NULL DEFAULT '0.00',
                operator_type TEXT NOT NULL DEFAULT 'Owner Operator',
                operator_percentage REAL DEFAULT 0.0,
                payment_date TEXT,
                payment_reference TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                finalized_at TIMESTAMP,
                paid_at TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settlement_loads (
                id SERIAL PRIMARY KEY,
                settlement_id INTEGER NOT NULL REFERENCES settlements(id) ON DELETE CASCADE,
                load_number TEXT NOT NULL,
                origin TEXT,
                destination TEXT,
                miles INTEGER NOT NULL DEFAULT 0,
                tractor TEXT,
                ship_date TEXT,
                gross_freight TEXT NOT NULL DEFAULT '0.00',
                driver_percentage REAL NOT NULL,
                driver_earnings TEXT NOT NULL DEFAULT '0.00',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settlement_deductions (
                id SERIAL PRIMARY KEY,
                settlement_id INTEGER NOT NULL REFERENCES settlements(id) ON DELETE CASCADE,
                description TEXT NOT NULL,
                category TEXT NOT NULL,
                deduction_date TEXT,
                base_amount TEXT NOT NULL DEFAULT '0.00',
                amount TEXT NOT NULL DEFAULT '0.00',
                note TEXT,
                percentage REAL DEFAULT 0,
                deduct_from_driver_income INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id SERIAL PRIMARY KEY,
                settlement_id INTEGER,
                action TEXT NOT NULL,
                details TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            );

            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'staff',
                full_name TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settlement_1099_payments (
                id SERIAL PRIMARY KEY,
                driver_id INTEGER NOT NULL REFERENCES drivers(id) ON DELETE CASCADE,
                payment_date TEXT NOT NULL,
                tractor_number TEXT,
                base_payment TEXT NOT NULL DEFAULT '0.00',
                bonus TEXT NOT NULL DEFAULT '0.00',
                amount_paid TEXT NOT NULL DEFAULT '0.00',
                notes TEXT,
                pay_year INTEGER NOT NULL DEFAULT 2026,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            conn.execute("""
            CREATE OR REPLACE FUNCTION strftime(fmt text, val text) RETURNS text AS $$
            BEGIN
                IF fmt = '%Y' THEN
                    RETURN SUBSTRING(val FROM 1 FOR 4);
                ELSIF fmt = '%Y-%m' THEN
                    RETURN SUBSTRING(val FROM 1 FOR 7);
                ELSIF fmt = '%m' THEN
                    RETURN SUBSTRING(val FROM 6 FOR 2);
                ELSIF fmt = '%d' THEN
                    RETURN SUBSTRING(val FROM 9 FOR 2);
                ELSE
                    RETURN SUBSTRING(val FROM 1 FOR 4);
                END IF;
            END;
            $$ LANGUAGE plpgsql IMMUTABLE;
            """)

            _migrate_sqlite_to_postgres(conn)
        else:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS drivers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                driver_code TEXT UNIQUE,
                full_name TEXT NOT NULL,
                address TEXT,
                city TEXT,
                state TEXT,
                zip_code TEXT,
                phone TEXT,
                email TEXT,
                tractor_number TEXT,
                default_percentage REAL NOT NULL DEFAULT 88.0,
                payment_method TEXT NOT NULL DEFAULT 'ACH',
                payment_frequency TEXT NOT NULL DEFAULT 'Weekly',
                recurring_payment_amount REAL NOT NULL DEFAULT 0.00,
                recurring_eld_frequency TEXT NOT NULL DEFAULT 'None',
                recurring_eld_amount REAL NOT NULL DEFAULT 0.00,
                recurring_ifta_frequency TEXT NOT NULL DEFAULT 'None',
                recurring_ifta_amount REAL NOT NULL DEFAULT 0.00,
                recurring_insurance_frequency TEXT NOT NULL DEFAULT 'None',
                recurring_insurance_amount REAL NOT NULL DEFAULT 0.00,
                operator_type TEXT NOT NULL DEFAULT 'Owner Operator',
                operator_percentage REAL DEFAULT 0.0,
                start_date TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settlements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                settlement_number TEXT UNIQUE NOT NULL,
                driver_id INTEGER NOT NULL,
                period_start_date TEXT NOT NULL,
                period_end_date TEXT NOT NULL,
                settlement_date TEXT NOT NULL,
                payment_method TEXT NOT NULL DEFAULT 'ACH',
                driver_address TEXT,
                driver_city TEXT,
                driver_state TEXT,
                driver_zip TEXT,
                tractor_number TEXT,
                settlement_percentage REAL NOT NULL DEFAULT 88.0,
                status TEXT NOT NULL DEFAULT 'Draft',
                total_loads INTEGER NOT NULL DEFAULT 0,
                total_miles INTEGER NOT NULL DEFAULT 0,
                gross_freight TEXT NOT NULL DEFAULT '0.00',
                gross_driver_earnings TEXT NOT NULL DEFAULT '0.00',
                total_deductions TEXT NOT NULL DEFAULT '0.00',
                net_settlement TEXT NOT NULL DEFAULT '0.00',
                operator_type TEXT NOT NULL DEFAULT 'Owner Operator',
                operator_percentage REAL DEFAULT 0.0,
                payment_date TEXT,
                payment_reference TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                finalized_at TIMESTAMP,
                paid_at TIMESTAMP,
                FOREIGN KEY (driver_id) REFERENCES drivers(id)
            );

            CREATE TABLE IF NOT EXISTS settlement_loads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                settlement_id INTEGER NOT NULL,
                load_number TEXT NOT NULL,
                origin TEXT,
                destination TEXT,
                miles INTEGER NOT NULL DEFAULT 0,
                tractor TEXT,
                ship_date TEXT,
                gross_freight TEXT NOT NULL DEFAULT '0.00',
                driver_percentage REAL NOT NULL,
                driver_earnings TEXT NOT NULL DEFAULT '0.00',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (settlement_id) REFERENCES settlements(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS settlement_deductions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                settlement_id INTEGER NOT NULL,
                description TEXT NOT NULL,
                category TEXT NOT NULL,
                deduction_date TEXT,
                base_amount TEXT NOT NULL DEFAULT '0.00',
                amount TEXT NOT NULL DEFAULT '0.00',
                note TEXT,
                percentage REAL DEFAULT 0,
                deduct_from_driver_income INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (settlement_id) REFERENCES settlements(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                settlement_id INTEGER,
                action TEXT NOT NULL,
                details TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'staff',
                full_name TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settlement_1099_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                driver_id INTEGER NOT NULL,
                payment_date TEXT NOT NULL,
                tractor_number TEXT,
                base_payment TEXT NOT NULL DEFAULT '0.00',
                bonus TEXT NOT NULL DEFAULT '0.00',
                amount_paid TEXT NOT NULL DEFAULT '0.00',
                notes TEXT,
                pay_year INTEGER NOT NULL DEFAULT 2026,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (driver_id) REFERENCES drivers(id) ON DELETE CASCADE
            );
            """)

        # Default company settings
        default_settings = [
            ("company_name", "Sara Express LLC"),
            ("address_line", "Company Street Address"),
            ("city_state_zip", "City, State ZIP"),
            ("phone", "(000) 000-0000"),
            ("email", "info@saraexpress.com"),
            ("default_percentage", "88.0"),
            ("default_payment_method", "ACH")
        ]
        for key, val in default_settings:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, val))

        # Default admin and staff users if not present
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM users")
        if cur.fetchone()[0] == 0:
            import hashlib
            def _hash_pw(pw, salt=None):
                if not salt:
                    salt = os.urandom(16).hex()
                dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt.encode("utf-8"), 100000)
                return f"{salt}:{dk.hex()}"

            # Admin user: admin / Admin@Sara2026
            conn.execute(
                "INSERT INTO users (username, password_hash, role, full_name, is_active) VALUES (?, ?, ?, ?, 1)",
                ("admin", _hash_pw("Admin@Sara2026"), "admin", "System Administrator")
            )
            # Staff user: staff / Staff@Sara2026
            conn.execute(
                "INSERT INTO users (username, password_hash, role, full_name, is_active) VALUES (?, ?, ?, ?, 1)",
                ("staff", _hash_pw("Staff@Sara2026"), "staff", "Settlement Staff")
            )

        # Migrate driver recurring deduction & payment columns if not present
        _migrate_driver_columns(conn)

        # Percentage-based deductions (Dispatch Fee etc.)
        _migrate_deduction_columns(conn)

        # Settlements operator columns
        _migrate_settlement_columns(conn)

    conn.close()


def hash_password(password: str) -> str:
    import hashlib
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000)
    return f"{salt}:{dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    import hashlib
    try:
        salt, expected_hex = stored_hash.split(":")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000)
        return dk.hex() == expected_hex
    except Exception:
        return False


if __name__ == "__main__":
    init_db()
    print("Database initialized successfully.")
