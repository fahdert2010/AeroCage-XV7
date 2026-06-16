"""APManagerFacade — Compatibility layer for main_app.py.

Facade only. No resource ownership. Only delegation to services.
Maintains exact API surface expected by main_app.py while delegating
to the new per-AP session architecture (AR-2026-002).

main_app.py should call ONLY this facade. Never internal services directly.
"""

import csv
from datetime import datetime
from typing import Optional, Callable

from services.session_manager import SessionManager
from services.ssh_service import SSHService
from services.radio_service import RadioService
from services.airserv_service import AirservService
from services.airodump_service import AirodumpService
from services.watchdog_service import WatchdogService
from services.aireplay_service import AireplayService
from services.iwinfo_service import IWInfoService
from services.event_log_service import EventLogService
from services.exclusion_engine import ExclusionEngine
from services.attack_registry import AttackRegistry
from services.network_change_tracker import NetworkChangeTracker
from services.multi_ap_scheduler import MultiAPScheduler


class APManagerFacade:
    """Facade that provides the old APManager API while using new services.
    
    Facade only — delegates to services. No resource ownership.
    """
    
    def __init__(self, db_manager):
        self._db_manager = db_manager
        
        # Initialize services in dependency order
        self.event_log = EventLogService()
        self.exclusion_engine = ExclusionEngine()
        self.attack_registry = AttackRegistry()
        self.session_manager = SessionManager()
        self.ssh_service = SSHService(db_manager)
        self.radio_service = RadioService(self.ssh_service)
        self.network_change_tracker = NetworkChangeTracker(db_manager)
        self.iwinfo_service = IWInfoService(self.ssh_service, db_manager)
        self.airserv_service = AirservService(self.ssh_service, self.session_manager)
        self.airodump_service = AirodumpService(self.session_manager)
        self.watchdog_service = WatchdogService(self.event_log, self.airodump_service)
        self.aireplay_service = AireplayService(self.ssh_service, self.session_manager)
        self.scheduler = MultiAPScheduler(self.event_log)
        
        # Track active AP for Tab 4 state (backward compat with main_app.py)
        self._active_airserv_ap_id = None
        self._active_airserv_frequency = None

    # === Tab 2: iwinfo (unchanged API) ===

    def get_ap_radios(self, ap_id: int) -> dict:
        return self.radio_service.get_ap_radios(ap_id)

    def start_iwinfo_scan(self, ap_id: int, frequency: str,
                          radio_interface: str, callback: Callable) -> bool:
        return self.iwinfo_service.start_scan(ap_id, frequency, radio_interface, callback)

    def export_iwinfo_results_to_csv(self, ap_id: int, frequency: str,
                                     filename: str) -> bool:
        return self.iwinfo_service.export_to_csv(ap_id, frequency, filename)

    def get_iwinfo_archive_for_display(self, ap_id: int, frequency: str) -> list:
        return self.network_change_tracker.get_archive(ap_id, frequency)

    # === Tab 3: Airserv + Airodump (UNIFIED chain) ===

    def start_airserv_scan_chain(self, ap_id: int, frequency: str,
                                  channel: int, port: int, callback: Callable):
        """Start airserv on AP + attach local airodump-ng + watchdog.
        
        This replaces the old two-step:
            start_airserv_ng_remote() + start_airodump_ng_scan()
        """
        self.event_log.log(ap_id, "info",
            f"Starting scan chain: AP{ap_id} {frequency} CH{channel} :{port}")
        
        # 1. Prepare session
        session = self.session_manager.prepare(ap_id, frequency)
        
        # 2. Connect SSH
        ssh = self.ssh_service.connect(ap_id)
        if not ssh:
            callback("Error", "SSH connection failed")
            return
        session.ssh_manager = ssh
        
        # 3. Create monitor interface
        session.monitor_interface = self.radio_service.create_monitor_interface(
            ap_id, frequency)
        if not session.monitor_interface:
            callback("Error", "Failed to create monitor interface")
            return
        
        # 4. Start airserv-ng on remote AP
        def on_airserv_done(success):
            if not success:
                callback("Error", "Failed to start airserv-ng")
                return
            
            self.event_log.log(ap_id, "info", "Airserv-ng ready, starting airodump-ng")
            
            # 5. Start local airodump-ng
            ap_data = self._db_manager.get_access_point_by_id(ap_id)
            remote_ip = ap_data[2] if ap_data else "127.0.0.1"
            
            if not self.airodump_service.start(ap_id, remote_ip, port):
                callback("Error", "Failed to start airodump-ng")
                return
            
            # 6. Start watchdog (parses CSV, calls callback)
            def watchdog_callback(status, data):
                if status == "LiveUpdate" or status == "RESTARTED":
                    callback(status, data)
                elif status == "CRASH":
                    self.event_log.log(ap_id, "warning", 
                        "Airodump-ng restarted by watchdog")
                    callback("Info", {"message": "Airodump-ng restarted"})
                elif status == "ERROR":
                    callback("Error", data.get("message", "Watchdog error"))
                elif status == "STALLED":
                    self.event_log.log(ap_id, "warning",
                        f"No data for {data.get('seconds', '?')}s")
            
            if self.watchdog_service.start(ap_id, watchdog_callback):
                self.session_manager.transition_state(ap_id, "scanning")
                self.event_log.log(ap_id, "info",
                    "Scan chain started successfully")
                callback("Success", {
                    "monitor_interface": session.monitor_interface,
                    "pid": session.airserv_process.get('pid') if session.airserv_process else None
                })
            else:
                callback("Error", "Failed to start watchdog")
        
        # Actually start airserv
        success = self.airserv_service.start(ap_id, channel, port)
        if success:
            # Also handle "already running" case
            self.event_log.log(ap_id, "info", "Airserv-ng started or already running")
            
            ap_data = self._db_manager.get_access_point_by_id(ap_id)
            remote_ip = ap_data[2] if ap_data else "127.0.0.1"
            
            if not self.airodump_service.start(ap_id, remote_ip, port):
                callback("Error", "Failed to start airodump-ng")
                return
            
            def watchdog_callback(status, data):
                if status == "LiveUpdate" or status == "RESTARTED":
                    callback(status, data)
                elif status == "CRASH":
                    self.event_log.log(ap_id, "warning", 
                        "Airodump-ng restarted by watchdog")
                    callback("Info", {"message": "Airodump-ng restarted"})
                elif status == "ERROR":
                    callback("Error", data.get("message", "Watchdog error"))
            
            if self.watchdog_service.start(ap_id, watchdog_callback):
                self.session_manager.transition_state(ap_id, "scanning")
                callback("Success", {
                    "monitor_interface": session.monitor_interface,
                    "pid": session.airserv_process.get('pid') if session.airserv_process else None
                })
            else:
                callback("Error", "Failed to start watchdog")
        else:
            # Check if airserv is already running (common case)
            self.event_log.log(ap_id, "info", "Airserv might already be running, continuing")
            ap_data = self._db_manager.get_access_point_by_id(ap_id)
            remote_ip = ap_data[2] if ap_data else "127.0.0.1"
            
            if not self.airodump_service.start(ap_id, remote_ip, port):
                callback("Error", "Failed to start airodump-ng")
                return
            
            def watchdog_callback(status, data):
                if status == "LiveUpdate" or status == "RESTARTED":
                    callback(status, data)
                elif status == "CRASH":
                    callback("Info", {"message": "Airodump-ng restarted"})
            
            if self.watchdog_service.start(ap_id, watchdog_callback):
                self.session_manager.transition_state(ap_id, "scanning")
                callback("Info", {"message": "already running", 
                                  "monitor_interface": session.monitor_interface})
            else:
                callback("Error", "Failed to start watchdog")

    def stop_airserv_scan_chain(self, ap_id: int, frequency: str):
        """Stop airserv + detach airodump + stop watchdog.
        
        Does NOT stop attacks (Requirement 7: only explicit user action).
        """
        self.event_log.log(ap_id, "info", "Stopping scan chain")
        
        # 1. Stop watchdog (CSV parsing)
        self.watchdog_service.stop(ap_id)
        
        # 2. Stop local airodump-ng
        self.airodump_service.stop(ap_id)
        
        # 3. Stop remote airserv-ng
        self.airserv_service.stop(ap_id)
        
        # 4. Remove monitor interface (only if no active attacks)
        session = self.session_manager.get_session(ap_id)
        if session and not session.aireplay_processes:
            self.radio_service.remove_monitor_interface(ap_id)
        
        # 5. Clean up session (handles orphaned attacks)
        self.session_manager.cleanup(ap_id)
        
        self.event_log.log(ap_id, "info", "Scan chain stopped")

    # === Tab 4: Full Attack Chain ===

    def start_full_attack_chain(self, ap_id: int, frequency: str,
                                 channel: int, port: int,
                                 deauth_packets: int, callback: Callable):
        """Full attack chain: airserv → engine → filter → attack.
        
        Replaces old multi-step process.
        """
        self.event_log.log(ap_id, "info", "Starting full attack chain")
        self._active_airserv_ap_id = ap_id
        self._active_airserv_frequency = frequency
        
        session = self.session_manager.prepare(ap_id, frequency)
        
        # Connect SSH
        ssh = self.ssh_service.connect(ap_id)
        if not ssh:
            callback("Error", "SSH connection failed")
            return
        session.ssh_manager = ssh
        
        # Create monitor interface
        session.monitor_interface = self.radio_service.create_monitor_interface(
            ap_id, frequency)
        if not session.monitor_interface:
            callback("Error", "Failed to create monitor interface")
            return
        
        # Start airserv
        self.airserv_service.start(ap_id, channel, port)
        
        ap_data = self._db_manager.get_access_point_by_id(ap_id)
        remote_ip = ap_data[2] if ap_data else "127.0.0.1"
        
        # Start local airodump-ng
        if not self.airodump_service.start(ap_id, remote_ip, port):
            callback("Error", "Failed to start airodump-ng")
            return
        
        # Start watchdog with attack callback
        def attack_watchdog_callback(status, data):
            if status == "LiveUpdate":
                # Filter through ExclusionEngine
                filtered = self.exclusion_engine.filter_networks(data)
                
                # Auto-launch attacks for new targets
                for (essid, bssid, ch), clients in filtered.items():
                    for client in clients:
                        if client.get('BSSID') != "(not associated)":
                            mac = client.get('Station MAC', '')
                            # Register and start attack
                            self.attack_registry.register(
                                ap_id, bssid, mac, None)
                            self.aireplay_service.start_attack(
                                ap_id, bssid, mac, deauth_packets)
                            self.event_log.log(ap_id, "attack",
                                f"Auto-attack: {bssid} → {mac}")
                
                callback("LiveUpdate", filtered)
            elif status == "RESTARTED":
                # Attacks continue unaffected (Requirement 6)
                self.event_log.log(ap_id, "info",
                    "Airodump restarted, attacks continue")
            elif status == "CRASH":
                callback("Info", {"message": "Airodump-ng restarted"})
            else:
                callback(status, data)
        
        if self.watchdog_service.start(ap_id, attack_watchdog_callback):
            self.session_manager.transition_state(ap_id, "attacking")
            self.event_log.log(ap_id, "info",
                "Full attack chain started")
            callback("Success", {
                "monitor_interface": session.monitor_interface
            })
        else:
            callback("Error", "Failed to start watchdog")

    def stop_full_attack_chain(self, ap_id: int, frequency: str):
        """Stop all scan + attack processes for an AP.
        
        Stops: watchdog, airodump, airserv, monitor interface.
        Does NOT stop attacks unless user explicitly requested it.
        """
        self.event_log.log(ap_id, "info", "Stopping full attack chain")
        
        # Stop watchdog and airodump (safe — attacks are remote)
        self.watchdog_service.stop(ap_id)
        self.airodump_service.stop(ap_id)
        
        # Stop airserv (safe — attacks don't need it)
        self.airserv_service.stop(ap_id)
        
        # Remove monitor interface (⚠️ risky if attacks active)
        session = self.session_manager.get_session(ap_id)
        has_attacks = session and bool(session.aireplay_processes)
        
        if has_attacks:
            self.event_log.log(ap_id, "warning",
                "Monitor interface preserved: {N} attacks still active")
        else:
            self.radio_service.remove_monitor_interface(ap_id)
        
        # Clean up session (moves to orphaned if attacks active)
        self.session_manager.cleanup(ap_id)
        
        self.event_log.log(ap_id, "info",
            "Full attack chain stopped. Attacks continue until explicit stop.")

    def stop_attacks_only(self, ap_id: int, frequency: str):
        """Stop attacks only. Scan continues (Requirement 7: explicit user action)."""
        stopped = self.attack_registry.stop_all_for_ap(ap_id)
        self.aireplay_service.stop_all_for_ap(ap_id)
        
        # Now safe to remove monitor interface
        self.radio_service.remove_monitor_interface(ap_id)
        
        # Clean up orphaned session if any
        self.session_manager.abandon_orphaned(ap_id)
        
        self.event_log.log(ap_id, "info",
            f"User stopped {stopped} attacks. Scan continues.")

    def restart_airodump_only(self, ap_id: int):
        """Restart airodump-ng. Attacks continue unaffected (Requirement 6)."""
        self.airodump_service.restart(ap_id)
        self.event_log.log(ap_id, "info",
            "Airodump-ng restarted. Active attacks unaffected.")

    # === Attack Status ===

    def get_attack_status(self, ap_id: int) -> dict:
        """Get current attack status for an AP."""
        attacks = self.attack_registry.get_attacks_for_ap(ap_id)
        return {
            'active_count': len(attacks),
            'attacks': [{
                'attack_id': a.attack_id,
                'bssid': a.bssid,
                'client_mac': a.client_mac,
                'status': a.status
            } for a in attacks]
        }

    def get_event_log(self, ap_id: int) -> list:
        """Get event log for an AP."""
        return self.event_log.get_logs(ap_id)

    # === Export ===

    def export_airodump_results_to_csv(self, ap_id: int, frequency: str,
                                        filename: str) -> bool:
        """Export airodump-ng results to CSV."""
        results = self._db_manager.get_airodump_scan_results(ap_id, frequency)
        if not results:
            return False
        
        try:
            with open(filename, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Timestamp", "AP ESSID", "AP BSSID", "AP Channel",
                    "Client MAC", "Client Signal"
                ])
                for row in results:
                    writer.writerow(row)
            return True
        except Exception as e:
            print(f"Facade: Export failed: {e}")
            return False

    # === Legacy API compatibility (wrappers for old method names) ===

    def start_airserv_ng_remote(self, ap_id: int, frequency: str,
                                 radio_interface: str, channel: int,
                                 port: int, callback: Callable) -> bool:
        """Legacy wrapper — delegates to start_airserv_scan_chain."""
        self.start_airserv_scan_chain(ap_id, frequency, channel, port, callback)
        return True

    # M1: start_airodump_ng_scan — MISSING METHOD fix
    # Called by main_app.py Tab 3 (lines 532, 545).
    # This was the OLD local airodump-ng scanner.
    # In AR-2026-002, airodump-ng is started automatically as part of
    # start_airserv_scan_chain(). This wrapper is a compatibility shim
    # that allows the old call to work without modifying main_app.py.
    def start_airodump_ng_scan(self, ap_id: int, frequency: str,
                                remote_ip: str, port: int,
                                callback: Callable) -> bool:
        """Legacy compatibility: start airodump-ng for existing airserv session.
        
        In the new architecture, airodump-ng is started automatically by
        start_airserv_scan_chain(). This method is only needed when
        airserv was already running ("already running" callback path).
        
        Delegates to: AirodumpService.start() + WatchdogService.start()
        """
        # Ensure session exists
        session = self.session_manager.get_or_create_session(ap_id, frequency)
        session.ssh_manager = self.ssh_service.get_connection(ap_id)
        
        # Start local airodump-ng
        if not self.airodump_service.start(ap_id, remote_ip, port):
            callback("Error", "Failed to start airodump-ng")
            return False
        
        # Start watchdog to parse CSV and call callback
        def watchdog_callback(status, data):
            if status == "LiveUpdate":
                callback(status, data)
            elif status == "RESTARTED":
                callback("LiveUpdate", {})
            elif status == "CRASH":
                callback("Info", {"message": "Airodump restarted"})
            elif status == "STALLED":
                pass  # Don't propagate stall to old callback
        
        if self.watchdog_service.start(ap_id, watchdog_callback):
            self.session_manager.transition_state(ap_id, "scanning")
            return True
        
        callback("Error", "Failed to start watchdog")
        return False

    # M2: stop_airodump_ng_scan — MISSING METHOD fix
    def stop_airodump_ng_scan(self, ap_id: int, frequency: str) -> bool:
        """Legacy compatibility: stop airodump-ng only.
        
        In the new architecture, delegates to WatchdogService + AirodumpService.
        Does NOT stop airserv (that's stop_airserv_ng_remote's job).
        """
        watchdog_stopped = self.watchdog_service.stop(ap_id)
        airodump_stopped = self.airodump_service.stop(ap_id)
        return watchdog_stopped or airodump_stopped

    # M3: stop_airserv_ng_remote — MISSING METHOD fix
    def stop_airserv_ng_remote(self, ap_id: int, frequency: str) -> bool:
        """Legacy compatibility: stop airserv-ng on remote AP.
        
        In the new architecture, delegates to AirservService.stop().
        """
        return self.airserv_service.stop(ap_id)

    # M4: start_airodump_ng_remote — MISSING METHOD fix
    # Called by main_app.py Tab 4 (line 788).
    # In AR-2026-002, airodump runs LOCALLY on Kali, not remotely on AP.
    # This method starts the local airodump-ng and attaches it to the session.
    def start_airodump_ng_remote(self, ap_id: int, frequency: str,
                                  monitor_interface: str,
                                  callback: Callable) -> bool:
        """Legacy compatibility: start airodump-ng (now always local).
        
        The 'monitor_interface' parameter is ignored — in the new architecture
        the monitor interface is stored in APSession and managed by RadioService.
        
        Delegates to: AirodumpService.start() + WatchdogService.start()
        """
        session = self.session_manager.get_session(ap_id)
        if not session:
            callback("Error", "No active session for AP")
            return False
        
        # Get remote_ip from airserv_process or DB
        if session.airserv_process:
            remote_ip = self._get_remote_ip_for_session(ap_id)
            port = session.airserv_process.get('port', 666)
        else:
            callback("Error", "No airserv process running")
            return False
        
        if not self.airodump_service.start(ap_id, remote_ip, port):
            callback("Error", "Failed to start airodump-ng")
            return False
        
        def watchdog_callback(status, data):
            if status == "LiveUpdate":
                callback(status, data)
            elif status == "RESTARTED":
                callback("LiveUpdate", {})
            elif status == "CRASH":
                callback("Info", {"message": "Airodump restarted"})
            elif status == "ERROR":
                callback("Error", data.get("message", "Watchdog error"))
        
        if self.watchdog_service.start(ap_id, watchdog_callback):
            self.session_manager.transition_state(ap_id, "attacking")
            return True
        
        callback("Error", "Failed to start watchdog")
        return False

    # M5: _stop_remote_processes — MISSING METHOD fix
    # Called by main_app.py Tab 4 (line 922) as a PRIVATE method.
    # This is a public wrapper that replaces the old private method.
    def stop_remote_processes(self, ap_id: int, frequency: str,
                               radio_interface: str = None,
                               monitor_interface: str = None) -> bool:
        """Public replacement for old _stop_remote_processes.
        
        Stops: watchdog, airodump, airserv, monitor interface, SSH.
        Does NOT stop attacks (Requirement 7).
        
        This is the clean version of what main_app.py was doing by
        calling the old private _stop_remote_processes method.
        """
        self.event_log.log(ap_id, "info", "Stopping remote processes (legacy call)")
        
        self.watchdog_service.stop(ap_id)
        self.airodump_service.stop(ap_id)
        self.airserv_service.stop(ap_id)
        
        # Remove monitor interface (only if no active attacks)
        session = self.session_manager.get_session(ap_id)
        if session and not session.aireplay_processes:
            self.radio_service.remove_monitor_interface(ap_id)
        
        # Disconnect SSH
        self.ssh_service.disconnect(ap_id)
        
        # Clean up session
        self.session_manager.cleanup(ap_id)
        
        self.event_log.log(ap_id, "info", "Remote processes stopped")
        return True

    # M6: get_ssh_session — MISSING METHOD fix
    # Called by main_app.py Tab 4 (line 923) to get SSH manager for _stop_remote_processes.
    # With M5 fixed, this is no longer needed for stop. But provide it for safety.
    def get_ssh_session(self, ap_id: int) -> Optional[object]:
        """Legacy compatibility: get SSH session for an AP.
        
        Returns the raw SSHManager for backward compatibility.
        New code should use SSHService directly.
        """
        return self.ssh_service.get_connection(ap_id)

    def _get_remote_ip_for_session(self, ap_id: int) -> str:
        """Helper: extract remote IP from session or DB."""
        session = self.session_manager.get_session(ap_id)
        if session and session.ssh_manager:
            try:
                return session.ssh_manager.hostname
            except AttributeError:
                pass
        ap_data = self._db_manager.get_access_point_by_id(ap_id)
        return ap_data[2] if ap_data else "127.0.0.1"

    def start_aireplay_ng_remote_attack(self, ap_id: int, frequency: str,
                                         monitor_interface: str, bssid: str,
                                         client_mac: str, attack_type: str,
                                         packets: int, callback: Callable) -> bool:
        """Legacy wrapper for launching a single attack."""
        return self.aireplay_service.start_attack(
            ap_id, bssid, client_mac, packets, callback)

    def stop_aireplay_ng_remote_attack(self, ap_id: int, frequency: str,
                                        bssid: str, client_mac: str) -> bool:
        """Legacy wrapper for stopping a single attack."""
        return self.aireplay_service.stop_attack(ap_id, bssid, client_mac)

    # === Cleanup ===

    def cleanup_all_sessions(self):
        """Full cleanup across all services."""
        self.event_log.log(0, "system", "Full cleanup initiated")
        
        self.scheduler.stop()
        self.watchdog_service.stop_all()
        self.attack_registry.stop_all()
        self.aireplay_service.stop_all()
        self.airserv_service.stop_all()
        self.radio_service.cleanup_all()
        self.ssh_service.disconnect_all()
        self.session_manager.cleanup_all()
        self.network_change_tracker.clear_all()
        self.event_log.clear_all()