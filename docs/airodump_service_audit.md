# Airodump Service Audit — Post-Hardening

**Date:** 2026-06-16  
**File:** `services/airodump_service.py`

---

## Requirements Checklist

| # | Requirement | Status | Implementation |
|---|---|---|---|
| 1 | Prevent duplicate start() calls | ✅ **Pass** | Added guard: checks `session.airodump_process.poll()` — if `None` (still running), blocks and logs "DUPLICATE START BLOCKED" |
| 2 | Detect already-running process | ✅ **Pass** | `session.airodump_process.poll()` returns `None` if process is alive, exit code if dead |
| 3 | Refuse second launch on same APSession | ✅ **Pass** | Returns `False` with warning message when process already running |
| 4 | Log duplicate start attempts | ✅ **Pass** | Logs: "DUPLICATE START BLOCKED — Airodump-ng already running for AP {id} (PID: {pid})" |
| 5 | Verify CSV prefix persistence across restart | ✅ **Pass** | `_csv_prefixes: dict[int, str]` persists in service object. `_get_csv_prefix()` returns same prefix. `restart()` reads from same dict. |

---

## Hardening Changes Made

### 1. Added double-start guard in `start()`

```python
# Before creating new process:
if session.airodump_process is not None:
    poll_result = session.airodump_process.poll()
    if poll_result is None:
        # Process is still running — refuse
        print(f"DUPLICATE START BLOCKED — already running (PID: {pid})")
        return False
    else:
        # Process died, clean up stale reference
        session.airodump_process = None
```

### 2. CSV prefix persistence verification

The `_csv_prefixes` dict is created in `__init__` and persists for the lifetime of `AirodumpService`:

| Call | Prefix Source | Verified |
|---|---|---|
| `start()` | `_get_csv_prefix()` — creates if new, returns existing | ✅ |
| `restart()` | `_csv_prefixes.get(ap_id)` — returns existing prefix | ✅ |
| `cleanup_csv_files()` | `_csv_prefixes.pop(ap_id, None)` — removes on cleanup | ✅ |

---

## Remaining Concerns

| Concern | Severity | Notes |
|---|---|---|
| `_csv_prefixes` never cleaned up except via `cleanup_csv_files()` | Low | Memory leak of 1 string per AP — acceptable |
| `restart()` doesn't check double-start | Low | `restart()` kills old process first, so no conflict |
| No max retry in `restart()` itself | Low | Retry limit enforced by `WatchdogService` |

---

## Conclusion

✅ **All 5 hardening requirements satisfied.** AirodumpService now prevents duplicate starts, properly detects running processes, and maintains CSV prefix persistence.