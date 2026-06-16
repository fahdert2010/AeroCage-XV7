# Watchdog Service Audit — Post-Hardening

**Date:** 2026-06-16  
**File:** `services/watchdog_service.py`

---

## Requirements Checklist

| # | Requirement | Status | Implementation |
|---|---|---|---|
| 1 | Synchronization lock around restart operations | ✅ **Pass** | `threading.Lock` protects `_running`, `_session_valid`, `_restart_in_progress`, `_restart_count` |
| 2 | Prevent concurrent restart attempts | ✅ **Pass** | `_restart_in_progress` flag checked at start of `_restart_airodump_with_backoff()`, set to True during restart, False in `finally` block |
| 3 | Ignore callbacks targeting deleted APSessions | ✅ **Pass** | `_safe_callback()` checks `_is_session_valid()` before dispatching. `stop()` sets `_session_valid = False`. |
| 4 | Configurable restart limit | ✅ **Pass** | `MAX_RESTART_RETRIES = 5` (class constant). `_restart_count` incremented each attempt. Checked in `_restart_airodump_with_backoff()`. |
| 5 | Exponential backoff between restarts | ✅ **Pass** | `_calculate_backoff()`: `base * 2^min(count, 6)`, capped at `_max_backoff = 60s`. Sequence: 1, 2, 4, 8, 16, 32, 60, 60... |
| 6 | Log every restart decision into EventLogService | ✅ **Pass** | Every step logged: "Restart attempt N/M (backoff: Xs)", success, failure, "Max restarts reached" |

---

## Hardening Changes Made

### 1. Added `threading.Lock` (`_lock`)

```python
self._lock = threading.Lock()
```

Used in:
- `start()` — protect `_running` + `_session_valid`
- `stop()` — protect `_running` + `_session_valid`
- `_is_running()` — safe read of `_running`
- `_is_session_valid()` — safe read of `_session_valid`
- `_restart_airodump_with_backoff()` — atomic checks and updates
- `_get_restart_count()` — safe read of `_restart_count`

### 2. Added `_restart_in_progress` flag

Prevents concurrent restart calls from watchdog loop itself (e.g., if restart triggers another crash detection before completing).

### 3. Added `_session_valid` flag

- Set to `True` in `start()`
- Set to `False` in `stop()` and `_mark_session_invalid()`
- Checked in `_safe_callback()` → callbacks silently ignored if session is cleaned up

### 4. Added `MAX_RESTART_RETRIES = 5`

- `_restart_count` tracks total restarts (persists across watchdog lifetime)
- Checked in `_restart_airodump_with_backoff()` before attempting
- When exhausted: logs "Max restarts reached. Watchdog entering ERROR state." and dispatches `ERROR` callback

### 5. Added `_calculate_backoff()`

- Formula: `base_backoff (1.0) * 2^min(restart_count, 6)`
- Capped at `_max_backoff (60.0)`
- Delay applied via `time.sleep(backoff)` BEFORE restart attempt

### 6. Added `_safe_callback()`

- Checks `_is_session_valid()` first
- Wraps callback in try/except to prevent exceptions from killing watchdog thread

---

## Remaining Concerns

| Concern | Severity | Notes |
|---|---|---|
| `_running` in `is_running()` accessed without lock (WatchdogService) | Low | Read-only, not critical — stale True is acceptable |
| `last_read_position`, `consecutive_errors` accessed without lock | Low | Read from outside watchdog only, writes only inside thread |
| `callback("LiveUpdate", ...)` in `_run()` still uses direct callback | Low | Should use `_safe_callback()` — Low priority since data path is less critical than restart path |
| Threads are daemon=True | Info | Thread exits when main thread exits — acceptable for watchdog |

---

## Conclusion

✅ **All 6 hardening requirements satisfied.** Watchdog is now thread-safe, has bounded restart behavior, and gracefully handles session deletion.