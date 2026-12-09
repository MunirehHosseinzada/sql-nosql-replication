# Sales Data: SQL + NoSQL with Fragmentation and Replication


A small system that stores a sales-transactions dataset in **two different database types**
(PostgreSQL and MongoDB), splits the data between them, lets the user **search** and
**modify** it through a graphical front, and keeps the shared data consistent with a
**replication protocol**.

## Features

- **Two database types:** PostgreSQL (relational / SQL) and MongoDB (document / NoSQL)
- **Horizontal fragmentation:** the CSV is split into three equal parts
  - 1/3 only in MongoDB
  - 1/3 only in PostgreSQL
  - 1/3 in **both** databases (replicated)
- **Search:** over all data, or in PostgreSQL only, or in MongoDB only, on any column
- **Modify:** edit any column of any record; changes to replicated records are propagated
- **Replication:** eager / synchronous, centralized (leader-follower)
- **Verification:** a check of completeness, reconstruction, disjointness and replica consistency
- **Two fronts:** a graphical web front (Streamlit) and a simple terminal menu

## Architecture


`Transaction_ID` is the primary key in PostgreSQL and the `_id` of each MongoDB document.

## Data fragmentation

After reading the CSV (duplicate `Transaction_ID`s are dropped, first occurrence kept), the
rows are split by their order in the file:

The three correctness criteria of fragmentation:

- **Completeness:** every row exists in at least one database.
- **Reconstruction:** the full dataset is the union of both databases, merged by
  `Transaction_ID` (this is what the "All data" search does).
- **Disjointness:** the fragments are intentionally *not* disjoint. The last third exists in
  both databases and serves as the replicated data.


## Replication protocol

**Eager / Synchronous + Centralized (leader-follower)**

Where updates are done **Centralized:** PostgreSQL is the leader, MongoDB is the follower
When updates are propagated **Eager / synchronous:** the change is applied to both copies before it counts as successful
Write sent to the follower **Forwarded** to the leader
Reads, Allowed on both databases
Rows that exist in one database only | No replica, so only that copy is updated

How a write to a replicated row works:

1. The update goes to the leader (if the user addressed MongoDB, it is forwarded to PostgreSQL).
2. Inside one PostgreSQL transaction the leader row is updated.
3. The same change is applied to the follower (MongoDB) before the transaction commits.
4. If the follower update fails, the PostgreSQL transaction is rolled back. If the PostgreSQL
   commit fails after MongoDB was updated, the MongoDB change is undone.

Why this protocol: no inconsistencies between copies and the simplest to implement. The drawbacks (longer response time, lower availability, only suitable for few updates) are acceptable for a small system like this.

> Note: this is a simplified eager protocol, not a full two-phase commit.
> The two databases do not share a distributed transaction manager.

## Requirements

- Python 3.9+
- PostgreSQL (running on `localhost:5432`, with an empty database named `assignment_4`)
- MongoDB (running on `localhost:27017`)

```bash
docker run -d --name mongo -p 27017:27017 mongo:7
```

## Setup and run

```bash
pip3 install -r requirements.txt
```

1. Put the dataset in the project folder as `Sales_transactions_2022_2025.csv`
   (it is not included in this repository).
2. Check the PostgreSQL connection settings at the top of `assignment4.py`
   (default: user `postgres`, password `admin`, database `assignment_4`).

### Graphical front

```bash
python3 -m streamlit run app.py
```

Open the **Setup** tab and load the CSV the first time. The browser opens at
`http://localhost:8501`.


