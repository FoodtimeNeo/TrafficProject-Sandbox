from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Awaitable, Callable

import yaml

from .config import SCENARIOS_DIR

logger = logging.getLogger("trans_sandbox.scenario_runner")


class ScenarioRunner:
    """Executes YAML-defined timed stress-test scenarios against the live sandbox."""

    def __init__(self, dispatch_fn: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self._dispatch = dispatch_fn
        self._task: asyncio.Task[None] | None = None
        self.active_scenario: str | None = None
        self.current_step: int = 0
        self.total_steps: int = 0

    def list_scenarios(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not SCENARIOS_DIR.exists():
            return out
        for p in sorted(SCENARIOS_DIR.glob("*.yaml")):
            try:
                doc = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
                out.append({
                    "id": p.stem,
                    "name": doc.get("name", p.stem),
                    "description": doc.get("description", ""),
                    "steps": len(doc.get("steps", [])),
                })
            except Exception:
                continue
        return out

    async def start(self, scenario_id: str) -> dict[str, Any]:
        await self.stop()
        path = SCENARIOS_DIR / f"{scenario_id}.yaml"
        if not path.exists():
            raise FileNotFoundError(f"Scenario '{scenario_id}' not found")
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        steps: list[dict[str, Any]] = doc.get("steps", [])
        self.active_scenario = scenario_id
        self.current_step = 0
        self.total_steps = len(steps)
        self._task = asyncio.create_task(self._run_loop(scenario_id, steps))
        return {"status": "started", "scenario_id": scenario_id, "steps": len(steps)}

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        self.active_scenario = None
        self.current_step = 0
        self.total_steps = 0

    async def _run_loop(self, scenario_id: str, steps: list[dict[str, Any]]) -> None:
        logger.info("Starting scenario '%s' (%d steps)", scenario_id, len(steps))
        try:
            for idx, step in enumerate(steps, start=1):
                delay = float(step.get("delay_s", 0.0))
                if delay > 0:
                    await asyncio.sleep(delay)
                self.current_step = idx
                cmd = step.get("command")
                if isinstance(cmd, dict):
                    await self._dispatch(cmd)
        except asyncio.CancelledError:
            logger.info("Scenario '%s' cancelled.", scenario_id)
            raise
        finally:
            self.active_scenario = None

    def status(self) -> dict[str, Any]:
        return {
            "active_scenario": self.active_scenario,
            "current_step": self.current_step,
            "total_steps": self.total_steps,
        }
