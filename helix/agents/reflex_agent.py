# Copyright (c) 2026 HELIX. All rights reserved.
# HELIX Personal Intelligence OS
"""ReflexAgent manages self-improvement and behavioural rules."""

import asyncio
import logging
from typing import Any
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from helix.event_bus import bus, ChatTurn
from helix.db.schema import get_session
from helix.llm_client import llm_client
from helix.config import config

logger = logging.getLogger(__name__)

class ReflexAgent:
    """Agent that reflects on conversations to extract rules."""

    def __init__(self) -> None:
        self._stop_event = asyncio.Event()
        self._tasks: list[asyncio.Task[Any]] = []
        self._turn_count = 0

        self.rules_file = Path(config.vault.index_path).expanduser() / "self" / "rules.md"
        self.rules_file.parent.mkdir(parents=True, exist_ok=True)

        bus.subscribe(ChatTurn, self._on_chat_turn)

    async def _on_chat_turn(self, event: ChatTurn) -> None:
        """Tracks chat turns and conditionally triggers reflection."""
        if event.role == "user":
            self._turn_count += 1
            if self._turn_count >= 5:
                self._turn_count = 0
                asyncio.create_task(self.reflect(event.session_id))

    _ALLOWED_RULE_TYPES = frozenset({"retrieval", "behavioural", "preference", "memory", "task"})
    _MAX_RULE_TEXT_LENGTH = 500

    async def _fetch_recent_turns(self, limit: int = 20) -> list[Any]:
        async with get_session() as session:
            result = await session.execute(
                text("SELECT role, content FROM conversations ORDER BY timestamp DESC LIMIT :limit"),
                {"limit": limit},
            )
            rows = list(result.fetchall())
        rows.reverse()
        return rows

    def _build_reflection_prompt(self, formatted_turns: str) -> str:
        return f"""
            Review this conversation session and identify improvements.

            Session summary:
            <session>
            {formatted_turns}
            </session>

            Identify and write:
            1. Any questions the assistant answered poorly or incompletely
            2. Information the user had to repeat (suggests memory gap)
            3. User preferences revealed (communication style, topics, formats)
            4. Any tasks or commitments mentioned but not tracked

            Write improvement rules in this exact JSON format:
            {{
              "rules": [
                {{
                  "rule_text": "When user asks about X, always also check Y",
                  "rule_type": "retrieval",
                  "confidence": 0.8
                }}
              ],
              "user_preferences": ["prefers bullet points"],
              "missed_tasks": ["follow up with John by Friday"]
            }}
            """

    @classmethod
    def _sanitize_rule(cls, raw_rule: Any) -> dict[str, Any] | None:
        """Sanitize LLM-emitted reflection rules before DB and Markdown persistence."""
        import re

        if not isinstance(raw_rule, dict):
            return None
        raw_text = str(raw_rule.get("rule_text", ""))
        cleaned_text = re.sub(r"[\x00-\x1f\x7f]+", " ", raw_text).strip()
        cleaned_text = re.sub(r"\s+", " ", cleaned_text)[: cls._MAX_RULE_TEXT_LENGTH]
        if not cleaned_text:
            return None
        # Neutralize leading markdown heading/HTML injection tokens in rules.md
        cleaned_text = cleaned_text.replace("<", "&lt;").replace(">", "&gt;")

        raw_type = str(raw_rule.get("rule_type", "behavioural")).strip().lower()
        rule_type = raw_type if raw_type in cls._ALLOWED_RULE_TYPES else "behavioural"

        try:
            confidence = float(raw_rule.get("confidence", 0.7))
        except (TypeError, ValueError):
            confidence = 0.7
        confidence = max(0.0, min(1.0, confidence))

        return {"rule_text": cleaned_text, "rule_type": rule_type, "confidence": confidence}

    async def _persist_rules(self, rules: list[dict[str, Any]], now_str: str) -> None:
        import aiofiles

        async with get_session() as session:
            for rule in rules:
                await session.execute(
                    text("""
                        INSERT INTO reflex_rules (id, rule_text, rule_type, confidence, created_at)
                        VALUES (:id, :txt, :type, :conf, :now)
                    """),
                    {
                        "id": str(uuid.uuid4()),
                        "txt": rule["rule_text"],
                        "type": rule["rule_type"],
                        "conf": rule["confidence"],
                        "now": now_str,
                    },
                )
            await session.commit()

        file_is_empty = (not self.rules_file.exists()) or self.rules_file.stat().st_size == 0
        async with aiofiles.open(self.rules_file, "a", encoding="utf-8") as f:
            if file_is_empty:
                await f.write("# HELIX Behavioural Rules\n*Auto-generated by ReflexAgent.*\n\n")
            for rule in rules:
                await f.write(f"- **{rule['rule_type'].capitalize()}**: {rule['rule_text']}\n")

    async def reflect(self, session_id: str | None = None) -> None:
        """Trigger reflection loop based on recent conversation context."""
        import re

        logger.info("ReflexAgent reflection triggered.")
        try:
            rows = await self._fetch_recent_turns()
            if not rows:
                return

            formatted_turns = "\n".join(f"{r[0].upper()}: {r[1]}" for r in rows)
            prompt = self._build_reflection_prompt(formatted_turns)
            response_text = await llm_client.generate(
                prompt=prompt, system="Return ONLY valid JSON.", expect_json=True
            )
            cleaned = re.sub(r"^```json\s*|\s*```$", "", response_text.strip())
            data = json.loads(cleaned)

            raw_rules = data.get("rules", []) if isinstance(data, dict) else []
            sanitized = [r for item in raw_rules if (r := self._sanitize_rule(item)) is not None]
            if not sanitized:
                return

            await self._persist_rules(sanitized, datetime.now(timezone.utc).isoformat())
            logger.info("ReflexAgent stored %d new rules.", len(sanitized))
        except json.JSONDecodeError:
            logger.warning("ReflexAgent failed to parse LLM JSON.")
        except Exception as e:
            logger.error("ReflexAgent reflection failed: %s", e)

    async def run(self) -> None:
        while not self._stop_event.is_set():
            await asyncio.sleep(1.0)

    async def stop(self) -> None:
        self._stop_event.set()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        logger.info("ReflexAgent stopped.")
