# Dependency Graph — AeroCage-XV7 (Revised per AR-2026-001)

## 1. Architectural Overview

```
                         ┌─────────────────────────────┐
                         │      APScannerApp (UI)       │
                         │  (main_app.py)               │
                         │                              │
                         │  Per-AP Workspaces:          │
                         │  ┌─AP1──┐ ┌─AP2──┐ ┌─APN──┐ │
                         │  │Log   │ │Log   │ │Log   │ │
                         │  │Status│ │Status│ │Status│ │
                         │  │Target│ │Target│ │Target│ │
                         │  └──────┘ └──────┘ └──────┘ │
                         └───────────┬─────────────────┘
                                     │
                         ┌───────────▼─────────────────┐
                         │     APManagerFacade          │
                         │  (Compatibility Layer)       │
                         └───────────┬─────────────────┘
                                     │
          ┌──────────────────────────┼──────────────────────────┐
          │                          │                          │
 ┌────────▼────────┐       ┌─────────▼─────────┐     ┌─────────▼─────────┐
 │   SessionManager │       │   AirodumpEngine   │     │  MultiAPScheduler  │
 │  (SSH + State)   │       │  (LOCAL only)      │     │ (Concurrency)      │
 │                  │       │                    │     │                   │
 │  Manages N APs   │       │  Single local      │     │  Schedules scans  │
 │  concurrently    │       │  airodump-ng       │     │  + attacks across │
 │                  │       │  process on Kali   │     │  multiple APs     │
 └────────┬────────┘       └─────────┬──────────┘     └─────────┬─────────┘
          │                          │                          │
          │              ┌───────────┴───────────┐              │
          │              │  NetworkChangeTracker  │              │
          │              │  (DB + Event Logging) │              │
          │              └───────────┬───────────┘              │
          │                          │                          │
 ┌────────▼──────────────────────────┼──────────────────────────▼─────────┐
 │                           ┌───────▼────────┐                           │
 │                           │  EventLogService│                          │
 │                           │                 │                          │
 │                           │  Per-AP logs    │                          │
 │                           │  Attack history │                          │
 │                           └─────────────────┘                          │
 ├────────────────────────────────────────────────────────────────────────┤
 │  Remote AP Responsibilities (per AP via SSH):                          │
 │  ├── SSHService          → Connection lifecycle                       │
 │  ├── RadioService        → Monitor interface creation                 │
 │  ├── AirservService      → airserv-ng start/stop                      │
 │  └── AireplayService     → aireplay-ng execution                      │
 └────────────────────────────────────────────────────────────────────────┘
```

## 2. Call Graph (Revised)

### main_app.py → APManagerFacade → Services

| UI Action | Facade Method | Delegates To |
|---|---|---|
| Tab 2: iwinfo scan | `start_iwinfo_scan(ap_id, freq, iface, cb)` | `IWInfoService.start_scan()` |
| Tab 2: export iwinfo | `export_iwinfo_results_to_csv(...)` | `IWInfoService.export_to_csv()` |
| Tab 2: show archive | `get_iwinfo_archive_for_display(...)` | `NetworkChangeTracker.get_archive()` |
| Tab 3: start scan | `start_airserv_scan_chain(ap_id, freq, ch, port, cb)` | → `SessionManager.prepare(ap_id)` → `AirservService.start()` → `AirodumpEngine.attach_callback(ap_id, cb)` |
| Tab 3: stop scan | `stop_airserv_scan_chain(ap_id, freq)` | → `AirodumpEngine.detach(ap_id)` → `AirservService.stop()` → `SessionManager.cleanup(ap_id)` |
| Tab 4: start full attack | `start_full_attack_chain(ap_id, freq, ch, port, deauth_packets, cb)` | → `SessionManager.prepare(ap_id)` → `AirservService.start()` → `AirodumpEngine.attach_callback(ap_id, cb_local)` → `ExclusionEngine.filter(clients)` → `AttackRegistry.register(targets)` → `AireplayService.start_attack(bssid, mac)` |
| Tab 4: stop all | `stop_full_attack_chain(ap_id, freq)` | → `AttackRegistry.stop_all_for_ap(ap_id)` → `AireplayService.stop_all_for_ap()` → `AirodumpEngine.detach(ap_id)` → `AirservService.stop()` → `SessionManager.cleanup(ap_id)` |
| All tabs: AP select | `get_ap_radios(ap_id)` | `RadioService.get_ap_radios(ap_id)` |
| App close | `cleanup_all_sessions()` | All services coordinated via `MultiAPScheduler` |

### SessionManager → Per-AP Services

```
SessionManager (controls N concurrent sessions)
  ├── ap_registry: dict[int, APSession]
  │
  └── APSession (per AP)
        ├── ssh_session: SSHManager
        ├── monitor_interface: str | None
        ├── airserv_process: dict | None
        ├── aireplay_processes: dict[str, dict]   # keyed by (bssid, client_mac)
        ├── event_log: list[EventLog]
        ├── target_registry: set[tuple[str, str]]  # (bssid, client_mac)
        └── status: str  # "idle" | "scanning" | "attacking" | "error"
```

### AirodumpEngine → Local Process

```
AirodumpEngine (SINGLE instance, runs on Kali)
  ├── subprocess: Popen               # One airodump-ng process
  ├── csv_file: str                   # Output CSV path
  ├── attached_aps: set[int]          # Which APs are listening to updates
  ├── last_parsed_data: dict          # Latest parsed CSV data
  │
  └── callbacks: dict[int, callable]  # Per-AP callback registry
        # {ap_id: callback(parsed_data) → UI update}
```

### NetworkChangeTracker → DB

```
NetworkChangeTracker
  ├── db_manager: DBManager
  │
  ├── on_network_appeared(ap_id, ssid, bssid, channel, signal): ...
  ├── on_network_disappeared(ap_id, ssid, bssid): ...
  ├── on_client_appeared(ap_id, bssid, client_mac, signal): ...
  ├── on_client_disappeared(ap_id, bssid, client_mac): ...
  └── get_archive(ap_id, frequency): list[tuple]
```

### ExclusionEngine

```
ExclusionEngine
  ├── exclusion_rules: list[callable]
  │     # Default: lambda ssid: "Fahd" not in (ssid or "")
  │
  ├── add_rule(rule: callable): void
  ├── remove_rule(rule: callable): void
  ├── filter_networks(networks: dict) -> dict
  └── filter_clients(clients: list) -> list
```

### AttackRegistry

```
AttackRegistry
  ├── active_attacks: dict[str, AttackRecord]
  │     # key: f"{ap_id}:{bssid}:{client_mac}"
  │
  ├── register(ap_id, bssid, client_mac, callback) -> str  # returns attack_id
  ├── unregister(attack_id) -> bool
  ├── get_attacks_for_ap(ap_id) -> list[AttackRecord]
  ├── get_attack_status(attack_id) -> str
  └── stop_all_for_ap(ap_id) -> int   # count stopped
```

### EventLogService

```
EventLogService
  ├── per_ap_logs: dict[int, list[EventLog]]
  │     # {ap_id: [EventLog(timestamp, type, message, data), ...]}
  │
  ├── log(ap_id, event_type, message, data=None) -> void
  ├── get_logs(ap_id) -> list[EventLog]
  ├── get_logs_since(ap_id, timestamp) -> list[EventLog]
  ├── clear_logs(ap_id) -> void
  └── clear_all() -> void
```

### MultiAPScheduler

```
MultiAPScheduler
  ├── sessions: dict[int, APSchedule]
  │     # {ap_id: APSchedule{interval, last_run, next_run, callback}}
  │
  ├── schedule(ap_id, interval_sec, callback) -> void
  ├── unschedule(ap_id) -> void
  ├── run_now(ap_id) -> void
  ├── pause(ap_id) -> void
  ├── resume(ap_id) -> void
  └── is_running(ap_id) -> bool
```

## 3. Import Graph (Revised)

```
main_app.py
  ├── import: tkinter (tk, ttk, messagebox, scrolledtext, filedialog)
  ├── import: threading
  ├── import: time
  ├── import: csv
  ├── import: os
  ├── import: re
  ├── import: DBManager           ← db_manager.py
  └── import: APManagerFacade     ← ap_manager_facade.py

ap_manager_facade.py
  ├── from services.session_manager import SessionManager
  ├── from services.radio_service import RadioService
  ├── from services.iwinfo_service import IWInfoService
  ├── from services.airserv_service import AirservService
  ├── from services.aireplay_service import AireplayService
  ├── from services.airodump_engine import AirodumpEngine
  ├── from services.network_change_tracker import NetworkChangeTracker
  ├── from services.event_log_service import EventLogService
  ├── from services.attack_registry import AttackRegistry
  ├── from services.exclusion_engine import ExclusionEngine
  └── from services.multi_ap_scheduler import MultiAPScheduler

services/
  ├── session_manager.py
  │     └── import: ssh_manager.SSHManager
  ├── radio_service.py
  │     └── import: session_manager.SessionManager
  ├── iwinfo_service.py
  │     └── import: session_manager.SessionManager, db_manager.DBManager
  ├── airserv_service.py
  │     └── import: session_manager.SessionManager, radio_service.RadioService
  ├── aireplay_service.py
  │     └── import: session_manager.SessionManager
  ├── airodump_engine.py
  │     └── import: subprocess, csv, threading, network_change_tracker
  ├── network_change_tracker.py
  │     └── import: db_manager.DBManager, datetime
  ├── event_log_service.py
  │     └── import: datetime
  ├── attack_registry.py
  │     └── import: datetime
  ├── exclusion_engine.py
  │     └── (no external imports)
  └── multi_ap_scheduler.py
        └── import: threading, time

ssh_manager.py
  └── import: paramiko

db_manager.py
  └── import: sqlite3, datetime
```

## 4. Service Dependency Graph

```
APManagerFacade
  ├── SessionManager
  │     └── SSHService (inline, via get_ssh_session)
  ├── RadioService
  │     └── SessionManager (for SSH access)
  ├── IWInfoService
  │     ├── SessionManager
  │     └── DBManager
  ├── AirservService
  │     ├── SessionManager
  │     └── RadioService
  ├── AireplayService
  │     └── SessionManager
  ├── AirodumpEngine (singular)
  │     └── NetworkChangeTracker
  ├── NetworkChangeTracker
  │     └── DBManager
  ├── EventLogService (standalone)
  ├── AttackRegistry (standalone)
  ├── ExclusionEngine (standalone)
  └── MultiAPScheduler
        └── EventLogService (for logging schedule events)

Deprecated:
  ├── AirodumpService (local + remote split) → replaced by AirodumpEngine
  └── active_local_processes / active_remote_processes → replaced by SessionManager
```

## 5. Comparison: Old Architecture vs New Architecture

| Aspect | Old (Current) | New (AR-2026-001) |
|---|---|---|
| Airodump-ng | Split: local (Tab 3) + remote (Tab 4) | **Single local engine** on Kali for both tabs |
| Session tracking | Flat dicts (`active_ssh_sessions`, `active_remote_processes`, `active_local_processes`) | **SessionManager** with per-AP `APSession` objects |
| Concurrency | Limited (sequential scan per AP) | **MultiAPScheduler** — concurrent per-AP operations |
| Event logging | None (callbacks only) | **EventLogService** — persisted per-AP logs |
| Network tracking | Simple DB insert | **NetworkChangeTracker** — appearance/disappearance tracking |
| Attack tracking | Simple dict (process keyed by bssid+mac) | **AttackRegistry** — full lifecycle management |
| Client filtering | Hardcoded in `_update_aireplay_clients_list` | **ExclusionEngine** — pluggable rules |
| UI | Single treeview per tab | **Per-AP workspaces** with real-time status panels |