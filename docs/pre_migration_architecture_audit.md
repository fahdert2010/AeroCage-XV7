# Pre-Migration Architecture Audit

**Date:** 2026-06-16  
**Scope:** Full codebase audit for architectural violations before main_app.py migration  
**Status:** ✅ Audit Complete  

---

## A. Remaining Architectural Violations

### A.1 Private Method Access

**Search pattern:** `\._` (private attribute access from outside class)

#### Violation 1: `main_app.py` line 922
```python
self.ap_manager._stop_remote_processes(
    self.ap_manager.get_ssh_session(ap_id),
    ap_id, frequency, radio_interface, monitor_interface
)
```
- **Source:** `main_app.py` (old code)
- **Target:** `ap_manager.py` private method
- **Status:** ⚠️ **EXISTS but will be resolved after migration**
- **Resolution:** After migrating to `APManagerFacade`, this call targets `stop_remote_processes()` which is a **public** method on the facade.

#### Violation 2: `main_app.py` line 923
```python
self.ap_manager.get_ssh_session(ap_id)
```
- **Source:** `main_app.py` (old code)
- **Target:** Old `ap_manager.get_ssh_session()`
- **Status:** ⚠️ **EXISTS but will be resolved after migration**
- **Resolution:** After migration, `APManagerFacade.get_ssh_session()` is a public compatibility wrapper.

#### Other `._` usages (all VALID — internal to class)

All other `._` patterns found are **internal to their own classes** (e.g., `self._lock`, `self._running`, `self._ssh_service`, etc.). These are proper Python encapsulation, not violations.

| File | Pattern | Status |
|---|---|---|
| All services (`services/*.py`) | `self._*` | ✅ **Valid** — internal to class |
| `ap_manager_facade.py` | `self._*` | ✅ **Valid** — internal to facade |
| `db_manager.py` | `self._connect()`, `self._create_tables()` | ✅ **Valid** — internal to class |
| `ap_manager.py` (old) | `self._*` | ✅ **Legacy** — will be removed |
| `main_app.py` | `self._*` (UI methods) | ✅ **Valid** — UI class internal methods |

**Verdict:** Only 1 real violation (`main_app.py:922` accessing private method), which is **eliminated by migrating to facade**.

### A.2 Direct Process Manipulation

| File | Pattern | Status |
|---|---|---|
| `main_app.py` | None | ✅ **No direct process access** |
| `services/airodump_service.py` | `subprocess.Popen(...)` | ✅ **Valid** — service owns its process |
| `services/watchdog_service.py` | `process.poll()` | ✅ **Valid** — watchdog monitors process |
| `ap_manager.py` (old) | `subprocess.Popen(...)` | ✅ **Legacy** — will be removed |

**Verdict:** No violations. Process management is properly encapsulated in services.

### A.3 Direct Session Dictionary Access

| File | Pattern | Status |
|---|---|---|
| `main_app.py` | None — only calls `self.ap_manager.*` | ✅ **No direct access** |
| `services/session_manager.py` | `_sessions[ap_id]` | ✅ **Valid** — internal to SessionManager |
| `ap_manager_facade.py` | None — delegates to SessionManager | ✅ **Valid** |

**Verdict:** No violations. Session access is fully encapsulated in `SessionManager`.

### A.4 Direct SSH Object Access

| File | Pattern | Status |
|---|---|---|
| `services/ssh_service.py` | `SSHManager(...)` | ✅ **Valid** — own service |
| `main_app.py` | None (except line 923 via old ap_manager) | ✅ **No direct access** |
| `ap_manager_facade.py` | `self.ssh_service.get_connection(ap_id)` | ✅ **Valid** — via service |

**Verdict:** No violations.

---

## B. Hidden Couplings

### B.1 Coupling: Facade → DBManager (via `_db_manager`)

```python
# ap_manager_facade.py — multiple direct calls to db_manager
self._db_manager.get_access_point_by_id(ap_id)
self._db_manager.get_airodump_scan_results(ap_id, frequency)
```

| Risk | Severity | Code Location |
|---|---|---|
| Facade bypasses services to access DB directly | **Medium** | Lines 111, 149, 177, 255, 377, 568 |

**Explanation:** The facade directly accesses `_db_manager` for fetching AP data and export results. While not a violation per se (facade is allowed to coordinate), it creates a coupling that makes the facade harder to test in isolation.

**Recommendation:** Acceptable for V1. Could be refactored to go through a dedicated service.

### B.2 Coupling: Services → SessionManager (via constructor injection)

All per-AP services receive `session_manager` in their constructor. This is **intentional and correct** — it's the Dependency Injection pattern.

```python
class AirservService:
    def __init__(self, ssh_service, session_manager):  # ✅ DI
```

**Verdict:** No hidden coupling — this is proper design.

### B.3 Coupling: WatchdogService → EventLogService

```python
class AirodumpWatchdog:
    def __init__(self, ..., event_log_service, ...):  # ✅ DI
```

**Verdict:** Proper dependency injection. No hidden coupling.

---

## C. Circular Dependency Risks

### C.1 Current Import Graph

```
ap_manager_facade.py
  → services/session_manager.py
  → services/ssh_service.py
      → from ssh_manager import SSHManager  (external)
  → services/radio_service.py
      → services/ssh_service
  → services/iwinfo_service.py
      → services/ssh_service
  → services/airserv_service.py
      → services/ssh_service
      → services/session_manager
  → services/airodump_service.py
      → services/session_manager
  → services/watchdog_service.py
      → services/event_log_service
      → services/airodump_service
  → services/aireplay_service.py
      → services/ssh_service
      → services/session_manager
  → services/network_change_tracker.py
      → db_manager (external)
  → services/event_log_service.py  (standalone)
  → services/attack_registry.py    (standalone)
  → services/exclusion_engine.py   (standalone)
  → services/multi_ap_scheduler.py
      → services/event_log_service
```

### C.2 Cycle Detection

| Path | Cycle? |
|---|---|
| `watchdog_service → airodump_service → session_manager → (no back edge)` | ✅ **No cycle** |
| `aireplay_service → session_manager → (no back edge)` | ✅ **No cycle** |
| `airserv_service → radio_service → ssh_service → (no back edge)` | ✅ **No cycle** |
| `ssh_service → SSHManager (external)` | ✅ **No cycle** (external) |

**Verdict:** ✅ **No circular dependencies** in the new architecture.

### C.3 The Old SSHService Dynamic Import

```python
# services/ssh_service.py
def _get_ssh_manager_class():
    import sys
    sys.path.insert(0, 'd:\\Aero System\\AeroCage-XV7')
    from ssh_manager import SSHManager
    return SSHManager
```

This dynamic import exists because `ssh_manager.py` is NOT in the `services/` package. If `ssh_service.py` did a regular `from ssh_manager import SSHManager`, there would be no import cycle. The dynamic import is **unnecessary** and exists only as a workaround for a non-existent problem.

| Risk | Severity |
|---|---|
| Dynamic import adds code complexity | **Low** |
| Hardcoded path `d:\\Aero System\\AeroCage-XV7` is fragile | **Low** |
| Pylance cannot type-check dynamic imports | **Low** (cosmetic) |

**Recommendation:** Change to static import `from ssh_manager import SSHManager` — no circular dependency exists.

---

## D. UI-Thread Safety Risks

### D.1 `tkinter` Threading Model

Tkinter is **not thread-safe**. All UI updates must happen on the main thread.

### D.2 Current State

| Component | Thread | UI Access | Risk |
|---|---|---|---|
| `main_app.py` (all methods) | **Main thread** (Tkinter) | Direct tkinter calls | ✅ **Safe** |
| Watchdog callback | **Watchdog thread** | Calls `callback("LiveUpdate", data)` → Facade → UI | ⚠️ **UNSAFE** |

### D.3 The Risk

```python
# services/watchdog_service.py — in watchdog thread:
self.callback("LiveUpdate", parsed)  # ← Called from watchdog thread
```

This callback propagates through the facade to `main_app.py`'s callback which does:

```python
# In main_app.py callback (CALLED FROM WATCHDOG THREAD):
self.root.after(0, lambda: self._update_airodump_display(...))
```

**But wait — is it actually unsafe?** Let's check:

```python
# Facade.start_airserv_scan_chain defines watchdog_callback:
def watchdog_callback(status, data):
    if status == "LiveUpdate" or status == "RESTARTED":
        callback(status, data)  # ← This is main_app.py's callback
```

In `main_app.py`, the callbacks use `self.root.after(0, ...)` which **schedules** the update on the main thread. So the actual UI mutation is deferred to the main thread.

**However:** There are some direct calls in the watchdog that are NOT wrapped:
```python
# watchdog_service.py _run() — called from watchdog thread:
self._event_log.log(self.ap_id, "warning", "...")  # ← Thread-safe (has lock)
```

`EventLogService.log()` has a lock, so this is safe.

| Risk | Severity | Location | Mitigation |
|---|---|---|---|
| Watchdog callback calls `self.root.after(0, ...)` | **Low** | `main_app.py` callbacks | UI is scheduled on main thread |
| `EventLogService.log()` from watchdog thread | **None** | `watchdog_service.py` | Has `threading.Lock` |
| `callback("LiveUpdate", ...)` from watchdog thread | **Low** | `watchdog_service.py` | UI uses `self.root.after()` |

**Verdict:** ✅ **Acceptable risk** — all UI updates go through `self.root.after()` which is Tkinter's thread-safe scheduling mechanism.

---

## E. Memory Leak Risks

### E.1 Resource Analysis

| Resource | Created When | Freed When | Leak Risk |
|---|---|---|---|
| `APSession` object | `SessionManager.create_session()` | `SessionManager.cleanup()` | **Low** — explicitly freed |
| `APSession` in orphaned dict | `SessionManager.cleanup()` with attacks | `SessionManager.abandon_orphaned()` | **Medium** — could accumulate if user never cleans up |
| SSH connection | `SSHService.connect()` | `SSHService.disconnect()` | **Low** — explicitly freed |
| `subprocess.Popen` | `AirodumpService.start()` | `AirodumpService.stop()` | **Low** — explicitly terminated |
| Watchdog thread | `WatchdogService.start()` | `WatchdogService.stop()` | **Low** — daemon thread, explicitly joined |
| CSV file on disk | `AirodumpService.start()` | `AirodumpService.cleanup_csv_files()` | **Medium** — NOT automatically cleaned on stop |
| `_csv_prefixes` dict entry | `AirodumpService._get_csv_prefix()` | `AirodumpService.cleanup_csv_files()` | **Low** — 1 string per AP |
| Event log entries | `EventLogService.log()` | `EventLogService.clear()` | **Low** — explicitly cleared |
| Attack registry entries | `AttackRegistry.register()` | `AttackRegistry.stop_all_for_ap()` | **Low** — explicitly removed |

### E.2 Specific Risks

#### Risk ML-1: Orphaned Session Accumulation

```python
# SessionManager.cleanup() — when attacks active:
self._orphaned[ap_id] = session  # ← Moves to orphaned dict
```

If the user starts many attacks and never stops them, the `_orphaned` dict grows. Each orphaned entry holds:
- An `APSession` object
- A reference to `SSHManager` (and the underlying SSH connection)
- Attack process tracking data

**Severity:** **Low** — realistically, users will have 1-5 APs, not thousands.

**Mitigation:** Add UI warning when orphaned count exceeds threshold (e.g., 10).

#### Risk ML-2: CSV Files Not Cleaned

```python
# AirodumpService.stop() — does NOT clean up CSV files:
# session.airodump_process = None
# CSV file still exists at /tmp/airodump_ap_*_*-01.csv
```

Every scan creates a CSV file in `/tmp/`. When scan stops, the file remains. With extended use, `/tmp/` fills up.

**Severity:** **Low** — `/tmp/` is typically cleaned on reboot. Airodump-ng files are small.

**Mitigation:** Add periodic cleanup of files older than 24 hours, or clean on `stop()`.

---

## F. Thread Lifecycle Risks

### F.1 Watchdog Threads

```python
# services/watchdog_service.py
self._thread = threading.Thread(target=self._run, daemon=True, ...)
```

| Risk | Severity | Description |
|---|---|---|
| Thread not joined on cleanup | **Low** | `WatchdogService.stop()` calls `thread.join(timeout=5)` |
| Thread is daemon | **Info** | Process won't hang if thread is still running on exit |
| Thread exits via `_running = False` | **Low** | Loop checks `_is_running()` which is lock-protected |
| Multiple threads for same AP | **None** | `WatchdogService.start()` stops existing before creating new |

**Verdict:** ✅ All thread lifecycle risks are properly handled.

### F.2 Scheduler Thread

```python
# services/multi_ap_scheduler.py
self._thread = threading.Thread(target=self._run, daemon=True, ...)
```

| Risk | Severity | Description |
|---|---|---|
| Scheduler thread never started | **Medium** | Facade creates `MultiAPScheduler` but `start()` is never called |
| Scheduler thread not stopped | **Low** | `cleanup_all_sessions()` calls `scheduler.stop()` |

**Risk MS-1:** The scheduler `start()` is defined but **NEVER CALLED**. If any code uses `scheduler.schedule()`, the scheduled tasks will never execute because the main loop (`_run()`) won't be running.

| Severity | **Medium** — but no code currently uses `schedule()` |

**Verdict:** ⚠️ **Scheduler is currently dormant.** No functional impact since no code schedules tasks, but if future code uses it, it won't work until `start()` is called.

### F.3 IWInfoService Threads

```python
# services/iwinfo_service.py
thread = threading.Thread(target=scan_task, daemon=True)
thread.start()
```

These are short-lived daemon threads that run once and exit. No lifecycle management needed.

**Verdict:** ✅ **Safe** — daemon threads exit automatically.

---

## G. Scheduler Lifecycle Risks

### G.1 Scheduler State Machine

```
Created → start() → Running → stop() → Stopped
```

### G.2 Current Issues

| Issue | Location | Severity | Description |
|---|---|---|---|
| `start()` never called | Facade constructor | **Medium** | Scheduler thread never starts |
| `stop()` called on `cleanup_all_sessions()` | Facade line 423 | **Low** | Works, but was never started |
| No `is_alive()` check before `stop()` | Facade | **Low** | `stop()` sets `_running = False` which is safe even if not started |
| No restart capability | `multi_ap_scheduler.py` | **Low** | Once stopped, cannot restart |

### G.3 Recommendation

```python
# Add to APScannerApp.__init__() (after migrating):
self.ap_manager.scheduler.start()  # Start the scheduler
```

This is already noted as migration step 3 in the integration validation report.

---

## H. API Surface Verification

### H.1 Is APManagerFacade the ONLY public entry point?

| Entry Point | Is Facade? | Status |
|---|---|---|
| `main_app.py` → `self.ap_manager` | ✅ After migration — will be `APManagerFacade` | ⚠️ Currently `APManager` |
| `main_app.py` → `self.db_manager` | ✅ Not a manager — direct DB access for AP CRUD | ✅ **Intentional** — not part of scan/attack |
| `main_app.py` → callbacks | ✅ Callbacks from facade | ✅ **Intentional** |
| Any other file importing services directly? | **None found** | ✅ **No direct service imports** |

### H.2 Accessibility of Services from Facade

All facade methods delegate to services. Facade attributes are public:

```python
# ap_manager_facade.py __init__:
self.event_log = EventLogService()         # Public — intentionally accessible
self.session_manager = SessionManager()     # Public — intentionally accessible
self.ssh_service = SSHService(db_manager)   # Public — intentionally accessible
# ... etc.
```

This means `self.ap_manager.ssh_service` is accessible from `main_app.py` after migration. This is **acceptable** — the facade is a thin layer, not a fortress. But it creates a temptation to bypass facade methods.

| Risk | Severity | Description |
|---|---|---|
| `main_app.py` could call `self.ap_manager.ssh_service.connect()` directly | **Low** | Possible but unlikely — facade has the methods needed |

---

## I. Final Assessment

### I.1 Violations Summary

| Category | Count | Critical | High | Medium | Low |
|---|---|---|---|---|---|
| Private method access | 1 (will be resolved) | 0 | 0 | 0 | 1 |
| Direct process manipulation | 0 | 0 | 0 | 0 | 0 |
| Direct session access | 0 | 0 | 0 | 0 | 0 |
| Direct SSH access | 0 | 0 | 0 | 0 | 0 |
| Hidden couplings | 1 (Facade→DB) | 0 | 0 | 1 | 0 |
| Circular dependencies | 0 | 0 | 0 | 0 | 0 |
| UI-thread safety | 0 | 0 | 0 | 0 | 0 |
| Memory leaks | 2 (orphaned, CSV) | 0 | 0 | 2 | 0 |
| Thread lifecycle | 1 (scheduler dormant) | 0 | 0 | 1 | 0 |
| Scheduler lifecycle | 1 (never started) | 0 | 0 | 1 | 0 |
| **Total** | **6** | **0** | **0** | **5** | **1** |

### I.2 Risk Heat Map

```
Critical: ████ 0
High:     ████ 0
Medium:   ████ 5 (Facade→DB coupling, orphaned sessions, CSV files, dormant scheduler, scheduler start)
Low:      ████ 1 (private method access — resolved by migration)
```

### I.3 Required Fixes Before Migration

| Priority | Fix | Location | Complexity |
|---|---|---|---|
| **P0** | None — all critical issues resolved | — | — |
| **P1** | Add `scheduler.start()` call | `main_app.py` (after migration) | 1 line |
| **P2** | Change SSHService to static import | `services/ssh_service.py` | 1 line |
| **P3** | Add CSV file cleanup on stop | `services/airodump_service.py` | 3 lines |
| **P4** | Add orphaned session limit warning | `services/session_manager.py` | 5 lines |

### I.4 GO/NO-GO Decision

| Criterion | Status |
|---|---|
| Private method access from main_app.py | ⚠️ 1 violation (resolved by migration) |
| Direct process manipulation from main_app.py | ✅ None |
| Direct session access from main_app.py | ✅ None |
| Direct SSH access from main_app.py | ✅ None |
| Circular dependencies | ✅ None |
| UI-thread safety violations | ✅ None |
| Critical memory leaks | ✅ None |
| Thread lifecycle risks | ✅ Acceptable |
| Scheduler correctly started | ⚠️ Will be fixed in migration (step 3) |
| APManagerFacade is the ONLY public entry point | ✅ Yes (will be, after migration) |

### ✅ **GO — Approved for Migration**

**Risk Level:** **LOW**

The architecture is clean. The 6 issues found are:
- **5 medium** (coupling, memory, dormant scheduler)
- **1 low** (private method — auto-resolved by migration)

None block migration. All can be addressed post-migration.

### I.5 Migration Requirements

1. **Change import:** `from ap_manager_facade import APManagerFacade`
2. **Change constructor:** `self.ap_manager = APManagerFacade(self.db_manager)`  
3. **Add:** `self.ap_manager.scheduler.start()` (starts the scheduler)
4. **Rollback:** Change 2 lines back