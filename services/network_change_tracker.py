"""NetworkChangeTracker — Tracks network appearance/disappearance.

Monitors changes in scanned networks over time and stores them in the database.
Provides archive data for UI display.
"""

from typing import Optional
from datetime import datetime


class ChangeReport:
    """Report of network changes detected in an update cycle."""
    
    def __init__(self):
        self.added_networks: list = []
        self.removed_networks: list = []
        self.added_clients: list = []
        self.removed_clients: list = []
        self.changed_networks: list = []


class NetworkChangeTracker:
    """Tracks network and client appearance/disappearance over time.
    
    Shared service (not per-AP): maintains previous state per AP.
    Owns: in-memory network state per AP
    Does NOT own: database (uses DBManager)
    """
    
    def __init__(self, db_manager):
        self._db_manager = db_manager
        # Track known networks per AP: {ap_id: {(bssid, ssid)}}
        self._previous_networks: dict[int, set] = {}

    def update(self, ap_id: int, frequency: str, parsed_data: dict) -> ChangeReport:
        """Process a new scan update and detect changes.
        
        Args:
            ap_id: Access Point ID
            frequency: Frequency band (e.g., '2.4GHz')
            parsed_data: dict keyed by (essid, bssid, channel) with client lists
            
        Returns:
            ChangeReport with all detected changes
        """
        report = ChangeReport()
        
        # Get current set of known networks for this AP
        current_bssids = set()
        current_networks = {}
        
        for (essid, bssid, channel), clients in parsed_data.items():
            if bssid:
                current_bssids.add(bssid)
                current_networks[bssid] = {
                    'essid': essid,
                    'channel': channel,
                    'clients': clients
                }

        # Get previous state
        previous_bssids = self._previous_networks.get(ap_id, set())
        
        # Detect removed networks
        for old_bssid in previous_bssids:
            if old_bssid not in current_bssids:
                # Network disappeared
                self._db_manager.add_iwinfo_archive_entry(
                    ap_id, frequency,
                    '', old_bssid, 0, 0, 0, 0, '', '', 'removed'
                )
                report.removed_networks.append(old_bssid)

        # Detect added/changed networks
        for bssid, net_info in current_networks.items():
            if bssid not in previous_bssids:
                # Network appeared
                try:
                    channel = int(net_info['channel']) if net_info['channel'] else 0
                except (ValueError, TypeError):
                    channel = 0
                    
                self._db_manager.add_iwinfo_archive_entry(
                    ap_id, frequency,
                    net_info['essid'], bssid, channel,
                    0, 0, 0, '', '', 'added'
                )
                report.added_networks.append(bssid)

        # Update previous state
        self._previous_networks[ap_id] = current_bssids

        return report

    def get_archive(self, ap_id: int, frequency: str) -> list[tuple]:
        """Get archive data for UI display.
        
        Returns:
            List of tuples (timestamp, essid, bssid, channel, change_type)
        """
        return self._db_manager.get_iwinfo_archive(ap_id, frequency)

    def clear(self, ap_id: int):
        """Clear tracked state for an AP."""
        self._previous_networks.pop(ap_id, None)

    def clear_all(self):
        """Clear all tracked state."""
        self._previous_networks.clear()