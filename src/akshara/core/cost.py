"""Thread-safe CostLedger that keeps max_workers concurrency active under --cost-ceiling-usd."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json


class CostCeilingExceeded(RuntimeError):
    pass


class CostSlot:
    """One budget reservation, released for certain when its `with` block ends (`with ledger.slot() as reserved:`).

    Reserving happens when the slot is created, so `CostCeilingExceeded` can be caught around `ledger.slot()`
    apart from errors raised by the work inside the block. Recording or releasing settles the slot once; a
    second settle is a no-op, so it can never give back another worker's reservation. If the block raises
    before the call was recorded, the reservation is returned without spend: a call that was paid for but
    never recorded is under-counted, which is better than every other worker waiting on it forever.
    """

    def __init__(self, ledger: CostLedger, estimated_usd: float | None) -> None:
        self._ledger = ledger
        self._estimated_usd = estimated_usd
        self.reserved_usd = ledger.acquire_slot(estimated_usd)
        self.settled = False

    def renew(self) -> None:
        """Reserve again after settling, for a retry inside the same block (an expired cache, a larger output)."""
        if not self.settled:
            raise RuntimeError("renew() on a slot that still holds its reservation")
        self.reserved_usd = self._ledger.acquire_slot(self._estimated_usd)
        self.settled = False

    def take(self) -> float:
        """Settle the slot and return the amount to release (0.0 if it was already settled)."""
        if self.settled:
            return 0.0
        self.settled = True
        return self.reserved_usd

    def __enter__(self) -> CostSlot:
        return self

    def __exit__(self, *exc: object) -> None:
        if not self.settled:
            self._ledger.release_without_spend(self)


def _reserved_amount(reserved: float | CostSlot) -> float:
    return reserved.take() if isinstance(reserved, CostSlot) else float(reserved)


class CostLedger:
    """Thread-safe spend tracker with pre-call reservation and shared cancellation event.

    Fixes the `akshara_rebuild` bottleneck where setting `cost_ceiling_usd` forced
    single-threaded execution (`max_workers=1`). Here, N concurrent worker threads
    atomically reserve conservative estimated call budgets before dispatching API
    calls, reconcile actual spend on completion, and trip `cancelled_event` the
    instant cumulative spend reaches `ceiling_usd`.
    """

    def __init__(
        self,
        ledger_path: str | Path,
        *,
        ceiling_usd: float | None = None,
        default_reservation_usd: float = 0.008,
    ) -> None:
        self.ledger_path = Path(ledger_path)
        self.jsonl_path = self.ledger_path.with_suffix(".jsonl")
        self.ceiling_usd = float(ceiling_usd) if ceiling_usd is not None else None
        self.default_reservation_usd = float(default_reservation_usd)
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self.cancelled_event = threading.Event()
        self._reserved_usd = 0.0
        self._spent_usd = 0.0
        self._entries: list[dict[str, Any]] = []
        if self.ledger_path.is_file():
            existing = json.loads(self.ledger_path.read_text(encoding="utf-8"))
            self._entries = list(existing.get("entries") or [])
        if self.jsonl_path.is_file():
            jsonl_entries: list[dict[str, Any]] = []
            for ln in self.jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines():
                ln = ln.strip()
                if ln:
                    try:
                        jsonl_entries.append(json.loads(ln))
                    except Exception:
                        continue
            if len(jsonl_entries) > len(self._entries):
                self._entries = jsonl_entries
        self._spent_usd = round(sum(float(item.get("cost_usd") or 0.0) for item in self._entries), 8)

    @property
    def total_spent_usd(self) -> float:
        with self._lock:
            return round(self._spent_usd, 8)

    @property
    def entries(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._entries)

    def slot(self, estimated_usd: float | None = None) -> CostSlot:
        """Reserve budget for one API call; use as `with ledger.slot() as reserved:` so it is always released."""
        return CostSlot(self, estimated_usd)

    def acquire_slot(self, estimated_usd: float | None = None) -> float:
        """Atomically reserve budget before an API call; raise CostCeilingExceeded if over ceiling."""
        reserve = self.default_reservation_usd if estimated_usd is None else max(0.0, float(estimated_usd))
        with self._cond:
            while True:
                if self.cancelled_event.is_set():
                    raise CostCeilingExceeded(f"Cost ceiling (${self.ceiling_usd:.4f}) already reached.")
                if self.ceiling_usd is None:
                    self._reserved_usd += reserve
                    return reserve
                if (self._spent_usd + self._reserved_usd + reserve) <= self.ceiling_usd:
                    self._reserved_usd += reserve
                    return reserve
                # Allow a single call through only if nothing is spent/reserved yet and reserve <= ceiling
                if (self._spent_usd + self._reserved_usd) == 0 and reserve <= self.ceiling_usd:
                    self._reserved_usd += reserve
                    return reserve
                # Wait when only transient in-flight reservations block this call (`_spent_usd + reserve <= ceiling_usd`)
                if self._reserved_usd > 0 and (self._spent_usd + reserve) <= self.ceiling_usd:
                    self._cond.wait()
                    continue
                self.cancelled_event.set()
                self._cond.notify_all()
                raise CostCeilingExceeded(
                    f"Projected spend ${self._spent_usd + self._reserved_usd + reserve:.4f} "
                    f"would exceed ceiling ${self.ceiling_usd:.4f}"
                )

    def release_and_record(
        self,
        reserved_usd: float | CostSlot,
        *,
        stage: str,
        provider: str,
        model: str,
        cost_usd: float,
        page_number: int | None = None,
        input_tokens: int = 0,
        cached_input_tokens: int = 0,
        output_tokens: int = 0,
        thoughts_tokens: int = 0,
        is_batch: bool = False,
        status: str = "ok",
    ) -> dict[str, Any]:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "stage": stage,
            "page_number": page_number,
            "provider": provider,
            "model": model,
            "is_batch": is_batch,
            "status": status,
            "input_tokens": int(input_tokens),
            "cached_input_tokens": int(cached_input_tokens),
            "output_tokens": int(output_tokens),
            "thoughts_tokens": int(thoughts_tokens),
            "cost_usd": round(float(cost_usd), 8),
        }
        release_usd = _reserved_amount(reserved_usd)
        with self._cond:
            self._reserved_usd = max(0.0, self._reserved_usd - release_usd)
            self._spent_usd = round(self._spent_usd + float(cost_usd), 8)
            self._entries.append(entry)
            if self.ceiling_usd is not None and self._spent_usd >= self.ceiling_usd:
                self.cancelled_event.set()
            self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with self.jsonl_path.open("a", encoding="utf-8") as jh:
                jh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            # Avoid O(N^2) full-JSON rewrites on 800-page books while keeping small runs immediately synced
            if len(self._entries) <= 50 or len(self._entries) % 15 == 0 or self.cancelled_event.is_set():
                self._write_snapshot_unlocked()
            self._cond.notify_all()
        return entry

    def flush(self) -> None:
        with self._lock:
            if self._entries or self.ledger_path.is_file():
                self._write_snapshot_unlocked()

    def _write_snapshot_unlocked(self) -> None:
        snapshot = {
            "version": "cost-ledger-v2",
            "ceiling_usd": self.ceiling_usd,
            "total_spent_usd": self._spent_usd,
            "entry_count": len(self._entries),
            "entries": list(self._entries),
        }
        atomic_write_json(self.ledger_path, snapshot)

    def release_without_spend(self, reserved_usd: float | CostSlot) -> None:
        release_usd = _reserved_amount(reserved_usd)
        with self._cond:
            self._reserved_usd = max(0.0, self._reserved_usd - release_usd)
            self._cond.notify_all()


def release_error_or_record(
    ledger: CostLedger,
    reserved: float | CostSlot,
    stage: str,
    provider: Any,
    res: Any,
    *,
    page_number: int | None = None,
    is_batch: bool = False,
) -> None:
    """Settle a failed provider call: record it if it was billed (tokens or cost reported), else release it."""
    prov = (getattr(res, "provenance", None) or {}) if res is not None else {}
    cost_usd = float(prov.get("cost_estimate_usd") or 0.0)
    in_tok = int(prov.get("input_tokens") or 0)
    out_tok = int(prov.get("output_tokens") or 0)
    th_tok = int(prov.get("thoughts_tokens") or 0)
    if cost_usd > 0.0 or in_tok > 0 or out_tok > 0 or th_tok > 0:
        kind = getattr(res, "kind", None)
        status_str = str(getattr(kind, "value", None) or "failed")
        ledger.release_and_record(
            reserved,
            stage=stage,
            provider=prov.get("provider", getattr(provider, "name", "unknown")),
            model=prov.get("model", getattr(provider, "model", "unknown")),
            cost_usd=cost_usd,
            page_number=page_number,
            input_tokens=in_tok,
            cached_input_tokens=int(prov.get("cached_input_tokens") or 0),
            output_tokens=out_tok,
            thoughts_tokens=th_tok,
            status=status_str,
            is_batch=is_batch,
        )
    else:
        ledger.release_without_spend(reserved)
