"""Assignment 4: SQL (PostgreSQL) + NoSQL (MongoDB) with fragmentation and replication.

Data split (horizontal fragmentation, by row order in the CSV):
    first 1/3  -> MongoDB only
    second 1/3 -> PostgreSQL only
    last 1/3   -> both databases (replicated rows)

Replication protocol: EAGER / SYNCHRONOUS + CENTRALIZED (leader-follower)
    Leader   = PostgreSQL
    Follower = MongoDB
    - Writes always go to the leader. A write sent to the follower is forwarded to the leader.
    - For replicated rows the leader applies the change and the same change is applied to the
      follower inside the same operation. If either side fails, everything is rolled back.
    - Rows that exist in only one database have no replica, so only that copy is updated.

Install:  pip install "psycopg[binary]" pymongo
"""

import csv
import re
from datetime import date, time
from decimal import Decimal

import pymongo
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------
CSV_FILE = "Sales_transactions_2022_2025.csv"
RESULT_LIMIT = 500      # max rows fetched from each database per search
SHOW_LIMIT = 20         # max rows printed per search

postgres_db = psycopg.connect(
    host="localhost", port="5432", dbname="assignment_4",
    user="postgres", password="admin", row_factory=dict_row, autocommit=True,
)

mongo_connection = pymongo.MongoClient("mongodb://localhost:27017")
mongo_db = mongo_connection["assignment_4"]
mongo_collection = mongo_db["transactions"]

# ----------------------------------------------------------------------------
# Schema (from the data dictionary)
# ----------------------------------------------------------------------------
COLUMNS = [
    ("Transaction_ID", "text"), ("Order_ID", "text"), ("Customer_ID", "text"),
    ("Customer_Name", "text"), ("Customer_Age", "int"), ("Customer_Gender", "text"),
    ("Customer_Segment", "text"), ("Order_Date", "date"), ("Order_Time", "time"),
    ("Sales_Channel", "text"), ("Store_ID", "text"), ("Store_Name", "text"),
    ("Country", "text"), ("Region", "text"), ("City", "text"),
    ("Product_ID", "text"), ("Product_Name", "text"), ("Product_Category", "text"),
    ("Product_Subcategory", "text"), ("Quantity", "int"), ("Unit_Price", "dec"),
    ("Discount_Percentage", "dec"), ("Sales_Amount", "dec"), ("Cost_Amount", "dec"),
    ("Profit", "dec"), ("Payment_Method", "text"), ("Order_Status", "text"),
    ("Shipping_Method", "text"), ("Delivery_Days", "int"), ("Return_Flag", "text"),
    ("Return_Reason", "text"), ("Sales_Representative", "text"), ("Promotion_Code", "text"),
    ("Customer_Rating", "dec"), ("Inventory_Level", "int"), ("Order_Year", "int"),
]
TYPES = dict(COLUMNS)
PK = "Transaction_ID"
LOWER_TO_NAME = {name.lower(): name for name, _ in COLUMNS}
SQL_TYPES = {"text": "TEXT", "int": "INTEGER", "dec": "NUMERIC(12,2)",
             "date": "DATE", "time": "TIME"}


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def convert(field, raw):
    """Convert a raw string to the right type for the field. Returns None if empty/invalid."""
    if raw is None:
        return None
    raw = str(raw).strip()
    if raw == "":
        return None
    t = TYPES[field]
    try:
        if t == "int":
            return int(float(raw))
        if t == "dec":
            return round(float(raw), 2)
        if t == "date":
            return date.fromisoformat(raw).isoformat()
        if t == "time":
            return time.fromisoformat(raw).isoformat()
    except ValueError:
        return None
    return raw


def normalize_pg(row):
    """PostgreSQL row (lowercase keys, Decimal/date objects) -> plain dict like the Mongo docs."""
    out = {}
    for name, _ in COLUMNS:
        v = row.get(name.lower())
        if isinstance(v, Decimal):
            v = float(v)
        elif isinstance(v, (date, time)):
            v = v.isoformat()
        out[name] = v
    return out


def normalize_mongo(doc):
    return {name: doc.get(name) for name, _ in COLUMNS}


def resolve_field(text):
    return LOWER_TO_NAME.get(text.strip().lower())


def print_record(rec):
    for name, _ in COLUMNS:
        print(f"   {name:22}: {rec[name]}")


# ----------------------------------------------------------------------------
# Initialization: create table + load CSV with 1/3 - 1/3 - 1/3 split
# ----------------------------------------------------------------------------
def initialize_dbs():
    with open(CSV_FILE, mode="r", newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(f, dialect=dialect)
        reader.fieldnames = [h.strip() for h in (reader.fieldnames or [])]
        print("Detected columns:", reader.fieldnames[:5], "...")
        raw_rows = list(reader)
    print("Raw rows read:", len(raw_rows))
    if PK not in (reader.fieldnames or []):
        raise SystemExit(f"Column '{PK}' not found. Is this the right CSV file?")

    rows, seen = [], set()
    for raw in raw_rows:
        rec = {name: convert(name, raw.get(name)) for name, _ in COLUMNS}
        tid = rec[PK]
        if tid is None or tid in seen:
            continue
        seen.add(tid)
        rows.append(rec)

    n = len(rows)
    a, b = n // 3, 2 * n // 3
    mongo_only, pg_only, both = rows[:a], rows[a:b], rows[b:]
    for_mongo = mongo_only + both
    for_pg = pg_only + both

    # --- PostgreSQL (SQL) ---
    cols_sql = ", ".join(
        f"{name.lower()} {SQL_TYPES[t]}" + (" PRIMARY KEY" if name == PK else "")
        for name, t in COLUMNS)
    postgres_db.execute("DROP TABLE IF EXISTS transactions")
    postgres_db.execute(f"CREATE TABLE transactions ({cols_sql})")
    col_names = ", ".join(name.lower() for name, _ in COLUMNS)
    placeholders = ", ".join(["%s"] * len(COLUMNS))
    insert = f"INSERT INTO transactions ({col_names}) VALUES ({placeholders})"
    with postgres_db.transaction():
        with postgres_db.cursor() as cur:
            cur.executemany(insert, [[r[name] for name, _ in COLUMNS] for r in for_pg])

    # --- MongoDB (NoSQL) ---
    mongo_collection.drop()
    docs = [dict(r, _id=r[PK]) for r in for_mongo]
    for i in range(0, len(docs), 5000):
        mongo_collection.insert_many(docs[i:i + 5000])

    print(f"CSV rows: {n}")
    print(f"  MongoDB only    : {len(mongo_only)}")
    print(f"  PostgreSQL only : {len(pg_only)}")
    print(f"  Both (replicas) : {len(both)}")
    show_counts()


def show_counts():
    pg_count = postgres_db.execute("SELECT COUNT(*) AS c FROM transactions").fetchone()["c"]
    mg_count = mongo_collection.count_documents({})
    print(f"PostgreSQL rows: {pg_count} | MongoDB documents: {mg_count}")


# ----------------------------------------------------------------------------
# Read operations
# ----------------------------------------------------------------------------
def pg_get(tid):
    row = postgres_db.execute(
        "SELECT * FROM transactions WHERE transaction_id = %s", (tid,)).fetchone()
    return normalize_pg(row) if row else None


def mongo_get(tid):
    doc = mongo_collection.find_one({"_id": tid})
    return normalize_mongo(doc) if doc else None


def search_pg(field, value):
    col = sql.Identifier(field.lower())
    if TYPES[field] == "text":
        q = sql.SQL("SELECT * FROM transactions WHERE {} ILIKE %s "
                    "ORDER BY transaction_id LIMIT %s").format(col)
        params = (f"%{value}%", RESULT_LIMIT)
    else:
        v = convert(field, value)
        if v is None:
            return []
        q = sql.SQL("SELECT * FROM transactions WHERE {} = %s "
                    "ORDER BY transaction_id LIMIT %s").format(col)
        params = (v, RESULT_LIMIT)
    return [normalize_pg(r) for r in postgres_db.execute(q, params).fetchall()]


def search_mongo(field, value):
    if TYPES[field] == "text":
        query = {field: {"$regex": re.escape(value), "$options": "i"}}
    else:
        v = convert(field, value)
        if v is None:
            return []
        query = {field: v}
    cursor = mongo_collection.find(query).sort("_id", 1).limit(RESULT_LIMIT)
    return [normalize_mongo(d) for d in cursor]


def search_all(field, value):
    """Query both databases and merge by Transaction_ID (reconstruction, no duplicates)."""
    merged = {}
    for rec in search_pg(field, value):
        merged[rec[PK]] = {"rec": rec, "src": {"PostgreSQL"}}
    for rec in search_mongo(field, value):
        if rec[PK] in merged:
            merged[rec[PK]]["src"].add("MongoDB")
        else:
            merged[rec[PK]] = {"rec": rec, "src": {"MongoDB"}}
    out = []
    for tid in sorted(merged):
        src = merged[tid]["src"]
        label = "BOTH" if len(src) == 2 else ("PG" if "PostgreSQL" in src else "MONGO")
        out.append((merged[tid]["rec"], label))
    return out


def print_results(results):
    """results: list of (record, source label)."""
    if not results:
        print("No results.")
        return
    print(f"Found {len(results)} row(s) (showing up to {SHOW_LIMIT}):")
    print(f"{'ID':<12}{'Customer':<22}{'Product':<28}{'Date':<12}{'Sales':>10}  Source")
    for rec, src in results[:SHOW_LIMIT]:
        print(f"{str(rec['Transaction_ID']):<12}{str(rec['Customer_Name'])[:20]:<22}"
              f"{str(rec['Product_Name'])[:26]:<28}{str(rec['Order_Date']):<12}"
              f"{str(rec['Sales_Amount']):>10}  {src}")


def search_menu():
    print("Search in: 1) All data  2) PostgreSQL only  3) MongoDB only")
    scope = input("Choose: ").strip()
    if scope not in ("1", "2", "3"):
        print("Not a valid option.")
        return
    print("Columns: " + ", ".join(name for name, _ in COLUMNS))
    field = resolve_field(input("Column to search: "))
    if field is None:
        print("Unknown column.")
        return
    value = input(f"Value for {field}: ").strip()
    if scope == "1":
        results = search_all(field, value)
    elif scope == "2":
        results = [(r, "PG") for r in search_pg(field, value)]
    else:
        results = [(r, "MONGO") for r in search_mongo(field, value)]
    print_results(results)


def view_record():
    tid = input("Transaction_ID: ").strip()
    p, m = pg_get(tid), mongo_get(tid)
    if not p and not m:
        print("Not found in either database.")
        return
    where = "BOTH (replicated)" if p and m else ("PostgreSQL only" if p else "MongoDB only")
    print(f"Record {tid} exists in: {where}")
    if p:
        print("--- PostgreSQL ---")
        print_record(p)
    if m:
        print("--- MongoDB ---")
        print_record(m)


# ----------------------------------------------------------------------------
# Update + replication (Eager / Synchronous, Centralized)
# ----------------------------------------------------------------------------
def pg_update(tid, changes):
    sets = sql.SQL(", ").join(
        sql.SQL("{} = %s").format(sql.Identifier(k.lower())) for k in changes)
    q = sql.SQL("UPDATE transactions SET {} WHERE transaction_id = %s").format(sets)
    cur = postgres_db.execute(q, list(changes.values()) + [tid])
    if cur.rowcount != 1:
        raise RuntimeError("PostgreSQL update affected no rows")


def mongo_update(tid, changes):
    res = mongo_collection.update_one({"_id": tid}, {"$set": changes})
    if res.matched_count != 1:
        raise RuntimeError("MongoDB update matched no documents")


def update_record(tid, changes, target):
    """target = 'pg' or 'mongo': the database the user addressed."""
    in_pg, in_mongo = pg_get(tid) is not None, mongo_get(tid) is not None

    if not in_pg and not in_mongo:
        print("Transaction not found.")
        return False

    # Not replicated: only one copy exists, update it directly.
    if in_pg and not in_mongo:
        pg_update(tid, changes)
        print("Updated in PostgreSQL (no replica exists for this row).")
        return True
    if in_mongo and not in_pg:
        mongo_update(tid, changes)
        print("Updated in MongoDB (no replica exists for this row).")
        return True

    # Replicated row: centralized protocol -> the leader (PostgreSQL) takes the write.
    if target == "mongo":
        print("MongoDB is a follower: write forwarded to the leader (PostgreSQL).")

    old_mongo = {k: mongo_get(tid)[k] for k in changes}
    mongo_done = False
    try:
        with postgres_db.transaction():          # BEGIN ... COMMIT / ROLLBACK
            pg_update(tid, changes)              # 1. update the leader
            mongo_update(tid, changes)           # 2. update the follower (eager)
            mongo_done = True
        # leaving the block = COMMIT on the leader
        print("Updated in BOTH databases (eager synchronous replication).")
        return True
    except Exception as e:
        if mongo_done:                           # leader commit failed -> undo follower
            mongo_update(tid, old_mongo)
        print(f"Replication failed, everything rolled back: {e}")
        return False


def update_menu():
    tid = input("Transaction_ID to modify: ").strip()
    p, m = pg_get(tid), mongo_get(tid)
    if not p and not m:
        print("Transaction not found.")
        return
    where = "BOTH" if p and m else ("PostgreSQL only" if p else "MongoDB only")
    print(f"This record exists in: {where}")
    field = resolve_field(input("Column to modify: "))
    if field is None:
        print("Unknown column.")
        return
    if field == PK:
        print("The key cannot be changed.")
        return
    raw = input(f"New value for {field} (empty = NULL): ").strip()
    value = convert(field, raw)
    if raw != "" and value is None:
        print(f"Invalid value for type '{TYPES[field]}'.")
        return
    changes = {field: value}
    if field == "Order_Date" and value is not None:       # derived column
        changes["Order_Year"] = int(value[:4])

    target = "pg"
    if p and m:
        target = "mongo" if input("Send the write to 1) PostgreSQL  2) MongoDB: ").strip() == "2" else "pg"
    elif m:
        target = "mongo"

    if update_record(tid, changes, target):
        view_record_by_id(tid)


def view_record_by_id(tid):
    p, m = pg_get(tid), mongo_get(tid)
    for label, rec in (("PostgreSQL", p), ("MongoDB", m)):
        if rec:
            print(f"--- {label} ---  {field_preview(rec)}")


def field_preview(rec):
    return f"{rec['Transaction_ID']} | {rec['Customer_Name']} | {rec['Product_Name']} | " \
           f"qty={rec['Quantity']} | sales={rec['Sales_Amount']} | status={rec['Order_Status']}"


# ----------------------------------------------------------------------------
# Verification of the three fragmentation criteria + replica consistency
# ----------------------------------------------------------------------------
def verify():
    pg_ids = {r["transaction_id"] for r in
              postgres_db.execute("SELECT transaction_id FROM transactions").fetchall()}
    mongo_ids = {d["_id"] for d in mongo_collection.find({}, {"_id": 1})}
    shared = pg_ids & mongo_ids
    total = len(pg_ids | mongo_ids)
    print(f"Total distinct rows (reconstruction): {total}")
    print(f"  PostgreSQL only: {len(pg_ids - mongo_ids)}")
    print(f"  MongoDB only   : {len(mongo_ids - pg_ids)}")
    print(f"  In both        : {len(shared)}")

    mongo_docs = {}
    ids = list(shared)
    for i in range(0, len(ids), 1000):
        for d in mongo_collection.find({"_id": {"$in": ids[i:i + 1000]}}):
            mongo_docs[d["_id"]] = normalize_mongo(d)

    mismatches = []
    for row in postgres_db.execute("SELECT * FROM transactions").fetchall():
        tid = row["transaction_id"]
        if tid in mongo_docs and normalize_pg(row) != mongo_docs[tid]:
            mismatches.append(tid)
    if mismatches:
        print(f"INCONSISTENT replicas: {len(mismatches)} (e.g. {mismatches[:5]})")
    else:
        print("All replicated rows are identical in both databases.")


# ----------------------------------------------------------------------------
# Menu
# ----------------------------------------------------------------------------
def main_menu():
    print("")
    print("1) Search (all / PostgreSQL / MongoDB)")
    print("2) View one record in both databases")
    print("3) Modify a record (with replication)")
    print("4) Verify fragmentation and replica consistency")
    print("5) Show row counts")
    print("6) Initialize databases from CSV (deletes existing data!)")
    print("0) Quit")


def main():
    while True:
        main_menu()
        choice = input("What would you like to do? ").strip()
        try:
            if choice == "1":
                search_menu()
            elif choice == "2":
                view_record()
            elif choice == "3":
                update_menu()
            elif choice == "4":
                verify()
            elif choice == "5":
                show_counts()
            elif choice == "6":
                if input("This deletes and reloads both databases. Type YES: ") == "YES":
                    initialize_dbs()
            elif choice == "0":
                return
            else:
                print("Not a valid option.")
        except Exception as e:
            print(f"Error: {e}")


if __name__ == "__main__":
    main()
