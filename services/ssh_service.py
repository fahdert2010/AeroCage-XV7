"""SSHService — SSH connection lifecycle management.

Owns SSH connections (paramiko SSHManager instances) per AP.
Other services use this service to execute commands on remote APs.
SessionManager coordinates lifecycle; SSHService owns the transport.
"""

from typing import Optional, Tuple
import importlib

# Import SSHManager dynamically to avoid circular imports
def _get_ssh_manager_class():
    """Lazy import of SSHManager to avoid circular dependency issues."""
    import sys
    sys.path.insert(0, 'd:\\Aero System\\AeroCage-XV7')
    from ssh_manager import SSHManager
    return SSHManager


class SSHService:
    """SSH connection lifecycle manager.
    
    Owns: SSHManager instances (one per AP)
    Does NOT own: remote processes launched via SSH (those belong to AirservService, AireplayService)
    """
    
    def __init__(self, db_manager):
        self._db_manager = db_manager
        self._connections: dict[int, object] = {}  # ap_id -> SSHManager

    def connect(self, ap_id: int) -> Optional[object]:
        """Establish SSH connection to an AP.
        
        If connection already exists, returns existing one.
        
        Returns:
            SSHManager instance or None on failure
        """
        # Return existing connection
        if ap_id in self._connections:
            mgr = self._connections[ap_id]
            if mgr and hasattr(mgr, 'client') and mgr.client:
                return mgr
            # Connection lost, remove and reconnect
            del self._connections[ap_id]

        # Get AP credentials from DB
        ap_data = self._db_manager.get_access_point_by_id(ap_id)
        if not ap_data:
            print(f"SSHService: AP ID {ap_id} not found in database.")
            return None

        _, name, ip_address, username, password, _ = ap_data
        
        # Create SSH connection
        SSHManager = _get_ssh_manager_class()
        mgr = SSHManager(ip_address, username, password)
        if mgr.connect():
            self._connections[ap_id] = mgr
            print(f"SSHService: Connected to {name} ({ip_address})")
            return mgr
        else:
            print(f"SSHService: Failed to connect to {name} ({ip_address})")
            return None

    def get_connection(self, ap_id: int) -> Optional[object]:
        """Get existing SSH connection for an AP.
        
        Returns:
            SSHManager or None if not connected
        """
        return self._connections.get(ap_id)

    def disconnect(self, ap_id: int) -> bool:
        """Disconnect SSH session for an AP.
        
        Returns:
            True if connection was found and disconnected
        """
        mgr = self._connections.pop(ap_id, None)
        if mgr:
            try:
                mgr.disconnect()
            except Exception as e:
                print(f"SSHService: Error disconnecting AP {ap_id}: {e}")
            return True
        return False

    def disconnect_all(self) -> int:
        """Disconnect all SSH sessions.
        
        Returns:
            Number of sessions disconnected
        """
        ap_ids = list(self._connections.keys())
        for ap_id in ap_ids:
            self.disconnect(ap_id)
        return len(ap_ids)

    def execute(self, ap_id: int, command: str,
                sudo: bool = False, get_pty: bool = False,
                timeout: Optional[int] = None) -> Tuple[Optional[str], Optional[str], int]:
        """Execute a command on a remote AP via SSH.
        
        Auto-connects if not already connected.
        
        Returns:
            Tuple of (stdout, stderr, exit_code)
        """
        mgr = self.get_connection(ap_id)
        if not mgr:
            mgr = self.connect(ap_id)
            if not mgr:
                return None, "SSH connection failed.", -1

        try:
            return mgr.execute_command(command, sudo=sudo, get_pty=get_pty, timeout=timeout)
        except Exception as e:
            return None, str(e), -1

    def is_connected(self, ap_id: int) -> bool:
        """Check if an AP is currently connected."""
        mgr = self._connections.get(ap_id)
        return mgr is not None and hasattr(mgr, 'client') and mgr.client is not None