"""Thread-safe live progress logger (`stderr` + `run.log`) and structured `events.jsonl` writer."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class RunLogger:
    """Streams live stage/page telemetry to `stderr`, `run.log`, and `events.jsonl`."""

    def __init__(self, run_dir: str | Path, *, quiet: bool | None = None) -> None:
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.run_dir / "run.log"
        self.events_path = self.run_dir / "events.jsonl"
        self._lock = threading.Lock()
        self.started_monotonic = time.monotonic()
        self.started_at_iso = datetime.now(timezone.utc).isoformat()
        if quiet is None:
            self.quiet = bool(
                os.environ.get("AKSHARA_QUIET") == "1" or os.environ.get("PYTEST_CURRENT_TEST")
            )
        else:
            self.quiet = bool(quiet)

    def info(self, stage: str, message: str, **fields: Any) -> None:
        self._emit("info", stage, message, fields)

    def warn(self, stage: str, message: str, **fields: Any) -> None:
        self._emit("warn", stage, message, fields)

    def page_progress(
        self,
        done: int,
        total: int,
        *,
        page_number: int,
        model: str,
        status: str,
        cost_usd: float = 0.0,
        total_spent_usd: float = 0.0,
        ceiling_usd: float | None = None,
        cached_ratio: float | None = None,
        duration_s: float | None = None,
        note: str = "",
    ) -> None:
        pct = (done * 100.0 / max(1, total))
        parts = [f"[{done:>3d}/{total:<3d} {pct:5.1f}%] p.{page_number:04d} {status} ({model}"]
        if duration_s is not None:
            parts.append(f", {duration_s:.1f}s")
        if cached_ratio is not None and cached_ratio > 0:
            parts.append(f", cache {cached_ratio * 100.0:.0f}%")
        cap_str = f" / ${ceiling_usd:.2f}" if ceiling_usd is not None else ""
        parts.append(f", +${cost_usd:.4f}, total ${total_spent_usd:.4f}{cap_str})")
        if note:
            parts.append(f" [{note}]")
        msg = "".join(parts)
        self._emit(
            "info",
            "Stage 2/5 Primary",
            msg,
            {
                "event": "page_complete",
                "done": done,
                "total": total,
                "page_number": page_number,
                "model": model,
                "status": status,
                "cost_usd": round(cost_usd, 6),
                "total_spent_usd": round(total_spent_usd, 6),
                "cached_ratio": round(cached_ratio, 4) if cached_ratio is not None else None,
                "duration_s": round(duration_s, 3) if duration_s is not None else None,
                "note": note,
            },
        )

    def elapsed_seconds(self) -> float:
        return round(time.monotonic() - self.started_monotonic, 2)

    def _emit(self, level: str, stage: str, message: str, fields: dict[str, Any]) -> None:
        now_local = datetime.now().strftime("%H:%M:%S")
        now_utc = datetime.now(timezone.utc).isoformat()
        prefix = "WARN " if level == "warn" else ""
        line = f"[{now_local}] {stage:<22} | {prefix}{message}\n"
        event_obj = {
            "timestamp": now_utc,
            "level": level,
            "stage": stage,
            "message": message,
            **fields,
        }
        event_line = json.dumps(event_obj, ensure_ascii=False) + "\n"
        with self._lock:
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line)
            with self.events_path.open("a", encoding="utf-8") as efh:
                efh.write(event_line)
            if not self.quiet:
                sys.stderr.write(line)
                sys.stderr.flush()
