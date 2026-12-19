"""In-process district event broker notifying live SSE subscribers after DB commit."""

from __future__ import annotations

import asyncio
from collections import defaultdict


class OperationalEventBroker:
    """Lightweight asyncio fan-out signaling SSE generators to fetch committed outbox rows."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[int]]] = defaultdict(set)

    def subscribe(self, district_code: str) -> asyncio.Queue[int]:
        queue: asyncio.Queue[int] = asyncio.Queue(maxsize=64)
        self._subscribers[district_code].add(queue)
        return queue

    def unsubscribe(self, district_code: str, queue: asyncio.Queue[int]) -> None:
        subs = self._subscribers.get(district_code)
        if not subs:
            return
        subs.discard(queue)
        if not subs:
            self._subscribers.pop(district_code, None)

    def notify(self, district_code: str, sequence_no: int = 0) -> None:
        subs = self._subscribers.get(district_code)
        if not subs:
            return
        for queue in list(subs):
            try:
                queue.put_nowait(sequence_no)
            except asyncio.QueueFull:
                # Wakeup signal is coalesced; reader queries DB strictly by sequence_no > cursor.
                pass


operational_broker = OperationalEventBroker()
