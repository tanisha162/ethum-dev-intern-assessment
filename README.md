# ETHUM Dev Intern Technical Assessment

Author: Tanisha Gupta

Four small Python projects, one folder each:

| Folder | What it is | Tests |
|--------|------------|-------|
| `task1/` | Rebuild the Word: find a hidden word from rules like `P>E` | 26 |
| `task2/` | API rate limiter (sliding window), single client and per client | 16 |
| `task3/` | Messy contact CSV pipeline (clean, validate, dedupe-merge) | 13 |
| `task4/` | Webhook ingestion service (FastAPI + SQLite, retries, background worker) | 31 |

All 86 tests pass. Tasks 1 to 3 use only the Python standard library (plus `pytest`).
Task 4 needs `fastapi`, `uvicorn` and `httpx`.

## Python version

Python **3.11 or newer** (developed and tested on 3.13).

## Install

```bash
git clone https://github.com/tanisha162/ethum-dev-intern-assessment.git
cd ethum-dev-intern-assessment
pip install -r task4/requirements.txt     # fastapi, uvicorn, httpx, pytest
```

## Run each task

### Task 1: Rebuild the Word

```bash
cd task1
python -c "from solution import solution; print(solution(['I>N','A>I','P>A','S>P']))"   # SPAIN
python -m pytest -q
```

### Task 2: API Rate Limiter

```bash
cd task2
python -c "from rate_limiter import rejected; print(rejected([1,1,1,2,3,4,5,6], N=3, W=3))"   # [3, 4]
python -m pytest -q
```

### Task 3: Contact pipeline

```bash
cd task3
python pipeline.py contacts.csv            # writes clean.csv and rejected.csv in this folder
python pipeline.py contacts.csv some_dir   # or into another folder
python -m pytest -q
```

### Task 4: Webhook service

```bash
cd task4
uvicorn app:app --port 8000                # starts the API and the background worker
python -m pytest -q
```

Try it from a second terminal:

```bash
# new event -> 201
curl -i -X POST localhost:8000/events -H 'Content-Type: application/json' \
     -d '{"id":"evt_123","type":"lead.created","payload":{"name":"Amy"}}'

# same id again -> 200 {"id":"evt_123","duplicate":true}
curl -i -X POST localhost:8000/events -H 'Content-Type: application/json' \
     -d '{"id":"evt_123","type":"lead.created","payload":{"name":"Amy"}}'

curl localhost:8000/events/evt_123         # status, attempts, last_error
curl localhost:8000/stats                  # {"pending":..,"delivered":..,"failed":..}
```

Watch the server terminal: each attempt, failure and retry delay is logged.

**Forwarding target.** By default events are forwarded to
`https://httpbin.org/status/200,500,503` (random 200, 500 or 503). If you are offline
or httpbin is blocked on your network, use the included local stand-in:

```bash
python mock_httpbin.py &                                   # port 9000
WEBHOOK_URL=http://127.0.0.1:9000/status/200,500,503 uvicorn app:app --port 8000
```

The database file is `events.db` (change it with the `EVENTS_DB` environment variable).

## Run all tests

From the repository root:

```bash
python -m pytest -q          # 86 passed
```

## Task 2: running this across multiple servers

Keep the counters in a shared store instead of process memory: Redis with one key per
client (a sorted set of timestamps, or a Lua script so that "trim old entries, count,
add" is a single atomic step). Shard or route by `client_id` so one client always
talks to the same Redis shard. If a little inaccuracy is acceptable, each server can
keep local counters and sync them to Redis every so often, trading exact limits for
speed and fewer network calls.

## Task 3: how the design changes for a 5 GB file

Today the pipeline reads the whole file into memory, which is fine for small files but
not for 5 GB. For a big file I would:

- **Stream** the input row by row with `csv.reader` on an open file instead of reading it all, and
  write `rejected.csv` incrementally as each bad row is found.
- **Dedupe without holding everything in RAM.** Keep only a hash map of the latest row
  per email if the number of unique emails fits in memory. If it does not, use
  disk-backed storage: load rows into **SQLite** or **DuckDB** (an `INSERT ... ON CONFLICT`
  upsert that keeps the newest `updated_at` and fills empty fields), or do an
  **external sort** by email and merge neighbouring rows in one pass.
- **Process in chunks** (for example 100,000 rows at a time) and write the output
  incrementally, so memory use stays flat whatever the file size.

## Task 4: 3 things to change before production

1. **Replace SQLite with Postgres and use a real queue.** SQLite allows one writer
   at a time and the worker polls the table. Postgres plus a queue (SQS, Redis streams,
   RabbitMQ) lets many workers share the load, with proper locking
   (`SELECT ... FOR UPDATE SKIP LOCKED`) so two workers never send the same event.
2. **Add security.** Authenticate callers and verify a request signature (for example an
   HMAC header), add rate limiting and a body size limit, and keep secrets in a secrets
   manager instead of environment files.
3. **Add observability and failure handling.** Send events that exhaust their retries to a
   dead-letter queue instead of leaving them as `failed` rows, add metrics and structured
   logs (delivery latency, retry counts, failure rate), alerts, and a circuit breaker so
   a dead destination is not hammered.

## Design decisions and edge cases

**Task 1**
- Rules are checked strictly: exactly `X>Y` with uppercase `A-Z`. Anything else
  (lowercase, `A->B`, `None`, a non-list) returns `IMPOSSIBLE` instead of crashing.
- An empty list and a self-rule like `A>A` are `IMPOSSIBLE`.
- Duplicate rules are fine (checked by comparing to the stored successor/predecessor).
- O(n) time: one pass over the rules, then one walk over at most 26 letters.

**Task 2**
- The window is `(t - W, t]`: open on the left, so a request at exactly `t - W` is
  outside the window. The deque is trimmed with `oldest <= t - W`.
- Rejected requests are never added to the deque, so they do not count.
- `N = 0` rejects everything. `W = 0` means an empty window, so every request is
  accepted when `N > 0`. A random test compares the fast version with a slow brute force.
- Each timestamp is pushed once and popped at most once, so it is amortized O(n).

**Task 3**
- Reason order is `missing_email`, then `invalid_email`, then `invalid_date`.
- Duplicates are merged, not rejected. Rows are processed oldest to newest, so the newer
  value wins field by field and an empty newer field keeps the older value.
- Dates are normalized to `YYYY-MM-DD`, so sorting dates as text is safe.
- **One extra reason code, `malformed_row`**, is used for rows with the wrong number of
  columns or undecodable bytes (the three codes in the brief cannot describe those).
  If the header lacks a required column, every row is rejected as `malformed_row`.
  An empty file produces two header-only output files and no crash.
- Name Title Case is done word by word with `capitalize()`, so `mcdonald` becomes
  `Mcdonald`. That is a known simplification.

**Task 4**
- Idempotency is done by the database: `id` is the `PRIMARY KEY` and the insert is
  `INSERT OR IGNORE`; `rowcount` says if it was new. There is no "check then insert".
  A repeated id with a different body is still treated as a duplicate (the first one wins).
- WAL mode and a 5 second `busy_timeout` are set on every connection.
- `POST /events` only writes one row, so it returns at once. A background asyncio task
  (started in the lifespan handler) does the forwarding.
- Only HTTP **200** counts as delivered. Retries use
  `min(60, 1 * 2**attempt) * random(0.5, 1.5)` seconds, at most 5 attempts, then `failed`.
  `next_attempt_at` is stored in the database, so retries survive a restart.
- The HTTP sender and the delay function are parameters of `create_app`, so tests
  replace them with fakes.
- The worker is designed for one process. Running several copies against one database
  could send an event twice (see production point 1).
- The optional LLM bonus (`/events/failed/summary`) is **not implemented**, because no
  API key was provided.
