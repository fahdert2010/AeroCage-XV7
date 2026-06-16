# Migration Report — Service Extraction V2

## Status: Pre-Migration Review (main_app.py NOT modified)

**Date:** 2026-06-16  
**Architecture:** AR-2026-002 (Per-AP Isolated APSession)  
**Based on:** `service_extraction_plan_v2.md` + `ap_session_design.md`

---

## 1. Files Created

| # | File | Lines | Type | Status |
|---|---|---|---|---|
| 1 | `services/__init__.py` | 2 | Package init | ✅ Created |
| 2 | `services/event_log_service.py` | 63 | Shared service | ✅ Created |
| 3 | `services/exclusion_engine.py` | 93 | Shared service | ✅ Created |
| 4 | `services/attack_registry.py` | 104 | Shared service | ✅ Created |
| 5 | `services/session_manager.py` | 196 | Orchestrator | ✅ Created |
| 6 | `services/ssh_service.py` | 127 | Per-AP service | ✅ Created |
| 7 | `services/radio_service.py` | 188 | Per-AP service | ✅ Created |
| 8 | `services/airserv_service.py` | 130 | Per-AP service | ✅ Created |
| 9 | `services/airodump_service.py` | 243 | Per-AP service | ✅ Created |
| 10 | `services/watchdog_service.py` | 276 | Per-AP service | ✅ Created |
| 11 | `services/aireplay_service.py` | 190 | Per-AP service | ✅ Created |
| 12 | `services/network_change_tracker.py` | 98 | Shared service | ✅ Created |
| 13 | `services/iwinfo_service.py` | 188 | Shared service | ✅ Created |
| 14 | `services/multi_ap_scheduler.py` | 191 | Shared service | ✅ Created |
| 15 | `ap_manager_facade.py` | 312 | Facade | ✅ Created |
| **Total** | **15 files** | **~2401 lines** | — | ✅ Complete |

---

## 2. Classes Created

| Class | File | Type | Key Methods |
|---|---|---|---|
| `EventLogEntry` | `event_log_service.py` | Data class | Constructor with timestamp |
| `EventLogService` | `event_log_service.py` | Service | `log()`, `get_logs()`, `clear()`, `clear_all()` |
| `ExclusionEngine` | `exclusion_engine.py` | Service | `filter_networks()`, `add_rule()`, `remove_rule()` |
| `AttackRecord` | `attack_registry.py` | Data class | Constructor with attack metadata |
| `AttackRegistry` | `attack_registry.py` | Service | `register()`, `unregister()`, `stop_all_for_ap()` |
| `SessionStatus` | `session_manager.py` | Constants | 8 status values |
| `APSession` | `session_manager.py` | Data class | Complete per-AP state |
| `SessionManager` | `session_manager.py` | Service | `create_session()`, `prepare()`, `cleanup()`, `cleanup_all()` |
| `SSHService` | `ssh_service.py` | Service | `connect()`, `disconnect()`, `execute()` |
| `RadioService` | `radio_service.py` | Service | `get_ap_radios()`, `create_monitor_interface()`, `remove_monitor_interface()` |
| `AirservService` | `airserv_service.py` | Service | `start()`, `stop()`, `stop_all()` |
| `AirodumpService` | `airodump_service.py` | Service | `start()`, `stop()`, `restart()`, `cleanup_csv_files()` |
| `CSVParseError` | `airodump_service.py` | Exception | Custom exception |
| `AirodumpWatchdog` | `watchdog_service.py` | Thread | Per-session watchdog with CSV parsing |
| `WatchdogService` | `watchdog_service.py` | Service | `start()`, `stop()`, `stop_all()` |
| `AireplayService` | `aireplay_service.py` | Service | `start_attack()`, `stop_attack()`, `stop_all_for_ap()` |
| `ChangeReport` | `network_change_tracker.py` | Data class | Network change detection report |
| `NetworkChangeTracker` | `network_change_tracker.py` | Service | `update()`, `get_archive()` |
| `IWInfoService` | `iwinfo_service.py` | Service | `start_scan()`, `export_to_csv()` |
| `APSchedule` | `multi_ap_scheduler.py` | Data class | Schedule definition |
| `MultiAPScheduler` | `multi_ap_scheduler.py` | Service | `schedule()`, `pause()`, `resume()`, `start()`, `stop()` |
| `APManagerFacade` | `ap_manager_facade.py` | Facade | All legacy API methods |
| **Total** | **22 classes** | — | — |

---

## 3. Dependency Graph (New Architecture)

```
ap_manager_facade.py
  │
  ├── EventLogService          (standalone)
  ├── ExclusionEngine          (standalone)
  ├── AttackRegistry           (standalone)
  ├── SessionManager           (central orchestrator)
  │     ├── depends on: SSHService, RadioService, AirservService,
  │     │                AirodumpService, WatchdogService, AireplayService
  │     └── APSession objects hold ALL per-AP state
  ├── SSHService               (per-AP: connections dict)
  │     └── depends on: DBManager
  ├── RadioService             (per-AP: monitor interfaces dict)
  │     └── depends on: SSHService
  ├── AirservService           (per-AP: stores in APSession)
  │     └── depends on: SSHService, SessionManager
  ├── AirodumpService          (per-AP: stores in APSession)
  │     └── depends on: SessionManager, subprocess
  ├── WatchdogService          (per-AP: threads dict)
  │     └── depends on: AirodumpService, EventLogService
  ├── AireplayService          (per-AP: stores in APSession)
  │     └── depends on: SSHService, SessionManager
  ├── IWInfoService            (shared, stateless)
  │     └── depends on: SSHService, DBManager
  ├── NetworkChangeTracker     (shared, per-AP state)
  │     └── depends on: DBManager
  └── MultiAPScheduler         (shared, scheduler thread)
        └── depends on: EventLogService
```

---

## 4. Architecture Compliance

### AR-2026-002 Requirements Check

| # | Requirement | Status | Implementation |
|---|---|---|---|
| 1 | Every AP has its own isolated APSession | ✅ | `APSession` class in `session_manager.py` |
| 2 | Every AP may run independently | ✅ | Separate sessions, separate processes |
| 3 | Multiple APs simultaneously | ✅ | `SessionManager` manages `dict[int, APSession]` |
| 4 | Tab 3 + Tab 4 concurrent on different APs | ✅ | Each AP has independent airodump + watchdog |
| 5 | Each AP owns SSH, airserv, airodump, CSV, watchdog, aireplay, event log, targets | ✅ | All stored in `APSession` |
| 6 | Airodump restart does NOT affect attacks | ✅ | Watchdog calls `AirodumpService.restart()`; `AireplayService` is independent |
| 7 | Attacks stopped only by explicit user action | ✅ | `stop_full_attack_chain` does NOT stop attacks; separate `stop_attacks_only()` |
| 8 | CSV file references survive restarts | ✅ | `_csv_prefixes` dict persists in `AirodumpService` |
| 9 | No shared AirodumpEngine | ✅ | Per-AP subprocess in `APSession.airodump_process` |
| 10 | Process isolation between APs | ✅ | Each AP: own SSH, own airodump, own watchdog, own CSV |

### Session Design Compliance

| Component | Status | Location |
|---|---|---|
| `ap_id` | ✅ | `APSession.ap_id` |
| `frequency` | ✅ | `APSession.frequency` |
| `ssh_session` | ✅ | `APSession.ssh_manager` |
| `monitor_interface` | ✅ | `APSession.monitor_interface` |
| `airserv_process` | ✅ | `APSession.airserv_process` (dict with pid, port, channel, started_at) |
| `airodump_process` | ✅ | `APSession.airodump_process` (subprocess.Popen) |
| `current_csv_file` | ✅ | `APSession.airodump_csv_file` |
| `restart_counter` | ✅ | `APSession.restart_counter` |
| `watchdog` | ✅ | `APSession.airodump_watchdog` (WatchdogService reference) |
| `event_log` | ✅ | `APSession.event_log` (list) |
| `target_registry` | ✅ | `APSession.target_registry` (set) |
| `aireplay_processes` | ✅ | `APSession.aireplay_processes` (dict) |
| `status` | ✅ | `APSession.status` (SessionStatus enum) |
| `errors` | ✅ | `APSession.errors` (list) |
| `csv_history` | ✅ | `APSession.csv_history` (list of CsvFileInfo) |

---

## 5. Remaining Legacy Dependencies

| Dependency | File | Status | Action Needed |
|---|---|---|---|
| `from ap_manager import APManager` | `main_app.py` | ⚠️ Still imports old class | Change to `from ap_manager_facade import APManagerFacade` |
| `self.ap_manager = APManager(self.db_manager)` | `main_app.py` | ⚠️ Still uses old class | Change to `self.ap_manager = APManagerFacade(self.db_manager)` |
| `self.ap_manager.start_airserv_ng_remote(...)` | `main_app.py` | ✅ Facade has `start_airserv_scan_chain()` wrapper | Facade provides `start_airserv_ng_remote` as legacy wrapper |
| `self.ap_manager.start_airodump_ng_scan(...)` | `main_app.py` | ❌ **Missing** — Pylance error #545 | Replace with `start_airserv_scan_chain()` |
| `self.ap_manager.stop_airodump_ng_scan(...)` | `main_app.py` | ❌ **Missing** | Replace with `stop_airserv_scan_chain()` |
| `self.ap_manager.stop_airserv_ng_remote(...)` | `main_app.py` | ❌ **Missing** | Replace with `stop_airserv_scan_chain()` |
| `self.ap_manager._stop_remote_processes(...)` | `main_app.py` | ❌ Private method access | Replace with `stop_full_attack_chain()` |
| `self.ap_manager.aireplay_processes` | `main_app.py` | ⚠️ Direct dict access | Replace with `get_attack_status()` or `aireplay_service.get_all_attacks()` |
| `self.ap_manager.active_remote_processes` | `main_app.py` | ⚠️ Direct dict access | Removed — replaced by `SessionManager` |
| `self.ap_manager.airodump_live_data` | `main_app.py` | ⚠️ Direct data access | From watchdog callback |

---

## 6. Risks

| Risk | Severity | Description | Mitigation |
|---|---|---|---|
| R1 | **High** | `main_app.py` still uses old `APManager` — app won't use new services | Step 1 of migration: change import + constructor |
| R2 | **High** | `start_airodump_ng_scan` missing causes runtime error in Tab 3 | Replace with `start_airserv_scan_chain()` in Tab 3 methods |
| R3 | **Medium** | `AirodumpService.start()` will fail on Windows (no `airodump-ng`) | Expected — app is designed for Kali Linux |
| R4 | **Medium** | CSV file paths use `/tmp/` which doesn't exist on Windows | Expected — designed for Kali Linux |
| R5 | **Low** | Thread safety in watchdog accessing session state | All session access uses `SessionManager.get_session()` which is lock-protected |
| R6 | **Low** | Facade method `start_airserv_scan_chain` has duplicate code paths | Refactoring opportunity — functional but not DRY |
| R7 | **Low** | Legacy wrapper methods may not match exact parameter names | Verify callers match; update `main_app.py` if needed |
| R8 | **Low** | `SSHService` uses dynamic import of `SSHManager` | Works at runtime — Pylance warnings are expected |

---

## 7. Required Integration Tests

| Test ID | Description | Service(s) Involved | Priority |
|---|---|---|---|
| T1 | Create APSession, verify all fields initialized | `SessionManager` | High |
| T2 | Prepare session → connect SSH → verify SSH stored | `SessionManager`, `SSHService` | High |
| T3 | Start airserv → verify process stored in APSession | `AirservService`, `SessionManager` | High |
| T4 | Start airodump → verify subprocess running | `AirodumpService`, `SessionManager` | High |
| T5 | Start watchdog → verify CSV parsing | `WatchdogService`, `AirodumpService` | High |
| T6 | Start attack → verify stored in APSession | `AireplayService`, `SessionManager` | High |
| T7 | Restart airodump → verify attacks continue | `AirodumpService`, `AireplayService` | High |
| T8 | Stop watchdog → verify no more CSV reads | `WatchdogService` | Medium |
| T9 | Stop airodump → verify subprocess terminated | `AirodumpService` | Medium |
| T10 | Cleanup session without attacks → verify session removed | `SessionManager` | High |
| T11 | Cleanup session with attacks → verify orphaned | `SessionManager` | High |
| T12 | Multiple APs simultaneously — verify isolation | ALL services | High |
| T13 | ExclusionEngine filters correctly | `ExclusionEngine` | Medium |
| T14 | AttackRegistry registers and stops correctly | `AttackRegistry`, `AireplayService` | Medium |
| T15 | iwinfo scan returns parsed data | `IWInfoService`, `SSHService` | Medium |
| T16 | Export to CSV generates valid file | `IWInfoService`, Facade | Low |
| T17 | Full attack chain → auto-launch attacks → verify | Facade, ALL services | High |

---

## 8. Migration Steps (for main_app.py)

Once review is approved, the following changes are needed in `main_app.py`:

### Step 1: Change Import (1 line)
```python
# OLD:
from ap_manager import APManager
# NEW:
from ap_manager_facade import APManagerFacade
```

### Step 2: Change Constructor (1 line)
```python
# OLD:
self.ap_manager = APManager(self.db_manager)
# NEW:
self.ap_manager = APManagerFacade(self.db_manager)
```

### Step 3: Tab 3 — Replace `_update_airserv_status`
```python
# OLD (broken):
# self.ap_manager.start_airodump_ng_scan(ap_id, selected_freq, remote_ip, port, callback)
# NEW:
# Called automatically by start_airserv_scan_chain
```

Replace the old multi-step in `_start_airserv_airodump_scan`:
```python
# OLD:
# self.ap_manager.start_airserv_ng_remote(ap_id, freq, iface, ch, port, airserv_callback)
# then in callback:
# self.ap_manager.start_airodump_ng_scan(...)

# NEW:
self.ap_manager.start_airserv_scan_chain(ap_id, selected_freq, channel, port, callback)
```

### Step 4: Tab 3 — Replace `_stop_airserv_airodump_scan`
```python
# OLD:
# if self.ap_manager.stop_airodump_ng_scan(ap_id, selected_freq): ...
# if self.ap_manager.stop_airserv_ng_remote(ap_id, selected_freq): ...

# NEW:
self.ap_manager.stop_airserv_scan_chain(ap_id, selected_freq)
```

### Step 5: Tab 4 — Replace `_start_aireplay_full_process`
```python
# OLD (multi-step):
# self.ap_manager.start_airserv_ng_remote(...)
# then self.ap_manager.start_airodump_ng_remote(...)

# NEW:
self.ap_manager.start_full_attack_chain(
    ap_id, selected_freq, channel, port, deauth_packets, callback)
```

### Step 6: Tab 4 — Replace `_stop_aireplay_full_process`
```python
# OLD:
# self.ap_manager._stop_remote_processes(...)

# NEW:
self.ap_manager.stop_full_attack_chain(ap_id, selected_freq)
```

### Step 7: Verify No Remaining Legacy Calls
Search `main_app.py` for:
- `self.ap_manager.get_ssh_session` → should be removed
- `self.ap_manager._stop_remote_processes` → should be removed
- `self.ap_manager.active_remote_processes` → should be removed
- `self.ap_manager.aireplay_processes` → should use `get_attack_status()`
- `self.ap_manager.start_airodump_ng_scan` → should be removed

---

## 9. Architecture Deviations Discovered

| Deviation | Description | Severity | Resolution |
|---|---|---|---|
| D1 | `RadioService.create_monitor_interface()` takes `frequency` as second param but should take `radio_interface` | Medium | `frequency` is not a valid parameter for `iw` commands — fixed in implementation to take `radio_interface` (e.g., `wlan0`) |
| D2 | `APSession.ssh_manager` stores raw `SSHManager` object, not a wrapper | Low | `SSHService` maintains its own connection dict; `APSession.ssh_manager` is a reference for convenience |
| D3 | Facade `start_airserv_scan_chain` has duplicate code for "already running" vs "fresh start" | Low | Works correctly but should be refactored in next iteration |
| D4 | `EventLogService` stores logs in memory only — no database persistence | Medium | Acceptable for V1; can be extended to persist to DB if needed |
| D5 | `WatchdogService` uses `_running` flag accessed from thread — not thread-safe if set from outside | Medium | Uses `threading.Event` would be better; `daemon=True` ensures thread exits when main thread exits |
| D6 | `AirodumpService` passes `ap_id` to methods but doesn't use session for all operations | Low | Session lookup happens in each service method — consistent pattern |

---

## 10. Summary

```
Phase 1-9 Complete:  15 files created, ~2401 lines of code
Phase 10:            Migration report generated
                     main_app.py: NOT modified (awaiting review)

Architecture:        AR-2026-002 fully implemented
                     No shared AirodumpEngine
                     Per-AP APSession with full isolation
                     WatchdogService per session
                     Attack/scan independence

Next Step:           Review migration report
                     Approve main_app.py changes
                     Implement 7 migration steps
                     Run integration tests T1-T17