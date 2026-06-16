"""SessionManager — Central owner of APSession objects.

Implements AR-2026-002 per-AP isolated session model.
Each APSession owns its complete resource stack independently.
Thread-safe session registry.
"""

import threading
from datetime import datetime
from typing import Optional, Callable


class SessionStatus:
    """Possible session states matching ap_session_design.md FSM."""
    IDLE = "idle"
    SCANNING = "scanning"
    ATTACKING = "attacking"
    MIXED = "mixed"          # scanning + attacking simultaneously
    CRASHED = "crashed"      # airodump-ng process died
    ERROR = "error"          # unrecoverable error
    ORPHANED = "orphaned"    # attacks active but session cleaned
    CLEANING_UP = "cleaning_up"


class APSession:
    """Fully isolated session for a single Access Point.
    
    Each APSession owns:
    - SSH connection
    - Monitor interface (remote)
    - Airserv process (remote)
    - Airodump process (local)
    - CSV file(s)
    - Watchdog thread
    - Aireplay processes (remote)
    - Event log
    - Target registry
    """
    
    def __init__(self, ap_id: int, frequency: str):
        # Identity
        self.ap_id: int = ap_id
        self.frequency: str = frequency
        self.status: str = SessionStatus.IDLE
        self.created_at: datetime = datetime.now()
        self.last_activity: datetime = datetime.now()
        self.restart_counter: int = 0  # Number of airodump-ng restarts
        
        # Remote resources (via SSH)
        self.ssh_manager: Optional[object] = None  # SSHManager instance
        self.monitor_interface: Optional[str] = None
        self.original_radio: Optional[str] = None
        self.airserv_process: Optional[dict] = None  # {pid, port, channel, started_at}
        
        # Local resources (on Kali)
        self.airodump_process: Optional[object] = None  # subprocess.Popen
        self.airodump_csv_file: Optional[str] = None
        self.airodump_watchdog: Optional[object] = None  # WatchdogService reference
        self.watchdog_active: bool = False
        
        # Attack state
        self.aireplay_processes: dict[str, dict] = {}  # key: f"{bssid}:{client_mac}"
        self.target_registry: set = set()  # {(bssid, client_mac), ...}
        
        # Logging
        self.event_log: list = []  # EventLogEntry objects
        self.errors: list = []     # SessionError objects
        
        # For CSV rotation tracking
        self.csv_history: list[dict] = []  # CsvFileInfo objects

    def touch(self):
        """Update last activity timestamp."""
        self.last_activity = datetime.now()

    def __repr__(self) -> str:
        return (f"APSession(AP{self.ap_id}, {self.frequency}, "
                f"status={self.status}, attacks={len(self.aireplay_processes)})")


class SessionManager:
    """Central registry and manager for all APSession objects.
    
    Thread-safe. One session per (ap_id, frequency) pair.
    """
    
    # Threshold for orphaned session warnings
    ORPHAN_WARNING_THRESHOLD = 10
    
    def __init__(self, event_log_service=None):
        self._lock = threading.Lock()
        self._sessions: dict[int, APSession] = {}       # ap_id -> session
        self._orphaned: dict[int, APSession] = {}       # orphaned attacks
        self._event_log = event_log_service             # Optional for warnings

    # === Session Lifecycle ===

    def create_session(self, ap_id: int, frequency: str) -> APSession:
        """Create a new APSession for an AP/frequency pair.
        
        If a session already exists for this AP, it is NOT replaced.
        Use get_or_create_session() or remove_session() first.
        
        Returns:
            The newly created APSession
        """
        with self._lock:
            session = APSession(ap_id, frequency)
            self._sessions[ap_id] = session
            return session

    def get_session(self, ap_id: int) -> Optional[APSession]:
        """Get the active session for an AP.
        
        Returns:
            APSession or None if no session exists
        """
        with self._lock:
            return self._sessions.get(ap_id)

    def get_or_create_session(self, ap_id: int, frequency: str) -> APSession:
        """Get existing session or create new one.
        
        Returns:
            The existing or newly created APSession
        """
        with self._lock:
            if ap_id in self._sessions:
                return self._sessions[ap_id]
            session = APSession(ap_id, frequency)
            self._sessions[ap_id] = session
            return session

    def remove_session(self, ap_id: int) -> bool:
        """Remove a session from the active registry.
        
        Does NOT clean up resources — call cleanup() first.
        
        Returns:
            True if session was found and removed
        """
        with self._lock:
            if ap_id in self._sessions:
                del self._sessions[ap_id]
                return True
            return False

    # === Preparation and Cleanup ===

    def prepare(self, ap_id: int, frequency: str) -> APSession:
        """Prepare a session for use.
        
        Creates session if needed, sets status to idle.
        
        Returns:
            The prepared APSession
        """
        with self._lock:
            # Check for orphaned session first
            if ap_id in self._orphaned:
                session = self._orphaned.pop(ap_id)
                self._sessions[ap_id] = session
                session.status = SessionStatus.IDLE
                return session
            
            session = self.get_or_create_session(ap_id, frequency)
            session.status = SessionStatus.IDLE
            return session

    def transition_state(self, ap_id: int, new_status: str) -> bool:
        """Transition a session to a new state.
        
        Returns:
            True if session exists and was updated
        """
        with self._lock:
            session = self._sessions.get(ap_id)
            if session:
                session.status = new_status
                session.touch()
                return True
            return False

    def cleanup(self, ap_id: int) -> bool:
        """Full cleanup of a session.
        
        Sets status to CLEANING_UP, marks as orphaned if attacks active.
        Caller is responsible for stopping individual services.
        
        Returns:
            True if session was found
        """
        with self._lock:
            session = self._sessions.get(ap_id)
            if not session:
                return False
            
            session.status = SessionStatus.CLEANING_UP
            
            # If attacks are active, move to orphaned instead of deleting
            if session.aireplay_processes:
                session.status = SessionStatus.ORPHANED
                self._orphaned[ap_id] = session
                del self._sessions[ap_id]
                
                # Check threshold and emit warning
                orphan_count = len(self._orphaned)
                if orphan_count >= self.ORPHAN_WARNING_THRESHOLD and self._event_log:
                    self._event_log.log(ap_id, "warning",
                        f"Orphaned session count ({orphan_count}) "
                        f"exceeded threshold ({self.ORPHAN_WARNING_THRESHOLD}). "
                        f"Please stop orphaned attacks to free resources.")
                
                return True
            
            del self._sessions[ap_id]
            return True

    def cleanup_all(self) -> int:
        """Clean up all active sessions.
        
        Sessions with active attacks are moved to orphaned.
        
        Returns:
            Number of sessions cleaned up
        """
        with self._lock:
            ap_ids = list(self._sessions.keys())
            for ap_id in ap_ids:
                self.cleanup(ap_id)
            return len(ap_ids)

    # === Orphaned Sessions ===

    def get_orphaned_sessions(self) -> list[APSession]:
        """Get all orphaned sessions (attacks active but no session manager)."""
        with self._lock:
            return list(self._orphaned.values())

    def abandon_orphaned(self, ap_id: int) -> bool:
        """Remove an orphaned session entirely.
        
        Call this AFTER stopping all orphaned attacks.
        
        Returns:
            True if orphan was found and removed
        """
        with self._lock:
            if ap_id in self._orphaned:
                del self._orphaned[ap_id]
                return True
            return False

    # === Session Queries ===

    def get_all_session_ids(self) -> list[int]:
        """Get list of all active session AP IDs."""
        with self._lock:
            return list(self._sessions.keys())

    def get_all_sessions(self) -> list[APSession]:
        """Get list of all active sessions."""
        with self._lock:
            return list(self._sessions.values())

    def session_count(self) -> int:
        """Get number of active sessions."""
        with self._lock:
            return len(self._sessions)