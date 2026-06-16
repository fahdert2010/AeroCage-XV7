"""RadioService — Remote radio management on APs.

Owns monitor interface lifecycle on remote APs.
Creates, tracks, and removes monitor mode interfaces.
Original radio state is preserved for restoration.
"""

import re
from typing import Optional


class RadioService:
    """Manages wireless radio interfaces on remote APs.
    
    Owns: Monitor interface lifecycle (iw dev add/del via SSH)
    Does NOT own: SSH connections (uses SSHService)
    """
    
    def __init__(self, ssh_service):
        self._ssh_service = ssh_service
        # Track per-AP: monitor interface name and original radio
        self._monitor_interfaces: dict[int, str] = {}
        self._original_radios: dict[int, str] = {}

    def get_ap_radios(self, ap_id: int) -> dict[str, str]:
        """Detect available wireless radios on an AP.
        
        Returns:
            dict like {'2.4GHz': 'wlan0', '5GHz': 'wlan1'}
        """
        stdout, stderr, exit_code = self._ssh_service.execute(ap_id, "iwinfo")
        if exit_code != 0 or stdout is None:
            print(f"RadioService: Error getting AP radios for AP {ap_id}: {stderr}")
            return {}

        radios = {}
        lines = stdout.splitlines()
        current_iface = None
        
        for line in lines:
            match_iface = re.match(r'^(\S+)\s+ESSID:', line)
            if match_iface:
                current_iface = match_iface.group(1)
            elif current_iface and "Channel:" in line:
                if "(2.4" in line:
                    radios['2.4GHz'] = current_iface
                elif "(5." in line:
                    radios['5GHz'] = current_iface
                current_iface = None
        
        return radios

    def create_monitor_interface(self, ap_id: int, radio_interface: str) -> Optional[str]:
        """Create a monitor mode interface on the remote AP.
        
        Args:
            ap_id: Access Point ID
            radio_interface: Radio interface name (e.g., 'wlan0')
            
        Returns:
            Monitor interface name (e.g., 'wlan0mon') or None on failure
        """
        ssh = self._ssh_service
        monitor_name = f"{radio_interface}mon"

        # Step 1: Find physical radio and bring down conflicting interfaces
        stdout_iw, _, _ = ssh.execute(ap_id, "iw dev")
        phy_name = None
        if stdout_iw:
            for line in stdout_iw.splitlines():
                if f"Interface {radio_interface}" in line:
                    # Extract phy number
                    before = stdout_iw.split(f"Interface {radio_interface}")[0]
                    match_phy = re.search(r'phy#(\d+)', before)
                    if match_phy:
                        phy_name = f"phy{match_phy.group(1)}"
                        break

        if phy_name:
            # Bring down and delete existing interfaces on this phy
            stdout_phy, _, _ = ssh.execute(ap_id, 
                f"iw dev | grep -B 3 -A 5 '{phy_name}'")
            if stdout_phy:
                interfaces_to_down = []
                for line in stdout_phy.splitlines():
                    if "Interface" in line and "type" in line:
                        iface_name = line.split()[1]
                        interfaces_to_down.append(iface_name)
                
                for iface in interfaces_to_down:
                    ssh.execute(ap_id, f"ifconfig {iface} down")
                    ssh.execute(ap_id, f"iw dev {iface} del")

        # Step 2: Create monitor interface
        ssh.execute(ap_id, f"iw dev {monitor_name} del")  # Remove existing if any
        _, stderr, ec = ssh.execute(ap_id,
            f"iw dev {radio_interface} interface add {monitor_name} type monitor")

        if ec != 0:
            # Fallback: try setting radio itself to monitor mode
            print(f"RadioService: Failed to create {monitor_name}, trying fallback: {stderr}")
            _, stderr2, ec2 = ssh.execute(ap_id,
                f"iw dev {radio_interface} set type monitor")
            if ec2 == 0:
                self._monitor_interfaces[ap_id] = radio_interface
                self._original_radios[ap_id] = radio_interface
                return radio_interface
            print(f"RadioService: Fallback also failed: {stderr2}")
            return None

        # Step 3: Bring up monitor interface
        _, stderr, ec = ssh.execute(ap_id, f"ifconfig {monitor_name} up")
        if ec != 0:
            print(f"RadioService: Failed to bring up {monitor_name}: {stderr}")
            return None

        self._monitor_interfaces[ap_id] = monitor_name
        self._original_radios[ap_id] = radio_interface
        print(f"RadioService: Created monitor interface {monitor_name} for AP {ap_id}")
        return monitor_name

    def remove_monitor_interface(self, ap_id: int) -> bool:
        """Remove monitor interface and restore original radio.
        
        Returns:
            True if cleanup was performed
        """
        monitor = self._monitor_interfaces.pop(ap_id, None)
        original = self._original_radios.pop(ap_id, None)
        
        if not monitor:
            return False

        ssh = self._ssh_service
        
        # Bring down and delete monitor interface
        ssh.execute(ap_id, f"ifconfig {monitor} down")
        ssh.execute(ap_id, f"iw dev {monitor} del")

        # Restore original radio if different from monitor
        if original and original != monitor:
            ssh.execute(ap_id, f"ifconfig {original} up")

        # Reload wifi config to restore APs
        ssh.execute(ap_id, "wifi reload")
        
        print(f"RadioService: Removed monitor interface {monitor} for AP {ap_id}")
        return True

    def get_monitor_interface(self, ap_id: int) -> Optional[str]:
        """Get the monitor interface name for an AP."""
        return self._monitor_interfaces.get(ap_id)

    def cleanup_all(self) -> int:
        """Remove all monitor interfaces.
        
        Returns:
            Number of interfaces cleaned up
        """
        ap_ids = list(self._monitor_interfaces.keys())
        for ap_id in ap_ids:
            self.remove_monitor_interface(ap_id)
        return len(ap_ids)