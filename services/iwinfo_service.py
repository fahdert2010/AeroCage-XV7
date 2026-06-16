"""IWInfoService — iwinfo scanning, parsing, archiving.

Shared service for executing iwinfo scans on remote APs.
Short-lived SSH commands — no persistent processes.
"""

import re
import csv
import threading
from typing import Optional, Callable


class IWInfoService:
    """iwinfo scan execution and result management.
    
    Shared service (not per-AP). All operations are short-lived.
    Owns: Nothing (no persistent processes)
    Does NOT own: SSH connections (uses SSHService)
    """
    
    def __init__(self, ssh_service, db_manager):
        self._ssh_service = ssh_service
        self._db_manager = db_manager

    def start_scan(self, ap_id: int, frequency: str,
                   radio_interface: str, callback: Callable) -> bool:
        """Start an iwinfo scan in a background thread.
        
        Args:
            ap_id: Access Point ID
            frequency: Frequency band (e.g., '2.4GHz')
            radio_interface: Radio interface name
            callback: Function called with (status, data)
            
        Returns:
            True if scan was initiated
        """
        def scan_task():
            # Clear previous results
            self._db_manager.clear_iwinfo_scan_results(ap_id, frequency)

            stdout, stderr, exit_code = self._ssh_service.execute(
                ap_id, f"iwinfo {radio_interface} scan"
            )

            if exit_code != 0 or stdout is None:
                if callback:
                    callback("Error", f"iwinfo scan failed: {stderr}")
                return

            # Parse output
            scanned_networks = self._parse_scan_output(stdout)
            current_bssids = {net['BSSID'] for net in scanned_networks}

            # Get previous results for archiving
            previous = self._db_manager.get_iwinfo_scan_results(ap_id, frequency)
            previous_bssids = {res[2] for res in previous}

            # Archive removed networks
            for prev_res in previous:
                if prev_res[2] not in current_bssids:
                    self._db_manager.add_iwinfo_archive_entry(
                        ap_id, frequency,
                        prev_res[1], prev_res[2], prev_res[3], prev_res[4],
                        prev_res[5], prev_res[6], prev_res[7], prev_res[8],
                        'removed'
                    )

            # Store new results
            for net in scanned_networks:
                self._db_manager.add_iwinfo_scan_result(
                    ap_id, frequency,
                    net.get('ESSID'), net.get('BSSID'), net.get('Channel'),
                    net.get('Signal'), net.get('Noise'), net.get('Quality'),
                    net.get('Bitrate'), net.get('Encryption')
                )
                if net['BSSID'] not in previous_bssids:
                    self._db_manager.add_iwinfo_archive_entry(
                        ap_id, frequency,
                        net.get('ESSID'), net.get('BSSID'), net.get('Channel'),
                        net.get('Signal'), net.get('Noise'), net.get('Quality'),
                        net.get('Bitrate'), net.get('Encryption'), 'added'
                    )

            # Return results
            all_results = self._db_manager.get_iwinfo_scan_results(ap_id, frequency)
            if callback:
                callback("Success", all_results)

        thread = threading.Thread(target=scan_task, daemon=True)
        thread.start()
        return True

    def _parse_scan_output(self, output: str) -> list[dict]:
        """Parse raw iwinfo scan output into structured format."""
        networks = []
        current = {}
        lines = output.splitlines()

        for line in lines:
            line = line.strip()
            if line.startswith("Cell"):
                if current:
                    networks.append(current)
                current = {"BSSID": line.split(" - ")[1] if " - " in line else ""}
            elif line.startswith("ESSID:"):
                current["ESSID"] = line.split(": ")[1].strip().strip('"') if ": " in line else ""
            elif line.startswith("Mode:"):
                current["Mode"] = line.split(": ")[1].strip() if ": " in line else ""
            elif line.startswith("Channel:"):
                try:
                    current["Channel"] = int(line.split(": ")[1].split(" ")[0])
                except (ValueError, IndexError):
                    current["Channel"] = 0
            elif line.startswith("Signal:"):
                match = re.search(r'Signal: (-?\d+) dBm', line)
                if match:
                    current["Signal"] = int(match.group(1))
                match = re.search(r'Noise: (-?\d+) dBm', line)
                if match:
                    current["Noise"] = int(match.group(1))
                match = re.search(r'Quality: (\d+)/(\d+)', line)
                if match:
                    current["Quality"] = int(match.group(1)) * 100 // int(match.group(2))
            elif line.startswith("Bit Rate:"):
                current["Bitrate"] = line.split(": ")[1].split(" ")[0] if ": " in line else ""
            elif line.startswith("Encryption:"):
                current["Encryption"] = line.split(": ")[1].strip() if ": " in line else ""

        if current:
            networks.append(current)
        return networks

    def get_results_for_display(self, ap_id: int, frequency: str) -> list[tuple]:
        """Get formatted iwinfo results for UI display."""
        results = self._db_manager.get_iwinfo_scan_results(ap_id, frequency)
        formatted = []
        for res in results:
            formatted.append((
                res[0], res[1], res[2], res[3], res[4],
                res[5], res[6], res[7], res[8]
            ))
        return formatted

    def get_archive_for_display(self, ap_id: int, frequency: str) -> list[tuple]:
        """Get formatted iwinfo archive for UI display."""
        results = self._db_manager.get_iwinfo_archive(ap_id, frequency)
        formatted = []
        for res in results:
            formatted.append((
                res[0], res[1], res[2], res[3], res[4],
                res[5], res[6], res[7], res[8], res[9]
            ))
        return formatted

    def export_to_csv(self, ap_id: int, frequency: str, filename: str) -> bool:
        """Export iwinfo results to CSV file."""
        results = self.get_results_for_display(ap_id, frequency)
        if not results:
            return False

        try:
            with open(filename, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Timestamp", "ESSID", "BSSID", "Channel", "Signal (dBm)",
                    "Noise (dBm)", "Quality (%)", "Bitrate", "Encryption"
                ])
                for row in results:
                    writer.writerow(row)
            return True
        except Exception as e:
            print(f"IWInfoService: Export failed: {e}")
            return False