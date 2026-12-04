from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import PROJECT_ROOT


class GroundTruthLogger:
    """Records precise ground-truth traffic incidents (timestamps, visible cameras, 2D bboxes)
    to both in-memory ring buffer and persistent JSONL for downstream CV evaluation."""

    def __init__(self) -> None:
        self.history: list[dict[str, Any]] = []
        self.active_snapshot: list[dict[str, Any]] = []
        date_tag = datetime.now(timezone.utc).strftime("%Y%m%d")
        self.log_path: Path = PROJECT_ROOT / "data" / f"ground_truth_{date_tag}.jsonl"
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    def record_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        entry = {
            "wall_time_utc": self._now_iso(),
            "action": action,
            **payload,
        }
        self.history.append(entry)
        if len(self.history) > 500:
            self.history = self.history[-500:]
        try:
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass
        return entry

    def update_active(self, active_events: list[dict[str, Any]]) -> None:
        ts = self._now_iso()
        self.active_snapshot = [{**ev, "updated_utc": ts} for ev in active_events]
