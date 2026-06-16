# Migration Plan — Phase 6 (Revised per AR-2026-001)

## Goal

Update `main_app.py` to depend only on `APManagerFacade` and never on internal services directly. This is the final phase that ties together all previous phases.

---

## Architectural Decision AR-2026-001

**Core architectural decisions:**
1. **Single local AirodumpEngine** on Kali — replaces both local and remote airodump-ng
2. **SessionManager** — per-AP isolated state (SSH, monitor interface, processes, targets, logs)
3. **Multi-AP concurrency** — supported via `MultiAPScheduler` + isolated `APSession` objects
4. **New services:** `EventLogService`, `NetworkChangeTracker`, `AttackRegistry`, `ExclusionEngine`

---

## Step-by-Step Migration

### Step 1: Create Service Files Directory

```
services/
├── __init__.py                    (empty, or package docstring)
```

### Step 2: Create Services in Dependency Order

| Order | Service | Files | Dependencies |
|---|---|---|---|
| 1 | `EventLogService` | `event_log_service.py` | None (standalone) |
| 2 | `ExclusionEngine` | `exclusion_engine.py` | None (standalone) |
| 3 | `AttackRegistry` | `attack_registry.py` | None (standalone) |
| 4 | `SessionManager` | `session_manager.py` | `DBManager` (for fetching AP credentials) |
| 5 | `RadioService` | `radio_service.py` | `SessionManager` |
| 6 | `IWInfoService` | `iwinfo_service.py` | `SessionManager`, `DBManager` |
| 7 | `NetworkChangeTracker` | `network_change_tracker.py` | `DBManager` |
| 8 | `AirodumpEngine` | `airodump_engine.py` | `DBManager`, `NetworkChangeTracker` |
| 9 | `AirservService` | `airserv_service.py` | `SessionManager`, `RadioService` |
| 10 | `AireplayService` | `aireplay_service.py` | `SessionManager` |
| 11 | `MultiAPScheduler` | `multi_ap_scheduler.py` | `EventLogService` |

### Step 3: Create the Facade (`ap_manager_facade.py`)

**File:** `ap_manager_facade.py` (at project root)

The facade maintains the exact same API surface that `main_app.py` currently expects, while delegating to the new services.

```python
from services.session_manager import SessionManager
from services.radio_service import RadioService
from services.iwinfo_service import IWInfoService
from services.airserv_service import AirservService
from services.aireplay_service import AireplayService
from services.airodump_engine import AirodumpEngine
from services.network_change_tracker import NetworkChangeTracker
from services.event_log_service import EventLogService
from services.attack_registry import AttackRegistry
from services.exclusion_engine import ExclusionEngine
from services.multi_ap_scheduler import MultiAPScheduler

class APManagerFacade:
    def __init__(self, db_manager):
        # Initialize services in dependency order
        self.event_log = EventLogService()
        self.exclusion_engine = ExclusionEngine()
        self.attack_registry = AttackRegistry()
        self.session_manager = SessionManager(db_manager)
        self.radio_service = RadioService(self.session_manager)
        self.iwinfo_service = IWInfoService(self.session_manager, db_manager)
        self.network_change_tracker = NetworkChangeTracker(db_manager)
        self.airodump_engine = AirodumpEngine(db_manager, self.network_change_tracker)
        self.airserv_service = AirservService(self.session_manager, self.radio_service)
        self.aireplay_service = AireplayService(self.session_manager)
        self.scheduler = MultiAPScheduler()
        
        # Track which AP is currently "active" per tab for Tab 4 state
        self._active_airserv_ap_id = None
        self._active_airserv_frequency = None

    # === Tab 2: iwinfo (unchanged from main_app.py perspective) ===
    def get_ap_radios(self, ap_id):
        return self.radio_service.get_ap_radios(ap_id)

    def start_iwinfo_scan(self, ap_id, frequency, radio_interface, callback):
        return self.iwinfo_service.start_scan(ap_id, frequency, radio_interface, callback)

    def export_iwinfo_results_to_csv(self, ap_id, frequency, filename):
        return self.iwinfo_service.export_to_csv(ap_id, frequency, filename)

    def get_iwinfo_archive_for_display(self, ap_id, frequency):
        return self.network_change_tracker.get_archive(ap_id, frequency)

    # === Tab 3: Airserv + Airodump (UNIFIED via AirodumpEngine) ===
    def start_airserv_scan_chain(self, ap_id, frequency, channel, port, callback):
        """Starts airserv on AP + attaches to local AirodumpEngine."""
        self.event_log.log(ap_id, "info", f"Starting airserv scan chain on {frequency}")
        self.session_manager.prepare(ap_id, frequency)
        
        def on_airserv_ready(status, data):
            if status == "Success":
                self.event_log.log(ap_id, "info", 
                    f"Airserv ready (PID: {data.get('pid')})")
                # Attach to the single local AirodumpEngine
                self.airodump_engine.attach_callback(ap_id, 
                    lambda s, d: callback(s, d))
                callback("Success", data)
            elif status == "Info" and "already running" in str(data):
                self.airodump_engine.attach_callback(ap_id,
                    lambda s, d: callback(s, d))
                callback(status, data)
            else:
                self.event_log.log(ap_id, "error", f"Airserv failed: {data}")
                callback(status, data)
        
        self.airserv_service.start(ap_id, frequency, channel, port, on_airserv_ready)

    def stop_airserv_scan_chain(self, ap_id, frequency):
        """Stops airserv + detaches from AirodumpEngine."""
        self.event_log.log(ap_id, "info", "Stopping airserv scan chain")
        self.airodump_engine.detach(ap_id)
        self.airserv_service.stop(ap_id, frequency)
        self.session_manager.cleanup(ap_id, frequency)

    def export_airodump_results_to_csv(self, ap_id, frequency, filename):
        """Exports airodump-ng results for a given AP/frequency."""
        results = self.db_manager.get_airodump_scan_results(ap_id, frequency)
        if not results:
            return False
        import csv
        with open(filename, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(["Timestamp", "AP ESSID", "AP BSSID", "AP Channel", 
                           "Client MAC", "Client Signal"])
            for row in results:
                writer.writerow(row)
        return True

    # === Tab 4: Aireplay Attack (UNIFIED) ===
    def start_full_attack_chain(self, ap_id, frequency, channel, port, 
                                 deauth_packets, callback):
        """Full attack chain: airserv → engine → filter → registry → aireplay."""
        self.event_log.log(ap_id, "info", "Starting full attack chain")
        self._active_airserv_ap_id = ap_id
        self._active_airserv_frequency = frequency
        
        self.session_manager.prepare(ap_id, frequency)
        
        def on_airserv_ready(status, data):
            if status == "Success" or (status == "Info" and "already running" in str(data)):
                self.event_log.log(ap_id, "info", "Airserv ready, attaching engine")
                
                def engine_callback(engine_status, engine_data):
                    # Filter through ExclusionEngine
                    if engine_status == "LiveUpdate":
                        filtered_data = self.exclusion_engine.filter_networks(engine_data)
                        # Auto-register targets for attack
                        for (essid, bssid, ch), clients in filtered_data.items():
                            for client in clients:
                                if client.get('BSSID') != "(not associated)":
                                    attack_id = self.attack_registry.register(
                                        ap_id, bssid, client['Station MAC'],
                                        lambda s, d: None)
                                    # Start attack
                                    self.aireplay_service.start_attack(
                                        ap_id, bssid, client['Station MAC'],
                                        deauth_packets,
                                        lambda s, d: self.event_log.log(
                                            ap_id, "attack", 
                                            f"{bssid}/{client['Station MAC']}: {s}"))
                        callback("LiveUpdate", filtered_data)
                    else:
                        callback(engine_status, engine_data)
                
                self.airodump_engine.attach_callback(ap_id, engine_callback)
                callback(status, data)
            else:
                self.event_log.log(ap_id, "error", f"Attack chain failed: {data}")
                callback(status, data)
        
        self.airserv_service.start(ap_id, frequency, channel, port, on_airserv_ready)

    def stop_full_attack_chain(self, ap_id, frequency):
        """Stop all attack + scan processes for an AP."""
        self.event_log.log(ap_id, "info", "Stopping full attack chain")
        stopped = self.attack_registry.stop_all_for_ap(ap_id)
        self.event_log.log(ap_id, "info", f"Stopped {stopped} active attacks")
        self.aireplay_service.stop_all_for_ap(ap_id, frequency)
        self.airodump_engine.detach(ap_id)
        self.airserv_service.stop(ap_id, frequency)
        self.radio_service.remove_monitor_interface(ap_id, frequency)
        self.session_manager.cleanup(ap_id, frequency)
        self._active_airserv_ap_id = None
        self._active_airserv_frequency = None

    # === New API methods for enhanced UI ===
    def get_attack_status(self, ap_id):
        """Returns current attack status for an AP."""
        attacks = self.attack_registry.get_attacks_for_ap(ap_id)
        return {
            'active_count': len(attacks),
            'attacks': [{
                'bssid': a.bssid,
                'client_mac': a.client_mac,
                'status': a.status
            } for a in attacks]
        }

    def get_event_log(self, ap_id):
        """Returns event log for an AP."""
        return self.event_log.get_logs(ap_id)

    # === Cleanup ===
    def cleanup_all_sessions(self):
        """Full cleanup across all services."""
        self.event_log.log(0, "system", "Full cleanup initiated")
        self.scheduler.stop()
        self.attack_registry.stop_all_for_ap(None)  # None = all APs
        self.aireplay_service.stop_all()
        self.airodump_engine.stop()
        self.airserv_service.stop_all()
        self.session_manager.cleanup_all()
        self.event_log.clear_all()
```

---

### Step 4: Update `main_app.py` — Imports

**Current:**
```python
from ap_manager import APManager
```

**New:**
```python
from ap_manager_facade import APManagerFacade
```

---

### Step 5: Update `main_app.py` — Constructor

**Current:**
```python
self.ap_manager = APManager(self.db_manager)
```

**New:**
```python
self.ap_manager = APManagerFacade(self.db_manager)
```

---

### Step 6: Update `main_app.py` — Tab 3 Methods

**Replace:**
```python
def _start_airserv_airodump_scan(self):
    # ... old code ...
    self.ap_manager.start_airserv_ng_remote(...)
    # ... later ...
    self.ap_manager.start_airodump_ng_scan(...)
```

**With:**
```python
def _start_airserv_airodump_scan(self):
    # ... validate inputs ...
    self.ap_manager.start_airserv_scan_chain(
        ap_id, selected_freq, channel, port, callback)
```

**Replace:**
```python
def _stop_airserv_airodump_scan(self):
    # ... old code with stop_airodump_ng_scan + stop_airserv_ng_remote ...
```

**With:**
```python
def _stop_airserv_airodump_scan(self):
    # ... validate ...
    self.ap_manager.stop_airserv_scan_chain(ap_id, selected_freq)
```

---

### Step 7: Update `main_app.py` — Tab 4 Methods

**Replace `_start_aireplay_full_process`:**
```python
# Old: Separate calls to airserv + airodump + aireplay
# New: Single unified call
def _start_aireplay_full_process(self):
    # ... validate inputs ...
    self.ap_manager.start_full_attack_chain(
        ap_id, selected_freq, channel, port, deauth_packets, 
        self._handle_aireplay_engine_update)
```

**Replace `_stop_aireplay_full_process`:**
```python
# Old: self.ap_manager._stop_remote_processes(...)  ← private method!
# New: Clean public facade call
def _stop_aireplay_full_process(self):
    self.ap_manager.stop_full_attack_chain(ap_id, frequency)
```

---

### Step 8: Add Per-AP Event Log Panel to UI

In `_create_aireplay_attack_tab`, add:

```python
# Event log panel
log_frame = ttk.LabelFrame(self.aireplay_attack_frame, 
                           text="سجل الأحداث (Event Log)")
log_frame.pack(padx=10, pady=5, fill="both", expand=True)

self.event_log_text = scrolledtext.ScrolledText(
    log_frame, wrap=tk.WORD, width=80, height=8)
self.event_log_text.pack(fill="both", expand=True)
```

Add a periodic refresh:
```python
def _refresh_event_log_display(self):
    if self.aireplay_current_ap_id:
        logs = self.ap_manager.get_event_log(self.aireplay_current_ap_id)
        self.event_log_text.config(state="normal")
        self.event_log_text.delete(1.0, tk.END)
        for log_entry in logs[-50:]:  # Show last 50 entries
            self.event_log_text.insert(tk.END, 
                f"[{log_entry.timestamp}] {log_entry.message}\n")
        self.event_log_text.config(state="disabled")
    self.root.after(2000, self._refresh_event_log_display)  # Refresh every 2s
```

---

### Step 9: Verify No Remaining Direct Dependencies

Search for and verify removal of:
- `self.ap_manager.get_ssh_session` → replaced by `SessionManager`
- `self.ap_manager._stop_remote_processes` → replaced by `stop_full_attack_chain`
- `self.ap_manager.start_airodump_ng_scan` → replaced by `start_airserv_scan_chain`
- `self.ap_manager.stop_airodump_ng_scan` → replaced by `stop_airserv_scan_chain`
- `self.ap_manager.stop_airserv_ng_remote` → replaced by `stop_airserv_scan_chain`
- `self.ap_manager.start_airodump_ng_remote` → replaced by `AirodumpEngine`
- `self.ap_manager.active_remote_processes` → replaced by `SessionManager`
- `self.ap_manager.active_local_processes` → replaced by `AirodumpEngine`

After migration, `main_app.py` should ONLY call:
```python
self.ap_manager.<method_name>
```
Where all methods are defined on the facade.

---

## Existing File Changes Summary

| File | Lines Changed | Change Type |
|---|---|---|
| `main_app.py` | ~30 lines | Update imports (1 line), constructor (1 line), Tab 3 methods (~10 lines), Tab 4 methods (~15 lines), add event log panel (~3 lines) |
| `ap_manager.py` | — | **No changes** — kept as reference, not deleted until fully tested |
| `ssh_manager.py` | — | **No changes** — used as-is by `SessionManager` |
| `db_manager.py` | ~10 lines | **Minor:** Add `get_airodump_scan_results_for_export()` if needed |

---

## New Files to Create

| File | Lines | Priority |
|---|---|---|
| `services/__init__.py` | 1 | High |
| `services/event_log_service.py` | ~40 | High |
| `services/exclusion_engine.py` | ~30 | High |
| `services/attack_registry.py` | ~50 | High |
| `services/session_manager.py` | ~100 | High |
| `services/radio_service.py` | ~90 | Medium |
| `services/iwinfo_service.py` | ~130 | Medium |
| `services/network_change_tracker.py` | ~60 | Medium |
| `services/airodump_engine.py` | ~170 | High |
| `services/airserv_service.py` | ~70 | Medium |
| `services/aireplay_service.py` | ~80 | Medium |
| `services/multi_ap_scheduler.py` | ~80 | Medium |
| `ap_manager_facade.py` | ~200 | High |
| **Total new lines** | **~1100** | — |

---

## Risk Assessment

| Risk | Impact | Mitigation |
|---|---|---|
| `AirodumpEngine` doesn't parse CSV correctly | High | Restore parsing logic exactly from `old/ap_manager.py` |
| Per-AP state not properly isolated | High | `APSession` objects are independent; test with 2+ APs |
| SSH session conflicts | Medium | `SessionManager` assigns one SSH session per AP, never shared |
| Facade introduces regressions | High | Keep `ap_manager.py` as fallback until full test pass |
| UI event log panel performance | Low | Limit to last 50 entries, refresh every 2s, not every frame |
| Tab 3/Tab 4 conflict using same engine | Low | `attach_callback`/`detach` pattern ensures clean separation |

---

## Rollback Plan

If migration fails at any point:

1. **Revert `main_app.py`** — change import back to `from ap_manager import APManager`
2. **Keep new files** — services don't affect existing code until facade is used
3. **`ap_manager.py` remains untouched** — full backup is always available
4. **Test incrementally** — after each service is created, run `ap_manager.py` tests to ensure nothing is broken

The old `ap_manager.py` should be kept as a reference during migration and only removed after all services pass integration testing.