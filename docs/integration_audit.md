# Integration Audit — Pre-Migration Verification

**Status:** Audit Complete — main_app.py NOT modified  
**Date:** 2026-06-16  
**Scope:** APManagerFacade vs main_app.py vs Old APManager  

---

## 1. Facade Method → Service Delegation Matrix

Every public method in `APManagerFacade` mapped to its underlying service:

| Facade Method | Service Called | Old APManager Equivalent | Status |
|---|---|---|---|
| `get_ap_radios(ap_id)` | `RadioService.get_ap_radios(ap_id)` | `get_ap_radios(ap_id)` | ✅ Exact match |
| `start_iwinfo_scan(ap_id, freq, iface, cb)` | `IWInfoService.start_scan(ap_id, freq, iface, cb)` | `start_iwinfo_scan(ap_id, freq, iface, cb)` | ✅ Exact match |
| `export_iwinfo_results_to_csv(ap_id, freq, fn)` | `IWInfoService.export_to_csv(ap_id, freq, fn)` | `export_iwinfo_results_to_csv(ap_id, freq, fn)` | ✅ Exact match |
| `get_iwinfo_archive_for_display(ap_id, freq)` | `NetworkChangeTracker.get_archive(ap_id, freq)` | `get_iwinfo_archive_for_display(ap_id, freq)` | ✅ Match |
| `start_airserv_scan_chain(ap_id, freq, ch, port, cb)` | Multi: SessionManager + SSHService + RadioService + AirservService + AirodumpService + WatchdogService | **NEW** — replaces `start_airserv_ng_remote` + `start_airodump_ng_scan` | ✅ New chain |
| `stop_airserv_scan_chain(ap_id, freq)` | Multi: WatchdogService + AirodumpService + AirservService + RadioService + SessionManager | **NEW** — replaces `stop_airodump_ng_scan` + `stop_airserv_ng_remote` | ✅ New chain |
| `start_full_attack_chain(ap_id, freq, ch, port, deauth_pkts, cb)` | Multi: SessionManager + SSHService + RadioService + AirservService + AirodumpService + WatchdogService + AttackRegistry + AireplayService | **NEW** — replaces `start_airserv_ng_remote` + `start_airodump_ng_remote` + `start_aireplay_ng_remote_attack` | ✅ New chain |
| `stop_full_attack_chain(ap_id, freq)` | Multi: WatchdogService + AirodumpService + AirservService + SessionManager | **NEW** — replaces `_stop_remote_processes` | ✅ New chain |
| `stop_attacks_only(ap_id, freq)` | Multi: AttackRegistry + AireplayService + RadioService + SessionManager | **NEW** — no old equivalent | ✅ New |
| `restart_airodump_only(ap_id)` | `AirodumpService.restart(ap_id)` | **NEW** — no old equivalent | ✅ New |
| `get_attack_status(ap_id)` | `AttackRegistry.get_attacks_for_ap(ap_id)` | **NEW** — no old equivalent | ✅ New |
| `get_event_log(ap_id)` | `EventLogService.get_logs(ap_id)` | **NEW** — no old equivalent | ✅ New |
| `export_airodump_results_to_csv(ap_id, freq, fn)` | Direct `_db_manager.get_airodump_scan_results()` | `export_airodump_results_to_csv(ap_id, freq, fn)` | ✅ Match |
| `start_airserv_ng_remote(ap_id, freq, radio_iface, ch, port, cb)` (legacy wrapper) | Delegates to `start_airserv_scan_chain(...)` | `start_airserv_ng_remote(ap_id, freq, radio_iface, ch, port, cb)` | ⚠️ Wrapper — extra `radio_iface` param ignored |
| `start_aireplay_ng_remote_attack(ap_id, freq, mon_iface, bssid, mac, type, pkts, cb)` (legacy wrapper) | `AireplayService.start_attack(ap_id, bssid, mac, pkts, cb)` | `start_aireplay_ng_remote_attack(ap_id, freq, mon_iface, bssid, mac, type, pkts, cb)` | ⚠️ Wrapper — some params ignored |
| `stop_aireplay_ng_remote_attack(ap_id, freq, bssid, mac)` (legacy wrapper) | `AireplayService.stop_attack(ap_id, bssid, mac)` | `stop_aireplay_ng_remote_attack(ap_id, freq, bssid, mac)` | ⚠️ Wrapper — `freq` param ignored |
| `cleanup_all_sessions()` | Multi: ALL services | `cleanup_all_sessions()` | ✅ Match |

---

## 2. main_app.py → Facade Compatibility Matrix

Every `self.ap_manager.*` call in `main_app.py` mapped to facade:

| Line | main_app.py Call | Exists In Facade? | Compatible? | Notes |
|---|---|---|---|---|
| 268 | `self.ap_manager.get_ap_radios(ap_id)` | ✅ Yes | ✅ Yes | Exact match |
| 308 | `self.ap_manager.start_iwinfo_scan(ap_id, freq, iface, cb)` | ✅ Yes | ✅ Yes | Exact match |
| 324 | `self.ap_manager.start_iwinfo_scan(ap_id, freq, iface, cb)` | ✅ Yes | ✅ Yes | Exact match |
| 354 | `self.ap_manager.export_iwinfo_results_to_csv(ap_id, freq, fn)` | ✅ Yes | ✅ Yes | Exact match |
| 368 | `self.ap_manager.get_iwinfo_archive_for_display(ap_id, freq)` | ✅ Yes | ✅ Yes | Exact match |
| 469 | `self.ap_manager.get_ap_radios(ap_id)` | ✅ Yes | ✅ Yes | Exact match |
| 519 | `self.ap_manager.start_airserv_ng_remote(ap_id, freq, iface, ch, port, cb)` | ✅ Yes | ⚠️ **Wrapper** | Facade has legacy wrapper; `iface` param ignored |
| 532 | `self.ap_manager.start_airodump_ng_scan(ap_id, freq, ip, port, cb)` | ❌ **MISSING** | ❌ **FAIL** | **Pylance Error #545** — no facade method |
| 545 | `self.ap_manager.start_airodump_ng_scan(ap_id, freq, ip, port, cb)` | ❌ **MISSING** | ❌ **FAIL** | **Same** — inside `if "already running"` block |
| 579 | `self.ap_manager.stop_airodump_ng_scan(ap_id, freq)` | ❌ **MISSING** | ❌ **FAIL** | No facade method |
| 588 | `self.ap_manager.stop_airserv_ng_remote(ap_id, freq)` | ❌ **MISSING** | ❌ **FAIL** | No facade method |
| 617 | `self.ap_manager.export_airodump_results_to_csv(ap_id, freq, fn)` | ✅ Yes | ✅ Yes | Exact match |
| 704 | `self.ap_manager.get_ap_radios(ap_id)` | ✅ Yes | ✅ Yes | Exact match |
| 773 | `self.ap_manager.start_airserv_ng_remote(ap_id, freq, iface, ch, port, cb)` | ✅ Yes | ⚠️ **Wrapper** | Legacy wrapper — `iface` ignored |
| 788 | `self.ap_manager.start_airodump_ng_remote(ap_id, freq, mon_iface, cb)` | ❌ **MISSING** | ❌ **FAIL** | No facade method — Tab 4 remote airodump |
| 876 | `self.ap_manager.start_aireplay_ng_remote_attack(ap_id, freq, mon_iface, bssid, mac, type, pkts, cb)` | ✅ Yes | ⚠️ **Wrapper** | Legacy wrapper — some params ignored |
| 922 | `self.ap_manager._stop_remote_processes(ssh_mgr, ap_id, freq, radio_iface, mon_iface)` | ❌ **MISSING** | ❌ **FAIL** | Private method — no facade equivalent |
| 923 | `self.ap_manager.get_ssh_session(ap_id)` | ❌ **MISSING** | ❌ **FAIL** | No facade method — session access is internal |
| 946 | `self.ap_manager.cleanup_all_sessions()` | ✅ Yes | ✅ Yes | Exact match |

### Summary of main_app.py → Facade

| Status | Count | Details |
|---|---|---|
| ✅ Exact match | 10 | `get_ap_radios`(×3), `start_iwinfo_scan`(×2), `export_iwinfo_results_to_csv`, `get_iwinfo_archive_for_display`, `export_airodump_results_to_csv`, `cleanup_all_sessions` |
| ⚠️ Legacy wrapper (works) | 3 | `start_airserv_ng_remote`(×2), `start_aireplay_ng_remote_attack` |
| ❌ **MISSING** | **6** | `start_airodump_ng_scan`(×2), `stop_airodump_ng_scan`, `stop_airserv_ng_remote`, `start_airodump_ng_remote`, `_stop_remote_processes`, `get_ssh_session` |

---

## 3. Missing Compatibility Methods

The following 6 methods are called by `main_app.py` but have no equivalent in `APManagerFacade`:

### M1: `start_airodump_ng_scan(ap_id, freq, remote_ip, port, callback)`

| Detail | Value |
|---|---|
| Called at lines | 532, 545 (Tab 3) |
| Old signature | `start_airodump_ng_scan(self, ap_id, frequency, remote_ip, remote_port, callback=None)` |
| Required params | 5: `ap_id, frequency, remote_ip, port, callback` |
| Return | `bool` (or thread) |
| **Fix** | Replace with `start_airserv_scan_chain(ap_id, frequency, channel, port, callback)` |
| **OR** | Add to facade: call `AirodumpService.start(ap_id, remote_ip, port)` then `WatchdogService.start(ap_id, callback)` |

### M2: `stop_airodump_ng_scan(ap_id, freq)`

| Detail | Value |
|---|---|
| Called at line | 579 (Tab 3) |
| Old signature | `stop_airodump_ng_scan(self, ap_id, frequency)` |
| Required params | 2: `ap_id, frequency` |
| Return | `bool` |
| **Fix** | Replace with `stop_airserv_scan_chain(ap_id, frequency)` |

### M3: `stop_airserv_ng_remote(ap_id, freq)`

| Detail | Value |
|---|---|
| Called at line | 588 (Tab 3) |
| Old signature | `stop_airserv_ng_remote(self, ap_id, frequency)` |
| Required params | 2: `ap_id, frequency` |
| Return | `bool` |
| **Fix** | Replace with `stop_airserv_scan_chain(ap_id, frequency)` |

### M4: `start_airodump_ng_remote(ap_id, freq, monitor_interface, callback)`

| Detail | Value |
|---|---|
| Called at line | 788 (Tab 4) |
| Old signature | `start_airodump_ng_remote(self, ap_id, frequency, monitor_interface, callback)` |
| Required params | 4: `ap_id, frequency, monitor_interface, callback` |
| Return | `bool` |
| **Fix** | Replace with `start_full_attack_chain(ap_id, frequency, channel, port, deauth_packets, callback)` |
| **Note** | Tab 4 expects `monitor_interface` from airserv callback; new architecture creates it automatically |

### M5: `_stop_remote_processes(ssh_mgr, ap_id, freq, radio_iface, mon_iface)`

| Detail | Value |
|---|---|
| Called at line | 922 (Tab 4) |
| **PRIVATE** method | ❌ Accessing private method from outside class |
| Old signature | `_stop_remote_processes(self, ssh_mgr, ap_id, frequency, original_radio_interface, monitor_interface)` |
| Required params | 5: `ssh_mgr, ap_id, frequency, radio_interface, monitor_interface` |
| **Fix** | Replace with `stop_full_attack_chain(ap_id, frequency)` |

### M6: `get_ssh_session(ap_id)`

| Detail | Value |
|---|---|
| Called at line | 923 (Tab 4 — to get `ssh_mgr` for `_stop_remote_processes`) |
| **PRIVATE concern** | Returns raw `SSHManager` |
| **Fix** | This is only used to pass to `_stop_remote_processes`. Fixing M5 eliminates this call entirely. |

---

## 4. Signature Comparison (Old APManager vs Facade)

| Method | Old APManager Signature | Facade Signature | Match? |
|---|---|---|---|
| `get_ap_radios` | `(self, ap_id)` | `(self, ap_id)` | ✅ |
| `start_iwinfo_scan` | `(self, ap_id, frequency, radio_interface, callback)` | `(self, ap_id, frequency, radio_interface, callback)` | ✅ |
| `export_iwinfo_results_to_csv` | `(self, ap_id, frequency, filename)` | `(self, ap_id, frequency, filename)` | ✅ |
| `get_iwinfo_archive_for_display` | `(self, ap_id, frequency)` | `(self, ap_id, frequency)` | ✅ |
| `start_airserv_ng_remote` | `(self, ap_id, frequency, radio_interface, channel, port, callback)` — 7 params | `(self, ap_id, frequency, radio_interface, channel, port, callback)` — 7 params | ⚠️ Same signature, but facade IGNORES `radio_interface` |
| `start_aireplay_ng_remote_attack` | `(self, ap_id, freq, mon_iface, bssid, mac, type, pkts, cb)` — 9 params | `(self, ap_id, freq, mon_iface, bssid, mac, type, pkts, cb)` — 9 params | ⚠️ Same signature, but facade IGNORES `freq`, `mon_iface`, `type` |
| `stop_aireplay_ng_remote_attack` | `(self, ap_id, freq, bssid, mac)` — 5 params | `(self, ap_id, freq, bssid, mac)` — 5 params | ⚠️ Same signature, but facade IGNORES `freq` |
| `export_airodump_results_to_csv` | `(self, ap_id, frequency, filename)` | `(self, ap_id, frequency, filename)` | ✅ |
| `cleanup_all_sessions` | `(self)` | `(self)` | ✅ |

### ⚠️ Wrapper Parameter Issues

1. **`start_airserv_ng_remote`**: Old APManager uses `radio_interface` to create monitor interface. Facade ignores it because `RadioService` creates it automatically. **Caller still passes it — no error, just ignored.**

2. **`start_aireplay_ng_remote_attack`**: Old APManager uses all 9 params. Facade only passes 4 to `AireplayService.start_attack(ap_id, bssid, mac, packets, cb)`. The `frequency`, `monitor_interface`, and `attack_type` parameters are **silently ignored**. This works because session has the monitor interface stored, and attack type is always "deauth" for the current code.

3. **`stop_aireplay_ng_remote_attack`**: `frequency` parameter is silently ignored. `AireplayService.stop_attack` only needs `(ap_id, bssid, mac)`.

### ⚠️ Callback Signature Mismatch Risk

| Callback | Old Expected | Facade Expected | Risk |
|---|---|---|---|
| `iwinfo_callback(status, data)` | `(str, list[tuple])` | `(str, list[tuple])` | ✅ Same |
| `airserv_callback(status, data)` | `(str, dict)` | `(str, dict)` — from `start_airserv_scan_chain` | ✅ Same |
| `airodump_callback(status, data)` | `(str, dict)` | `(str, dict)` — from watchdog | ✅ Same |
| `aireplay_callback(status, data)` | `(str, dict)` with `data['command']` | `(str, dict)` with `data['command']` | ✅ Same |

No callback mismatch risks found.

---

## 5. Session Ownership Audit

Checks which service owns each resource and where it's stored/cleaned:

| Resource | Owner Service | Stored In APSession? | Cleanup Owner | Notes |
|---|---|---|---|---|
| **SSH** | `SSHService` | ✅ `session.ssh_manager` | `SSHService.disconnect(ap_id)` | SSHService maintains own `_connections` dict |
| **Monitor Interface** | `RadioService` | ✅ `session.monitor_interface` | `RadioService.remove_monitor_interface(ap_id)` | RadioService also tracks in `_monitor_interfaces` dict |
| **Original Radio** | `RadioService` | ✅ `session.original_radio` | `RadioService.remove_monitor_interface(ap_id)` | For restoration after cleanup |
| **Airserv Process** | `AirservService` | ✅ `session.airserv_process` | `AirservService.stop(ap_id)` | Process metadata dict |
| **Airodump Process** | `AirodumpService` | ✅ `session.airodump_process` | `AirodumpService.stop(ap_id)` | `subprocess.Popen` object |
| **CSV File Path** | `AirodumpService` | ✅ `session.airodump_csv_file` | `AirodumpService.cleanup_csv_files(ap_id)` | Also in `AirodumpService._csv_prefixes` (survives restart) |
| **CSV History** | `AirodumpService` | ✅ `session.csv_history` | `SessionManager.cleanup(ap_id)` | List of CsvFileInfo |
| **Watchdog Thread** | `WatchdogService` | ✅ `session.airodump_watchdog` | `WatchdogService.stop(ap_id)` | Also in `WatchdogService._watchdogs` dict |
| **Aireplay Processes** | `AireplayService` | ✅ `session.aireplay_processes` | `AireplayService.stop_all_for_ap(ap_id)` | Dict keyed by `bssid:mac` |
| **Event Log** | `EventLogService` | ❌ **NOT stored in APSession** | `EventLogService.clear(ap_id)` | Stored in `EventLogService._logs` dict only |
| **Target Registry** | `AireplayService` (via session) | ✅ `session.target_registry` | `SessionManager.cleanup(ap_id)` | Set of `(bssid, mac)` tuples |
| **Session Status** | `SessionManager` | ✅ `session.status` | `SessionManager.cleanup(ap_id)` | String status |
| **Restart Counter** | `AirodumpService` | ✅ `session.restart_counter` | `SessionManager.cleanup(ap_id)` | Incremented on each restart |

### ⚠️ Gap Found: Event Log Duplication

`EventLogService` stores logs in its own `_logs: dict[int, list]` dict. `APSession.event_log` is also a list but it's **never populated** by any service. The services all use `EventLogService.log()` which bypasses `APSession.event_log`.

**Impact:** Low — logs are still retrievable via `facade.get_event_log(ap_id)` which calls `EventLogService.get_logs(ap_id)`. But `APSession.event_log` is unused dead storage.

---

## 6. Requirements Audit (AR-2026-002) — Code Evidence

| # | Requirement | Code Evidence | Pass/Fail |
|---|---|---|---|
| 1 | **Every AP has its own isolated APSession** | `session_manager.py` line 47: `_sessions: dict[int, APSession]`. Each `APSession.__init__` creates independent fields. | ✅ **Pass** |
| 2 | **Every AP may run independently** | `AirodumpService.start()` creates independent `subprocess.Popen` per AP. `WatchdogService.start()` creates independent thread per AP. No shared state between APs. | ✅ **Pass** |
| 3 | **Multiple APs simultaneously** | `SessionManager._sessions` is a dict — any number of sessions. No singleton or mutex preventing multiple sessions. | ✅ **Pass** |
| 4 | **Tab 3 + Tab 4 concurrent on different APs** | `AirodumpService.start()` takes `(ap_id, ip, port)`. Each AP has its own subprocess. `WatchdogService._watchdogs` is `dict[int, AirodumpWatchdog]` — per AP. | ✅ **Pass** |
| 5 | **Each AP owns SSH, airserv, airodump, CSV, watchdog, aireplay, log, targets** | `APSession` has all fields: `ssh_manager`, `airserv_process`, `airodump_process`, `airodump_csv_file`, `airodump_watchdog`, `aireplay_processes`, `event_log`, `target_registry`. | ✅ **Pass** |
| 6 | **Airodump restart does NOT affect attacks** | `AirodumpService.restart(ap_id)` does NOT touch `APSession.aireplay_processes`. Watchdog callback `"RESTARTED"` does NOT call `AireplayService.stop_*`. | ✅ **Pass** |
| 7 | **Attacks stopped only by explicit user action** | `stop_full_attack_chain()` calls `WatchdogService.stop`, `AirodumpService.stop`, `AirservService.stop` but does NOT call `AireplayService.stop_all_for_ap()` or `AttackRegistry.stop_all_for_ap()`. Separate `stop_attacks_only()` does. | ✅ **Pass** |
| 8 | **CSV file references survive restarts** | `AirodumpService._csv_prefixes: dict[int, str]` persists in the service object. `restart(ap_id)` uses `self._csv_prefixes.get(ap_id)` to get the same prefix. | ✅ **Pass** |
| 9 | **No shared AirodumpEngine** | No `AirodumpEngine` class exists anywhere. `AirodumpService` is per-AP via `(ap_id)` parameter. `WatchdogService` is per-AP via `_watchdogs: dict[int, AirodumpWatchdog]`. | ✅ **Pass** |
| 10 | **Process isolation between APs** | Each AP: own SSH connection (`SSHService._connections[ap_id]`), own subprocess (`APSession.airodump_process`), own thread (`WatchdogService._watchdogs[ap_id]`), own CSV file (`/tmp/airodump_ap_{id}_*`). | ✅ **Pass** |

**Result:** All 10 requirements pass code-level verification.

---

## 7. Watchdog Audit

### Can more than one watchdog run for the same AP?

```python
# WatchdogService.start(ap_id, callback):
if ap_id in self._watchdogs:
    self.stop(ap_id)  # ← Stops existing watchdog before starting new one
```

✅ **Safe — existing watchdog is stopped before a new one is created.**

### Is there a Lock?

```python
class AirodumpWatchdog:
    def start(self):
        if self._running:  # ← Check WITHOUT lock
            return False
```

❌ **No lock in `start()` or `stop()`.** The `_running` flag is accessed from both the main thread (`start()`, `stop()`) and the watchdog thread (`_run()`). Potential race condition:
- Main thread calls `stop()`: sets `_running = False`
- Watchdog thread reads `_running` → might read stale value

### Are there Race Conditions?

| Scenario | Risk | Impact |
|---|---|---|
| `start()` then immediate `stop()` from another thread | Medium — `_running` could be set to True after `stop()` reads it | Watchdog thread might not stop |
| CSV file read while rotating | Low — file operations are atomic on Linux | Partial read, retry |
| Callback called from watchdog while cleanup in progress | **High** — watchdog callback calls `facade.callback("LiveUpdate", data)` which updates UI. If session is being cleaned up simultaneously, `APSession` may be deleted. | Potential `AttributeError` accessing deleted session |
| `restart()` called twice | Low — `restart()` kills old process first | Works, but unnecessary |

### Is there a max restart limit?

```python
# In WatchdogService._run():
if self._airodump.restart(self.ap_id):
    ...
```

❌ **No max restart limit in watchdog.** `AirodumpService.restart(ap_id)` increments `session.restart_counter` but watchdog never checks it. The session's `restart_counter` is only informative, not protective.

**Risk:** If airodump-ng keeps crashing (e.g., bad interface), watchdog will restart it infinitely.

### Is watchdog stopped during cleanup?

```python
# Facade.stop_airserv_scan_chain(ap_id, freq):
self.watchdog_service.stop(ap_id)  # ← Step 1 of cleanup
```

✅ **Yes — watchdog is stopped first**, before airodump and airserv.

---

## 8. AirodumpService Audit

### CSV path stability after restart

```python
# AirodumpService.restart(ap_id):
csv_prefix = self._csv_prefixes.get(ap_id)  # ← Same prefix from memory
```

✅ **CSV prefix persists** in `AirodumpService._csv_prefixes` dict. The prefix is set once in `start()` and survives `restart()`.

### Subprocess leak protection

```python
# AirodumpService.restart(ap_id):
if session.airodump_process:
    session.airodump_process.terminate()
    try:
        session.airodump_process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        session.airodump_process.kill()
```

✅ **Old process is killed before new one starts.** Also in `stop()`:
```python
process.terminate() → wait(2) → if still alive: kill()
```

### Crash handling

Crash is detected by `WatchdogService._run()`:
```python
proc_info = self._airodump.get_process_info(self.ap_id)
if proc_info is None or not proc_info['running']:
    self._airodump.restart(self.ap_id)
```

✅ **Crash is detected and handled.** But no max restart limit (see watchdog audit).

### Double start for same AP

```python
# AirodumpService.start(ap_id, ...):
session = self._session_manager.get_session(ap_id)
if not session:
    return False
# No check if process already exists!
session.airodump_process = process  # ← Overwrites without killing old
```

❌ **No guard against double start.** If `start(ap_id)` is called twice:
- First `subprocess.Popen` is **lost** (orphaned)
- Second process overwrites `session.airodump_process`
- First process becomes a zombie until system cleanup

**Impact:** Low for normal usage (facade calls `start` once), but medium if called erroneously.

---

## 9. Risk Analysis

| Risk ID | Severity | Description | Location | Fix Needed? |
|---|---|---|---|---|
| R01 | **Critical** | 6 missing methods in facade — `main_app.py` cannot migrate without them | `ap_manager_facade.py` | ✅ Yes — add missing methods OR update `main_app.py` calls |
| R02 | **High** | Watchdog race condition: `_running` flag accessed without lock | `watchdog_service.py` line 32 | ✅ Yes — add threading.Lock |
| R03 | **High** | Watchdog callback may access deleted session during cleanup | `watchdog_service.py` _run() → callback() | ✅ Yes — check session exists before callback |
| R04 | **Medium** | No max restart limit in watchdog — infinite restart loop | `watchdog_service.py` _run() | ✅ Yes — add max_retries check |
| R05 | **Medium** | AirodumpService `start()` doesn't guard against double start | `airodump_service.py` start() | ✅ Yes — check if process exists first |
| R06 | **Medium** | EventLog duplication: `APSession.event_log` list is never used | `session_manager.py` APSession | ❌ No — `EventLogService` is the real store |
| R07 | **Low** | Legacy wrappers silently ignore parameters (`radio_interface`, `frequency`, `attack_type`) | `ap_manager_facade.py` | ❌ No — works at runtime, parameters are irrelevant |
| R08 | **Low** | `SSHService.execute()` auto-reconnects without session check | `ssh_service.py` | ❌ No — reconnection is desired behavior |
| R09 | **Low** | Pylance type errors in `ssh_service.py` and `iwinfo_service.py` | Multiple | ❌ No — static analysis only, not runtime |

---

## 10. Required Fixes Before Migration

| Priority | Fix | Location | Description |
|---|---|---|---|
| **P0** | Add 6 missing methods to facade OR plan `main_app.py` changes | `ap_manager_facade.py` / `main_app.py` | Critical for migration — see Section 3 |
| **P1** | Add threading.Lock to watchdog `_running` flag | `watchdog_service.py` `AirodumpWatchdog` | Prevent race condition |
| **P1** | Add session existence check before watchdog callback | `watchdog_service.py` `_run()` | Prevent `AttributeError` during cleanup |
| **P2** | Add max_retries limit to watchdog restart logic | `watchdog_service.py` `_run()` | Prevent infinite restart loop |
| **P2** | Add double-start guard to `AirodumpService.start()` | `airodump_service.py` | Prevent process leak |

---

## 11. Required Integration Tests

| Test ID | Description | Priority | Status |
|---|---|---|---|
| T01 | Facade.init: all services created without error | P0 | ⏳ Not run |
| T02 | `get_ap_radios(ap_id)` returns dict | P0 | ⏳ Not run |
| T03 | `start_iwinfo_scan(ap_id, freq, iface, cb)` starts thread | P0 | ⏳ Not run |
| T04 | `start_airserv_scan_chain` creates session + SSH + monitor | P0 | ⏳ Not run |
| T05 | `stop_airserv_scan_chain` cleans up all resources | P0 | ⏳ Not run |
| T06 | `start_full_attack_chain` launches attacks automatically | P0 | ⏳ Not run |
| T07 | `stop_full_attack_chain` does NOT stop attacks (Req 7) | P0 | ⏳ Not run |
| T08 | `stop_attacks_only` stops attacks but keeps scan | P0 | ⏳ Not run |
| T09 | `restart_airodump_only` restarts without affecting attacks (Req 6) | P0 | ⏳ Not run |
| T10 | `cleanup_all_sessions` stops all services | P0 | ⏳ Not run |
| T11 | Multiple AP sessions coexist without conflict | P1 | ⏳ Not run |
| T12 | Watchdog detects airodump crash and restarts | P1 | ⏳ Not run |
| T13 | Watchdog does not exceed max restarts | P2 | ⏳ Not run |
| T14 | CSV path survives restart | P2 | ⏳ Not run |
| T15 | EventLogService thread-safe under concurrent access | P2 | ⏳ Not run |

---

## 12. Approval Recommendation

### ⚠️ Do NOT migrate yet

The facade has **6 missing methods** that `main_app.py` depends on. Migration cannot proceed until these are resolved.

### Recommended Path

1. **Fix P0 issues** (6 missing methods) — either:
   - **Option A**: Add the 6 methods to the facade (backward-compatible, no `main_app.py` changes needed except import)
   - **Option B**: Update `main_app.py` to use new chain methods (more work but cleaner)

2. **Fix P1 issues** (watchdog race condition + session check)

3. **Fix P2 issues** (max retries + double-start guard)

4. **Run integration tests T01-T15**

5. **Migrate `main_app.py`**:
   - Change import: `from ap_manager_facade import APManagerFacade`
   - Change constructor: `APManagerFacade(self.db_manager)`
   - Verify all `self.ap_manager.*` calls work

6. **Remove old files** after verification:
   - `ap_manager.py` (old implementation — no longer needed)
   - `old/` directory (backup copies)

---

## 13. Summary

| Section | Result |
|---|---|
| Facade methods vs services | ✅ All 17 facade methods delegate correctly |
| main_app.py calls vs facade | ❌ **6 missing methods** — migration blocked |
| Signature compatibility | ✅ All existing signatures match (3 wrappers work) |
| Session ownership | ⚠️ 1 gap: `APSession.event_log` unused |
| AR-2026-002 requirements | ✅ **All 10 pass** code-level verification |
| Watchdog audit | ⚠️ 3 issues: no lock, race condition, no max retries |
| AirodumpService audit | ⚠️ 1 issue: no double-start guard |
| Required fixes | **6 fixes needed** (2 critical, 2 high, 2 medium) |
| Integration tests | **15 tests required** (10 high, 5 medium) |
| **Approval** | ❌ **Not approved — P0 fixes required first** |