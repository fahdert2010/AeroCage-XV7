# Service Extraction Plan — Version 2

## Based on AR-2026-002 and APSession-Centric Architecture

---

## 1. Architectural Principles

### 1.1 Core Principles

| # | Principle | Description |
|---|---|---|
| 1 | **Per-AP Isolation** | Every AP owns its complete resource stack. No sharing between APs. |
| 2 | **Session-Centric** | `APSession` is the unit of isolation. Services operate on sessions, not directly on AP IDs. |
| 3 | **Process Ownership** | Every process (SSH, airserv, airodump, aireplay) is owned by exactly one `APSession`. |
| 4 | **Watchdog per Process** | Every long-running local process has a dedicated watchdog. |
| 5 | **Cleanup Cascade** | Session cleanup frees all owned resources. No orphaned resources (except by design — see Attack Persistence). |
| 6 | **Attack Independence** | Aireplay processes on remote AP are independent of local processes. They survive airodump restarts. |

### 1.2 Service Map

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                          APManagerFacade                                    │
│                    (Orchestration Layer)                                     │
│                                                                             │
│  Delegates to → SessionManager → owns → APSession[]                         │
│                      │                                                      │
│                      ├── SessionManager owns:                               │
│                      │     ├── SSH sessions (via SSHService)                │
│                      │     ├── Monitor interfaces (via RadioService)        │
│                      │     ├── Airserv processes (via AirservService)       │
│                      │     ├── Airodump processes (via AirodumpService)     │
│                      │     ├── Watchdog threads (via WatchdogService)       │
│                      │     └── Aireplay processes (via AireplayService)     │
│                      │                                                      │
│                      └── Shared Services (not per-AP):                      │
│                            ├── EventLogService                              │
│                            ├── ExclusionEngine                              │
│                            ├── AttackRegistry                               │
│                            ├── NetworkChangeTracker                         │
│                            ├── IWInfoService                                │
│                            └── MultiAPScheduler                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 1.3 Service Inventory

| # | Service | Type | Owns Processes? |
|---|---|---|---|
| 1 | `SessionManager` | **Orchestrator** | Owns `APSession` registry |
| 2 | `SSHService` | Per-AP | SSH connections |
| 3 | `RadioService` | Per-AP | Monitor interface creation/deletion |
| 4 | `AirodumpService` | Per-AP | Local `airodump-ng` subprocess + CSV files |
| 5 | `WatchdogService` | Per-AP | Watchdog thread per session |
| 6 | `AirservService` | Per-AP | Remote `airserv-ng` process via SSH |
| 7 | `AireplayService` | Per-AP | Remote `aireplay-ng` processes via SSH |
| 8 | `IWInfoService` | **Shared** | None (short-lived SSH commands) |
| 9 | `EventLogService` | **Shared** | None (in-memory lists) |
| 10 | `ExclusionEngine` | **Shared** | None (stateless filtering) |
| 11 | `AttackRegistry` | **Shared** | None (in-memory registry) |
| 12 | `NetworkChangeTracker` | **Shared** | None (DB operations) |
| 13 | `MultiAPScheduler` | **Shared** | Scheduler thread |

---

## 2. Service 1: `SessionManager`

### Responsibilities

- Create and manage `APSession` objects
- Provide session lookup by `ap_id`
- Coordinate cleanup across all per-AP services
- Track session state machine transitions
- Maintain orphaned session list

### Public API

```python
class SessionManager:
    def prepare(self, ap_id: int, frequency: str) -> APSession
    def get_session(self, ap_id: int) -> APSession | None
    def get_orphaned_sessions(self) -> list[APSession]
    def transition_state(self, ap_id: int, new_state: SessionStatus) -> bool
    def cleanup(self, ap_id: int) -> bool
    def cleanup_all(self)
    def abandon_orphaned(self, ap_id: int) -> bool
```

### Dependencies

- `SSHService` (for creating SSH connections)
- `RadioService` (for monitor interface)
- `AirodumpService` (for local airodump-ng)
- `WatchdogService` (for CSV parsing thread)
- `AirservService` (for remote airserv-ng)
- `AireplayService` (for remote attacks)

### Owned Resources

- `sessions: dict[int, APSession]` — active sessions
- `orphaned_sessions: dict[int, APSession]` — sessions with active attacks but stopped scanning
- Each `APSession` object (identity fields only — resources owned by individual services)

### Lifecycle

```
Created → prepare(ap_id, freq) → Active
Active → cleanup(ap_id) → Destroyed
Active → cleanup(ap_id) with active attacks → Orphaned
Orphaned → abandon_orphaned(ap_id) → Destroyed
Created → cleanup_all() → Destroyed (all)
```

---

## 3. Service 2: `SSHService`

### Responsibilities

- Establish SSH connections to remote APs
- Cache connections per session
- Execute commands on remote APs
- Close/disconnect connections on cleanup

### Public API

```python
class SSHService:
    def connect(self, ap_id: int) -> SSHManager | None
    def get_connection(self, ap_id: int) -> SSHManager | None
    def disconnect(self, ap_id: int) -> bool
    def disconnect_all(self)
    def execute(self, ap_id: int, command: str, **kwargs) -> tuple[str, str, int]
```

### Dependencies

- `SSHManager` (from `ssh_manager.py` — no changes needed)
- `DBManager` (for fetching AP credentials)

### Owned Resources

- `connections: dict[int, SSHManager]` — one per AP

### Lifecycle

```
connect(ap_id) → SSHManager created, authenticated
    │
    ├── execute(ap_id, "command") → used by AirservService, AireplayService, RadioService
    │
    ├── get_connection(ap_id) → returned to callers
    │
    └── disconnect(ap_id) → SSHManager closed, removed from dict
```

### Process Ownership

**Owns:** SSH connection process (paramiko client)
**Does NOT own:** remote processes launched via SSH (those are owned by the service that launched them)

---

## 4. Service 3: `RadioService`

### Responsibilities

- Detect available wireless radios on remote AP (2.4GHz, 5GHz)
- Create monitor mode interfaces on remote AP
- Delete monitor interfaces and restore original radio state
- Track monitor interface per session

### Public API

```python
class RadioService:
    def get_ap_radios(self, ap_id: int) -> dict[str, str]
    def create_monitor_interface(self, ap_id: int, radio_interface: str) -> str | None
    def remove_monitor_interface(self, ap_id: int) -> bool
```

### Dependencies

- `SSHService` (for executing commands on remote AP)

### Owned Resources

- `monitor_interfaces: dict[int, str]` — monitor interface name per AP
- `original_radios: dict[int, str]` — original radio name per AP (for restoration)

### Lifecycle

```
SessionManager.prepare() calls RadioService:
    │
    ├── get_ap_radios(ap_id) → used by UI to populate frequency combobox
    │
    ├── create_monitor_interface(ap_id, radio_iface) → creates wlan0mon on remote AP
    │       stores: monitor_interfaces[ap_id] = "wlan0mon"
    │       stores: original_radios[ap_id] = "wlan0"
    │
    └── SessionManager.cleanup() calls:
            remove_monitor_interface(ap_id) → deletes wlan0mon, restores original
```

### Process Ownership

**Owns:** Monitor interface lifecycle (iw dev add/del commands via SSH)
**Does NOT own:** SSH connection

---

## 5. Service 4: `AirodumpService` (Per-Session)

### Responsibilities

- Start a **per-session** local `airodump-ng` subprocess on Kali
- Generate and track unique CSV file prefix per session
- Terminate the subprocess on cleanup
- Restart the subprocess on crash (same CSV prefix — Requirement 8)
- Track CSV file history (rotation tracking)
- Clean up temporary CSV files on session end

### Public API

```python
class AirodumpService:
    def start(self, ap_id: int, remote_ip: str, port: int) -> bool
    def stop(self, ap_id: int) -> bool
    def restart(self, ap_id: int) -> bool
    def get_csv_file(self, ap_id: int) -> str | None
    def get_process_info(self, ap_id: int) -> dict | None
    def is_running(self, ap_id: int) -> bool
    def cleanup_csv_files(self, ap_id: int) -> bool
```

### Dependencies

- `SessionManager` (for accessing `APSession`)
- `subprocess` module

### Owned Resources

- For each AP:
  - `subprocess.Popen` — the airodump-ng process
  - `current_csv_file: str` — path to active CSV file
  - `csv_history: list[CsvFileInfo]` — history of CSV files
  - `csv_prefix: str` — the base prefix (survives restarts)

### CSV File Naming

```
/tmp/airodump_ap_{ap_id}_{frequency_safe}
```

Where `frequency_safe` = `frequency.replace(".", "")` (e.g., `"2.4GHz"` → `"24GHz"`)

### Lifecycle

```
start(ap_id, ip, port):
    │
    ├── Generate CSV prefix: /tmp/airodump_ap_{ap_id}_{freq_safe}
    ├── subprocess.Popen(["airodump-ng", "-w", prefix, f"{ip}:{port}"])
    ├── Store in APSession.airodump_process
    ├── Store in APSession.current_csv_file = prefix + "-01.csv"
    └── Append to APSession.csv_history
    │
stop(ap_id):
    ├── process.terminate()
    ├── Wait 2s, if still alive: process.kill()
    ├── Clear APSession.airodump_process
    └── Optionally: cleanup_csv_files(ap_id)
    │
restart(ap_id):
    ├── Read csv_prefix from APSession.current_csv_file
    ├── Extract remote_ip:port from APSession.airserv_process
    ├── subprocess.Popen with SAME prefix
    ├── Update APSession.airodump_process
    ├── Update APSession.current_csv_file (may rotate to -02)
    └── Append to APSession.csv_history
    │
Session ends:
    └── cleanup_csv_files(ap_id) → rm /tmp/airodump_ap_{ap_id}_*
```

### Process Ownership

**Owns:** Local `airodump-ng` subprocess (one per session)
**Does NOT own:** Watchdog thread (owned by WatchdogService), remote processes

### Restart Responsibility

`AirodumpService.restart()` is called by `WatchdogService` when it detects the process has died. The restart uses the **same CSV prefix** to ensure file path survival (Requirement 8).

---

## 6. Service 5: `WatchdogService` (Per-Session)

### Responsibilities

- Start a **per-session** watchdog thread that monitors airodump-ng health
- Periodically poll the airodump-ng process status
- Read new CSV data from the current CSV file
- Parse CSV data using `_parse_airodump_csv_data` logic
- Call per-session callback with parsed data (→ UI update)
- Detect airodump-ng crashes and trigger restart via `AirodumpService.restart()`
- Track `last_read_position` for CSV resume across restarts
- Track `consecutive_errors` for parse failure detection
- Stop watchdog thread on session cleanup

### Public API

```python
class WatchdogService:
    def start(self, ap_id: int, callback: callable) -> bool
    def stop(self, ap_id: int) -> bool
    def is_running(self, ap_id: int) -> bool
    def get_last_read_position(self, ap_id: int) -> int
    def get_consecutive_errors(self, ap_id: int) -> int
```

### Dependencies

- `SessionManager` (for accessing `APSession`)
- `AirodumpService` (for `get_csv_file()`, `restart()`, `is_running()`)
- `EventLogService` (for logging events)
- `threading` module
- `time` module

### Owned Resources

- For each AP:
  - `watchdog_thread: threading.Thread` — the monitoring thread
  - `_running: bool` — flag to control thread loop
  - `last_read_position: int` — byte offset in CSV file
  - `consecutive_errors: int` — count of parse failures
  - `parse_interval: float` — seconds between polls (default: 2.0)
  - `last_parse_at: datetime` — timestamp of last successful parse

### Watchdog Thread Internals

```
watchdog_thread(ap_id):
    while _running[ap_id]:
        # 1. Check airodump-ng process health
        process = AirodumpService.get_process_info(ap_id)
        if process is None or process.poll() is not None:
            log("Airodump-ng process died, restarting...")
            AirodumpService.restart(ap_id)
            reset_last_read_position(ap_id)  # New process, new file
            continue
        
        # 2. Read new CSV data
        csv_file = AirodumpService.get_csv_file(ap_id)
        if csv_file and os.path.exists(csv_file):
            current_size = os.path.getsize(csv_file)
            if current_size < last_read_position:
                # CSV rotation detected
                log("CSV rotation detected")
                handle_csv_rotation(ap_id)
                continue
            
            with open(csv_file, 'r') as f:
                f.seek(last_read_position)
                new_data = f.read()
                last_read_position = f.tell()
                
                if new_data:
                    try:
                        parsed = parse_airodump_csv(new_data)
                        if parsed:
                            consecutive_errors = 0
                            callback("LiveUpdate", parsed)
                    except Exception as e:
                        consecutive_errors += 1
                        if consecutive_errors > 10:
                            log("Too many parse errors")
        
        # 3. CSV rotation detection (Method B)
        check_csv_rotation(ap_id)
        
        time.sleep(parse_interval)
```

### Lifecycle

```
start(ap_id, callback):
    │
    ├── Create threading.Thread(target=_run, args=(ap_id, callback))
    ├── Set daemon=True
    ├── thread.start()
    ├── Store in APSession.airodump_watchdog
    └── Set _running[ap_id] = True
    │
stop(ap_id):
    ├── Set _running[ap_id] = False
    ├── thread.join(timeout=5)  # Wait up to 5s for graceful stop
    ├── If still alive: thread cannot be killed (daemon=True ensures exit)
    └── Clear APSession.airodump_watchdog
    │
Session ends:
    └── stop(ap_id) called by SessionManager.cleanup()
```

### Process Ownership

**Owns:** Watchdog thread (one per session)
**Does NOT own:** Airodump-ng process, CSV files, callbacks

### Restart Responsibility

`WatchdogService` **detects** crashes and **requests** restart from `AirodumpService`. Watchdog does NOT restart itself — it calls `AirodumpService.restart()` and then resumes monitoring.

### CSV Rotation Detection

Three methods (see `ap_session_design.md` Section 5):
- **Method A:** File size comparison (size < last_read_position → rotation)
- **Method B:** Periodic scan of `/tmp` for higher-numbered CSV files
- **Method C:** Process monitoring (new PID → potential new file)

After rotation, `last_read_position` is reset to 0 and the new file path is obtained from `AirodumpService`.

---

## 7. Service 6: `AirservService` (Per-Session)

### Responsibilities

- Start `airserv-ng` on remote AP via SSH
- Track remote process PID and parameters
- Stop `airserv-ng` on remote AP via SSH (kill PID)

### Public API

```python
class AirservService:
    def start(self, ap_id: int, channel: int, port: int) -> bool
    def stop(self, ap_id: int) -> bool
    def get_process_info(self, ap_id: int) -> RemoteProcessInfo | None
    def is_running(self, ap_id: int) -> bool
```

### Dependencies

- `SSHService` (for executing commands on remote AP)
- `RadioService` (monitor interface must exist before airserv starts)
- `SessionManager` (for accessing `APSession`)

### Owned Resources

- For each AP (stored in `APSession.airserv_process`):
  - `pid: int` — remote PID
  - `port: int` — port number
  - `channel: int` — channel number
  - `started_at: datetime`

### Lifecycle

```
start(ap_id, channel, port):
    │
    ├── Get monitor interface from APSession (created by RadioService)
    ├── SSH: "iw dev {monitor_iface} set channel {channel}"
    ├── SSH: "nohup airserv-ng -p {port} -c {channel} -d {monitor_iface} > /dev/null 2>&1 & echo $!"
    ├── Parse PID from stdout
    ├── Store in APSession.airserv_process
    └── Return True/False
    │
stop(ap_id):
    ├── Get PID from APSession.airserv_process
    ├── SSH: "kill {pid}"
    ├── Clear APSession.airserv_process
    └── Return True/False
```

### Process Ownership

**Owns:** Remote `airserv-ng` process (via SSH)
**Does NOT own:** SSH connection, monitor interface

---

## 8. Service 7: `AireplayService` (Per-Session)

### Responsibilities

- Start `aireplay-ng` deauth attacks on remote AP via SSH
- Track multiple attack processes per session (keyed by `bssid:client_mac`)
- Stop specific attacks or all attacks for an AP
- Attacks are **independent** of airodump-ng — they survive restarts (Requirement 6)
- Attacks are stopped **only by explicit user action** (Requirement 7)

### Public API

```python
class AireplayService:
    def start_attack(self, ap_id: int, bssid: str, client_mac: str, 
                     packets: int, callback: callable) -> bool
    def stop_attack(self, ap_id: int, bssid: str, client_mac: str) -> bool
    def stop_all(self, ap_id: int) -> int
    def get_attack_info(self, ap_id: int, bssid: str, 
                        client_mac: str) -> RemoteAttackInfo | None
    def get_all_attacks(self, ap_id: int) -> dict[str, RemoteAttackInfo]
    def is_any_attack_active(self, ap_id: int) -> bool
```

### Dependencies

- `SSHService` (for executing commands on remote AP)
- `SessionManager` (for accessing `APSession`)

### Owned Resources

- For each AP (stored in `APSession.aireplay_processes`):
  - `dict[str, RemoteAttackInfo]` keyed by `f"{bssid}:{client_mac}"`
  - Each entry: `{pid, bssid, client_mac, packets, status, started_at, last_output, callback}`

### Lifecycle

```
start_attack(ap_id, bssid, client_mac, packets, callback):
    │
    ├── Get monitor interface from APSession
    ├── SSH: "nohup aireplay-ng -0 {packets} -a {bssid} -c {client_mac} {mon_iface} > /dev/null 2>&1 & echo $!"
    ├── Parse PID from stdout
    ├── Store in APSession.aireplay_processes[key] = RemoteAttackInfo
    ├── Log event: "Attack started: {bssid} → {client_mac}"
    └── Return True/False
    │
stop_attack(ap_id, bssid, client_mac):
    ├── Look up key in APSession.aireplay_processes
    ├── SSH: "kill {pid}"
    ├── Set status = "stopped"
    ├── Remove from APSession.aireplay_processes
    └── Return True/False
    │
stop_all(ap_id):
    ├── Iterate all entries in APSession.aireplay_processes
    ├── SSH: "kill {pid}" for each
    ├── Clear APSession.aireplay_processes
    └── Return count of stopped attacks
    │
Session enters orphaned state:
    ├── Aireplay processes CONTINUE (remote, via nohup)
    ├── Monitor interface PRESERVED (not deleted)
    ├── SSH connection PRESERVED (not disconnected)
    └── User can later stop attacks via stop_attack()
```

### Attack Independence Matrix

```
Event                          │ Attacks Continue?
───────────────────────────────┼───────────────────
Airodump-ng crash              │ ✅ YES (remote process)
Airodump-ng restart            │ ✅ YES (remote process)
Watchdog restart               │ ✅ YES (remote process)
CSV rotation                   │ ✅ YES (remote process)
Session cleanup (scan only)    │ ✅ YES (becomes orphaned)
User clicks "Stop Attacks"     │ ❌ NO (explicit action)
User clicks "Stop Everything"  │ ❌ NO (explicit action)
App close (user confirms stop) │ ❌ NO (explicit action)
App close (user defers)        │ ✅ YES (becomes orphaned)
SSH disconnect                 │ ⚠️ YES but orphaned (cannot manage)
Monitor interface deleted      │ ❌ NO (aireplay loses its NIC)
```

### Process Ownership

**Owns:** Remote `aireplay-ng` processes (one or more per session)
**Does NOT own:** SSH connection, monitor interface, airodump-ng process

---

## 9. Service 8: `IWInfoService` (Shared)

### Responsibilities

- Execute iwinfo scans on remote APs (short-lived SSH commands)
- Parse raw iwinfo output
- Store/archive results in database
- Export results to CSV

### Public API

```python
class IWInfoService:
    def start_scan(self, ap_id: int, frequency: str, 
                   radio_interface: str, callback: callable) -> bool
    def get_results_for_display(self, ap_id: int, frequency: str) -> list[tuple]
    def get_archive_for_display(self, ap_id: int, frequency: str) -> list[tuple]
    def export_to_csv(self, ap_id: int, frequency: str, filename: str) -> bool
```

### Dependencies

- `SSHService` (for executing commands)
- `DBManager` (for storing/retrieving results)

### Owned Resources

- None (short-lived operations, no persistent processes)

### Lifecycle

Short-lived per-call. No session binding.

---

## 10. Service 9: `EventLogService` (Shared)

### Responsibilities

- Maintain per-AP event logs in memory
- Support retrieval, filtering, and clearing
- Each log entry: timestamp, event_type, message, optional data

### Public API

```python
class EventLogService:
    def log(self, ap_id: int, event_type: str, message: str, data: dict | None = None)
    def get_logs(self, ap_id: int) -> list[EventLogEntry]
    def get_logs_since(self, ap_id: int, timestamp: datetime) -> list[EventLogEntry]
    def clear_logs(self, ap_id: int)
    def clear_all(self)
```

### Dependencies

- None (standalone)

### Owned Resources

- `per_ap_logs: dict[int, list[EventLogEntry]]` — in-memory

### Lifecycle

Created once at application start. Cleared on `clear_all()`.

---

## 11. Service 10: `ExclusionEngine` (Shared)

### Responsibilities

- Filter networks and clients based on configurable rules
- Default rule: exclude networks where ESSID contains "Fahd"
- Pluggable rule system (add/remove rules at runtime)

### Public API

```python
class ExclusionEngine:
    def add_rule(self, rule: callable) -> str  # Returns rule ID
    def remove_rule(self, rule_id: str) -> bool
    def filter_networks(self, networks: dict) -> dict
    def filter_clients(self, topic_registry: list, clients: list) -> list
    def get_rules(self) -> list[dict]
```

### Dependencies

- None (stateless filtering)

### Owned Resources

- `exclusion_rules: list[dict]` — in-memory rule definitions

### Lifecycle

Created once at application start.

---

## 12. Service 11: `AttackRegistry` (Shared)

### Responsibilities

- Register and track active attacks across all sessions
- Provide centralized status queries
- Enforce attack lifecycle rules (only explicit user action stops attacks)
- Persist attack state for orphaned session recovery

### Public API

```python
class AttackRegistry:
    def register(self, ap_id: int, bssid: str, client_mac: str, 
                 callback: callable) -> str  # Returns attack_id
    def unregister(self, attack_id: str) -> bool
    def get_attack(self, ap_id: int, bssid: str, 
                   client_mac: str) -> AttackRecord | None
    def get_attacks_for_ap(self, ap_id: int) -> list[AttackRecord]
    def get_all_attacks(self) -> list[AttackRecord]
    def stop_all_for_ap(self, ap_id: int) -> int
    def stop_all(self) -> int
```

### Dependencies

- `AireplayService` (for actually stopping remote processes)

### Owned Resources

- `active_attacks: dict[str, AttackRecord]` — in-memory

### Lifecycle

Created once at application start. Entries added on `register()`, removed on `unregister()` or `stop_all_for_ap()`.

---

## 13. Service 12: `NetworkChangeTracker` (Shared)

### Responsibilities

- Track network and client appearance/disappearance over time
- Store changes in database for archiving
- Provide archive data for UI display

### Public API

```python
class NetworkChangeTracker:
    def update(self, ap_id: int, parsed_data: dict) -> ChangeReport
    def get_archive(self, ap_id: int, frequency: str) -> list[tuple]
```

### Dependencies

- `DBManager`

### Owned Resources

- `previous_networks: dict[int, set]` — per-AP set of known (bssid, ssid) tuples

### Lifecycle

Created once at application start.

---

## 14. Service 13: `MultiAPScheduler` (Shared)

### Responsibilities

- Schedule per-AP periodic operations (iwinfo scans, status checks)
- Run operations concurrently across multiple APs
- Support pause/resume per AP

### Public API

```python
class MultiAPScheduler:
    def schedule(self, ap_id: int, interval_sec: int, callback: callable)
    def unschedule(self, ap_id: int)
    def run_now(self, ap_id: int)
    def pause(self, ap_id: int)
    def resume(self, ap_id: int)
    def is_scheduled(self, ap_id: int) -> bool
    def start()
    def stop()
```

### Dependencies

- `EventLogService` (for logging schedule events)
- `threading`, `time` modules

### Owned Resources

- `schedules: dict[int, APSchedule]` — per-AP schedule definitions
- `_scheduler_thread: threading.Thread` — main scheduler loop

### Lifecycle

```
start() → begins scheduling loop
stop() → terminates scheduler thread
```

---

## 15. Process Ownership Summary

```
Process                    │ Owned By              │ Location     │ Survives Restart?
───────────────────────────┼───────────────────────┼──────────────┼──────────────────
SSH connection             │ SSHService            │ Local        │ No (new connect)
Monitor interface          │ RadioService          │ Remote AP    │ No (recreated)
Airserv-ng (remote)        │ AirservService        │ Remote AP    │ No (restarted)
Airodump-ng (local)        │ AirodumpService       │ Local Kali   │ Yes (req 8)
Watchdog thread            │ WatchdogService       │ Local Kali   │ Yes (restarted)
Aireplay-ng (remote)       │ AireplayService       │ Remote AP    │ Yes (req 6, 7)
CSV files                  │ AirodumpService       │ Local Kali   │ Yes (req 8)
Event logs                 │ EventLogService       │ Memory       │ Yes (app lifetime)
Attack records             │ AttackRegistry        │ Memory       │ Yes (app lifetime)
```

## 16. Restart Responsibility Matrix

```
Failure                     │ Detected By          │ Restart Triggered By       │ Recovery Action
────────────────────────────┼──────────────────────┼────────────────────────────┼─────────────────────────
Airodump-ng crash           │ WatchdogService      │ WatchdogService            │ AirodumpService.restart()
Airodump-ng max retries     │ WatchdogService      │ WatchdogService            │ Set status = ERROR
CSV rotation                │ WatchdogService      │ N/A (auto-detect)          │ Update CSV file ref
Aireplay-ng crash (single)  │ (not detected)       │ N/A (remote, no watchdog)  │ Log error, continue
Aireplay-ng crash (all)     │ (not detected)       │ N/A (remote, no watchdog)  │ Log error, update status
Airserv-ng crash            │ (not detected)       │ N/A (remote, no watchdog)  │ ERROR (needs user action)
SSH connection lost         │ SSHService           │ SessionManager             │ ERROR (cannot recover)
Watchdog thread crash       │ (not detected)       │ N/A (thread died)          │ Log warning, session continues without updates
```

## 17. Cleanup Responsibility Matrix

```
Cleanup Action              │ Responsible Service  │ Execution Order
────────────────────────────┼──────────────────────┼─────────────────
Stop watchdog thread        │ WatchdogService      │ 1
Terminate airodump-ng       │ AirodumpService      │ 2
Clean up CSV files          │ AirodumpService      │ 3 (optional)
Stop airserv-ng (remote)    │ AirservService       │ 4
Stop aireplay attacks       │ AireplayService      │ 5 (only if user requested)
Remove monitor interface    │ RadioService         │ 6
Restore original radio      │ RadioService         │ 7
Disconnect SSH              │ SSHService           │ 8
Destroy APSession           │ SessionManager       │ 9
Log cleanup complete        │ EventLogService      │ 10
```

## 18. Service Dependency Graph

```
APManagerFacade
  │
  ├── SessionManager
  │     ├── SSHService
  │     │     └── SSHManager (external)
  │     ├── RadioService
  │     │     └── SSHService
  │     ├── AirodumpService
  │     │     └── subprocess (external)
  │     ├── WatchdogService
  │     │     ├── AirodumpService
  │     │     ├── EventLogService
  │     │     └── threading (external)
  │     ├── AirservService
  │     │     ├── SSHService
  │     │     └── RadioService
  │     └── AireplayService
  │           └── SSHService
  │
  ├── IWInfoService
  │     ├── SSHService
  │     └── DBManager (external)
  │
  ├── EventLogService (standalone)
  ├── ExclusionEngine (standalone)
  ├── AttackRegistry
  │     └── AireplayService
  ├── NetworkChangeTracker
  │     └── DBManager (external)
  └── MultiAPScheduler
        └── EventLogService
```

## 19. Comparison: V1 vs V2

| Aspect | V1 (Rejected) | V2 (Accepted) |
|---|---|---|
| Airodump management | `AirodumpEngine` (singleton, shared) | `AirodumpService` (per-session) |
| Process monitoring | None | `WatchdogService` (per-session) |
| CSV tracking | Single file, shared | Per-session file with history |
| Restart handling | Not designed | Watchdog detects, AirodumpService restarts |
| Attack independence | Not addressed | 5 explicit persistence rules |
| Orphaned sessions | Not addressed | Full orphan lifecycle |
| Cleanup by state | Not addressed | 7 states with specific cleanup procedures |
| Number of services | 12 (incl. AirodumpEngine) | 13 (incl. WatchdogService, excl. AirodumpEngine) |

## 20. Migration Path (Revised)

| Step | Service | Files | Dependencies | New/Extracted |
|---|---|---|---|---|
| 1 | `EventLogService` | `event_log_service.py` | None | **NEW** |
| 2 | `ExclusionEngine` | `exclusion_engine.py` | None | **NEW** (from UI) |
| 3 | `AttackRegistry` | `attack_registry.py` | None | **NEW** |
| 4 | `SSHService` | `ssh_service.py` | DBManager | Extracted from `ap_manager` |
| 5 | `SessionManager` | `session_manager.py` | SSHService | **NEW** (replaces flat dicts) |
| 6 | `NetworkChangeTracker` | `network_change_tracker.py` | DBManager | **NEW** (extracted archive logic) |
| 7 | `RadioService` | `radio_service.py` | SSHService, SessionManager | Extracted from `ap_manager` |
| 8 | `IWInfoService` | `iwinfo_service.py` | SSHService, DBManager | Extracted from `ap_manager` |
| 9 | `AirodumpService` | `airodump_service.py` | SessionManager | **NEW** (per-session, replaces shared Engine) |
| 10 | `WatchdogService` | `watchdog_service.py` | AirodumpService, EventLogService | **NEW** |
| 11 | `AirservService` | `airserv_service.py` | SSHService, RadioService | Extracted from `ap_manager` |
| 12 | `AireplayService` | `aireplay_service.py` | SSHService, SessionManager | Extracted from `ap_manager` |
| 13 | `MultiAPScheduler` | `multi_ap_scheduler.py` | EventLogService | **NEW** (from periodic scan) |
| 14 | `APManagerFacade` | `ap_manager_facade.py` | ALL services | **NEW** (compatibility layer) |
| 15 | Update `main_app.py` | — | Facade | Change import + constructor |