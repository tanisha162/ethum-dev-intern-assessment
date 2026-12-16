"""Webhook ingestion service: FastAPI + SQLite.

Run:  uvicorn app:app --port 8000
"""

import asyncio
import contextlib
import logging
import os
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StringConstraints

import database
import worker

# A string that is trimmed and must not be empty afterwards.
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class EventIn(BaseModel):
    id: NonEmptyStr
    type: NonEmptyStr
    payload: dict[str, Any]  # must be a JSON object (not a list, string, null...)


def create_app(db_path=None, sender=None, delay_fn=None,
               start_worker=True, poll_interval=0.5):
    """Build the app. The sender and delay function can be replaced in tests."""
    if db_path is None:
        db_path = os.environ.get("EVENTS_DB", "events.db")
    if sender is None:
        sender = worker.http_sender
    if delay_fn is None:
        delay_fn = worker.backoff_delay

    # uvicorn does not configure the root logger, so do it once for our logs.
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    @contextlib.asynccontextmanager
    async def lifespan(app):
        database.init_db(db_path)
        task = None
        if start_worker:
            task = asyncio.create_task(
                worker.worker_loop(db_path, sender, delay_fn, poll_interval)
            )
        yield
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="Webhook Ingestion Service", lifespan=lifespan)

    # These are plain `def` routes, so FastAPI runs them in a thread pool.
    # The POST only writes one row and returns: it never waits for forwarding.
    @app.post("/events")
    def create_event(event: EventIn):
        is_new = database.insert_event(db_path, event.id, event.type, event.payload)
        if is_new:
            return JSONResponse(status_code=201,
                                content={"id": event.id, "status": "pending"})
        return JSONResponse(status_code=200,
                            content={"id": event.id, "duplicate": True})

    @app.get("/events/{event_id}")
    def read_event(event_id: str):
        event = database.get_event(db_path, event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="Event not found")
        return event

    @app.get("/stats")
    def read_stats():
        return database.get_stats(db_path)

    return app


# This is the object uvicorn starts: `uvicorn app:app`
app = create_app()
