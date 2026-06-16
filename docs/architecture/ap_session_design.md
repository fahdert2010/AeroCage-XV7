# APSession-Centric Architecture Design

## Based on AR-2026-002

---

## 1. Class Diagram

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              APSession                                      │
│                          (Fully Isolated)                                   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                        Identity                                     │   │
│  ├─────────────────────────────────────────────────────────────────────┤   │
│  │  ap_id: int                     ← Unique Access Point ID            │   │
│  │  frequency: str                 ← "2.4GHz" or "5GHz"               │   │
│  │  status: SessionStatus          ← idle | scanning | attacking |     │   │
│  │                                     mixed | error | crashed         │   │
│  │  restart_counter: int           ← Number of airodump-ng restarts    │   │
│  │  created_at: datetime           ← Session creation timestamp        │   │
│  │  last_activity: datetime        ← Last meaningful event             │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                    Remote Resources (via SSH)                        │   │
│  ├─────────────────────────────────────────────────────────────────────┤   │
│  │  ssh_session: SSHManager        ← Authenticated SSH connection      │   │
│  │  monitor_interface: str | None  ← e.g., "wlan0mon"                 │   │
│  │  original_radio: str | None     ← e.g., "radio0" (to restore)      │   │
│  │  airserv_process: RemoteProcessInfo | None                         │   │
│  │      ├── pid: int               ← Remote PID                       │   │
│  │      ├── port: int              ← e.g., 666                        │   │
│  │      ├── channel: int           ← e.g., 6                          │   │
│  │      └── started_at: datetime   ← When airserv was started         │   │
│  │                                                                     │   │
│  │  aireplay_processes: dict[str, RemoteAttackInfo]                    │   │
│  │      └── key: f"{bssid}:{client_mac}"                              │   │
│  │          ├── bssid: str         ← Target AP BSSID                  │   │
│  │          ├── client_mac: str    ← Target client MAC                 │   │
│  │          ├── pid: int           ← Remote PID of aireplay-ng        │   │
│  │          ├── packets: int       ← Deauth packet count (0=∞)        │   │
│  │          ├── status: AttackStatus ← active | completed | failed    │   │
│  │          ├── started_at: datetime                                   │   │
│  │          ├── last_output: str   ← Last line of stdout/stderr       │   │
│  │          └── callback: callable ← For status updates to UI         │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                    Local Resources (on Kali)                        │   │
│  ├─────────────────────────────────────────────────────────────────────┤   │
│  │  airodump_process: subprocess.Popen | None                         │   │
│  │      ├── pid: int               ← Local PID                        │   │
│  │      ├── command: str           ← The full command string          │   │
│  │      └── started_at: datetime   ← When process was started         │   │
│  │                                                                     │   │
│  │  current_csv_file: str | None   ← Path to active CSV file          │   │
│  │      └── e.g., /tmp/airodump_ap_1_24GHz-01.csv                    │   │
│  │                                                                     │   │
│  │  csv_history: list[CsvFileInfo] ← History of CSV files used        │   │
│  │      └── Each entry:                                               │   │
│  │          ├── filepath: str                                          │   │
│  │          ├── started_at: datetime                                   │   │
│  │          ├── ended_at: datetime | None                              │   │
│  │          └── bytes_read: int     ← How much was parsed             │   │
│  │                                                                     │   │
│  │  watchdog: WatchdogInfo | None                                     │   │
│  │      ├── thread: threading.Thread                                  │   │
│  │      ├── last_read_position: int ← Byte offset in CSV file        │   │
│  │      ├── parse_interval: float   ← Seconds between polls (2.0)    │   │
│  │      ├── last_parse_at: datetime │ ← Last successful parse         │   │
│  │      └── consecutive_errors: int← Track parse failures            │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                      State & Logging                                │   │
│  ├─────────────────────────────────────────────────────────────────────┤   │
│  │  target_registry: set[tuple[str, str]]                              │   │
│  │      └── {(bssid, client_mac), ...}  ← All discovered targets      │   │
│  │                                                                     │   │
│  │  event_log: list[EventLogEntry]  ← Ordered by timestamp            │   │
│  │      └── Each entry:                                               │   │
│  │          ├── timestamp: datetime                                    │   │
│  │          ├── event_type: str    ← "info" | "warning" | "error"     │   │
│  │          │                           | "attack" | "restart"        │   │
│  │          ├── message: str                                           │   │
│  │          └── data: dict | None  ← Optional structured data         │   │
│  │                                                                     │   │
│  │  errors: list[SessionError]     ← Non-fatal errors for diagnostics │   │
│  │      └── Each entry:                                               │   │
│  │          ├── timestamp: datetime                                    │   │
│  │          ├── source: str        ← "SSH" | "airserv" | "airodump"   │   │
│  │          │                           | "aireplay" | "watchdog"     │   │
│  │          └── message: str                                           │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────────┘


┌─────────────────────────────────────────────────────────────────────────────┐
│                          Supporting Types                                    │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  SessionStatus = Enum("idle", "scanning", "attacking", "mixed",            │
│                       "error", "crashed", "cleaning_up")                   │
│                                                                             │
│  AttackStatus = Enum("active", "completed", "failed", "stopped")           │
│                                                                             │
│  RemoteProcessInfo = {                                                      │
│      pid: int,                                                              │
│      port: int,                                                             │
│      channel: int,                                                          │
│      started_at: datetime                                                   │
│  }                                                                          │
│                                                                             │
│  RemoteAttackInfo = {                                                       │
│      bssid: str,                                                            │
│      client_mac: str,                                                       │
│      pid: int,                                                              │
│      packets: int,                                                          │
│      status: AttackStatus,                                                  │
│      started_at: datetime,                                                  │
│      last_output: str,                                                      │
│      callback: callable                                                     │
│  }                                                                          │
│                                                                             │
│  CsvFileInfo = {                                                            │
│      filepath: str,                                                         │
│      started_at: datetime,                                                  │
│      ended_at: datetime | None,                                             │
│      bytes_read: int                                                        │
│  }                                                                          │
│                                                                             │
│  WatchdogInfo = {                                                           │
│      thread: threading.Thread,                                              │
│      last_read_position: int,                                               │
│      parse_interval: float,                                                 │
│      last_parse_at: datetime,                                               │
│      consecutive_errors: int                                                │
│  }                                                                          │
│                                                                             │
│  EventLogEntry = {                                                          │
│      timestamp: datetime,                                                   │
│      event_type: str,                                                       │
│      message: str,                                                          │
│      data: dict | None                                                      │
│  }                                                                          │
│                                                                             │
│  SessionError = {                                                           │
│      timestamp: datetime,                                                   │
│      source: str,                                                           │
│      message: str                                                           │
│  }                                                                          │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Lifecycle Diagram

```
                    ┌──────────────────────────────────────┐
                    │            SessionManager             │
                    │         (Orchestrator)                │
                    └──────────────────────────────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │   prepare(ap_id, freq)   │
                    │                         │
                    │  Creates APSession       │
                    │  Connects SSH            │
                    │  Detects radio           │
                    └────────────┬────────────┘
                                 │
                    ┌────────────▼────────────┐
                    │   Session is born        │
                    │   status = "idle"        │
                    │   restart_counter = 0    │
                    └────────────┬────────────┘
                                 │
           ┌─────────────────────┼─────────────────────┐
           │                     │                     │
           ▼                     ▼                     ▼
   ┌───────────────┐   ┌───────────────────┐   ┌───────────────┐
   │ Tab 3: Scan   │   │ Tab 4: Attack     │   │ Tab 2: iwinfo │
   │               │   │                   │   │ (short-lived) │
   │ start_airserv │   │ start_airserv     │   │               │
   │   + airodump  │   │   + airodump      │   │ SSH → scan    │
   │               │   │   + aireplay      │   │   → done      │
   └───────┬───────┘   └────────┬──────────┘   └───────┬───────┘
           │                    │                       │
           ▼                    ▼                       ▼
   ┌───────────────┐   ┌───────────────────┐   ┌───────────────┐
   │ status:       │   │ status:           │   │ SSH disconnect│
   │ "scanning"    │   │ "attacking"       │   │ Session ends  │
   │               │   │  or "mixed"       │   │               │
   │ watchdog runs │   │ watchdog runs     │   │               │
   │ CSV parsing   │   │ CSV parsing       │   │               │
   │               │   │ aireplay running  │   │               │
   └───────┬───────┘   └────────┬──────────┘   └───────────────┘
           │                    │
           │     ┌──────────────┘
           │     │
           ▼     ▼
   ┌─────────────────────┐
   │  User stops session  │
   │                      │
   │  stop_watchdog()     │
   │  stop_airodump()     │
   │  stop_airserv()      │
   │  remove_monitor()    │
   │  SSH disconnect()    │
   └──────────┬──────────┘
              │
   ┌──────────▼──────────┐
   │  cleanup(ap_id)      │
   │                      │
   │  Destroy APSession   │
   │  Remove from registry│
   │  status → "cleaning" │
   │  then deleted        │
   └──────────────────────┘

IMPORTANT: If attacks are still running when session stops:
  - watchdog stops
  - airodump stops
  - SSH disconnects
  - aireplay processes on remote AP become ORPHANED
  → This is INTENTIONAL (requirement 7: attacks continue until explicit user action)
  → The user must explicitly stop attacks BEFORE closing the session
  → OR: session_manager must track orphaned processes for later cleanup
```

---

## 3. State Machine

```
                   ┌───────────────────────────────────────────────────┐
                   │                 APSession FSM                     │
                   └───────────────────────────────────────────────────┘


                         ┌──────┐
                         │ IDLE │
                         └──┬───┘
                            │
                 ┌──────────┴──────────┐
                 │                     │
          prepare()              prepare()
          (Tab 3)                (Tab 4)
                 │                     │
                 ▼                     ▼
          ┌──────────┐          ┌──────────────┐
          │ SCANNING │          │  ATTACKING    │
          └────┬─────┘          └──────┬────────┘
               │                       │
               │  start_attack()       │  attack ends
               │  (Tab 4 from          │  (all targets
               │   within scan)        │   completed)
               │                       │
               ▼                       ▼
          ┌──────────┐          ┌──────────────┐
          │  MIXED   │          │  SCANNING     │
          │          │          │  (fallback)   │
          │ scanning │          └──────┬────────┘
          │  +       │                 │
          │ attacking│                 │
          └────┬─────┘                 │
               │                       │
               │  stop_attacks()       │  stop_scan()
               │  (user stops          │  (user stops
               │   attacks only)       │   scan only)
               │                       │
               ▼                       ▼
          ┌──────────┐          ┌──────────────┐
          │ SCANNING │          │     IDLE      │
          │ (attacks │          │  (if no other │
          │  stopped)│          │   features)   │
          └────┬─────┘          └──────────────┘
               │
               │  airodump-ng crash detected
               ▼
          ┌──────────┐
          │ CRASHED  │
          │          │
          │ airodump │
          │ process  │
          │ died     │
          └────┬─────┘
               │
               │  restart_airodump()
               │  (automatic, watchdog)
               ▼
          ┌──────────┐
          │ SCANNING │  ← restart_counter++
          │ (resumed)│     aireplay UNTOUCHED
          └────┬─────┘
               │
               │  Any unrecoverable error
               ▼
          ┌──────────┐
          │  ERROR   │
          │          │
          │ Needs    │
          │ user     │
          │ attention│
          └────┬─────┘
               │
               │  cleanup()
               ▼
          ┌──────────┐
          │  (DELETED)│  ← Session destroyed
          └──────────┘


Transitions Summary:

IDLE        → SCANNING   : prepare() + start_airserv() + start_airodump()
IDLE        → ATTACKING  : prepare() + start_airserv() + start_airodump() + start_aireplay()
SCANNING    → MIXED      : start_attack() called while scanning
SCANNING    → IDLE       : stop_scan_chain()  (no attacks active)
SCANNING    → CRASHED    : watchdog detects airodump-ng process death
ATTACKING   → MIXED      : additional scan started while attacking (Tab 3 re-attach)
ATTACKING   → SCANNING   : all attacks completed or user stopped attacks only
ATTACKING   → IDLE       : stop_full_attack_chain() (user stops everything)
MIXED       → SCANNING   : user stops attacks only (aireplay stops, airodump continues)
MIXED       → ATTACKING  : all scans stopped, only attacks remain
MIXED       → ERROR      : unrecoverable error in either subsystem
CRASHED     → SCANNING   : restart_airodump() successful
CRASHED     → ERROR      : restart_airodump() failed max_retry times
ERROR       → IDLE       : user intervention + manual reset
ANY STATE   → (DELETED)  : cleanup() called (app closing or session abandoned)

Guard Conditions:
- SCANNING → MIXED: REQUIRES at least one active attack in aireplay_processes
- MIXED → SCANNING: REQUIRES aireplay_processes is empty
- CRASHED → SCANNING: REQUIRES restart_counter < max_retries (default: 3)
- CRASHED → ERROR: REQUIRES restart_counter >= max_retries
- ANY → IDLE: REQUIRES no active airodump, no active airserv, no active aireplay
```

---

## 4. Restart Handling Flow

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                     Airodump-ng Restart Flow                                 │
│                                                                             │
│  Trigger: Watchdog detects process.poll() != None                          │
│           (airodump-ng subprocess died unexpectedly)                       │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Step 1: DETECT CRASH                                                │   │
│  │                                                                     │   │
│  │  Watchdog._run():                                                   │   │
│  │    while watchdog._running:                                         │   │
│  │        if airodump_process.poll() is not None:                      │   │
│  │            → LOG: "airodump-ng process died unexpectedly"           │   │
│  │            → session.status = CRASHED                               │   │
│  │            → call restart_airodump()                                │   │
│  │            → break out of parse loop                                │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Step 2: CHECK RETRY COUNT                                           │   │
│  │                                                                     │   │
│  │  if restart_counter >= MAX_RESTART_RETRIES (default: 3):            │   │
│  │      → LOG: "Max restarts reached for AP {ap_id}"                   │   │
│  │      → session.status = ERROR                                       │   │
│  │      → alert user via callback("MAX_RESTARTS", {ap_id})             │   │
│  │      → STOP: do not attempt restart                                 │   │
│  │      → aireplay attacks CONTINUE (remote, unaffected)               │   │
│  │      → return                                                       │   │
│  │                                                                     │   │
│  │  else:                                                              │   │
│  │      → restart_counter += 1                                         │   │
│  │      → LOG: "Restart attempt {restart_counter}/{max_retries}"       │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Step 3: EXTRACT CSV PREFIX                                          │   │
│  │                                                                     │   │
│  │  csv_path = session.current_csv_file                                │   │
│  │  if csv_path is None:                                               │   │
│  │      → LOG: "No CSV file reference - generating new one"            │   │
│  │      → csv_prefix = generate_new_prefix(ap_id, frequency)           │   │
│  │  else:                                                              │   │
│  │      → csv_prefix = csv_path.replace("-01.csv", "")                │   │
│  │      → LOG: "Using existing CSV prefix: {csv_prefix}"               │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Step 4: RESTART AIRODUMP-NG                                         │   │
│  │                                                                     │   │
│  │  remote_ip = extract from airserv_process                           │   │
│  │  port = extract from airserv_process                                │   │
│  │                                                                     │   │
│  │  command = ["airodump-ng", "-w", csv_prefix,                       │   │
│  │              f"{remote_ip}:{port}"]                                 │   │
│  │                                                                     │   │
│  │  try:                                                               │   │
│  │      new_process = subprocess.Popen(command, ...)                   │   │
│  │      session.airodump_process = new_process                         │   │
│  │                                                                     │   │
│  │      if new_process.poll() is not None:  # Immediate failure        │   │
│  │          → LOG: "Restart failed immediately - retrying..."          │   │
│  │          → go back to Step 2 (recursive with counter check)         │   │
│  │      else:                                                          │   │
│  │          → LOG: "Airodump-ng restarted successfully (PID: {pid})"   │   │
│  │          → session.status = SCANNING (or MIXED if attacks active)   │   │
│  │          → Restart watchdog with same callback                      │   │
│  │          → Watchdog resumes from last_read_position                 │   │
│  │          → callback("RESTARTED", {ap_id, new_pid})                  │   │
│  │  except Exception as e:                                             │   │
│  │      → LOG: "Restart failed with exception: {e}"                    │   │
│  │      → go back to Step 2 (recursive with counter check)             │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Step 5: UPDATE CSV HISTORY                                          │   │
│  │                                                                     │   │
│  │  If csv_path changed (new -01, -02, etc.):                         │   │
│  │      → Update session.current_csv_file to new path                  │   │
│  │      → Append to session.csv_history:                               │   │
│  │          {                                                           │   │
│  │              filepath: new_csv_path,                                │   │
│  │              started_at: now,                                       │   │
│  │              ended_at: None,                                        │   │
│  │              bytes_read: 0                                          │   │
│  │          }                                                           │   │
│  │      → Mark previous CSV entry as ended:                            │   │
│  │          {                                                           │   │
│  │              ...previous...,                                         │   │
│  │              ended_at: now                                           │   │
│  │          }                                                           │   │
│  └─────────────────────────────────────────────────────────────────────┘   │


┌─────────────────────────────────────────────────────────────────────────────┐
│                     Restart Decision Matrix                                  │
│                                                                             │
│  Condition                            │ Action                              │
│──────────────────────────────────────┼──────────────────────────────────────│
│  airodump-ng crash, counter < 3     │ → Auto-restart                       │
│  airodump-ng crash, counter >= 3    │ → ERROR state, notify user           │
│  airodump-ng crash, attacks active  │ → Restart, attacks CONTINUE          │
│  airodump-ng crash, no attacks      │ → Restart, normal resume             │
│  watchog consecutive_errors > 10    │ → Warning in event log, continue     │
│  CSV file not found                 │ → Generate new prefix, restart       │
│  airserv-ng crash                   │ → ERROR (airserv cannot auto-restart)│
│  SSH connection lost                │ → ERROR (cannot recover without SSH) │
│  aireplay-ng crash (single attack)  │ → Log error, other attacks continue  │
│  aireplay-ng crash (all attacks)    │ → Log error, status may change       │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 5. CSV Rotation Handling Flow

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    Airodump-ng CSV Rotation                                  │
│                                                                             │
│  Background: airodump-ng automatically rotates CSV files.                 │
│  If prefix is "/tmp/airodump_ap_1_24GHz":                                   │
│      First file:  /tmp/airodump_ap_1_24GHz-01.csv                         │
│      After rotate: /tmp/airodump_ap_1_24GHz-02.csv                        │
│      After rotate: /tmp/airodump_ap_1_24GHz-03.csv                        │
│      (This happens when airodump-ng is restarted or when it exceeds       │
│       internal file size limits, typically 1GB default)                   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Detection Strategy                                                   │   │
│  │                                                                     │   │
│  │  The watchdog uses TWO methods to detect CSV rotation:               │   │
│  │                                                                     │   │
│  │  Method A: File Size Monitoring                                      │   │
│  │  ─────────────────────────────────────                               │   │
│  │  1. Before each read, stat the current CSV file                      │   │
│  │  2. If file size < last_read_position:                               │   │
│  │       → File was rotated (new file is smaller/brand new)             │   │
│  │       → LOG: "CSV rotation detected (file shrunk)"                   │   │
│  │       → Update current_csv_file to next in sequence (-02, -03...)   │   │
│  │       → Reset last_read_position to 0                                │   │
│  │       → Read from beginning of new file                              │   │
│  │                                                                     │   │
│  │  Method B: Detect "-NN.csv" pattern in /tmp                          │   │
│  │  ───────────────────────────────────────────                         │   │
│  │  1. Periodically scan /tmp for files matching the prefix pattern     │   │
│  │  2. If a higher-numbered file exists (e.g., -02 when -01 is active): │   │
│  │       → LOG: "New CSV file detected: -02.csv"                       │   │
│  │       → Switch to new file                                           │   │
│  │       → Reset last_read_position to 0                                │   │
│  │                                                                     │   │
│  │  Method C: Process Monitoring                                        │   │
│  │  ─────────────────────────────                                       │   │
│  │  1. Check airodump_process.poll()                                    │   │
│  │  2. If process died and was restarted:                               │   │
│  │       → New process may create -02.csv                              │   │
│  │       → Update current_csv_file accordingly                          │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Flow Diagram                                                         │   │
│  │                                                                     │   │
│  │  Watchdog Loop:                                                      │   │
│  │  ─────────────                                                       │   │
│  │                                                                     │   │
│  │  1. sleep(parse_interval)                                            │   │
│  │  2. Check airodump_process alive?                                    │   │
│  │     ├── No → Enter restart flow (Section 4)                          │   │
│  │     └── Yes → Continue                                               │   │
│  │  3. Check current_csv_file exists?                                   │   │
│  │     ├── No → LOG warning, wait for file creation                     │   │
│  │     └── Yes → Continue                                               │   │
│  │  4. Stat file size                                                   │   │
│  │     ├── size < last_position → ROTATION DETECTED                    │   │
│  │     │   ├── LOG: "CSV rotation: -01 → -02"                         │   │
│  │     │   ├── Update csv_history: mark old file ended                 │   │
│  │     │   ├── Find next available CSV file                            │   │
│  │     │   ├── Update current_csv_file                                  │   │
│  │     │   ├── Reset last_read_position = 0                            │   │
│  │     │   └── Update csv_history: add new file entry                  │   │
│  │     └── size >= last_position → Continue                             │   │
│  │  5. Open current_csv_file, seek to last_position                     │   │
│  │  6. Read new data, parse CSV                                         │   │
│  │  7. Update last_position = current file position                     │   │
│  │  8. Call callback with parsed data                                   │   │
│  │  9. Go to 1                                                          │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 6. Attack Persistence Rules

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    Attack Persistence Rules                                  │
│                                                                             │
│  These rules govern how aireplay-ng attacks survive across various          │
│  session events. They implement requirements 6 and 7 from AR-2026-002.     │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Rule 1: Attack ↔ Airodump Independence                              │   │
│  │ ─────────────────────────────────────────────                      │   │
│  │                                                                     │   │
│  │  Attacks run on the REMOTE AP via SSH.                             │   │
│  │  Airodump-ng runs on LOCAL Kali.                                   │   │
│  │                                                                     │   │
│  │  RESULT: They are completely independent processes.                 │   │
│  │                                                                     │   │
│  │  Therefore:                                                         │   │
│  │  ✓ Airodump-ng crash → Attacks CONTINUE                             │   │
│  │  ✓ Airodump-ng restart → Attacks CONTINUE                           │   │
│  │  ✓ CSV file rotation → Attacks CONTINUE                             │   │
│  │  ✓ Watchdog restart → Attacks CONTINUE                              │   │
│  │  ✓ Session cleanup (scan only) → Attacks CONTINUE                   │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Rule 2: Only Explicit User Action Stops Attacks                     │   │
│  │ ────────────────────────────────────────────────────────            │   │
│  │                                                                     │   │
│  │  Attacks are stopped ONLY when one of these occurs:                 │   │
│  │                                                                     │   │
│  │  1. User clicks "Stop Attacks" button (stop_attacks_only)           │   │
│  │  2. User clicks "Stop Everything" (stop_full_attack_chain)          │   │
│  │  3. User closes app and confirms "stop all attacks"                  │   │
│  │  4. The attack process on remote AP completes naturally             │   │
│  │     (finite packet count reached, e.g., deauth_packets > 0)         │   │
│  │  5. Remote AP becomes unreachable (SSH lost) — attack ORPHANED      │   │
│  │                                                                     │   │
│  │  Attacks are NOT stopped by:                                        │   │
│  │  ✗ Airodump-ng crash or restart                                     │   │
│  │  ✗ Watchdog restart                                                 │   │
│  │  ✗ CSV rotation                                                     │   │
│  │  ✗ Session cleanup for Tab 3 (scan-only)                            │   │
│  │  ✗ Switching tabs in the UI                                         │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Rule 3: Attack Process Management                                   │   │
│  │ ─────────────────────────────────────                               │   │
│  │                                                                     │   │
│  │  When an attack is launched:                                        │   │
│  │                                                                     │   │
│  │  1. AireplayService.start_attack() is called                        │   │
│  │  2. SSH executes: "nohup aireplay-ng -0 {packets} -a {bssid}       │   │
│  │                     -c {client_mac} {monitor_iface} > /dev/null     │   │
│  │                     2>&1 & echo $!"                                │   │
│  │  3. Remote PID is captured                                          │   │
│  │  4. attack_registry.register() records the attack                   │   │
│  │  5. APSession.aireplay_processes[key] stores the RemoteAttackInfo   │   │
│  │  6. Event log entry: "Attack started: {bssid} → {client_mac}"      │   │
│  │                                                                     │   │
│  │  The attack runs CONTINUOUSLY (packets=0) or for N packets.         │   │
│  │  No local process is involved — the attack is entirely remote.      │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Rule 4: Attack Survivability During Session Cleanup                 │   │
│  │ ────────────────────────────────────────────────────────            │   │
│  │                                                                     │   │
│  │  When cleanup(ap_id) is called while attacks are active:            │   │
│  │                                                                     │   │
│  │  1. watchdog.stop()           ✓ Safe — attacks are remote           │   │
│  │  2. airodump_process.terminate() ✓ Safe — attacks are remote       │   │
│  │  3. airserv_service.stop()    ✓ Safe — attacks don't need airserv  │   │
│  │  4. radio_service.remove_monitor() ⚠️ RISKY — see below            │   │
│  │  5. ssh_session.disconnect()  ⚠️ RISKY — attacks ARE via SSH      │   │
│  │                                                                     │   │
│  │  ⚠️ RISK: Removing monitor interface while aireplay is running      │   │
│  │  → Aireplay-ng uses monitor interface on REMOTE AP                 │   │
│  │  → If we delete the monitor interface, aireplay-ng loses its NIC    │   │
│  │  → Aireplay-ng will error out and terminate                         │   │
│  │                                                                     │   │
│  │  ⚠️ RISK: Disconnecting SSH while aireplay is running               │   │
│  │  → Aireplay-ng was started with nohup, so it survives SSH drop      │   │
│  │  → BUT we can no longer manage (status check, stop) the attack      │   │
│  │  → The attack becomes ORPHANED                                      │   │
│  │                                                                     │   │
│  │  MITIGATION:                                                        │   │
│  │  ├── Before cleanup: CHECK if attacks are active                    │   │
│  │  ├── If active: LOG warning, do NOT remove monitor interface        │   │
│  │  ├── If active: LOG warning, do NOT disconnect SSH                │   │
│  │  └── Mark session as "orphaned" for later manual cleanup            │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Rule 5: Orphaned Attack Tracking                                    │   │
│  │ ─────────────────────────────────────                               │   │
│  │                                                                     │   │
│  │  When attacks become orphaned (session cleaned up while attacks     │   │
│  │  are still active):                                                 │   │
│  │                                                                     │   │
│  │  1. The APSession is NOT immediately deleted                        │   │
│  │  2. Instead, it enters ORPHANED state                               │   │
│  │  3. APSession remains in session_manager with minimal state:        │   │
│  │      ├── status: "orphaned"                                         │   │
│  │      ├── ssh_session: PRESERVED (do not disconnect)                 │   │
│  │      ├── aireplay_processes: PRESERVED (track active attacks)       │   │
│  │      ├── monitor_interface: PRESERVED (do not delete)               │   │
│  │      ├── airodump_process: TERMINATED (not needed)                  │   │
│  │      ├── watchdog: STOPPED (not needed)                             │   │
│  │      └── airserv_process: TERMINATED                                │   │
│  │  4. User can later:                                                 │   │
│  │      a. Reconnect to this session to manage orphaned attacks        │   │
│  │      b. Stop attacks explicitly                                     │   │
│  │      c. Then final cleanup removes the session entirely              │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 7. Session Cleanup Rules

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    Session Cleanup Rules                                     │
│                                                                             │
│  Cleanup is the process of destroying an APSession and freeing all its     │
│  resources. The cleanup procedure depends on the session's current state.  │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Cleanup Trigger States                                              │   │
│  │ ──────────────────────────                                         │   │
│  │                                                                     │   │
│  │  Trigger                      │ Guard Condition                     │   │
│  │ ──────────────────────────────┼─────────────────────────────────────│   │
│  │  User closes Tab 3             │ No active attacks                  │   │
│  │  User closes Tab 4             │ User confirms "stop attacks"       │   │
│  │  User clicks "Stop" button    │ None (but behavior depends on state)│   │
│  │  App closing                  │ Confirm dialog with user            │   │
│  │  Unrecoverable error          │ session.status == ERROR             │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Cleanup Procedure by State                                           │   │
│  │ ─────────────────────────────                                       │   │
│  │                                                                     │   │
│  │  State: IDLE                                                         │   │
│  │  ────────────                                                        │   │
│  │  1. No resources to clean up                                        │   │
│  │  2. Remove session from session_manager                             │   │
│  │  3. LOG: "Session {ap_id} cleaned up (was idle)"                    │   │
│  │                                                                     │   │
│  │  State: SCANNING                                                     │   │
│  │  ───────────────                                                     │   │
│  │  1. watchdog.stop()           → Stop CSV parsing thread            │   │
│  │  2. airodump_process.terminate() → Kill local airodump-ng          │   │
│  │  3. Wait 2 seconds for process to die                              │   │
│  │  4. If still alive: airodump_process.kill()                        │   │
│  │  5. airserv_service.stop()    → Kill remote airserv-ng SSH         │   │
│  │  6. radio_service.remove_monitor() → Delete remote monitor iface   │   │
│  │  7. Bring up original radio interface                             │   │
│  │  8. ssh_session.disconnect()  → Close SSH                          │   │
│  │  9. Remove session from session_manager                            │   │
│  │  10. LOG: "Session {ap_id} cleaned up (was scanning)"              │   │
│  │                                                                     │   │
│  │  State: ATTACKING                                                    │   │
│  │  ─────────────────                                                    │   │
│  │  ⚠️ Attacks must be handled specially (Rule 4)                      │   │
│  │                                                                     │   │
│  │  Option A: User requested "Stop Everything"                         │   │
│  │  ───────────────────────────────────────────                        │   │
│  │  1. FOR each attack in aireplay_processes:                          │   │
│  │      a. SSH: "kill {pid}" for each aireplay-ng process              │   │
│  │      b. attack_registry.unregister(attack_id)                       │   │
│  │      c. LOG: "Attack stopped: {bssid} → {client_mac}"              │   │
│  │  2. watchdog.stop()                                                 │   │
│  │  3. airodump_process.terminate()                                    │   │
│  │  4. airserv_service.stop()                                          │   │
│  │  5. radio_service.remove_monitor()                                  │   │
│  │  6. ssh_session.disconnect()                                        │   │
│  │  7. Remove session                                                  │   │
│  │  8. LOG: "Full session {ap_id} cleanup complete (attacks stopped)"  │   │
│  │                                                                     │   │
│  │  Option B: User closed app without stopping attacks                 │   │
│  │  ─────────────────────────────────────────────                      │   │
│  │  1. LOG: "WARNING: {len(attacks)} attacks still active!"           │   │
│  │  2. Show confirm dialog: "Stop {N} active attacks?"                 │   │
│  │  3. If user confirms YES → execute Option A                         │   │
│  │  4. If user confirms NO → execute Option C (orphan)                │   │
│  │                                                                     │   │
│  │  Option C: Orphan attacks (user chose not to stop)                  │   │
│  │  ────────────────────────────────────────                           │   │
│  │  1. LOG: "Orphaning {N} attacks for AP {ap_id}"                    │   │
│  │  2. watchdog.stop()            → Stop parsing                      │   │
│  │  3. airodump_process.terminate() → Kill local process               │   │
│  │  4. airserv_service.stop()     → Kill remote airserv               │   │
│  │  5. ⚠️ DO NOT remove monitor interface                             │   │
│  │  6. ⚠️ DO NOT disconnect SSH                                       │   │
│  │  7. session.status = "orphaned"                                     │   │
│  │  8. Store orphaned session in session_manager.orphaned list        │   │
│  │  9. LOG: "Session {ap_id} orphaned with {N} active attacks"        │   │
│  │                                                                     │   │
│  │  State: MIXED                                                        │   │
│  │  ────────────                                                       │   │
│  │  Same as ATTACKING — treat attacks with same care                   │   │
│  │                                                                     │   │
│  │  State: CRASHED                                                      │   │
│  │  ─────────────                                                      │   │
│  │  Same as SCANNING, but:                                             │   │
│  │  1. airodump_process may already be dead → skip terminate          │   │
│  │  2. LOG: "Session {ap_id} cleanup (was crashed after {N} restarts)" │   │
│  │                                                                     │   │
│  │  State: ERROR                                                        │   │
│  │  ────────────                                                       │   │
│  │  Same as SCANNING, but:                                             │   │
│  │  1. Attempt best-effort cleanup (some resources may be unavailable) │   │
│  │  2. LOG: "Session {ap_id} error cleanup"                           │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Cleanup Order (Standard)                                             │   │
│  │ ──────────────────────────                                          │   │
│  │                                                                     │   │
│  │  The order is designed to minimize impact on remaining resources:    │   │
│  │                                                                     │   │
│  │  1. Stop watchdog (stop reading CSV)                                │   │
│  │  2. Stop local airodump-ng (free local resources)                   │   │
│  │  3. Clean up temporary CSV files (optional)                         │   │
│  │  4. Stop remote airserv-ng (free remote resources)                  │   │
│  │  5. Stop remote aireplay attacks (if user requested)                │   │
│  │  6. Remove monitor interface (restore radio to normal mode)         │   │
│  │  7. Bring up original radio interface                              │   │
│  │  8. Disconnect SSH                                                  │   │
│  │  9. Remove session from session_manager                             │   │
│  │  10. Log completion                                                  │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Orphaned Session Cleanup (Final)                                     │   │
│  │ ────────────────────────────────────                                │   │
│  │                                                                     │   │
│  │  When user later decides to clean up orphaned attacks:              │   │
│  │                                                                     │   │
│  │  1. User connects to AP again (or selects orphaned session)         │   │
│  │  2. UI shows: "You have {N} orphaned attacks. Stop them?"           │   │
│  │  3. If user confirms:                                               │   │
│  │      a. FOR each orphaned attack:                                   │   │
│  │          i.  SSH: "kill {pid}"                                      │   │
│  │          ii. attack_registry.unregister()                           │   │
│  │      b. SSH: remove monitor interface                              │   │
│  │      c. SSH: bring up original radio                                │   │
│  │      d. ssh_session.disconnect()                                    │   │
│  │      e. Remove orphaned session entry                                │   │
│  │  4. If user defers:                                                  │   │
│  │      a. Keep orphaned entry for next time                            │   │
│  │      b. LOG: "User deferred orphan cleanup"                         │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │ Cleanup Safety Checks                                                │   │
│  │ ────────────────────────                                             │   │
│  │                                                                     │   │
│  │  Before any cleanup action, verify:                                 │   │
│  │                                                                     │   │
│  │  ✓ Is the SSH session still connected?                              │   │
│  │     → If not: skip all remote commands, log errors                  │   │
│  │  ✓ Is the airodump process still running?                           │   │
│  │     → If not: skip terminate, skip CSV cleanup                      │   │
│  │  ✓ Is the airserv process still tracked?                            │   │
│  │     → If not: skip SSH kill command                                 │   │
│  │  ✓ Are there aireplay attacks still active?                         │   │
│  │     → If yes: apply Attack Persistence Rules (Section 6)            │   │
│  │  ✓ Has the session already been partially cleaned?                  │   │
│  │     → If yes: skip already-cleaned resources                        │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Appendix A: Complete APSession JSON Representation

```json
{
  "ap_id": 1,
  "frequency": "2.4GHz",
  "status": "scanning",
  "restart_counter": 0,
  "created_at": "2026-06-16T09:00:00Z",
  "last_activity": "2026-06-16T09:15:00Z",

  "remote_resources": {
    "ssh_session": {
      "hostname": "192.168.1.1",
      "username": "root",
      "connected": true
    },
    "monitor_interface": "wlan0mon",
    "original_radio": "wlan0",
    "airserv_process": {
      "pid": 12345,
      "port": 666,
      "channel": 6,
      "started_at": "2026-06-16T09:01:00Z"
    },
    "aireplay_processes": {
      "AA:BB:CC:DD:EE:FF:00:11:22:33:44:55": {
        "bssid": "AA:BB:CC:DD:EE:FF",
        "client_mac": "00:11:22:33:44:55",
        "pid": 12346,
        "packets": 0,
        "status": "active",
        "started_at": "2026-06-16T09:10:00Z",
        "last_output": "Sent 64 deauth packets (64/sec)",
        "callback": "<function>"
      }
    }
  },

  "local_resources": {
    "airodump_process": {
      "pid": 98765,
      "command": "airodump-ng -w /tmp/airodump_ap_1_24GHz 192.168.1.1:666",
      "started_at": "2026-06-16T09:01:30Z"
    },
    "current_csv_file": "/tmp/airodump_ap_1_24GHz-01.csv",
    "csv_history": [
      {
        "filepath": "/tmp/airodump_ap_1_24GHz-01.csv",
        "started_at": "2026-06-16T09:01:30Z",
        "ended_at": null,
        "bytes_read": 102400
      }
    ],
    "watchdog": {
      "last_read_position": 102400,
      "parse_interval": 2.0,
      "last_parse_at": "2026-06-16T09:15:00Z",
      "consecutive_errors": 0
    }
  },

  "state": {
    "target_registry": [
      ["AA:BB:CC:DD:EE:FF", "00:11:22:33:44:55"],
      ["AA:BB:CC:DD:EE:FF", "66:77:88:99:AA:BB"]
    ],
    "event_log": [
      {
        "timestamp": "2026-06-16T09:00:00Z",
        "event_type": "info",
        "message": "Session created for AP 1"
      },
      {
        "timestamp": "2026-06-16T09:01:00Z",
        "event_type": "info",
        "message": "Airserv-ng started (PID: 12345)"
      },
      {
        "timestamp": "2026-06-16T09:01:30Z",
        "event_type": "info",
        "message": "Local airodump-ng started (PID: 98765)"
      },
      {
        "timestamp": "2026-06-16T09:10:00Z",
        "event_type": "attack",
        "message": "Attack started: AA:BB:CC:DD:EE:FF → 00:11:22:33:44:55",
        "data": {"bssid": "AA:BB:CC:DD:EE:FF", "client_mac": "00:11:22:33:44:55", "packets": 0}
      }
    ],
    "errors": []
  }
}
```

---

## Appendix B: Key Design Decisions Summary

| Decision | Rationale |
|---|---|
| Each AP has its OWN airodump-ng process | Process isolation (req 10), channel independence, crash independence |
| Each AP has its OWN CSV file path | Avoid file contention, survive restarts (req 8) |
| Each AP has its OWN watchdog thread | Independent parsing, independent restart handling |
| Attacks are stored as dict keyed by `bssid:mac` | Quick lookup, no duplicate attacks on same target |
| CSV history tracks file rotation | Enables seamless recovery across rotations |
| Restart counter with max 3 retries | Prevent infinite restart loops, alert user on persistent failure |
| Orphaned session state | Attacks survive session cleanup (req 7), user can manage later |
| Monitor interface NOT removed if attacks active | Attacks depend on monitor interface, removing it kills them |
| SSH NOT disconnected if attacks active | Need SSH to manage/stop attacks later |
| Airodump-ng restart does NOT reset CSV position | Watchdog tracks byte offset, resumes from last known position |
| Event log as list (not ring buffer) | Complete history for diagnostics, UI can show last N entries |