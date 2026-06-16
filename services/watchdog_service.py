"""WatchdogService — Per-session airodump-ng monitoring.

One watchdog thread per APSession. Monitors airodump-ng process health,
reads CSV data, detects CSV rotation, handles restarts.
Does NOT own airodump-ng process — only monitors it.
"""

import os
import time
import threading
from datetime import datetime
from typing import Optional, Callable


class AirodumpWatchdog:
    """Per-session watchdog that monitors airodump-ng and parses CSV.
    
    Owns: Watchdog thread (one per session)
    Does NOT own: Airodump-ng process, CSV files, callbacks
    
    Detects:
    - Airodump-ng process crash → triggers AirodumpService.restart()
    - CSV rotation → updates file reference
    - Stalled output (parse_interval exceeded)
    - Parse errors (tracks consecutive_errors)
    
    Thread Safety:
    - Uses threading.Lock for _running flag
    - Session existence check before callback dispatch
    - Configurable restart limit
    - Exponential backoff between restarts
    """
    
    # Maximum number of automatic restarts before giving up
    MAX_RESTART_RETRIES: int = 5
    
    def __init__(self, ap_id: int, csv_file: str,
                 callback: Callable, event_log_service,
                 airodump_service):
        self.ap_id = ap_id
        self.csv_file = csv_file
        self.callback = callback          # Called with parsed data → UI
        self._event_log = event_log_service
        self._airodump = airodump_service
        
        # Thread safety lock
        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        
        # Restart management
        self._restart_count: int = 0
        self._max_retries: int = self.MAX_RESTART_RETRIES
        self._base_backoff: float = 1.0   # Initial backoff seconds
        self._max_backoff: float = 60.0   # Maximum backoff seconds
        self._restart_in_progress: bool = False  # Prevent concurrent restarts
        self._session_valid: bool = True   # Set to False when session is cleaned up
        
        # CSV parsing state (survives restarts)
        self.last_read_position: int = 0
        self.consecutive_errors: int = 0
        self.parse_interval: float = 2.0  # seconds between polls
        self.last_parse_at: Optional[datetime] = None
        self.last_data_time: Optional[datetime] = None  # For stall detection

    def start(self) -> bool:
        """Start the watchdog thread.
        
        Returns:
            True if thread was started
        """
        with self._lock:
            if self._running:
                return False
            self._running = True
            self._session_valid = True
        
        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name=f"watchdog-AP{self.ap_id}"
        )
        self._thread.start()
        self._event_log.log(self.ap_id, "info",
            f"Watchdog started for AP {self.ap_id} "
            f"(interval: {self.parse_interval}s, max_retries: {self._max_retries})")
        return True

    def stop(self) -> bool:
        """Stop the watchdog thread gracefully.
        
        Returns:
            True if thread was stopped
        """
        with self._lock:
            was_running = self._running
            self._running = False
            self._session_valid = False
        
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None
        
        self._event_log.log(self.ap_id, "info", "Watchdog stopped")
        return was_running

    def _is_running(self) -> bool:
        """Thread-safe check if watchdog should continue."""
        with self._lock:
            return self._running

    def _mark_session_invalid(self):
        """Mark session as deleted — callbacks will be ignored."""
        with self._lock:
            self._session_valid = False
            self._running = False

    def _is_session_valid(self) -> bool:
        """Check if session is still valid for callbacks."""
        with self._lock:
            return self._session_valid

    def _calculate_backoff(self) -> float:
        """Calculate exponential backoff delay.
        
        Backoff = base * 2^attempt, capped at max_backoff.
        Example: 1, 2, 4, 8, 16, 30, 60, 60...
        """
        delay = self._base_backoff * (2 ** min(self._restart_count, 6))
        return min(delay, self._max_backoff)

    def _restart_airodump_with_backoff(self) -> bool:
        """Attempt restart with concurrency guard and exponential backoff.
        
        Returns:
            True if restart was successful
        """
        with self._lock:
            if self._restart_in_progress:
                self._event_log.log(self.ap_id, "warning",
                    "Restart already in progress, skipping")
                return False
            if not self._session_valid:
                self._event_log.log(self.ap_id, "info",
                    "Session invalid, skipping restart")
                return False
            if self._restart_count >= self._max_retries:
                self._event_log.log(self.ap_id, "error",
                    f"Max restarts reached ({self._max_retries}). "
                    f"Giving up on automatic restart.")
                return False
            self._restart_in_progress = True
        
        try:
            backoff = self._calculate_backoff()
            self._event_log.log(self.ap_id, "info",
                f"Restart attempt {self._restart_count + 1}/{self._max_retries} "
                f"(backoff: {backoff:.1f}s)")
            
            # Wait before attempting restart (backoff)
            time.sleep(backoff)
            
            # Attempt restart
            success = self._airodump.restart(self.ap_id)
            
            with self._lock:
                self._restart_count += 1
            
            if success:
                self._event_log.log(self.ap_id, "restart",
                    f"Airodump-ng restarted successfully "
                    f"(attempt {self._restart_count}/{self._max_retries})")
            else:
                self._event_log.log(self.ap_id, "error",
                    f"Airodump-ng restart FAILED "
                    f"(attempt {self._restart_count}/{self._max_retries})")
            
            return success
        finally:
            with self._lock:
                self._restart_in_progress = False

    def _safe_callback(self, status: str, data: dict):
        """Dispatch callback only if session is still valid."""
        if not self._is_session_valid():
            return  # Session was cleaned up, ignore callback
        try:
            self.callback(status, data)
        except Exception as e:
            self._event_log.log(self.ap_id, "error",
                f"Watchdog callback error: {e}")

    def _get_restart_count(self) -> int:
        """Thread-safe restart count access."""
        with self._lock:
            return self._restart_count

    def _run(self):
        """Main watchdog loop. Runs in a separate thread."""
        while self._is_running():
            try:
                # Step 1: Check airodump-ng process health
                proc_info = self._airodump.get_process_info(self.ap_id)
                if proc_info is None or not proc_info['running']:
                    self._event_log.log(self.ap_id, "warning",
                        "Airodump-ng process died. Restarting...")
                    self._safe_callback("CRASH", {"ap_id": self.ap_id})
                    
                    # Attempt restart with backoff and retry limit
                    if self._restart_airodump_with_backoff():
                        self.last_read_position = 0  # Reset for new process
                        self._safe_callback("RESTARTED", {"ap_id": self.ap_id})
                    else:
                        # Check if we've exhausted retries
                        if self._get_restart_count() >= self._max_retries:
                            self._event_log.log(self.ap_id, "error",
                                "Max restarts reached. Watchdog entering ERROR state.")
                            self._safe_callback("ERROR", {
                                "ap_id": self.ap_id,
                                "message": f"Max restarts ({self._max_retries}) reached"
                            })
                        else:
                            self._safe_callback("ERROR", {
                                "ap_id": self.ap_id,
                                "message": "Restart failed"
                            })
                    continue

                # Step 2: Get current CSV file
                csv_file = self._airodump.get_csv_file(self.ap_id)
                if not csv_file:
                    time.sleep(self.parse_interval)
                    continue

                # Update CSV file reference if it changed
                if csv_file != self.csv_file:
                    self._event_log.log(self.ap_id, "info",
                        f"CSV file changed: {self.csv_file} → {csv_file}")
                    self.csv_file = csv_file
                    self.last_read_position = 0

                # Step 3: Check CSV file exists
                if not os.path.exists(csv_file):
                    time.sleep(self.parse_interval)
                    continue

                # Step 4: Check for CSV rotation (Method A: file size)
                current_size = os.path.getsize(csv_file)
                if current_size < self.last_read_position:
                    self._event_log.log(self.ap_id, "info",
                        f"CSV rotation detected (size: {self.last_read_position} → {current_size})")
                    self._handle_csv_rotation()
                    continue

                # Step 5: Read new data
                if current_size > self.last_read_position:
                    try:
                        with open(csv_file, 'r', encoding='utf-8', errors='ignore') as f:
                            f.seek(self.last_read_position)
                            new_data = f.read()
                            self.last_read_position = f.tell()

                        if new_data:
                            parsed = self._parse_csv_data(new_data)
                            if parsed:
                                self.consecutive_errors = 0
                                self.last_parse_at = datetime.now()
                                self.last_data_time = datetime.now()
                                self.callback("LiveUpdate", parsed)
                            else:
                                # Parsing returned empty — might be partial data
                                pass
                    except Exception as e:
                        self.consecutive_errors += 1
                        if self.consecutive_errors > 10:
                            self._event_log.log(self.ap_id, "warning",
                                f"Too many parse errors ({self.consecutive_errors})")
                        # Don't crash on parse errors
                else:
                    # Step 6: Check for CSV rotation (Method B: scan /tmp)
                    self._check_csv_rotation_external()

                # Step 7: Check for stalled output
                if self.last_data_time:
                    stall_seconds = (datetime.now() - self.last_data_time).total_seconds()
                    if stall_seconds > 60:  # No data for 60 seconds
                        self._event_log.log(self.ap_id, "warning",
                            f"No data received for {int(stall_seconds)}s")
                        self.callback("STALLED", {"ap_id": self.ap_id, 
                            "seconds": stall_seconds})

            except Exception as e:
                self._event_log.log(self.ap_id, "error",
                    f"Watchdog exception: {str(e)}")
            
            time.sleep(self.parse_interval)

    def _handle_csv_rotation(self):
        """Handle CSV rotation by finding the next file in sequence."""
        import glob
        if not self.csv_file:
            return

        prefix = self.csv_file.replace("-01.csv", "").replace("-02.csv", "")
        pattern = f"{prefix}-*.csv"
        existing = sorted(glob.glob(pattern))

        # Find the file with the highest number
        current_num = 0
        if self.csv_file:
            try:
                base = self.csv_file.replace(prefix, "").replace(".csv", "")
                current_num = int(base.replace("-", ""))
            except (ValueError, IndexError):
                pass

        # Switch to the next file
        for f in existing:
            try:
                base = f.replace(prefix, "").replace(".csv", "")
                num = int(base.replace("-", ""))
                if num > current_num:
                    self.csv_file = f
                    self.last_read_position = 0
                    self._event_log.log(self.ap_id, "info",
                        f"Switched to CSV: {f}")
                    return
            except (ValueError, IndexError):
                continue

    def _check_csv_rotation_external(self):
        """Check for new CSV files via Method B (scan /tmp pattern)."""
        import glob
        if not self.csv_file:
            return

        # Extract prefix from current file
        prefix = self.csv_file.rsplit("-", 1)[0]
        if not prefix:
            return

        pattern = f"{prefix}-*.csv"
        existing = glob.glob(pattern)

        for f in existing:
            if f > self.csv_file:  # Higher numbered file exists
                self._event_log.log(self.ap_id, "info",
                    f"New CSV file detected: {f}")
                self.csv_file = f
                self.last_read_position = 0
                return

    def _parse_csv_data(self, csv_data: str) -> Optional[dict]:
        """Parse airodump-ng CSV data into structured format.
        
        Airodump-ng CSV has two sections separated by blank line:
        1. BSSIDs (Access Points)
        2. STATIONS (Clients)
        
        Returns:
            dict keyed by (essid, bssid, channel) with client lists,
            or None if parsing fails
        """
        lines = csv_data.strip().splitlines()
        if not lines:
            return None

        bssids_section = True
        ap_headers = []
        client_headers = []
        aps_raw = []
        clients_raw = []

        for line in lines:
            if not line.strip():
                bssids_section = False
                continue

            if bssids_section:
                if line.startswith("BSSID,"):
                    ap_headers = [h.strip() for h in line.split(',')]
                elif ap_headers:
                    values = [v.strip() for v in line.split(',')]
                    if len(values) == len(ap_headers):
                        aps_raw.append(dict(zip(ap_headers, values)))
            else:
                if line.startswith("Station MAC,"):
                    client_headers = [h.strip() for h in line.split(',')]
                elif client_headers:
                    values = [v.strip() for v in line.split(',')]
                    if len(values) == len(client_headers):
                        clients_raw.append(dict(zip(client_headers, values)))

        # Link clients to their APs
        linked_data = {}
        for ap in aps_raw:
            ap_bssid = ap.get('BSSID', '')
            ap_essid = ap.get('ESSID', '')
            ap_channel = ap.get('Channel', '')
            ap_key = (ap_essid, ap_bssid, ap_channel)
            linked_data[ap_key] = []

            for client in clients_raw:
                if client.get('BSSID') == ap_bssid:
                    linked_data[ap_key].append({
                        "Station MAC": client.get('Station MAC', ''),
                        "Signal": client.get('PWR', ''),
                        "BSSID": client.get('BSSID', ap_bssid)
                    })

        return linked_data if linked_data else None


class WatchdogService:
    """Manages multiple per-session watchdog instances.
    
    Owns: Watchdog threads (one per APSession)
    Does NOT own: Airodump-ng processes, CSV files
    """
    
    def __init__(self, event_log_service, airodump_service):
        self._event_log = event_log_service
        self._airodump = airodump_service
        self._watchdogs: dict[int, AirodumpWatchdog] = {}  # ap_id -> watchdog

    def start(self, ap_id: int, callback: Callable) -> bool:
        """Start a watchdog for an AP session.
        
        Args:
            ap_id: Access Point ID
            callback: Function called with (status, data) updates
            
        Returns:
            True if watchdog was started
        """
        # Stop existing watchdog if any
        if ap_id in self._watchdogs:
            self.stop(ap_id)

        csv_file = self._airodump.get_csv_file(ap_id)
        if not csv_file:
            self._event_log.log(ap_id, "error",
                "Cannot start watchdog: no CSV file for AP")
            return False

        watchdog = AirodumpWatchdog(
            ap_id=ap_id,
            csv_file=csv_file,
            callback=callback,
            event_log_service=self._event_log,
            airodump_service=self._airodump
        )
        
        if watchdog.start():
            self._watchdogs[ap_id] = watchdog
            return True
        return False

    def stop(self, ap_id: int) -> bool:
        """Stop the watchdog for an AP."""
        watchdog = self._watchdogs.pop(ap_id, None)
        if watchdog:
            return watchdog.stop()
        return False

    def is_running(self, ap_id: int) -> bool:
        """Check if watchdog is running for an AP."""
        watchdog = self._watchdogs.get(ap_id)
        return watchdog is not None and watchdog._running

    def get_last_read_position(self, ap_id: int) -> int:
        """Get the last CSV read position for an AP."""
        watchdog = self._watchdogs.get(ap_id)
        if watchdog:
            return watchdog.last_read_position
        return 0

    def get_consecutive_errors(self, ap_id: int) -> int:
        """Get consecutive parse error count for an AP."""
        watchdog = self._watchdogs.get(ap_id)
        if watchdog:
            return watchdog.consecutive_errors
        return 0

    def stop_all(self) -> int:
        """Stop all watchdogs.
        
        Returns:
            Number of watchdogs stopped
        """
        ap_ids = list(self._watchdogs.keys())
        for ap_id in ap_ids:
            self.stop(ap_id)
        return len(ap_ids)