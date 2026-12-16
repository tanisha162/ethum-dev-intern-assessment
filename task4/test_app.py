import asyncio
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import database
import worker
from app import create_app

BODY = {"id": "evt_1", "type": "lead.created", "payload": {"name": "Amy"}}


def no_delay(attempt):
    """Injected delay function: retry immediately so tests are fast."""
    return 0


def count_rows(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "test.db")
    database.init_db(path)
    return path


@pytest.fixture
def client(tmp_path):
    """App with the background worker switched OFF (pure API tests)."""
    app = create_app(db_path=str(tmp_path / "api.db"), start_worker=False)
    with TestClient(app) as test_client:
        yield test_client


def wait_until(condition, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


# ---------- 1. idempotency ----------

def test_new_event_then_duplicate(client):
    first = client.post("/events", json=BODY)
    assert first.status_code == 201
    second = client.post("/events", json=BODY)
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert client.get("/stats").json()["pending"] == 1  # stored only once


def test_duplicate_keeps_the_original_event(client):
    client.post("/events", json=BODY)
    other = {"id": "evt_1", "type": "other.type", "payload": {"x": 1}}
    assert client.post("/events", json=other).status_code == 200
    assert client.get("/events/evt_1").json()["type"] == "lead.created"


def test_concurrent_identical_posts_store_exactly_one_row(tmp_path):
    db = str(tmp_path / "concurrent.db")
    app = create_app(db_path=db, start_worker=False)
    with TestClient(app) as test_client:
        def post(_):
            return test_client.post("/events", json=BODY).status_code

        with ThreadPoolExecutor(max_workers=20) as pool:
            codes = list(pool.map(post, range(60)))

    assert codes.count(201) == 1      # exactly one request created it
    assert codes.count(200) == 59     # everyone else saw a duplicate
    assert count_rows(db) == 1


def test_concurrent_inserts_at_database_level(db_path):
    # Same idea without HTTP: many threads, each with its own connection.
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(
            lambda _: database.insert_event(db_path, "evt_x", "t", {"a": 1}),
            range(50)))
    assert results.count(True) == 1
    assert count_rows(db_path) == 1


# ---------- 2. retry logic (HTTP call is mocked) ----------

def make_sender(codes):
    """Fake sender that returns the given status codes one by one."""
    calls = []

    async def sender(event):
        calls.append(event["id"])
        code = codes[min(len(calls) - 1, len(codes) - 1)]
        if isinstance(code, Exception):
            raise code
        return code

    sender.calls = calls
    return sender


def run_until_settled(db_path, sender, max_rounds=20):
    for _ in range(max_rounds):
        tried = asyncio.run(worker.process_due_events(db_path, sender, no_delay))
        if tried == 0:
            return


def test_fail_then_succeed(db_path):
    database.insert_event(db_path, "evt_1", "t", {})
    sender = make_sender([503, 200])

    asyncio.run(worker.process_due_events(db_path, sender, no_delay))
    event = database.get_event(db_path, "evt_1")
    assert event["status"] == "pending"
    assert event["attempts"] == 1
    assert event["last_error"] == "HTTP 503"

    asyncio.run(worker.process_due_events(db_path, sender, no_delay))
    event = database.get_event(db_path, "evt_1")
    assert event["status"] == "delivered"
    assert event["attempts"] == 2


def test_five_failures_mark_event_failed(db_path):
    database.insert_event(db_path, "evt_1", "t", {})
    sender = make_sender([500])  # always 500

    run_until_settled(db_path, sender)

    event = database.get_event(db_path, "evt_1")
    assert event["status"] == "failed"
    assert event["attempts"] == 5
    assert event["last_error"] == "HTTP 500"
    assert len(sender.calls) == 5  # and it is NOT tried a sixth time


def test_network_exception_counts_as_failure(db_path):
    database.insert_event(db_path, "evt_1", "t", {})
    sender = make_sender([TimeoutError("took too long"), 200])

    run_until_settled(db_path, sender)

    event = database.get_event(db_path, "evt_1")
    assert event["status"] == "delivered"
    assert event["attempts"] == 2


def test_only_status_200_means_delivered(db_path):
    database.insert_event(db_path, "evt_1", "t", {})
    run_until_settled(db_path, make_sender([201]))  # 201 is not 200
    assert database.get_event(db_path, "evt_1")["status"] == "failed"


def test_event_not_due_yet_is_skipped(db_path):
    database.insert_event(db_path, "evt_1", "t", {})
    sender = make_sender([500, 200])
    # Retry delay of one hour: the second pass must NOT retry it.
    asyncio.run(worker.process_due_events(db_path, sender, lambda attempt: 3600))
    tried = asyncio.run(worker.process_due_events(db_path, sender, lambda attempt: 3600))
    assert tried == 0
    assert len(sender.calls) == 1
    assert database.get_event(db_path, "evt_1")["next_attempt_at"] > time.time() + 3000


def test_backoff_grows_is_capped_and_has_jitter():
    for attempt in range(1, 12):
        expected = min(worker.MAX_DELAY, worker.BASE_DELAY * 2 ** attempt)
        for _ in range(50):
            delay = worker.backoff_delay(attempt)
            assert 0.5 * expected <= delay <= 1.5 * expected
    assert len({worker.backoff_delay(3) for _ in range(20)}) > 1  # random


# ---------- background worker inside the running app ----------

def test_post_returns_immediately_and_worker_delivers_later(tmp_path):
    async def slow_sender(event):
        await asyncio.sleep(0.5)  # pretend the remote server is slow
        return 200

    app = create_app(db_path=str(tmp_path / "w.db"), sender=slow_sender,
                     delay_fn=no_delay, poll_interval=0.02)
    with TestClient(app) as test_client:
        start = time.time()
        assert test_client.post("/events", json=BODY).status_code == 201
        assert time.time() - start < 0.4  # did not wait for the 0.5 s forward
        assert wait_until(
            lambda: test_client.get("/events/evt_1").json()["status"] == "delivered")


def test_pending_events_are_picked_up_after_restart(tmp_path):
    db = str(tmp_path / "restart.db")
    # "Before the crash": the service stored two events and then died.
    database.init_db(db)
    database.insert_event(db, "old_1", "t", {})
    database.insert_event(db, "old_2", "t", {})

    # "After the restart": a new app starts on the same database file.
    app = create_app(db_path=db, sender=make_sender([200]),
                     delay_fn=no_delay, poll_interval=0.02)
    with TestClient(app) as test_client:
        assert wait_until(lambda: test_client.get("/stats").json()["delivered"] == 2)


def test_scheduled_retry_survives_restart(tmp_path):
    db = str(tmp_path / "retry.db")
    database.init_db(db)
    database.insert_event(db, "evt_1", "t", {})
    # First run: one failure, retry scheduled in the DB (far in the future).
    asyncio.run(worker.process_due_events(db, make_sender([500]), lambda a: 3600))
    assert database.get_event(db, "evt_1")["status"] == "pending"
    # Restart: not due yet, so nothing is sent.
    sender = make_sender([200])
    app = create_app(db_path=db, sender=sender, poll_interval=0.02)
    with TestClient(app):
        time.sleep(0.2)
    assert sender.calls == []


# ---------- 3. validation ----------

@pytest.mark.parametrize("bad_body", [
    {},                                                    # everything missing
    {"type": "t", "payload": {}},                          # no id
    {"id": "e", "payload": {}},                            # no type
    {"id": "e", "type": "t"},                              # no payload
    {"id": "", "type": "t", "payload": {}},                # empty id
    {"id": "   ", "type": "t", "payload": {}},             # blank id
    {"id": "e", "type": "", "payload": {}},                # empty type
    {"id": 123, "type": "t", "payload": {}},               # id not a string
    {"id": "e", "type": 5, "payload": {}},                 # type not a string
    {"id": "e", "type": "t", "payload": "text"},           # payload not an object
    {"id": "e", "type": "t", "payload": [1, 2]},           # payload is a list
    {"id": "e", "type": "t", "payload": None},             # payload null
])
def test_bad_bodies_get_422(client, bad_body):
    response = client.post("/events", json=bad_body)
    assert response.status_code == 422
    assert "detail" in response.json()  # a clear error message
    assert client.get("/stats").json()["pending"] == 0  # nothing was stored


def test_invalid_json_gets_422(client):
    response = client.post("/events", content="{not json",
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_empty_payload_object_is_allowed(client):
    assert client.post("/events", json={"id": "e", "type": "t", "payload": {}}).status_code == 201


# ---------- GET /events/{id} ----------

def test_get_event_and_404(client):
    client.post("/events", json=BODY)
    event = client.get("/events/evt_1").json()
    assert event["id"] == "evt_1"
    assert event["type"] == "lead.created"
    assert event["payload"] == {"name": "Amy"}
    assert event["status"] == "pending"
    assert event["attempts"] == 0
    assert event["last_error"] is None

    missing = client.get("/events/nope")
    assert missing.status_code == 404


# ---------- 4. stats ----------

def test_stats_empty_has_all_three_keys(client):
    assert client.get("/stats").json() == {"pending": 0, "delivered": 0, "failed": 0}


def test_stats_counts_each_status(db_path):
    for name in ["a", "b", "c", "d"]:
        database.insert_event(db_path, name, "t", {})
    database.mark_delivered(db_path, "a", 1)
    database.mark_delivered(db_path, "b", 2)
    database.mark_failed(db_path, "c", 5, "HTTP 500")
    assert database.get_stats(db_path) == {"pending": 1, "delivered": 2, "failed": 1}


def test_stats_through_api_after_delivery(tmp_path):
    app = create_app(db_path=str(tmp_path / "s.db"), sender=make_sender([200]),
                     delay_fn=no_delay, poll_interval=0.02)
    with TestClient(app) as test_client:
        test_client.post("/events", json=BODY)
        assert wait_until(lambda: test_client.get("/stats").json()["delivered"] == 1)
        assert test_client.get("/stats").json() == {"pending": 0, "delivered": 1, "failed": 0}
