# Facade Boundary Audit

**Date:** 2026-06-16  
**Scope:** APManagerFacade — True Facade or Service Container?  
**Status:** ✅ Audit Complete  

---

## 1. All Public Attributes of APManagerFacade

Every public attribute in `__init__`:

| # | Attribute | Type | Exposed? | Should Be Private? |
|---|---|---|---|---|
| 1 | `_db_manager` | `DBManager` | ✅ Private (`self._`) | N/A — already private |
| 2 | `event_log` | `EventLogService` | ⚠️ **Public** | ✅ Yes |
| 3 | `exclusion_engine` | `ExclusionEngine` | ⚠️ **Public** | ✅ Yes |
| 4 | `attack_registry` | `AttackRegistry` | ⚠️ **Public** | ✅ Yes |
| 5 | `session_manager` | `SessionManager` | ⚠️ **Public** | ✅ Yes |
| 6 | `ssh_service` | `SSHService` | ⚠️ **Public** | ✅ Yes |
| 7 | `radio_service` | `RadioService` | ⚠️ **Public** | ✅ Yes |
| 8 | `network_change_tracker` | `NetworkChangeTracker` | ⚠️ **Public** | ✅ Yes |
| 9 | `iwinfo_service` | `IWInfoService` | ⚠️ **Public** | ✅ Yes |
| 10 | `airserv_service` | `AirservService` | ⚠️ **Public** | ✅ Yes |
| 11 | `airodump_service` | `AirodumpService` | ⚠️ **Public** | ✅ Yes |
| 12 | `watchdog_service` | `WatchdogService` | ⚠️ **Public** | ✅ Yes |
| 13 | `aireplay_service` | `AireplayService` | ⚠️ **Public** | ✅ Yes |
| 14 | `scheduler` | `MultiAPScheduler` | ⚠️ **Public** | ✅ Yes |
| 15 | `_active_airserv_ap_id` | `int` | ✅ Private (`self._`) | N/A |
| 16 | `_active_airserv_frequency` | `str` | ✅ Private (`self._`) | N/A |

**Summary:** 2 private attributes, **12 public service attributes** that should be private.

---

## 2. Bypass Analysis

### How `main_app.py` Could Bypass Facade Methods

After migration, `main_app.py` holds a reference to `self.ap_manager` which is `APManagerFacade`. Since all services are public attributes, the following bypass scenarios are possible:

| Bypass Scenario | Example Code | Can It Happen? |
|---|---|---|
| Call SSHService directly | `self.ap_manager.ssh_service.connect(1)` | ✅ **Yes** — bypasses session creation |
| Access SessionManager | `self.ap_manager.session_manager.get_session(1)` | ✅ **Yes** — direct session access |
| Start airodump directly | `self.ap_manager.airodump_service.start(1, ip, port)` | ✅ **Yes** — skips watchdog |
| Start aireplay directly | `self.ap_manager.aireplay_service.start_attack(1, ...)` | ✅ **Yes** — skips attack registry |
| Direct event log | `self.ap_manager.event_log.log(1, "info", "test")` | ✅ **Yes** — direct write |
| Access scheduler | `self.ap_manager.scheduler.start()` | ✅ **Yes** — bypasses lifecycle |
| Remove monitor directly | `self.ap_manager.radio_service.remove_monitor_interface(1)` | ✅ **Yes** — bypasses cleanup chain |

### Why This Is Dangerous

Every bypass creates an inconsistency between what the facade tracks and what the services actually contain:

| Bypass | Consequence |
|---|---|
| `ssh_service.connect(1)` without `session_manager.prepare(1)` | No APSession created → session_manager doesn't know about the connection |
| `airodump_service.start(1, ...)` without `watchdog_service.start(1)` | Airodump-ng running without monitoring → crash goes undetected |
| `aireplay_service.start_attack(1, ...)` without `attack_registry.register(...)` | Attack running but not tracked in registry |
| `session_manager.cleanup(1)` without stopping services | Session removed but processes still running → orphaned resources |
| `radio_service.remove_monitor_interface(1)` without checking attacks | Attacks lose their interface → all aireplay-ng processes crash |

---

## 3. Risk Assessment Per Attribute

### HIGH RISK — Directly bypassable and creates inconsistent state

| Attribute | Bypass Method | Risk |
|---|---|---|
| `session_manager` | Direct `get_session()`, `cleanup()`, `remove_session()` | **HIGH** — skipping session state management |
| `ssh_service` | Direct `connect()`, `disconnect()` | **HIGH** — SSH without session tracking |
| `airodump_service` | Direct `start()`, `stop()`, `restart()` | **HIGH** — process without watchdog |
| `aireplay_service` | Direct `start_attack()`, `stop_attack()` | **HIGH** — attack without registry |

### MEDIUM RISK — Bypassable but less likely to cause inconsistencies

| Attribute | Bypass Method | Risk |
|---|---|---|
| `radio_service` | Direct `create_monitor_interface()` | **MEDIUM** — interface without session tracking |
| `airserv_service` | Direct `start()`, `stop()` | **MEDIUM** — remote process without session |
| `watchdog_service` | Direct `start()`, `stop()` | **MEDIUM** — watchdog without service coordination |
| `attack_registry` | Direct `register()`, `unregister()` | **MEDIUM** — registry without aireplay service |

### LOW RISK — Informational or standalone

| Attribute | Bypass Method | Risk |
|---|---|---|
| `event_log` | Direct `log()` | **LOW** — informational, no side effects |
| `exclusion_engine` | Direct `filter_networks()` | **LOW** — stateless, no side effects |
| `network_change_tracker` | Direct `get_archive()` | **LOW** — read-only access |
| `scheduler` | Direct `schedule()`, `start()` | **LOW** — standalone scheduler |

---

## 4. Facade Pattern Classification

### True Facade Characteristics

| Characteristic | Current State | Expected |
|---|---|---|
| Single entry point | ❌ **12 public service attributes** | 1 entry (facade methods only) |
| Hides subsystem complexity | ❌ **All subsystems exposed** | Only facade methods visible |
| Simplifies interface | ✅ **Facade methods exist** | ✅ |
| No bypass of facade | ❌ **Direct service access possible** | ❌ Not achieved |
| Enforces invariants | ❌ **Invariants can be bypassed** | Not enforced |

### Service Container Characteristics

| Characteristic | Current State | Expected |
|---|---|---|
| Holds references to all services | ✅ **Yes — 12 services** | N/A (this IS the pattern) |
| Services are accessible | ✅ **All public** | N/A |
| No coordination logic | ❌ **Facade methods DO coordinate** | N/A |
| No lifecycle management | ❌ **Facade manages cleanup** | N/A |

### Verdict

```
╔═══════════════════════════════════════════════════════╗
║                                                       ║
║   Current State:  SERVICE CONTAINER                   ║
║                                                       ║
║   APManagerFacade is a service container that         ║
║   ALSO has facade methods. But the 12 public service  ║
║   attributes allow any caller to bypass the facade    ║
║   entirely, breaking all invariants and state          ║
║   management.                                          ║
║                                                       ║
║   The facade methods are correct and well-designed.   ║
║   But they are NOT enforced by the architecture.     ║
║                                                       ║
╚═══════════════════════════════════════════════════════╝
```

---

## 5. Recommendation

### ✅ OPTION B: Convert Services to Private Members

```python
class APManagerFacade:
    def __init__(self, db_manager):
        self._db_manager = db_manager
        
        # Private services — NOT accessible from outside
        self._event_log = EventLogService()
        self._exclusion_engine = ExclusionEngine()
        self._attack_registry = AttackRegistry()
        self._session_manager = SessionManager()
        self._ssh_service = SSHService(db_manager)
        self._radio_service = RadioService(self._ssh_service)
        self._network_change_tracker = NetworkChangeTracker(db_manager)
        self._iwinfo_service = IWInfoService(self._ssh_service, db_manager)
        self._airserv_service = AirservService(self._ssh_service, self._session_manager)
        self._airodump_service = AirodumpService(self._session_manager)
        self._watchdog_service = WatchdogService(self._event_log, self._airodump_service)
        self._aireplay_service = AireplayService(self._ssh_service, self._session_manager)
        self._scheduler = MultiAPScheduler(self._event_log)
```

### Why NOT Option A (Keep Services Public)?

| Argument for Public | Argument Against | Verdict |
|---|---|---|
| Easier to test services | Breaks facade invariants | ❌ Against |
| More flexible for future use | Creates maintenance nightmare | ❌ Against |
| No harm if main_app.py doesn't bypass | Python has no enforcement | ❌ Against |
| Allows direct access for debugging | Debugging can use breakpoints | ❌ Against |

**Option B is the correct choice** because:
1. It **enforces** that all interaction goes through facade methods
2. It **prevents** inconsistent state from bypassed operations
3. It **preserves** the architectural invariants (session ownership, attack persistence, etc.)
4. It **costs** only a few characters (`_` prefix) with no runtime overhead

---

## 6. Impact of Converting to Private

### Changes Required

| Change | Scope | Lines Changed |
|---|---|---|
| `self.event_log` → `self._event_log` | Facade `__init__` + all facade methods | ~50 replacements |
| `self.session_manager` → `self._session_manager` | Same | ~20 replacements |
| `self.ssh_service` → `self._ssh_service` | Same | ~8 replacements |
| All other services → `_` prefix | Same | ~40 replacements |

**Total:** ~118 line-level changes, all in `ap_manager_facade.py` only. **No changes to `main_app.py` or any service file.**

### Breaking Changes

| Change | Breaks? | Resolution |
|---|---|---|
| `self.ap_manager.ssh_service` → `self.ap_manager._ssh_service` | ✅ **Yes — if main_app.py bypasses** | Should use facade methods |
| Facade methods (all public) | ✅ **No change** | All facade methods remain public |
| Service files | ✅ **No change** | Only facade file modified |

### Current `main_app.py` Impact

**None.** `main_app.py` currently calls:
```python
self.ap_manager.get_ap_radios(...)
self.ap_manager.start_iwinfo_scan(...)
self.ap_manager.start_airserv_ng_remote(...)
self.ap_manager.start_airodump_ng_scan(...)
self.ap_manager.stop_airodump_ng_scan(...)
self.ap_manager.stop_airserv_ng_remote(...)
self.ap_manager.start_airodump_ng_remote(...)
self.ap_manager.start_aireplay_ng_remote_attack(...)
self.ap_manager._stop_remote_processes(...)  # → facade.stop_remote_processes()
self.ap_manager.get_ssh_session(...)  # → facade.get_ssh_session()
self.ap_manager.cleanup_all_sessions()
self.ap_manager.export_iwinfo_results_to_csv(...)
self.ap_manager.export_airodump_results_to_csv(...)
self.ap_manager.get_iwinfo_archive_for_display(...)
```

**All are facade methods** — none access service attributes directly. So converting to private has **zero impact on `main_app.py`**.

---

## 7. Final Classification

### BEFORE (Current)

```
Service Container:  ✅
True Facade:        ❌
Enforcement:        ❌ None
```

### AFTER (If Option B is applied)

```
Service Container:  ❌ Services hidden
True Facade:        ✅ Only facade methods accessible
Enforcement:        ✅ Python `_` prefix (convention-based)
```

### The Conversion is a one-character fix:

```python
# Before:
self.event_log = EventLogService()           # Public
self.session_manager = SessionManager()      # Public

# After:
self._event_log = EventLogService()          # Private
self._session_manager = SessionManager()     # Private
```

**Risk of conversion:** NONE for current `main_app.py` code.  
**Benefit:** Architectural enforcement of facade pattern.