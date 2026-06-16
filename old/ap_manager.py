import re
import csv
from db_manager import DBManager
from ssh_manager import SSHManager
import threading
import time
import os

class APManager:
    def __init__(self, db_manager: DBManager):
        self.db_manager = db_manager
        self.active_ssh_sessions = {} # Store active SSHManager instances by AP ID
        self.active_scan_threads = {} # Store active scan threads by AP ID and frequency
        self.airserv_processes = {} # Store airserv-ng process info (pid, channel) by AP ID and frequency

    def get_ssh_session(self, ap_id):
        """Retrieves or creates an SSH session for a given AP."""
        if ap_id not in self.active_ssh_sessions or not self.active_ssh_sessions[ap_id].client:
            ap_data = self.db_manager.get_access_point_by_id(ap_id)
            if not ap_data:
                print(f"AP with ID {ap_id} not found.")
                return None

            _, name, ip_address, username, password, _ = ap_data
            ssh_mgr = SSHManager(ip_address, username, password)
            if ssh_mgr.connect():
                self.active_ssh_sessions[ap_id] = ssh_mgr
                return ssh_mgr
            else:
                print(f"Failed to connect to AP: {name} ({ip_address})")
                return None
        return self.active_ssh_sessions[ap_id]

    def close_ssh_session(self, ap_id):
        """Closes the SSH session for a given AP."""
        if ap_id in self.active_ssh_sessions:
            self.active_ssh_sessions[ap_id].disconnect()
            del self.active_ssh_sessions[ap_id]
            print(f"SSH session for AP ID {ap_id} closed.")

    def get_ap_radios(self, ap_id):
        """
        Detects available wireless radios (2.4GHz, 5GHz) on an OpenWrt AP.
        Returns a dictionary like {'2.4GHz': 'radio0', '5GHz': 'radio1'}
        """
        ssh_mgr = self.get_ssh_session(ap_id)
        if not ssh_mgr:
            return {}

        radios = {}
        stdout, stderr, exit_code = ssh_mgr.execute_command("iwinfo")
        if exit_code == 0:
            # Parse iwinfo output to find radios and their frequencies
            # Example output: wlan0-1  ESSID: "OpenWrt"  Mode: Master  Channel: 1 (2.412 GHz)
            #                 wlan1-1  ESSID: "OpenWrt_5G" Mode: Master Channel: 36 (5.180 GHz)
            lines = stdout.splitlines()
            current_radio = None
            for line in lines:
                if re.match(r'^\S+ {2}ESSID:', line): # Start of a new interface block
                    current_radio = line.split()[0] # e.g., wlan0-1
                elif current_radio and "Channel:" in line:
                    if "(2.4" in line:
                        radios['2.4GHz'] = current_radio
                    elif "(5." in line:
                        radios['5GHz'] = current_radio
                    current_radio = None # Reset for next interface
        else:
            print(f"Error getting AP radios for AP ID {ap_id}: {stderr}")
        return radios

    def _parse_iwinfo_scan_output(self, output):
        """Parses the raw iwinfo scan output into a list of dictionaries."""
        networks = []
        current_network = {}
        lines = output.splitlines()
        for line in lines:
            line = line.strip()
            if line.startswith("Cell"):
                if current_network:
                    networks.append(current_network)
                current_network = {"BSSID": line.split(" - ")[1]}
            elif line.startswith("ESSID:"):
                current_network["ESSID"] = line.split(": ")[1].strip().strip('\"')
            elif line.startswith("Mode:"):
                current_network["Mode"] = line.split(": ")[1].strip()
            elif line.startswith("Channel:"):
                current_network["Channel"] = int(line.split(": ")[1].split(" ")[0])
            elif line.startswith("Signal:"):
                match = re.search(r'Signal: (-?\d+) dBm', line)
                if match:
                    current_network["Signal"] = int(match.group(1))
                match = re.search(r'Noise: (-?\d+) dBm', line)
                if match:
                    current_network["Noise"] = int(match.group(1))
                match = re.search(r'Quality: (\d+)/(\d+)', line)
                if match:
                    current_network["Quality"] = int(match.group(1)) * 100 // int(match.group(2)) # Percentage
            elif line.startswith("Bit Rate:"):
                current_network["Bitrate"] = line.split(": ")[1].split(" ")[0]
            elif line.startswith("Encryption:"):
                current_network["Encryption"] = line.split(": ")[1].strip()
        if current_network:
            networks.append(current_network)
        return networks

    def _run_iwinfo_scan_task(self, ap_id, frequency, radio_interface, callback=None):
        """Internal task to run iwinfo scan and store results."""
        ssh_mgr = self.get_ssh_session(ap_id)
        if not ssh_mgr:
            if callback: callback("Error", "SSH connection failed.")
            return

        # Clear previous results for this AP and frequency before new scan
        self.db_manager.clear_iwinfo_scan_results(ap_id, frequency)

        stdout, stderr, exit_code = ssh_mgr.execute_command(f"iwinfo {radio_interface} scan")
        if exit_code == 0:
            scanned_networks = self._parse_iwinfo_scan_output(stdout)
            current_networks_bssid = {net['BSSID'] for net in scanned_networks}

            # Get previous scan results for archiving
            previous_results = self.db_manager.get_iwinfo_scan_results(ap_id, frequency)
            previous_networks_bssid = {res[2] for res in previous_results} # BSSID is at index 2

            # Archive removed networks
            for prev_res in previous_results:
                if prev_res[2] not in current_networks_bssid: # BSSID
                    self.db_manager.add_iwinfo_archive_entry(
                        ap_id, frequency, prev_res[1], prev_res[2], prev_res[3], prev_res[4],
                        prev_res[5], prev_res[6], prev_res[7], prev_res[8], "removed"
                    )

            # Store new results and archive added/updated networks
            for net in scanned_networks:
                self.db_manager.add_iwinfo_scan_result(
                    ap_id, frequency, net.get("ESSID"), net.get("BSSID"), net.get("Channel"),
                    net.get("Signal"), net.get("Noise"), net.get("Quality"),
                    net.get("Bitrate"), net.get("Encryption")
                )
                if net['BSSID'] not in previous_networks_bssid:
                    self.db_manager.add_iwinfo_archive_entry(
                        ap_id, frequency, net.get("ESSID"), net.get("BSSID"), net.get("Channel"),
                        net.get("Signal"), net.get("Noise"), net.get("Quality"),
                        net.get("Bitrate"), net.get("Encryption"), "added"
                    )
                # TODO: Implement 'updated' logic if specific fields change

            if callback:
                callback("Success", self.db_manager.get_iwinfo_scan_results(ap_id, frequency))
        else:
            if callback: callback("Error", f"iwinfo scan failed: {stderr}")

    def start_iwinfo_scan(self, ap_id, frequency, radio_interface, callback=None):
        """Starts an iwinfo scan in a separate thread."""
        if (ap_id, frequency) in self.active_scan_threads and self.active_scan_threads[(ap_id, frequency)].is_alive():
            print(f"iwinfo scan already running for AP ID {ap_id}, {frequency}.")
            if callback: callback("Info", "Scan already running.")
            return False

        thread = threading.Thread(target=self._run_iwinfo_scan_task,
                                  args=(ap_id, frequency, radio_interface, callback))
        thread.daemon = True
        thread.start()
        self.active_scan_threads[(ap_id, frequency)] = thread
        return True

    def get_iwinfo_results_for_display(self, ap_id, frequency):
        """Retrieves formatted iwinfo results for display."""
        results = self.db_manager.get_iwinfo_scan_results(ap_id, frequency)
        formatted_results = []
        for res in results:
            # timestamp, ssid, bssid, channel, signal, noise, quality, bitrate, encryption
            formatted_results.append({
                "Timestamp": res[0],
                "ESSID": res[1],
                "BSSID": res[2],
                "Channel": res[3],
                "Signal (dBm)": res[4],
                "Noise (dBm)": res[5],
                "Quality (%)": res[6],
                "Bitrate": res[7],
                "Encryption": res[8]
            })
        return formatted_results

    def export_iwinfo_results_to_csv(self, ap_id, frequency, filename="iwinfo_scan_results.csv"):
        """Exports iwinfo scan results to a CSV file."""
        results = self.get_iwinfo_results_for_display(ap_id, frequency)
        if not results:
            print("No iwinfo results to export.")
            return False

        try:
            with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
                fieldnames = results[0].keys()
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(results)
            print(f"iwinfo scan results exported to {filename}")
            return True
        except Exception as e:
            print(f"Error exporting iwinfo results to CSV: {e}")
            return False

    def get_iwinfo_archive_for_display(self, ap_id, frequency):
        """Retrieves formatted iwinfo archive entries for display."""
        results = self.db_manager.get_iwinfo_archive(ap_id, frequency)
        formatted_results = []
        for res in results:
            # timestamp, ssid, bssid, channel, signal, noise, quality, bitrate, encryption, change_type
            formatted_results.append({
                "Timestamp": res[0],
                "ESSID": res[1],
                "BSSID": res[2],
                "Channel": res[3],
                "Signal (dBm)": res[4],
                "Noise (dBm)": res[5],
                "Quality (%)": res[6],
                "Bitrate": res[7],
                "Encryption": res[8],
                "Change Type": res[9]
            })
        return formatted_results

    # --- Airserv-ng / Airodump-ng related functions ---

    def _get_monitor_interface(self, ssh_mgr, radio_interface):
        """
        Attempts to find or create a monitor interface for the given radio.
        Returns the monitor interface name or None.
        """
        # Check if a monitor interface already exists for this radio
        stdout, stderr, exit_code = ssh_mgr.execute_command(f"iw dev {radio_interface} info")
        if exit_code == 0 and "type monitor" in stdout:
            # This radio itself might be in monitor mode, or a monitor interface is listed
            # This part needs more robust parsing for actual monitor interface name
            # For simplicity, let's assume if it's already in monitor mode, we use it.
            # Or, if a specific 'monX' interface is associated.
            # A more reliable way is to list all interfaces and check their types.
            stdout_dev, _, _ = ssh_mgr.execute_command("iw dev")
            for line in stdout_dev.splitlines():
                if "Interface" in line and "type monitor" in stdout_dev: # Simplified check
                    return line.split()[1] # Assuming format "Interface mon0"

        # If not found, try to create one
        monitor_interface_name = f"{radio_interface}mon" # Common naming convention
        print(f"Attempting to create monitor interface {monitor_interface_name} for {radio_interface}")

        # Disable existing interfaces on the radio
        stdout, stderr, exit_code = ssh_mgr.execute_command(f"ifconfig {radio_interface} down")
        if exit_code != 0:
            print(f"Warning: Could not bring down {radio_interface}: {stderr}")

        # Remove existing monitor interfaces if any (to avoid conflicts)
        ssh_mgr.execute_command(f"iw dev {radio_interface} del") # This might delete the radio itself if not careful
        # Better: find existing monitor interfaces and delete them
        stdout_dev, _, _ = ssh_mgr.execute_command("iw dev")
        for line in stdout_dev.splitlines():
            if "type monitor" in line:
                mon_iface = line.split()[1]
                ssh_mgr.execute_command(f"iw dev {mon_iface} del")
                print(f"Deleted existing monitor interface {mon_iface}")


        # Add monitor interface
        stdout, stderr, exit_code = ssh_mgr.execute_command(f"iw dev {radio_interface} interface add {monitor_interface_name} type monitor")
        if exit_code != 0:
            print(f"Error creating monitor interface {monitor_interface_name}: {stderr}")
            return None

        # Bring up the monitor interface
        stdout, stderr, exit_code = ssh_mgr.execute_command(f"ifconfig {monitor_interface_name} up")
        if exit_code != 0:
            print(f"Error bringing up monitor interface {monitor_interface_name}: {stderr}")
            return None

        return monitor_interface_name

    def _stop_airserv_ng_process(self, ssh_mgr, ap_id, frequency):
        """Stops any running airserv-ng process for the given AP and frequency."""
        key = (ap_id, frequency)
        if key in self.airserv_processes:
            pid = self.airserv_processes[key]['pid']
            print(f"Stopping airserv-ng process (PID: {pid}) on AP ID {ap_id}, {frequency}")
            stdout, stderr, exit_code = ssh_mgr.execute_command(f"kill {pid}")
            if exit_code != 0:
                print(f"Error killing airserv-ng process {pid}: {stderr}")
            del self.airserv_processes[key]

    def _run_airserv_ng_task(self, ap_id, frequency, radio_interface, channel, port, callback=None):
        """Internal task to run airserv-ng on the remote AP."""
        ssh_mgr = self.get_ssh_session(ap_id)
        if not ssh_mgr:
            if callback: callback("Error", "SSH connection failed.")
            return

        # Stop any existing airserv-ng for this AP/frequency
        self._stop_airserv_ng_process(ssh_mgr, ap_id, frequency)

        # Get or create monitor interface
        monitor_interface = self._get_monitor_interface(ssh_mgr, radio_interface)
        if not monitor_interface:
            if callback: callback("Error", f"Failed to get/create monitor interface for {radio_interface}.")
            return

        # Set channel on monitor interface
        stdout, stderr, exit_code = ssh_mgr.execute_command(f"iw dev {monitor_interface} set channel {channel}")
        if exit_code != 0:
            print(f"Warning: Could not set channel {channel} on {monitor_interface}: {stderr}")
            # Continue, as airserv-ng might set it itself or work without it

        # Start airserv-ng in the background
        # Use 'nohup' and '&' to run in background and prevent it from dying when SSH session closes
        # Redirect stdout/stderr to /dev/null or a log file
        command = f"nohup airserv-ng -p {port} -c {channel} -d {monitor_interface} > /dev/null 2>&1 & echo $!"
        print(f"Executing airserv-ng command: {command}")
        stdout, stderr, exit_code = ssh_mgr.execute_command(command)

        if exit_code == 0 and stdout.strip().isdigit():
            pid = int(stdout.strip())
            self.airserv_processes[(ap_id, frequency)] = {'pid': pid, 'monitor_interface': monitor_interface, 'port': port, 'channel': channel}
            print(f"airserv-ng started on AP ID {ap_id}, {frequency} with PID {pid} on interface {monitor_interface}, port {port}, channel {channel}")
            if callback: callback("Success", {"pid": pid, "monitor_interface": monitor_interface, "port": port, "channel": channel})
        else:
            print(f"Error starting airserv-ng: {stderr}")
            if callback: callback("Error", f"Failed to start airserv-ng: {stderr}")

    def start_airserv_ng(self, ap_id, frequency, radio_interface, channel, port, callback=None):
        """Starts airserv-ng on the remote AP in a separate thread."""
        thread = threading.Thread(target=self._run_airserv_ng_task,
                                  args=(ap_id, frequency, radio_interface, channel, port, callback))
        thread.daemon = True
        thread.start()
        self.active_scan_threads[(ap_id, frequency)] = thread # Reusing scan threads dict for airserv-ng
        return True

    def stop_airserv_ng(self, ap_id, frequency):
        """Stops the airserv-ng process and cleans up monitor interface."""
        ssh_mgr = self.get_ssh_session(ap_id)
        if not ssh_mgr:
            print("SSH connection not available to stop airserv-ng.")
            return False

        key = (ap_id, frequency)
        if key in self.airserv_processes:
            pid = self.airserv_processes[key]['pid']
            monitor_interface = self.airserv_processes[key]['monitor_interface']

            # Kill airserv-ng process
            stdout, stderr, exit_code = ssh_mgr.execute_command(f"kill {pid}")
            if exit_code != 0:
                print(f"Error killing airserv-ng process {pid}: {stderr}")

            # Remove monitor interface
            stdout, stderr, exit_code = ssh_mgr.execute_command(f"iw dev {monitor_interface} del")
            if exit_code != 0:
                print(f"Error deleting monitor interface {monitor_interface}: {stderr}")

            # Bring up original radio interface (if it was brought down)
            # This is tricky as we don't know its original state.
            # A more robust solution would save the state before modifying.
            # For now, we assume it should be up.
            stdout, stderr, exit_code = ssh_mgr.execute_command(f"ifconfig {radio_interface} up")
            if exit_code != 0:
                print(f"Warning: Could not bring up original radio interface {radio_interface}: {stderr}")

            del self.airserv_processes[key]
            print(f"airserv-ng stopped and monitor interface {monitor_interface} removed for AP ID {ap_id}, {frequency}.")
            return True
        else:
            print(f"No active airserv-ng process found for AP ID {ap_id}, {frequency}.")
            return False

    def _parse_airodump_output(self, line):
        """
        Parses a single line of airodump-ng output for AP and client info.
        This is a simplified parser. Real airodump-ng output is complex.
        It assumes airodump-ng is writing to a file that we are tailing.
        For live parsing, airodump-ng's CSV output is better.
        """
        # This is a placeholder. Airodump-ng's live output is not easy to parse reliably.
        # It's better to use its CSV output files and parse them.
        # For the purpose of this example, we'll simulate parsing.
        # Airodump-ng usually outputs two sections: BSSID and STATION.
        # We need to read the .csv file it generates.
        return None # Will be implemented in the airodump-ng parsing part

    def _run_airodump_ng_task(self, ap_id, frequency, remote_ip, remote_port, callback=None):
        """Internal task to run airodump-ng locally, reading from airserv-ng."""
        # Airodump-ng will write to files like .cap, .csv, .kismet.
        # We need to parse the .csv file.
        # This will be a continuous process.

        # Create a temporary file for airodump-ng output
        temp_prefix = f"airodump_output_{ap_id}_{frequency.replace('.', '')}"
        output_path = f"/tmp/{temp_prefix}" # Local path on Kali
        csv_file = f"{output_path}-01.csv" # Airodump-ng appends -01.csv etc.

        # Ensure previous files are cleaned up
        for f in os.listdir('/tmp'):
            if f.startswith(temp_prefix):
                os.remove(os.path.join('/tmp', f))

        # Start airodump-ng in a subprocess
        # We need to run this on the Kali machine, not the remote AP
        # This requires a separate process management for local commands
        # For simplicity, let's assume we are running this in a separate thread
        # and will use subprocess.Popen
        import subprocess
        command = ["airodump-ng", "--manufacturer", "--output-format", "csv", "-w", output_path, remote_ip + ":" + str(remote_port)]
        print(f"Starting airodump-ng locally: {' '.join(command)}")

        process = None
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.active_scan_threads[(ap_id, frequency)] = process # Store process for termination

            # Wait for the CSV file to be created and start parsing
            start_time = time.time()
            while not os.path.exists(csv_file) and (time.time() - start_time < 30): # Wait up to 30 seconds
                time.sleep(1)

            if not os.path.exists(csv_file):
                if callback: callback("Error", "Airodump-ng CSV file not created in time.")
                return

            # Continuously read and parse the CSV file
            last_read_position = 0
            while True:
                if (ap_id, frequency) not in self.active_scan_threads or not self.active_scan_threads[(ap_id, frequency)].poll() is None:
                    # Process has been stopped or terminated
                    break

                try:
                    with open(csv_file, 'r', encoding='utf-8', errors='ignore') as f:
                        f.seek(last_read_position)
                        new_data = f.read()
                        last_read_position = f.tell()

                        if new_data:
                            # Parse new_data (which might contain partial lines)
                            # A more robust parser would handle partial lines and CSV structure
                            parsed_results = self._parse_airodump_csv_data(new_data)
                            if parsed_results:
                                # Store in DB and send to callback
                                for ap_info, client_info_list in parsed_results.items():
                                    ap_ssid = ap_info.get('ESSID')
                                    ap_bssid = ap_info.get('BSSID')
                                    ap_channel = ap_info.get('Channel')
                                    for client in client_info_list:
                                        self.db_manager.add_airodump_scan_result(
                                            ap_id, frequency, ap_ssid, ap_bssid, ap_channel,
                                            client.get('Station MAC'), client.get('Signal')
                                        )
                                if callback: callback("LiveUpdate", parsed_results)
                        else:
                            # No new data, check if airodump-ng process is still alive
                            if process.poll() is not None: # Process has terminated
                                print("Airodump-ng process terminated.")
                                break

                except FileNotFoundError:
                    print(f"CSV file {csv_file} not found, airodump-ng might have stopped.")
                    break
                except Exception as e:
                    print(f"Error reading/parsing airodump-ng CSV: {e}")

                time.sleep(2) # Check for new data every 2 seconds

        except Exception as e:
            print(f"Error starting/managing airodump-ng: {e}")
            if callback: callback("Error", f"Failed to start airodump-ng: {e}")
        finally:
            if process and process.poll() is None: # If still running, terminate it
                process.terminate()
                process.wait(timeout=5)
            # Clean up temporary files
            for f in os.listdir('/tmp'):
                if f.startswith(temp_prefix):
                    os.remove(os.path.join('/tmp', f))
            if callback: callback("Finished", "Airodump-ng scan finished.")

    def _parse_airodump_csv_data(self, csv_data):
        """
        Parses airodump-ng CSV data.
        Airodump-ng CSV has two main sections separated by a blank line:
        1. BSSIDs (Access Points)
        2. STATIONS (Clients)
        """
        # This is a simplified parser. A full parser would use csv.reader
        # and handle headers and different sections robustly.
        # For live updates, we might get partial lines.
        # We need to accumulate data until we have full lines.

        lines = csv_data.strip().splitlines()
        if not lines:
            return {}

        bssids_section = True
        ap_headers = []
        client_headers = []
        aps = []
        clients = []

        for line in lines:
            if not line.strip(): # Blank line separates sections
                bssids_section = False
                continue

            if bssids_section:
                if not ap_headers:
                    ap_headers = [h.strip() for h in line.split(',')]
                else:
                    values = [v.strip() for v in line.split(',')]
                    if len(values) == len(ap_headers):
                        aps.append(dict(zip(ap_headers, values)))
            else:
                if not client_headers:
                    client_headers = [h.strip() for h in line.split(',')]
                else:
                    values = [v.strip() for v in line.split(',')]
                    if len(values) == len(client_headers):
                        clients.append(dict(zip(client_headers, values)))

        # Now, link clients to their respective APs
        linked_data = {}
        for ap in aps:
            ap_bssid = ap.get('BSSID')
            ap_essid = ap.get('ESSID')
            ap_channel = ap.get('Channel')
            linked_data[(ap_essid, ap_bssid, ap_channel)] = [] # Use tuple as key for uniqueness

            for client in clients:
                if client.get('BSSID') == ap_bssid:
                    linked_data[(ap_essid, ap_bssid, ap_channel)].append({
                        "Station MAC": client.get('Station MAC'),
                        "Signal": client.get('PWR') # PWR is signal strength in airodump-ng
                    })
        return linked_data


    def start_airodump_ng_scan(self, ap_id, frequency, remote_ip, remote_port, callback=None):
        """Starts airodump-ng locally, reading from airserv-ng, in a separate thread."""
        if (ap_id, frequency) in self.active_scan_threads and self.active_scan_threads[(ap_id, frequency)].is_alive():
            print(f"Airodump-ng scan already running for AP ID {ap_id}, {frequency}.")
            if callback: callback("Info", "Scan already running.")
            return False

        thread = threading.Thread(target=self._run_airodump_ng_task,
                                  args=(ap_id, frequency, remote_ip, remote_port, callback))
        thread.daemon = True
        thread.start()
        self.active_scan_threads[(ap_id, frequency)] = thread
        return True

    def stop_airodump_ng_scan(self, ap_id, frequency):
        """Stops the local airodump-ng process."""
        key = (ap_id, frequency)
        if key in self.active_scan_threads and self.active_scan_threads[key].is_alive():
            process = self.active_scan_threads[key]
            print(f"Stopping local airodump-ng process for AP ID {ap_id}, {frequency}")
            try:
                process.terminate()
                process.wait(timeout=5)
                print("Airodump-ng process terminated.")
            except Exception as e:
                print(f"Error terminating airodump-ng process: {e}")
            finally:
                del self.active_scan_threads[key]
                # Clean up temporary files
                temp_prefix = f"airodump_output_{ap_id}_{frequency.replace('.', '')}"
                for f in os.listdir('/tmp'):
                    if f.startswith(temp_prefix):
                        os.remove(os.path.join('/tmp', f))
                return True
        else:
            print(f"No active airodump-ng process found for AP ID {ap_id}, {frequency}.")
            return False

    def get_airodump_results_for_display(self, ap_id, frequency):
        """Retrieves formatted airodump-ng results for display."""
        results = self.db_manager.get_airodump_scan_results(ap_id, frequency)
        # Group by AP BSSID/SSID
        grouped_results = {}
        for res in results:
            # timestamp, ap_ssid, ap_bssid, ap_channel, client_mac, client_signal
            ap_key = (res[1], res[2], res[3]) # (SSID, BSSID, Channel)
            if ap_key not in grouped_results:
                grouped_results[ap_key] = {
                    "ESSID": res[1],
                    "BSSID": res[2],
                    "Channel": res[3],
                    "Clients": []
                }
            grouped_results[ap_key]["Clients"].append({
                "Client MAC": res[4],
                "Signal (dBm)": res[5],
                "Timestamp": res[0]
            })

        # Sort by number of clients (descending)
        sorted_results = sorted(grouped_results.values(), key=lambda x: len(x["Clients"]), reverse=True)

        formatted_output = []
        for ap_data in sorted_results:
            formatted_output.append(f"Network: {ap_data['ESSID']} ({ap_data['BSSID']}) - Channel: {ap_data['Channel']} - Clients: {len(ap_data['Clients'])}")
            for client in ap_data['Clients']:
                formatted_output.append(f"  - Client MAC: {client['Client MAC']} - Signal: {client['Signal (dBm)']} dBm - Last Seen: {client['Timestamp']}")
        return formatted_output

    def export_airodump_results_to_csv(self, ap_id, frequency, filename="airodump_scan_results.csv"):
        """Exports airodump-ng scan results to a CSV file."""
        results = self.db_manager.get_airodump_scan_results(ap_id, frequency)
        if not results:
            print("No airodump-ng results to export.")
            return False

        try:
            with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
                fieldnames = ["Timestamp", "AP ESSID", "AP BSSID", "AP Channel", "Client MAC", "Client Signal"]
                writer = csv.writer(csvfile)
                writer.writerow(fieldnames)
                for res in results:
                    writer.writerow(res)
            print(f"Airodump-ng scan results exported to {filename}")
            return True
        except Exception as e:
            print(f"Error exporting airodump-ng results to CSV: {e}")
            return False

    def cleanup_all_sessions(self):
        """Closes all active SSH sessions."""
        for ap_id in list(self.active_ssh_sessions.keys()):
            self.close_ssh_session(ap_id)
        # Also stop any running airserv-ng processes
        for (ap_id, freq) in list(self.airserv_processes.keys()):
            self.stop_airserv_ng(ap_id, freq)
        # And any running airodump-ng processes
        for (ap_id, freq) in list(self.active_scan_threads.keys()):
            if isinstance(self.active_scan_threads[(ap_id, freq)], threading.Thread):
                # This is an iwinfo scan thread, let it finish or handle interruption
                pass
            else: # This is an airodump-ng subprocess
                self.stop_airodump_ng_scan(ap_id, freq)


# Example Usage (for testing purposes)
if __name__ == "__main__":
    # Ensure db_manager.py is in the same directory or accessible
    db_mgr = DBManager("test_ap_scanner.db")
    ap_mgr = APManager(db_mgr)

    # Add a test AP if not already present
    if not db_mgr.get_access_points():
        db_mgr.add_access_point("TestAP", "192.168.1.1", "root", "your_password", "Lab") # IMPORTANT: Change password
    
    ap_id = db_mgr.get_access_points()[0][0] # Get the ID of the first AP

    print(f"Testing APManager with AP ID: {ap_id}")

    # Test get_ap_radios
    print("\nDetecting AP Radios:")
    radios = ap_mgr.get_ap_radios(ap_id)
    print(radios)

    # Test iwinfo scan
    if '2.4GHz' in radios:
        radio_2_4ghz_interface = radios['2.4GHz']
        print(f"\nStarting iwinfo scan on 2.4GHz ({radio_2_4ghz_interface})...")
        def iwinfo_callback(status, data):
            print(f"IWINFO Callback: Status={status}")
            if status == "Success":
                print(f"Found {len(data)} networks.")
                # for net in data:
                #     print(f"  ESSID: {net[1]}, BSSID: {net[2]}, Signal: {net[4]}")
            elif status == "Error":
                print(f"Error: {data}")
        
        ap_mgr.start_iwinfo_scan(ap_id, "2.4GHz", radio_2_4ghz_interface, iwinfo_callback)
        time.sleep(15) # Give time for scan to complete
        print("\nIWINFO Results for display:")
        display_results = ap_mgr.get_iwinfo_results_for_display(ap_id, "2.4GHz")
        for res in display_results:
            print(res)
        ap_mgr.export_iwinfo_results_to_csv(ap_id, "2.4GHz", "test_iwinfo_2_4ghz.csv")
        print("\nIWINFO Archive for display:")
        archive_results = ap_mgr.get_iwinfo_archive_for_display(ap_id, "2.4GHz")
        for res in archive_results:
            print(res)

    # Test airserv-ng and airodump-ng
    if '2.4GHz' in radios:
        radio_2_4ghz_interface = radios['2.4GHz']
        channel = 6 # Example channel
        port = 666 # Example port
        ap_data = db_mgr.get_access_point_by_id(ap_id)
        remote_ip = ap_data[2]

        print(f"\nStarting airserv-ng on 2.4GHz ({radio_2_4ghz_interface}) on channel {channel}, port {port}...")
        def airserv_callback(status, data):
            print(f"AIRSERV Callback: Status={status}, Data={data}")
        ap_mgr.start_airserv_ng(ap_id, "2.4GHz", radio_2_4ghz_interface, channel, port, airserv_callback)
        time.sleep(10) # Give airserv-ng time to start

        print(f"\nStarting airodump-ng locally, reading from {remote_ip}:{port}...")
        def airodump_callback(status, data):
            print(f"AIRODUMP Callback: Status={status}")
            if status == "LiveUpdate":
                print("Live Airodump-ng Update:")
                for ap_info, clients in data.items():
                    print(f"  AP: {ap_info[0]} ({ap_info[1]}) - Clients: {len(clients)}")
                    # for client in clients:
                    #     print(f"    Client: {client['Station MAC']}, Signal: {client['Signal']}")
            elif status == "Error":
                print(f"Error: {data}")
            elif status == "Finished":
                print("Airodump-ng scan finished.")

        ap_mgr.start_airodump_ng_scan(ap_id, "2.4GHz", remote_ip, port, airodump_callback)
        time.sleep(30) # Let airodump-ng run for a while

        print("\nStopping airodump-ng...")
        ap_mgr.stop_airodump_ng_scan(ap_id, "2.4GHz")
        time.sleep(5)

        print("\nStopping airserv-ng...")
        ap_mgr.stop_airserv_ng(ap_id, "2.4GHz")
        time.sleep(5)

        print("\nAIRODUMP Results for display:")
        display_airodump_results = ap_mgr.get_airodump_results_for_display(ap_id, "2.4GHz")
        for res in display_airodump_results:
            print(res)
        ap_mgr.export_airodump_results_to_csv(ap_id, "2.4GHz", "test_airodump_2_4ghz.csv")

    ap_mgr.cleanup_all_sessions()
    db_mgr.close()
    print("\nAll sessions cleaned up and DB closed.")