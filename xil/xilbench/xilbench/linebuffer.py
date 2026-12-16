from __future__ import annotations

import collections


class LineBuffer:
    """Bounded line store with a running counter, so readers can ask for
    everything appended since their last read."""

    def __init__(self, maxlen: int = 4000):
        self._lines: collections.deque[str] = collections.deque(maxlen=maxlen)
        self.total = 0

    def append(self, line: str) -> None:
        self._lines.append(line)
        self.total += 1

    def since(self, seen: int, limit: int = 500) -> tuple[int, list[str]]:
        new = min(self.total - seen, len(self._lines), limit)
        return self.total, (list(self._lines)[-new:] if new > 0 else [])

    def __iter__(self):
        return iter(list(self._lines))

    def __len__(self) -> int:
        return len(self._lines)

    def text(self) -> str:
        return "\n".join(self._lines)
