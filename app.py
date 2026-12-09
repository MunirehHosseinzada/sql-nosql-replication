"""Simple graphical front (Streamlit) for assignment4.py

Run:   pip3 install streamlit
       python3 -m streamlit run app.py
Keep this file in the same folder as assignment4.py.
"""

import io
from contextlib import redirect_stdout

import streamlit as st

import assignment4 as a

st.set_page_config(page_title="Sales data: SQL + NoSQL", layout="wide")
st.title("Sales data: PostgreSQL + MongoDB")
st.caption("Replication: Eager/Synchronous, Centralized "
           "(leader = PostgreSQL, follower = MongoDB)")

COLUMN_NAMES = [n for n, _ in a.COLUMNS]


def run_captured(fn, *args):
    """Run a function from assignment4 and capture what it prints."""
    buf = io.StringIO()
    with redirect_stdout(buf):
        result = fn(*args)
    return result, buf.getvalue().strip()


def record_table(rec):
    return [{"Column": k, "Value": "" if v is None else str(v)} for k, v in rec.items()]


tab_search, tab_edit, tab_check, tab_setup = st.tabs(
    ["🔍 Search", "✏️ View / Modify", "✅ Verify", "⚙️ Setup"])

# ---------------------------------------------------------------- Search
with tab_search:
    scope = st.radio("Search in", ["All data", "PostgreSQL only", "MongoDB only"],
                     horizontal=True)
    c1, c2 = st.columns(2)
    field = c1.selectbox("Column", COLUMN_NAMES, index=COLUMN_NAMES.index("Country"))
    value = c2.text_input("Value",
                          help="Text columns: contains (ignores case). Numbers/dates: exact match.")
    if st.button("Search", type="primary"):
        try:
            if scope == "All data":
                results = a.search_all(field, value.strip())
            elif scope == "PostgreSQL only":
                results = [(r, "PG") for r in a.search_pg(field, value.strip())]
            else:
                results = [(r, "MONGO") for r in a.search_mongo(field, value.strip())]
            st.write(f"**{len(results)}** row(s) found "
                     f"(max {a.RESULT_LIMIT} per database). "
                     "Source: PG = only PostgreSQL, MONGO = only MongoDB, BOTH = replicated.")
            if results:
                st.dataframe([dict(Source=s, **r) for r, s in results])
        except Exception as e:
            st.error(f"Search failed: {e}")

# ---------------------------------------------------------------- View / Modify
with tab_edit:
    if "msg" in st.session_state:
        ok, text = st.session_state.pop("msg")
        (st.success if ok else st.error)(text or ("Done." if ok else "Failed."))

    tid = st.text_input("Transaction_ID", placeholder="e.g. T02016694").strip()
    if tid:
        try:
            p, m = a.pg_get(tid), a.mongo_get(tid)
        except Exception as e:
            st.error(f"Database error: {e}")
            p = m = None

        if not p and not m:
            st.warning("Transaction not found in either database.")
        else:
            where = ("BOTH (replicated)" if p and m
                     else "PostgreSQL only" if p else "MongoDB only")
            st.info(f"This record exists in: **{where}**")
            left, right = st.columns(2)
            with left:
                st.subheader("PostgreSQL")
                if p:
                    st.dataframe(record_table(p), height=400)
                else:
                    st.caption("Not in PostgreSQL")
            with right:
                st.subheader("MongoDB")
                if m:
                    st.dataframe(record_table(m), height=400)
                else:
                    st.caption("Not in MongoDB")

            st.divider()
            st.subheader("Modify")
            with st.form("edit_form"):
                f = st.selectbox("Column to modify",
                                 [n for n in COLUMN_NAMES if n != a.PK])
                v = st.text_input("New value (empty = NULL)")
                send_to = "PostgreSQL (leader)"
                if p and m:
                    send_to = st.radio(
                        "Send the write to",
                        ["PostgreSQL (leader)", "MongoDB (follower, forwarded to leader)"],
                        horizontal=True)
                submitted = st.form_submit_button("Apply change", type="primary")

            if submitted:
                new_value = a.convert(f, v)
                if v.strip() != "" and new_value is None:
                    st.session_state["msg"] = (False, f"Invalid value for type '{a.TYPES[f]}'.")
                else:
                    changes = {f: new_value}
                    if f == "Order_Date" and new_value is not None:
                        changes["Order_Year"] = int(new_value[:4])
                    if p and m:
                        target = "mongo" if send_to.startswith("MongoDB") else "pg"
                    else:
                        target = "mongo" if m else "pg"
                    try:
                        ok, log = run_captured(a.update_record, tid, changes, target)
                    except Exception as e:
                        ok, log = False, f"Error: {e}"
                    st.session_state["msg"] = (ok, log)
                st.rerun()

# ---------------------------------------------------------------- Verify
with tab_check:
    st.write("Checks completeness, reconstruction, disjointness and whether "
             "replicated rows are identical in both databases.")
    if st.button("Run verification"):
        try:
            _, counts = run_captured(a.show_counts)
            _, report = run_captured(a.verify)
            st.code(counts + "\n\n" + report)
        except Exception as e:
            st.error(f"Verification failed: {e}")

# ---------------------------------------------------------------- Setup
with tab_setup:
    st.warning("This deletes and reloads BOTH databases from the CSV file.")
    sure = st.checkbox("I understand")
    if st.button("Load CSV into databases", disabled=not sure):
        try:
            with st.spinner("Loading..."):
                _, log = run_captured(a.initialize_dbs)
            st.success("Done.")
            st.code(log)
        except SystemExit as e:
            st.error(str(e))
        except Exception as e:
            st.error(f"Failed: {e}")
