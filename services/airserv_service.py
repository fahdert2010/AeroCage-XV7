"""AirservService — Remote airserv-ng lifecycle management.

Per-session ownership: each APSession owns its airserv-ng process on the remote AP.
No global state. Process metadata stored in APSession.airserv_process.
"""

from typing import Optional
from datetime import datetime


class AirservService:
    """Manages airserv-ng lifecycle on remote APs.
    
    Owns: Remote airserv-ng process (via SSH)
    Does NOT own: SSH connection, monitor interface
    
    Process metadata stored in APSession.airserv_process dict:
    {
        'pid': int,
        'port': int,
        'channel': int,
        'started_at': datetime,
        'monitor_interface': str
    }
    """
    
    def __init__(self, ssh_service, session_manager):
        self._ssh_service = ssh_service
        self._session_manager = session_manager

    def start(self, ap_id: int, channel: int, port: int) -> bool:
        """Start airserv-ng on the remote AP.
        
        Requires: monitor interface already created by RadioService.
        
        Returns:
            True if airserv-ng was started successfully
        """
        session = self._session_manager.get_session(ap_id)
        if not session:
            print(f"AirservService: No session found for AP {ap_id}")
            return False

        monitor_iface = session.monitor_interface
        if not monitor_iface:
            print(f"AirservService: No monitor interface for AP {ap_id}")
            return False

        ssh = self._ssh_service

        # Set channel on monitor interface
        ssh.execute(ap_id, f"iw dev {monitor_iface} set channel {channel}")

        # Start airserv-ng in background
        command = (
            f"nohup airserv-ng -p {port} -c {channel} -d {monitor_iface} "
            f"> /dev/null 2>&1 & echo $!"
        )
        stdout, stderr, exit_code = ssh.execute(ap_id, command)

        if exit_code == 0 and stdout and stdout.strip().isdigit():
            pid = int(stdout.strip())
            session.airserv_process = {
                'pid': pid,
                'port': port,
                'channel': channel,
                'started_at': datetime.now(),
                'monitor_interface': monitor_iface
            }
            session.touch()
            print(f"AirservService: Started airserv-ng on AP {ap_id} (PID: {pid}, Port: {port})")
            return True
        else:
            print(f"AirservService: Failed to start airserv-ng on AP {ap_id}: {stderr}")
            return False

    def stop(self, ap_id: int) -> bool:
        """Stop airserv-ng on the remote AP.
        
        Returns:
            True if airserv-ng was stopped or not running
        """
        session = self._session_manager.get_session(ap_id)
        if not session or not session.airserv_process:
            print(f"AirservService: No airserv process for AP {ap_id}")
            return False

        pid = session.airserv_process['pid']
        ssh = self._ssh_service

        stdout, stderr, exit_code = ssh.execute(ap_id, f"kill {pid}")
        if exit_code != 0:
            print(f"AirservService: Error killing airserv-ng (PID {pid}) on AP {ap_id}: {stderr}")
        
        session.airserv_process = None
        session.touch()
        print(f"AirservService: Stopped airserv-ng on AP {ap_id} (PID: {pid})")
        return True

    def stop_all(self) -> int:
        """Stop all airserv-ng processes across all sessions.
        
        Returns:
            Number of processes stopped
        """
        count = 0
        for ap_id in self._session_manager.get_all_session_ids():
            if self.stop(ap_id):
                count += 1
        return count

    def get_status(self, ap_id: int) -> Optional[dict]:
        """Get airserv-ng process info for an AP.
        
        Returns:
            airserv_process dict or None if not running
        """
        session = self._session_manager.get_session(ap_id)
        if session:
            return session.airserv_process
        return None

    def is_running(self, ap_id: int) -> bool:
        """Check if airserv-ng is running for an AP."""
        session = self._session_manager.get_session(ap_id)
        return session is not None and session.airserv_process is not None