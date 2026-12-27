from __future__ import annotations

import json
import logging
import os
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


class RedisBroadcaster:
    """Optional Redis Pub/Sub publisher; degrades gracefully if Redis is unset or unreachable."""

    def __init__(self, redis_url: str = "", channel: str = "ndr_rescue:events") -> None:
        self.channel = channel
        self._client = None
        if redis_url:
            try:
                import redis  # type: ignore

                self._client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=2)
                self._client.ping()
                logger.info("Connected to Redis pub/sub channel %s", channel)
            except Exception as exc:
                logger.warning("Redis unavailable (%s); continuing without Redis pub/sub", exc)
                self._client = None

    def publish(self, event_payload: dict[str, Any]) -> None:
        if self._client is None:
            return
        try:
            self._client.publish(self.channel, json.dumps(event_payload, ensure_ascii=False))
        except Exception as exc:
            logger.debug("Redis publish failed: %s", exc)


def create_db_session_factory(database_url: str):
    # Normalize Supabase/Render postgres:// or postgresql:// URLs to psycopg v3 driver
    if database_url.startswith("postgres://"):
        database_url = "postgresql+psycopg://" + database_url[len("postgres://") :]
    elif database_url.startswith("postgresql://"):
        database_url = "postgresql+psycopg://" + database_url[len("postgresql://") :]

    connect_args: dict[str, Any] = {}
    if database_url.startswith("sqlite:///"):
        raw_path = database_url[len("sqlite:///") :]
        if raw_path and raw_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(raw_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        connect_args = {"check_same_thread": False}
    elif database_url == "sqlite:///:memory:":
        connect_args = {"check_same_thread": False}

    engine_kwargs: dict[str, Any] = {"connect_args": connect_args, "future": True}
    if database_url == "sqlite:///:memory:":
        engine_kwargs["poolclass"] = StaticPool
    elif not database_url.startswith("sqlite"):
        engine_kwargs["pool_pre_ping"] = True

    engine = create_engine(database_url, **engine_kwargs)

    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.close()

    from ops_audit import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
