# API Consistency Audit — API Mismatch Report (Revised per AR-2026-001)

## Summary

This report documents all mismatches between callers (in `main_app.py`) and implementations (in `ap_manager.py`), **superseded by the architectural decision AR-2026-001**. The new architecture resolves these mismatches by introducing a unified `AirodumpEngine` that replaces both the local and remote airodump-ng split.

---

## Architectural Decision AR-2026-001

**Decision:** Both Tab 3 (Airserv-ng/Airodump-ng) and Tab 4 (Aireplay-ng Attack) MUST use a **single local AirodumpEngine** running on Kali. The remote airodump-ng is deprecated.

**Impact on API Mismatches:**
- `start_airodump_ng_scan(ap_id, freq, ip, port, cb)` — **DEPRECATED** (old local method)
- `start_airodump_ng_remote(ap_id, freq, mon_iface, cb)` — **DEPRECATED** (old remote method)
- Both replaced by: `AirodumpEngine.attach_callback(ap_id, cb)` + single local `airodump_ng` subprocess

---

## Issue 1: `start_airodump_ng_scan` — Method Missing (DEPRECATED)

### Old Caller (main_app.py — Tab 3)

```python
self.ap_manager.start_airodump_ng_scan(ap_id, selected_freq, remote_ip, port, airodump_callback)
```

### Resolution per AR-2026-001

**This method is deprecated.** The new architecture replaces it with:

```python
# In APManagerFacade:
def start_airserv_scan_chain(self, ap_id, frequency, channel, port, callback):
    """Tab 3: Start airserv + attach to AirodumpEngine."""
    self.session_manager.prepare(ap_id, frequency)
    self.airserv_service.start(ap_id, frequency, channel, port, 
        lambda status, data: self._on_airserv_ready(ap_id, frequency, status, data, callback))
    
def _on_airserv_ready(self, ap_id, frequency, status, data, ui_callback):
    if status == "Success":
        self.airodump_engine.attach_callback(ap_id, 
            lambda s, d: ui_callback(s, d))
        self.event_log_service.log(ap_id, "info", "Scan started via unified engine")
```

### Status
| Check | Result |
|---|---|
| Method exists in old APManager? | ✅ Yes |
| Method exists in current APManager? | ❌ No |
| **Does new architecture need it?** | **❌ No — replaced by AirodumpEngine.attach_callback()** |

---

## Issue 2: `stop_airodump_ng_scan` — Method Missing (DEPRECATED)

### Old Caller (main_app.py — Tab 3)

```python
if self.ap_manager.stop_airodump_ng_scan(ap_id, selected_freq):
```

### Resolution per AR-2026-001

**This method is deprecated.** The new architecture replaces it with:

```python
# In APManagerFacade:
def stop_airserv_scan_chain(self, ap_id, frequency):
    """Tab 3: Detach from AirodumpEngine + stop airserv."""
    self.airodump_engine.detach(ap_id)
    self.event_log_service.log(ap_id, "info", "Scan stopped")
    self.airserv_service.stop(ap_id, frequency)
    self.session_manager.cleanup(ap_id, frequency)
```

### Status
| Check | Result |
|---|---|
| Method exists in old APManager? | ✅ Yes |
| **Does new architecture need it?** | **❌ No — replaced by AirodumpEngine.detach()** |

---

## Issue 3: `stop_airserv_ng_remote` — Method Missing (DEPRECATED)

### Old Caller (main_app.py — Tab 3)

```python
if self.ap_manager.stop_airserv_ng_remote(ap_id, selected_freq):
```

### Resolution per AR-2026-001

Replaced by `AirservService.stop()` within the chain:

```python
# In APManagerFacade:
def stop_airserv_scan_chain(self, ap_id, frequency):
    # ... detach engine first ...
    self.airserv_service.stop(ap_id, frequency)  # This is the new AirservService
    self.session_manager.cleanup(ap_id, frequency)
```

### Status
| Check | Result |
|---|---|
| **Does new architecture need it?** | **❌ No — replaced by AirservService.stop() called from facade** |

---

## Issue 4: `_stop_remote_processes` — Private Method Access (RESOLVED)

### Old Caller (main_app.py — Tab 4)

```python
self.ap_manager._stop_remote_processes(
    self.ap_manager.get_ssh_session(ap_id),
    ap_id, frequency, radio_interface, monitor_interface
)
```

### Resolution per AR-2026-001

Replaced by a clean public chain:

```python
# In APManagerFacade:
def stop_full_attack_chain(self, ap_id, frequency):
    """Tab 4: Stop all attack + scan processes for an AP."""
    self.attack_registry.stop_all_for_ap(ap_id)
    self.aireplay_service.stop_all_for_ap(ap_id, frequency)
    self.airodump_engine.detach(ap_id)
    self.airserv_service.stop(ap_id, frequency)
    self.radio_service.remove_monitor_interface(ap_id, frequency)
    self.session_manager.cleanup(ap_id, frequency)
    self.event_log_service.log(ap_id, "info", "Full attack chain stopped")
```

### Status
| Check | Result |
|---|---|
| Private method accessed from outside? | ⚠️ Previously yes |
| **Does new architecture need it?** | **❌ No — replaced by public facade chain** |

---

## New API Surface (AR-2026-001)

The following is the **correct** API that `main_app.py` will use with the new architecture:

### Tab 2: iwinfo (unchanged)
```python
self.ap_manager.get_ap_radios(ap_id)
self.ap_manager.start_iwinfo_scan(ap_id, freq, iface, cb)
self.ap_manager.export_iwinfo_results_to_csv(ap_id, freq, fn)
self.ap_manager.get_iwinfo_archive_for_display(ap_id, freq)
```

### Tab 3: Airserv/Airodump (revised)
```python
self.ap_manager.start_airserv_scan_chain(ap_id, freq, channel, port, ui_callback)
self.ap_manager.stop_airserv_scan_chain(ap_id, freq)
self.ap_manager.export_airodump_results_to_csv(ap_id, freq, fn)
```

### Tab 4: Aireplay Attack (revised)
```python
self.ap_manager.start_full_attack_chain(ap_id, freq, channel, port, deauth_packets, ui_callback)
self.ap_manager.stop_full_attack_chain(ap_id, freq)
self.ap_manager.get_attack_status(ap_id)  # NEW: returns current attack state
self.ap_manager.get_event_log(ap_id)      # NEW: returns event log
```

### App Close (revised)
```python
self.ap_manager.cleanup_all_sessions()
```

---

## Summary of Changes

| Old Method | Status | New Replacement |
|---|---|---|
| `start_airodump_ng_scan(ap_id, freq, ip, port, cb)` | ❌ Deprecated | `AirodumpEngine.attach_callback(ap_id, cb)` |
| `stop_airodump_ng_scan(ap_id, freq)` | ❌ Deprecated | `AirodumpEngine.detach(ap_id)` |
| `stop_airserv_ng_remote(ap_id, freq)` | ❌ Deprecated | `AirservService.stop(ap_id, freq)` |
| `_stop_remote_processes(ssh_mgr, ap_id, freq, radio, mon)` | ❌ Deprecated | `Facade.stop_full_attack_chain(ap_id, freq)` |
| `start_airserv_ng_remote(...)` | ✅ Kept | Renamed → `Facade.start_airserv_scan_chain(...)` |
| `start_airodump_ng_remote(...)` | ❌ Deprecated | Replaced by `AirodumpEngine` |
| `start_aireplay_ng_remote_attack(...)` | ✅ Kept | Renamed → `AireplayService.start_attack(...)` |
| `stop_aireplay_ng_remote_attack(...)` | ✅ Kept | Renamed → `AireplayService.stop_attack(...)` |