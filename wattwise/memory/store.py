"""Persistent SQLite preference memory, async background consolidation, and compaction."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from wattwise.config.settings import get_settings
from wattwise.observability.logging import get_logger, log_event
from wattwise.observability.pii_redactor import redact_payload, redact_text
from wattwise.observability.tracing import get_tracer

_logger = get_logger("wattwise.memory")
_tracer = get_tracer("wattwise.memory")


class AsyncPreferenceMemoryStore:
    """Persistent SQLite-backed long-term memory for homeowner energy preferences.

    All text and structured facts are actively scrubbed for PII before storage.
    """

    def __init__(self, db_path: str | None = None) -> None:
        self._db_path = db_path or get_settings().memory_db_path
        self._background_tasks: set[asyncio.Task[Any]] = set()

    async def initialize(self) -> None:
        """Create the persistent memory table if it does not already exist."""
        Path(os.path.dirname(self._db_path) or ".").mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS homeowner_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    preferences_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            await db.commit()

    async def save_consolidated_memory(
        self,
        *,
        user_id: str,
        session_id: str,
        raw_summary: str,
        preferences: dict[str, Any],
    ) -> None:
        """Persist PII-redacted memory summary and structured preferences."""
        with _tracer.start_as_current_span("memory.save_consolidated") as span:
            span.set_attribute("wattwise.user_id", user_id)
            span.set_attribute("wattwise.session_id", session_id)
            await self.initialize()

            safe_summary = redact_text(raw_summary)
            safe_prefs = redact_payload(preferences)
            created_at = datetime.now(UTC).isoformat()

            async with aiosqlite.connect(self._db_path) as db:
                await db.execute(
                    """
                    INSERT INTO homeowner_memories (
                        user_id, session_id, summary, preferences_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (user_id, session_id, safe_summary, json.dumps(safe_prefs), created_at),
                )
                await db.commit()

            log_event(
                _logger,
                "memory_consolidated",
                user_id=user_id,
                session_id=session_id,
                preference_keys=sorted(safe_prefs.keys()),
            )

    async def recall_recent_memories(
        self,
        user_id: str,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Retrieve the most recent consolidated memories for a homeowner."""
        await self.initialize()
        async with aiosqlite.connect(self._db_path) as db:
            cursor = await db.execute(
                """
                SELECT session_id, summary, preferences_json, created_at
                FROM homeowner_memories
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, limit),
            )
            rows = await cursor.fetchall()

        return [
            {
                "session_id": row[0],
                "summary": row[1],
                "preferences": json.loads(row[2]),
                "created_at": row[3],
            }
            for row in rows
        ]

    def schedule_background_consolidation(
        self,
        *,
        user_id: str,
        session_id: str,
        raw_summary: str,
        preferences: dict[str, Any],
    ) -> asyncio.Task[Any]:
        """Run memory consolidation asynchronously so UI / agent turns are never blocked."""
        task = asyncio.create_task(
            self.save_consolidated_memory(
                user_id=user_id,
                session_id=session_id,
                raw_summary=raw_summary,
                preferences=preferences,
            ),
            name=f"wattwise-memory-{session_id}",
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    async def flush_background_tasks(self) -> None:
        """Await any in-flight background memory consolidation tasks (useful in tests/shutdown)."""
        if self._background_tasks:
            await asyncio.gather(*list(self._background_tasks), return_exceptions=True)


def compact_conversation_history(
    messages: list[dict[str, str]],
    *,
    max_tokens: int | None = None,
    keep_recent_turns: int = 4,
) -> list[dict[str, str]]:
    """Apply token-budget sliding-window compaction with summary header to prevent context bloat.

    Uses a deterministic ~4 chars/token estimate to fold older turns into a concise
    system summary while keeping the most recent ``keep_recent_turns`` intact.
    """
    budget = max_tokens or get_settings().max_history_tokens
    estimated_tokens = sum(max(1, len(m.get("content", "")) // 4) for m in messages)
    if estimated_tokens <= budget or len(messages) <= keep_recent_turns:
        return list(messages)

    older = messages[:-keep_recent_turns]
    recent = messages[-keep_recent_turns:]

    bullet_points = []
    for msg in older:
        role = msg.get("role", "user")
        snippet = redact_text(msg.get("content", "")).strip().replace("\n", " ")[:140]
        bullet_points.append(f"- {role}: {snippet}")

    compacted_header = {
        "role": "system",
        "content": (
            f"[Compacted {len(older)} earlier turns to stay within {budget} token budget]\n"
            + "\n".join(bullet_points[:12])
        ),
    }
    return [compacted_header, *recent]
