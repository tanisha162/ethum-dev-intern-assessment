"""Background worker: forwards pending events and handles retries."""

import asyncio
import logging
import os
import random
import time

import httpx

import database

logger = logging.getLogger("webhook")

# Where events are forwarded. This URL randomly answers 200, 500 or 503.
# It can be overridden with an environment variable (handy for local demos).
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "https://httpbin.org/status/200,500,503")

MAX_ATTEMPTS = 5
BASE_DELAY = 1.0   # seconds
MAX_DELAY = 60.0   # seconds (the cap)


def backoff_delay(attempt):
    """Seconds to wait after the given failed attempt (1, 2, 3, ...).

    Exponential: base * 2**attempt, but never more than the cap.
    Jitter: multiply by a random number between 0.5 and 1.5 so that many
    failing events do not all retry at exactly the same moment.
    """
    delay = min(MAX_DELAY, BASE_DELAY * 2 ** attempt)
    return delay * random.uniform(0.5, 1.5)


async def http_sender(event):
    """Default sender: POST the event to WEBHOOK_URL, return the HTTP status code.

    Network problems raise an exception; the worker treats that as a failure.
    """
    body = {"id": event["id"], "type": event["type"], "payload": event["payload"]}
    async with httpx.AsyncClient(timeout=5.0) as client:
        response = await client.post(WEBHOOK_URL, json=body)
    return response.status_code


async def deliver_one(db_path, event, sender, delay_fn, now_fn):
    """Try to deliver one event once, and record what happened."""
    attempt = event["attempts"] + 1  # this is attempt number 1, 2, 3 ...
    try:
        status_code = await sender(event)
        error = None if status_code == 200 else "HTTP " + str(status_code)
    except Exception as exc:  # timeouts, DNS errors, ...
        error = type(exc).__name__ + ": " + str(exc)

    if error is None:
        database.mark_delivered(db_path, event["id"], attempt)
        logger.info("event %s delivered on attempt %d", event["id"], attempt)
    elif attempt >= MAX_ATTEMPTS:
        database.mark_failed(db_path, event["id"], attempt, error)
        logger.warning("event %s FAILED for good after %d attempts (%s)",
                       event["id"], attempt, error)
    else:
        delay = delay_fn(attempt)
        # The next try time goes into the DATABASE, so a restart does not lose it.
        database.mark_retry(db_path, event["id"], attempt, error, now_fn() + delay)
        logger.info("event %s attempt %d failed (%s); retry in %.1fs",
                    event["id"], attempt, error, delay)


async def process_due_events(db_path, sender, delay_fn, now_fn=time.time):
    """Deliver every event that is due right now. Returns how many were tried."""
    due = database.get_due_events(db_path, now_fn())
    # Events are independent, so try them at the same time.
    await asyncio.gather(
        *(deliver_one(db_path, event, sender, delay_fn, now_fn) for event in due)
    )
    return len(due)


async def worker_loop(db_path, sender, delay_fn, poll_interval):
    """Runs forever: look for due events, deliver them, sleep, repeat.

    On startup the very first pass picks up every event that is still
    'pending' and due - that is what makes restarts safe.
    """
    logger.info("worker started")
    while True:
        try:
            await process_due_events(db_path, sender, delay_fn)
        except asyncio.CancelledError:
            raise
        except Exception:  # never let the worker die because of one bad pass
            logger.exception("worker pass failed")
        await asyncio.sleep(poll_interval)
