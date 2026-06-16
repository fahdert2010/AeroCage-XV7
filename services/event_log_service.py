"""EventLogService — Per-AP event logging.

Thread-safe event log storage. Each entry contains timestamp, level, message.
Logs are stored per AP and can be retrieved, cleared individually or globally.
"""

import threading
from datetime import datetime
from typing import Optional


class EventLogEntry:
    """A single event log entry."""
    
    def __init__(self, ap_id: int, level: str, message: str):
        self.timestamp: datetime = datetime.now()
        self.ap_id: int = ap_id
        self.level: str = level          # "info", "warning", "error", "attack", "restart"
        self.message: str = message

    def __repr__(self) -> str:
        return f"[{self.timestamp.isoformat()}] [{self.level.upper()}] AP{self.ap_id}: {self.message}"


class EventLogService:
    """Per-AP event logging service. Thread-safe."""
    
    def __init__(self):
        self._lock = threading.Lock()
        self._logs: dict[int, list[EventLogEntry]] = {}  # ap_id -> list of entries

    def log(self, ap_id: int, level: str, message: str) -> None:
        """Add a log entry for the given AP."""
        entry = EventLogEntry(ap_id, level, message)
        with self._lock:
            if ap_id not in self._logs:
                self._logs[ap_id] = []
            self._logs[ap_id].append(entry)

    def get_logs(self, ap_id: int) -> list[EventLogEntry]:
        """Get all log entries for a given AP. Returns a copy."""
        with self._lock:
            return list(self._logs.get(ap_id, []))

    def get_logs_since(self, ap_id: int, since: datetime) -> list[EventLogEntry]:
        """Get log entries for an AP since a given timestamp."""
        with self._lock:
            return [e for e in self._logs.get(ap_id, []) if e.timestamp >= since]

    def clear(self, ap_id: int) -> None:
        """Clear all log entries for a given AP."""
        with self._lock:
            self._logs.pop(ap_id, None)

    def clear_all(self) -> None:
        """Clear all log entries for all APs."""
        with self._lock:
            self._logs.clear()

    def get_all_ap_ids(self) -> list[int]:
        """Get list of AP IDs that have log entries."""
        with self._lock:
            return list(self._logs.keys())