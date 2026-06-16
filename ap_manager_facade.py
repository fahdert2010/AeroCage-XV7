"""APManagerFacade — True Facade for main_app.py.

Only facade methods are accessible from outside. All services are private.
No bypass of facade logic is possible through public attributes.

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
    """True Facade that provides the old APManager API while using new services.
    
    All services are private. No external code can bypass facade methods.
    Only public facade methods are accessible from outside.
    """
    
    def __init__(self, db_manager):
        self._db_manager = db_manager
        
        # Private services — NOT accessible from outside
        self._event_log = EventLogService()
        self._exclusion_engine = ExclusionEngine()
        self._attack_registry = AttackRegistry()
        self._session_manager = SessionManager(self._event_log)
        self._ssh_service = SSHService(db_manager)
        self._radio_service = RadioService(self._ssh_service)
        self._network_change_tracker = NetworkChangeTracker(db_manager)
        self._iwinfo_service = IWInfoService(self._ssh_service, db_manager)
        self._airserv_service = AirservService(self._ssh_service, self._session_manager)
        self._airodump_service = AirodumpService(self._session_manager)
        self._watchdog_service = WatchdogService(self._event_log, self._airodump_service)
        self._aireplay_service = AireplayService(self._ssh_service, self._session_manager)
        self._scheduler = MultiAPScheduler(self._event_log)
        
        # Track active AP for Tab 4 state (backward compat with main_app.py)
        self._active_airserv_ap_id = None
        self._active_airserv_frequency = None

    # === Public Facade Methods — Tab 2: iwinfo ===

    def get_ap_radios(self, ap_id: int) -> dict:
        return self._radio_service.get_ap_radios(ap_id)

    def start_iwinfo_scan(self, ap_id: int, frequency: str,
                          radio_interface: str, callback: Callable) -> bool:
        return self._iwinfo_service.start_scan(ap_id, frequency, radio_interface, callback)

    def export_iwinfo_results_to_csv(self, ap_id: int, frequency: str,
                                     filename: str) -> bool:
        return self._iwinfo_service.export_to_csv(ap_id, frequency, filename)

    def get_iwinfo_archive_for_display(self, ap_id: int, frequency: str) -> list:
        return self._network_change_tracker.get_archive(ap_id, frequency)

    # === Public Facade Methods — Tab 3: Scan Chain ===

    def start_airserv_scan_chain(self, ap_id: int, frequency: str,
                                  channel: int, port: int, callback: Callable):
        """Start airserv on AP + attach local airodump-ng + watchdog."""
        self._event_log.log(ap_id, "info",
            f"Starting scan chain: AP{ap_id} {frequency} CH{channel} :{port}")
        
        # 1. Prepare session
        session = self._session_manager.prepare(ap_id, frequency)
        
        # 2. Connect SSH
        ssh = self._ssh_service.connect(ap_id)
        if not ssh:
            callback("Error", "SSH connection failed")
            return
        session.ssh_manager = ssh
        
        # 3. Create monitor interface
        session.monitor_interface = self._radio_service.create_monitor_interface(
            ap_id, frequency)
        if not session.monitor_interface:
            callback("Error", "Failed to create monitor interface")
            return
        
        # 4. Start airserv-ng on remote AP
        success = self._airserv_service.start(ap_id, channel, port)
        if success:
            self._event_log.log(ap_id, "info", "Airserv-ng started or already running")
            
            ap_data = self._db_manager.get_access_point_by_id(ap_id)
            remote_ip = ap_data[2] if ap_data else "127.0.0.1"
            
            if not self._airodump_service.start(ap_id, remote_ip, port):
                callback("Error", "Failed to start airodump-ng")
                return
            
            def watchdog_callback(status, data):
                if status in ("LiveUpdate", "RESTARTED"):
                    callback(status, data)
                elif status == "CRASH":
                    self._event_log.log(ap_id, "warning", 
                        "Airodump-ng restarted by watchdog")
                    callback("Info", {"message": "Airodump-ng restarted"})
                elif status == "ERROR":
                    callback("Error", data.get("message", "Watchdog error"))
                elif status == "STALLED":
                    self._event_log.log(ap_id, "warning",
                        f"No data for {data.get('seconds', '?')}s")
            
            if self._watchdog_service.start(ap_id, watchdog_callback):
                self._session_manager.transition_state(ap_id, "scanning")
                self._event_log.log(ap_id, "info", "Scan chain started successfully")
                callback("Success", {
                    "monitor_interface": session.monitor_interface,
                    "pid": session.airserv_process.get('pid') if session.airserv_process else None
                })
            else:
                callback("Error", "Failed to start watchdog")
        else:
            # Airserv already running — still start airodump
            self._event_log.log(ap_id, "info", "Airserv already running, continuing")
            ap_data = self._db_manager.get_access_point_by_id(ap_id)
            remote_ip = ap_data[2] if ap_data else "127.0.0.1"
            
            if not self._airodump_service.start(ap_id, remote_ip, port):
                callback("Error", "Failed to start airodump-ng")
                return
            
            def watchdog_callback(status, data):
                if status in ("LiveUpdate", "RESTARTED"):
                    callback(status, data)
                elif status == "CRASH":
                    callback("Info", {"message": "Airodump-ng restarted"})
            
            if self._watchdog_service.start(ap_id, watchdog_callback):
                self._session_manager.transition_state(ap_id, "scanning")
                callback("Info", {"message": "already running",
                                   "monitor_interface": session.monitor_interface})
            else:
                callback("Error", "Failed to start watchdog")

    def stop_airserv_scan_chain(self, ap_id: int, frequency: str):
        """Stop airserv + detach airodump + stop watchdog.
        Does NOT stop attacks (Requirement 7: only explicit user action).
        """
        self._event_log.log(ap_id, "info", "Stopping scan chain")
        self._watchdog_service.stop(ap_id)
        self._airodump_service.stop(ap_id)
        self._airserv_service.stop(ap_id)
        
        session = self._session_manager.get_session(ap_id)
        if session and not session.aireplay_processes:
            self._radio_service.remove_monitor_interface(ap_id)
        
        self._session_manager.cleanup(ap_id)
        self._event_log.log(ap_id, "info", "Scan chain stopped")

    # === Public Facade Methods — Tab 4: Full Attack Chain ===

    def start_full_attack_chain(self, ap_id: int, frequency: str,
                                 channel: int, port: int,
                                 deauth_packets: int, callback: Callable):
        """Full attack chain: airserv → airodump → filter → attack."""
        self._event_log.log(ap_id, "info", "Starting full attack chain")
        self._active_airserv_ap_id = ap_id
        self._active_airserv_frequency = frequency
        
        session = self._session_manager.prepare(ap_id, frequency)
        
        ssh = self._ssh_service.connect(ap_id)
        if not ssh:
            callback("Error", "SSH connection failed")
            return
        session.ssh_manager = ssh
        
        session.monitor_interface = self._radio_service.create_monitor_interface(
            ap_id, frequency)
        if not session.monitor_interface:
            callback("Error", "Failed to create monitor interface")
            return
        
        self._airserv_service.start(ap_id, channel, port)
        
        ap_data = self._db_manager.get_access_point_by_id(ap_id)
        remote_ip = ap_data[2] if ap_data else "127.0.0.1"
        
        if not self._airodump_service.start(ap_id, remote_ip, port):
            callback("Error", "Failed to start airodump-ng")
            return
        
        def attack_watchdog_callback(status, data):
            if status == "LiveUpdate":
                filtered = self._exclusion_engine.filter_networks(data)
                for (essid, bssid, ch), clients in filtered.items():
                    for client in clients:
                        if client.get('BSSID') != "(not associated)":
                            mac = client.get('Station MAC', '')
                            self._attack_registry.register(ap_id, bssid, mac, None)
                            self._aireplay_service.start_attack(
                                ap_id, bssid, mac, deauth_packets)
                            self._event_log.log(ap_id, "attack",
                                f"Auto-attack: {bssid} → {mac}")
                callback("LiveUpdate", filtered)
            elif status == "RESTARTED":
                self._event_log.log(ap_id, "info", "Airodump restarted, attacks continue")
            elif status == "CRASH":
                callback("Info", {"message": "Airodump-ng restarted"})
            else:
                callback(status, data)
        
        if self._watchdog_service.start(ap_id, attack_watchdog_callback):
            self._session_manager.transition_state(ap_id, "attacking")
            self._event_log.log(ap_id, "info", "Full attack chain started")
            callback("Success", {"monitor_interface": session.monitor_interface})
        else:
            callback("Error", "Failed to start watchdog")

    def stop_full_attack_chain(self, ap_id: int, frequency: str):
        """Stop all scan + attack processes. Does NOT stop attacks unless user requests it."""
        self._event_log.log(ap_id, "info", "Stopping full attack chain")
        self._watchdog_service.stop(ap_id)
        self._airodump_service.stop(ap_id)
        self._airserv_service.stop(ap_id)
        
        session = self._session_manager.get_session(ap_id)
        has_attacks = session and bool(session.aireplay_processes)
        if has_attacks:
            self._event_log.log(ap_id, "warning", "Monitor interface preserved: attacks active")
        else:
            self._radio_service.remove_monitor_interface(ap_id)
        
        self._session_manager.cleanup(ap_id)
        self._event_log.log(ap_id, "info", "Full attack chain stopped")

    def stop_attacks_only(self, ap_id: int, frequency: str):
        """Stop attacks only. Scan continues."""
        stopped = self._attack_registry.stop_all_for_ap(ap_id)
        self._aireplay_service.stop_all_for_ap(ap_id)
        self._radio_service.remove_monitor_interface(ap_id)
        self._session_manager.abandon_orphaned(ap_id)
        self._event_log.log(ap_id, "info", f"User stopped {stopped} attacks. Scan continues.")

    def restart_airodump_only(self, ap_id: int):
        """Restart airodump-ng. Attacks continue unaffected."""
        self._airodump_service.restart(ap_id)
        self._event_log.log(ap_id, "info", "Airodump-ng restarted. Active attacks unaffected.")

    # === Public Facade Methods — Attack Status ===

    def get_attack_status(self, ap_id: int) -> dict:
        attacks = self._attack_registry.get_attacks_for_ap(ap_id)
        return {
            'active_count': len(attacks),
            'attacks': [{'attack_id': a.attack_id, 'bssid': a.bssid,
                         'client_mac': a.client_mac, 'status': a.status}
                        for a in attacks]
        }

    def get_event_log(self, ap_id: int) -> list:
        return self._event_log.get_logs(ap_id)

    # === Public Facade Methods — Export ===

    def export_airodump_results_to_csv(self, ap_id: int, frequency: str,
                                        filename: str) -> bool:
        results = self._db_manager.get_airodump_scan_results(ap_id, frequency)
        if not results:
            return False
        try:
            with open(filename, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(["Timestamp", "AP ESSID", "AP BSSID",
                                 "AP Channel", "Client MAC", "Client Signal"])
                for row in results:
                    writer.writerow(row)
            return True
        except Exception as e:
            print(f"Facade: Export failed: {e}")
            return False

    # === Public Facade Methods — Scheduler ===

    def start_scheduler(self):
        """Start the multi-AP scheduler. Call from main_app.py init."""
        self._scheduler.start()

    def stop_scheduler(self):
        """Stop the multi-AP scheduler."""
        self._scheduler.stop()

    # === Legacy API Compatibility Wrappers ===

    def start_airserv_ng_remote(self, ap_id: int, frequency: str,
                                 radio_interface: str, channel: int,
                                 port: int, callback: Callable) -> bool:
        self.start_airserv_scan_chain(ap_id, frequency, channel, port, callback)
        return True

    def start_airodump_ng_scan(self, ap_id: int, frequency: str,
                                remote_ip: str, port: int,
                                callback: Callable) -> bool:
        """Legacy compatibility: start airodump-ng for existing airserv session."""
        session = self._session_manager.get_or_create_session(ap_id, frequency)
        session.ssh_manager = self._ssh_service.get_connection(ap_id)
        
        if not self._airodump_service.start(ap_id, remote_ip, port):
            callback("Error", "Failed to start airodump-ng")
            return False
        
        def watchdog_callback(status, data):
            if status == "LiveUpdate":
                callback(status, data)
            elif status == "RESTARTED":
                callback("LiveUpdate", {})
            elif status == "CRASH":
                callback("Info", {"message": "Airodump restarted"})
            elif status == "STALLED":
                pass
        
        if self._watchdog_service.start(ap_id, watchdog_callback):
            self._session_manager.transition_state(ap_id, "scanning")
            return True
        
        callback("Error", "Failed to start watchdog")
        return False

    def stop_airodump_ng_scan(self, ap_id: int, frequency: str) -> bool:
        watchdog_stopped = self._watchdog_service.stop(ap_id)
        airodump_stopped = self._airodump_service.stop(ap_id)
        return watchdog_stopped or airodump_stopped

    def stop_airserv_ng_remote(self, ap_id: int, frequency: str) -> bool:
        return self._airserv_service.stop(ap_id)

    def start_airodump_ng_remote(self, ap_id: int, frequency: str,
                                  monitor_interface: str,
                                  callback: Callable) -> bool:
        session = self._session_manager.get_session(ap_id)
        if not session:
            callback("Error", "No active session for AP")
            return False
        
        if session.airserv_process:
            remote_ip = self._get_remote_ip_for_session(ap_id)
            port = session.airserv_process.get('port', 666)
        else:
            callback("Error", "No airserv process running")
            return False
        
        if not self._airodump_service.start(ap_id, remote_ip, port):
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
        
        if self._watchdog_service.start(ap_id, watchdog_callback):
            self._session_manager.transition_state(ap_id, "attacking")
            return True
        
        callback("Error", "Failed to start watchdog")
        return False

    def stop_remote_processes(self, ap_id: int, frequency: str,
                               radio_interface: str = None,
                               monitor_interface: str = None) -> bool:
        """Public replacement for old _stop_remote_processes."""
        self._event_log.log(ap_id, "info", "Stopping remote processes")
        self._watchdog_service.stop(ap_id)
        self._airodump_service.stop(ap_id)
        self._airserv_service.stop(ap_id)
        
        session = self._session_manager.get_session(ap_id)
        if session and not session.aireplay_processes:
            self._radio_service.remove_monitor_interface(ap_id)
        
        self._ssh_service.disconnect(ap_id)
        self._session_manager.cleanup(ap_id)
        
        self._event_log.log(ap_id, "info", "Remote processes stopped")
        return True

    def get_ssh_session(self, ap_id: int) -> Optional[object]:
        return self._ssh_service.get_connection(ap_id)

    def _get_remote_ip_for_session(self, ap_id: int) -> str:
        session = self._session_manager.get_session(ap_id)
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
        return self._aireplay_service.start_attack(
            ap_id, bssid, client_mac, packets, callback)

    def stop_aireplay_ng_remote_attack(self, ap_id: int, frequency: str,
                                        bssid: str, client_mac: str) -> bool:
        return self._aireplay_service.stop_attack(ap_id, bssid, client_mac)

    # === Cleanup ===

    def cleanup_all_sessions(self):
        """Full cleanup across all services."""
        self._event_log.log(0, "system", "Full cleanup initiated")
        self._scheduler.stop()
        self._watchdog_service.stop_all()
        self._attack_registry.stop_all()
        self._aireplay_service.stop_all()
        self._airserv_service.stop_all()
        self._radio_service.cleanup_all()
        self._ssh_service.disconnect_all()
        self._session_manager.cleanup_all()
        self._network_change_tracker.clear_all()
        self._event_log.clear_all()