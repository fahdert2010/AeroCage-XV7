# Service Extraction Plan — Phase 3 (Revised per AR-2026-001)

## Goal

Split the monolithic `APManager` class into focused service classes, each owning a single responsibility. The current `APManager` (612 lines) mixes SSH lifecycle, radio management, iwinfo scanning, airserv-ng, airodump-ng, and aireplay-ng into one class.

---

## Architectural Decision AR-2026-001

**Core changes from original plan:**
1. **Airodump-ng: SINGLE local engine on Kali** — Both Tab 3 and Tab 4 use the same local `airodump-ng` subprocess. Remote airodump-ng is **deprecated**.
2. **SessionManager** — Per-AP isolated state (SSH, monitor interface, airserv process, attack state, event log, target registry)
3. **New services introduced:** `SessionManager`, `AirodumpEngine`, `EventLogService`, `NetworkChangeTracker`, `AttackRegistry`, `ExclusionEngine`, `MultiAPScheduler`
4. **Removed services (from original plan):** `AirodumpService` (local + remote split no longer needed)

---

## Proposed Directory Structure

```
services/
├── __init__.py
├── session_manager.py       # SSH + per-AP isolated state management
├── radio_service.py         # Radio discovery + monitor mode
├── iwinfo_service.py        # iwinfo scanning + parsing + archiving
├── airserv_service.py       # airserv-ng lifecycle (start/stop)
├── aireplay_service.py      # aireplay-ng attack execution
├── airodump_engine.py       # SINGLE local airodump-ng engine on Kali
├── network_change_tracker.py # Network appearance/disappearance tracking
├── event_log_service.py     # Per-AP event logging
├── attack_registry.py       # Attack lifecycle management
├── exclusion_engine.py      # Pluggable client/network filtering
├── multi_ap_scheduler.py    # Concurrent per-AP scheduling
ap_manager_facade.py         # Compatibility layer (Phase 4)
```

---

## Service 1: `SessionManager` — Per-AP Isolated State (NEW)

### Responsibilities
- Manage N concurrent SSH sessions
- Each AP has an isolated `APSession` containing:
  - SSH connection
  - Monitor interface reference
  - Airserv process info
  - Aireplay process registry
  - Event log
  - Target registry
  - Current status

### Proposed Interface

```python
class APSession:
    """Represents an isolated session for a single AP."""
    def __init__(self, ap_id: int):
        self.ap_id = ap_id
        self.ssh_session: SSHManager | None = None
        self.monitor_interface: str | None = None
        self.airserv_process: dict | None = None
        self.aireplay_processes: dict = {}  # {(bssid, mac): {pid, ...}}
        self.target_registry: set = set()   # {(bssid, client_mac)}
        self.status: str = "idle"            # idle|scanning|attacking|error
        self.frequency: str | None = None
        self.original_radio_interface: str | None = None

class SessionManager:
    def __init__(self, db_manager: DBManager):
        self.db_manager = db_manager
        self.sessions: dict[int, APSession] = {}

    def prepare(self, ap_id: int, frequency: str) -> APSession: ...
    def get_session(self, ap_id: int) -> APSession | None: ...
    def cleanup(self, ap_id: int, frequency: str) -> bool: ...
    def cleanup_all(self): ...
```

### Methods to Create (New)

| Method | Source | Notes |
|---|---|---|
| `prepare(ap_id, freq)` | Extracted from `get_ssh_session` + new | Creates `APSession`, connects SSH |
| `get_session(ap_id)` | Renamed from `get_ssh_session` | Returns `APSession` instead of raw `SSHManager` |
| `cleanup(ap_id, freq)` | Partially from `_stop_remote_processes` | Cleans session state |
| `cleanup_all()` | From `cleanup_all_sessions` | Iterates all sessions |

**Extracted from:** `ap_manager.py` lines 11-40 (`get_ssh_session`, `close_ssh_session`)

---

## Service 2: `RadioService` — Radio Discovery + Monitor Mode

### Responsibilities (unchanged from original plan)
- Detect available wireless radios (2.4GHz, 5GHz) via `iwinfo`
- Create/configure monitor mode interfaces on remote APs
- Clean up monitor interfaces

### Proposed Interface

```python
class RadioService:
    def __init__(self, session_manager: SessionManager):
        self.session_manager = session_manager

    def get_ap_radios(self, ap_id: int) -> dict[str, str]: ...
    def create_monitor_interface(self, ssh_mgr: SSHManager, radio_interface: str) -> str | None: ...
    def remove_monitor_interface(self, ap_id: int, frequency: str) -> bool: ...
```

### Methods to Extract

| Current Method | New Method | Changes |
|---|---|---|
| `get_ap_radios(ap_id)` | `get_ap_radios(ap_id)` | Uses `session_manager.get_session()` for SSH |
| `_get_monitor_interface_remote(ssh_mgr, radio_iface)` | `create_monitor_interface(ssh_mgr, radio_iface)` | Same, takes raw SSH manager |

**Extracted from:** `ap_manager.py` lines 42-70 and 207-266

---

## Service 3: `IWInfoService` — iwinfo Scanning + Parsing + Archiving

### Responsibilities (unchanged from original plan)
- Execute iwinfo scans on remote APs
- Parse raw iwinfo output
- Store/archive results in database
- Export results to CSV

### Proposed Interface

```python
class IWInfoService:
    def __init__(self, session_manager: SessionManager, db_manager: DBManager):
        self.session_manager = session_manager
        self.db_manager = db_manager

    def start_scan(self, ap_id: int, frequency: str, radio_interface: str,
                   callback: callable) -> bool: ...
    def get_results_for_display(self, ap_id: int, frequency: str) -> list[tuple]: ...
    def get_archive_for_display(self, ap_id: int, frequency: str) -> list[tuple]: ...
    def export_to_csv(self, ap_id: int, frequency: str, filename: str) -> bool: ...
```

**Extracted from:** `ap_manager.py` lines 72-203

---

## Service 4: `AirservService` — Airserv-ng Lifecycle

### Responsibilities (expanded from original plan)
- Start airserv-ng on remote AP
- Track airserv-ng processes via `SessionManager`
- Stop airserv-ng (public method)

### Proposed Interface

```python
class AirservService:
    def __init__(self, session_manager: SessionManager, radio_service: RadioService):
        self.session_manager = session_manager
        self.radio_service = radio_service

    def start(self, ap_id: int, frequency: str, channel: int, port: int,
              callback: callable) -> bool: ...
    def stop(self, ap_id: int, frequency: str) -> bool: ...
```

### Key Change from Original Plan

The `active_processes` dict is **removed** from `AirservService`. Process tracking moves to `SessionManager.APSession.airserv_process`. This ensures per-AP isolation.

**Extracted from:** `ap_manager.py` lines 312-355

---

## Service 5: `AirodumpEngine` — SINGLE Local Engine (NEW — replaces AirodumpService)

### Why This Change?

**Per AR-2026-001:**
- Both Tab 3 and Tab 4 MUST use a single local airodump-ng process on Kali
- Remote airodump-ng is **deprecated**
- The old split (`start_airodump_ng_scan` vs `start_airodump_ng_remote`) caused API mismatches and code duplication

### Responsibilities
- Start/manage a **single** local `airodump-ng` subprocess (via `subprocess.Popen`)
- Parse CSV output continuously
- Distribute parsed data to multiple attached AP callbacks
- Track network changes (appearance/disappearance) via `NetworkChangeTracker`

### Proposed Interface

```python
class AirodumpEngine:
    def __init__(self, db_manager: DBManager, network_change_tracker: NetworkChangeTracker):
        self.db_manager = db_manager
        self.network_change_tracker = network_change_tracker
        self.process: subprocess.Popen | None = None
        self.csv_file: str | None = None
        self.attached_aps: set[int] = set()   # Which AP IDs are listening
        self.callbacks: dict[int, callable] = {}  # {ap_id: callback(parsed_data)}
        self.last_parsed_data: dict = {}
        self._running: bool = False

    def start(self, remote_ip: str, port: int) -> bool: ...
    def stop(self) -> bool: ...
    def attach_callback(self, ap_id: int, callback: callable) -> bool: ...
    def detach(self, ap_id: int) -> bool: ...
    def is_running(self) -> bool: ...
    def get_latest_data(self) -> dict: ...
```

### How It Works

```
Tab 3 starts:  AirservService.start(ap1, ...) → AirodumpEngine.start(ip, port) → attaches callback(ap1)
Tab 4 starts:  AirservService.start(ap2, ...) → AirodumpEngine.attach_callback(ap2, cb)  ← Same engine!
Tab 3 stops:   AirodumpEngine.detach(ap1)     ← Engine keeps running if ap2 is still attached
Tab 4 stops:   AirodumpEngine.detach(ap2)     ← Engine stops only when all APs detach
App closes:    AirodumpEngine.stop()           ← Force stop
```

### Methods to Create

| Method | Source | Notes |
|---|---|---|
| `start(ip, port)` | From `_run_airodump_ng_task` in old `ap_manager.py` | Uses `subprocess.Popen` for local airodump-ng |
| `stop()` | From `stop_airodump_ng_scan` | Terminates subprocess |
| `attach_callback(ap_id, cb)` | **NEW** | Registers per-AP callback |
| `detach(ap_id)` | **NEW** | Removes per-AP callback; auto-stops when empty |

**Restored from:** `old/ap_manager.py` `_run_airodump_ng_task` and `stop_airodump_ng_scan`

---

## Service 6: `AireplayService` — Attack Execution

### Responsibilities (expanded from original plan)
- Launch deauth attacks on remote AP
- Track active attack processes via `SessionManager`
- Stop specific or all attacks for an AP

### Proposed Interface

```python
class AireplayService:
    def __init__(self, session_manager: SessionManager):
        self.session_manager = session_manager

    def start_attack(self, ap_id: int, bssid: str, client_mac: str,
                     packets: int, callback: callable) -> bool: ...
    def stop_attack(self, ap_id: int, bssid: str, client_mac: str) -> bool: ...
    def stop_all_for_ap(self, ap_id: int, frequency: str) -> int: ...
```

### Key Change from Original Plan

The `active_processes` dict moves to `SessionManager.APSession.aireplay_processes`. Each AP's attacks are isolated.

**Extracted from:** `ap_manager.py` lines 510-593

---

## Service 7: `NetworkChangeTracker` — Network Monitoring (NEW)

### Responsibilities
- Track network and client appearance/disappearance
- Store changes in database for archiving
- Provide archive data for UI

### Proposed Interface

```python
class NetworkChangeTracker:
    def __init__(self, db_manager: DBManager):
        self.db_manager = db_manager
        self.previous_networks: dict = {}  # {(ap_id): set of (bssid, ssid)}

    def update(self, ap_id: int, parsed_data: dict) -> dict: ...
    def get_archive(self, ap_id: int, frequency: str) -> list[tuple]: ...
```

**Extracted from:** `ap_manager.py` `_run_iwinfo_scan_task` (archive logic) + new functionality

---

## Service 8: `EventLogService` — Per-AP Event Logging (NEW)

### Responsibilities
- Maintain per-AP event logs in memory
- Support retrieval, filtering, and clearing
- Each log entry has: timestamp, type, message, optional data

### Proposed Interface

```python
class EventLog:
    def __init__(self, event_type: str, message: str, data=None): ...

class EventLogService:
    def __init__(self):
        self.per_ap_logs: dict[int, list[EventLog]] = {}

    def log(self, ap_id: int, event_type: str, message: str, data=None): ...
    def get_logs(self, ap_id: int) -> list[EventLog]: ...
    def get_logs_since(self, ap_id: int, timestamp) -> list[EventLog]: ...
    def clear_logs(self, ap_id: int): ...
    def clear_all(self): ...
```

---

## Service 9: `AttackRegistry` — Attack Lifecycle (NEW)

### Responsibilities
- Register and track active attacks
- Provide status updates per attack
- Support stopping all attacks for an AP

### Proposed Interface

```python
class AttackRecord:
    def __init__(self, ap_id: int, bssid: str, client_mac: str, 
                 status: str, callback: callable): ...

class AttackRegistry:
    def __init__(self):
        self.active_attacks: dict[str, AttackRecord] = {}

    def register(self, ap_id: int, bssid: str, client_mac: str, 
                 callback: callable) -> str: ...
    def unregister(self, attack_id: str) -> bool: ...
    def get_attacks_for_ap(self, ap_id: int) -> list[AttackRecord]: ...
    def stop_all_for_ap(self, ap_id: int) -> int: ...
```

---

## Service 10: `ExclusionEngine` — Client/Network Filtering (NEW)

### Responsibilities
- Filter networks and clients based on configurable rules
- Default rule: exclude networks containing "Fahd"
- Pluggable rule system (add/remove rules at runtime)

### Proposed Interface

```python
class ExclusionEngine:
    def __init__(self):
        self.exclusion_rules: list[callable] = []
        self._add_default_rules()

    def _add_default_rules(self): ...
    def add_rule(self, rule: callable): ...
    def remove_rule(self, rule: callable): ...
    def filter_networks(self, networks: dict) -> dict: ...
    def filter_clients(self, clients: list) -> list: ...
```

**Extracted from:** `main_app.py` `_update_aireplay_clients_list` (hardcoded `"Fahd" not in ap_ssid` check)

---

## Service 11: `MultiAPScheduler` — Concurrent Scheduling (NEW)

### Responsibilities
- Schedule per-AP periodic operations (scans, status checks)
- Run operations concurrently across multiple APs
- Support pause/resume per AP

### Proposed Interface

```python
class APSchedule:
    def __init__(self, interval: int, callback: callable): ...

class MultiAPScheduler:
    def __init__(self):
        self.schedules: dict[int, APSchedule] = {}
        self._running: bool = False
        self._thread: threading.Thread | None = None

    def schedule(self, ap_id: int, interval_sec: int, callback: callable): ...
    def unschedule(self, ap_id: int): ...
    def run_now(self, ap_id: int): ...
    def pause(self, ap_id: int): ...
    def resume(self, ap_id: int): ...
    def start(self): ...
    def stop(self): ...
    def is_running(self, ap_id: int) -> bool: ...
```

**Extracted from:** `main_app.py` `_start_iwinfo_scan_periodic` (periodic callback logic)

---

## Summary of Extractions

| Service | Lines Extracted | New Lines | Depends On | Status vs Original |
|---|---|---|---|---|
| `SessionManager` | ~40 | ~60 | `DBManager` | **NEW** (replaces flat dicts) |
| `RadioService` | ~90 | 0 | `SessionManager` | ✅ Unchanged |
| `IWInfoService` | ~130 | 0 | `SessionManager`, `DBManager` | ✅ Unchanged |
| `AirservService` | ~50 | ~20 (stop) | `SessionManager`, `RadioService` | ✅ Expanded |
| `AirodumpEngine` | ~120 | ~50 | `DBManager`, `NetworkChangeTracker` | **NEW** (replaces `AirodumpService`) |
| `AireplayService` | ~80 | 0 | `SessionManager` | ✅ Expanded |
| `NetworkChangeTracker` | ~30 | ~30 | `DBManager` | **NEW** (extracted archive logic) |
| `EventLogService` | 0 | ~40 | None | **NEW** |
| `AttackRegistry` | 0 | ~50 | None | **NEW** |
| `ExclusionEngine` | 0 | ~30 | None | **NEW** (extracted from UI) |
| `MultiAPScheduler` | ~20 | ~60 | `EventLogService` | **NEW** (extracted from periodic scan) |
| **Total** | **~560** | **~340** | — | **11 services** |

---

## Migration Path (Revised)

1. **Create `services/__init__.py`**
2. **Create `SessionManager` first** — all other services depend on it
3. **Create independent services** (no dependencies between them):
   - `EventLogService`
   - `ExclusionEngine`
   - `AttackRegistry`
4. **Create `RadioService`** — depends on `SessionManager`
5. **Create `IWInfoService`** — depends on `SessionManager` + `DBManager`
6. **Create `NetworkChangeTracker`** — depends on `DBManager`
7. **Create `AirodumpEngine`** — depends on `NetworkChangeTracker`
8. **Create `AirservService`** — depends on `SessionManager` + `RadioService`
9. **Create `AireplayService`** — depends on `SessionManager`
10. **Create `MultiAPScheduler`** — depends on `EventLogService`
11. **Create `APManagerFacade`** — ties all services together
12. **Update `main_app.py`** — change import + constructor

### Removed from Original Plan
- ❌ `AirodumpService` — replaced by `AirodumpEngine` + per-AP callback attachment
- ❌ `airserv_task_runner.py` — threading is handled by `MultiAPScheduler`
- ❌ `start_airodump_ng_scan` / `stop_airodump_ng_scan` — deprecated
- ❌ `active_local_processes` / `active_remote_processes` — replaced by `SessionManager`