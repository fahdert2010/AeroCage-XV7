import re
import csv
from db_manager import DBManager
from ssh_manager import SSHManager
import threading
import time
import os
import subprocess # Added for local airodump-ng and aireplay-ng

class APManager:
    def __init__(self, db_manager: DBManager):
        self.db_manager = db_manager
        self.active_ssh_sessions = {} # Store active SSHManager instances by AP ID
        self.active_scan_threads = {} # Store active scan threads by AP ID and frequency (for iwinfo, airodump)
        self.airserv_processes = {} # Store airserv-ng process info (pid, channel) by AP ID and frequency
        self.aireplay_processes = {} # Store aireplay-ng process info by AP ID and frequency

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
            lines = stdout.splitlines()
            current_radio = None
            for line in lines:
                # This regex is more robust for interface names like wlan0, wlan0-1, phy0-ap0
                match_iface = re.match(r'^(\S+)\s+ESSID:', line)
                if match_iface:
                    current_radio = match_iface.group(1)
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
            
            # Retrieve all current results for display
            all_current_results = self.db_manager.get_iwinfo_scan_results(ap_id, frequency)
            if callback:
                callback("Success", all_current_results)
        else:
            if callback: callback("Error", f"iwinfo scan failed: {stderr}")

    def start_iwinfo_scan(self, ap_id, frequency, radio_interface, callback=None):
        """Starts an iwinfo scan in a separate thread."""
        # Check if a scan for this AP and frequency is already running
        # This check is more for preventing multiple threads for the same scan type
        # The periodic scan logic in main_app handles rescheduling
        # if (ap_id, frequency, "iwinfo") in self.active_scan_threads and self.active_scan_threads[(ap_id, frequency, "iwinfo")].is_alive():
        #     print(f"iwinfo scan already running for AP ID {ap_id}, {frequency}.")
        #     if callback: callback("Info", "Scan already running.")
        #     return False

        thread = threading.Thread(target=self._run_iwinfo_scan_task,
                                  args=(ap_id, frequency, radio_interface, callback))
        thread.daemon = True
        thread.start()
        self.active_scan_threads[(ap_id, frequency, "iwinfo")] = thread # Store with type
        return True

    def get_iwinfo_results_for_display(self, ap_id, frequency):
        """Retrieves formatted iwinfo results for display."""
        results = self.db_manager.get_iwinfo_scan_results(ap_id, frequency)
        formatted_results = []
        for res in results:
            # timestamp, ssid, bssid, channel, signal, noise, quality, bitrate, encryption
            formatted_results.append((
                res[0], res[1], res[2], res[3], res[4], res[5], res[6], res[7], res[8]
            ))
        return formatted_results

    def export_iwinfo_results_to_csv(self, ap_id, frequency, filename="iwinfo_scan_results.csv"):
        """Exports iwinfo scan results to a CSV file."""
        results = self.get_iwinfo_results_for_display(ap_id, frequency)
        if not results:
            print("No iwinfo results to export.")
            return False

        try:
            with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
                fieldnames = ["Timestamp", "ESSID", "BSSID", "Channel", "Signal (dBm)", "Noise (dBm)", "Quality (%)", "Bitrate", "Encryption"]
                writer = csv.writer(csvfile)
                writer.writerow(fieldnames)
                for row in results:
                    writer.writerow(row)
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
            formatted_results.append((
                res[0], res[1], res[2], res[3], res[4], res[5], res[6], res[7], res[8], res[9]
            ))
        return formatted_results

    # --- Airserv-ng / Airodump-ng related functions ---

    def _get_monitor_interface(self, ssh_mgr, radio_interface):
        """
        Attempts to find or create a monitor interface for the given radio.
        Returns the monitor interface name or None.
        """
        # First, try to find an existing monitor interface associated with the radio
        stdout_dev, _, _ = ssh_mgr.execute_command("iw dev")
        monitor_interface_name = None
        current_phy = None
        for line in stdout_dev.splitlines():
            if line.strip().startswith("phy#"):
                current_phy = line.strip()
            elif "Interface" in line and current_phy:
                if radio_interface in line: # Check if the radio_interface is part of this phy
                    # Now check for monitor interfaces under this phy
                    # This is a heuristic, as iw dev output can be complex
                    # A more robust way would be to parse the entire iw dev output structure
                    pass # We'll rely on creation if not explicitly found

        # A more direct way to check for existing monitor interfaces
        stdout_dev, _, _ = ssh_mgr.execute_command("iw dev | grep 'type monitor' | awk '{print $2}'")
        existing_mon_ifaces = stdout_dev.strip().splitlines()
        if existing_mon_ifaces:
            # If there are existing monitor interfaces, we might need to be careful
            # For simplicity, we'll try to create a new one and clean up later if needed
            pass

        # Disable existing interfaces on the radio
        # This is crucial to allow creating a monitor interface
        # Get all interfaces associated with the radio_interface's phy
        # This is a simplified approach, a real-world scenario might need more complex parsing of `iw dev`
        stdout_ifaces, _, _ = ssh_mgr.execute_command(f"iw dev | grep -B 3 -A 5 'Interface {radio_interface}'")
        interfaces_to_down = []
        for line in stdout_ifaces.splitlines():
            if "Interface" in line and "type AP" in line: # Assuming we want to down AP interfaces
                iface_name = line.split()[1]
                interfaces_to_down.append(iface_name)
        
        for iface in interfaces_to_down:
            print(f"Attempting to bring down {iface} on AP...")
            ssh_mgr.execute_command(f"ifconfig {iface} down")
            ssh_mgr.execute_command(f"iw dev {iface} del") # Delete if it's a virtual interface

        # Try to create a new monitor interface
        monitor_interface_name = f"{radio_interface}mon" # Common naming convention
        print(f"Attempting to create monitor interface {monitor_interface_name} for {radio_interface}")

        # Delete any existing monitor interface with the same name to avoid conflicts
        ssh_mgr.execute_command(f"iw dev {monitor_interface_name} del")

        # Add monitor interface
        stdout, stderr, exit_code = ssh_mgr.execute_command(f"iw dev {radio_interface} interface add {monitor_interface_name} type monitor")
        if exit_code != 0:
            print(f"Error creating monitor interface {monitor_interface_name}: {stderr}")
            # Fallback: try to use the original radio_interface directly if it supports monitor mode
            # This is less ideal but might work if the radio itself can be put into monitor mode
            stdout, stderr, exit_code = ssh_mgr.execute_command(f"iw dev {radio_interface} set type monitor")
            if exit_code == 0:
                print(f"Successfully set {radio_interface} to monitor mode.")
                return radio_interface
            else:
                print(f"Error setting {radio_interface} to monitor mode: {stderr}")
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
            monitor_interface = self.airserv_processes[key]['monitor_interface']
            original_radio_interface = self.airserv_processes[key]['original_radio_interface']
            print(f"Stopping airserv-ng process (PID: {pid}) on AP ID {ap_id}, {frequency}")
            
            # Kill airserv-ng process
            stdout, stderr, exit_code = ssh_mgr.execute_command(f"kill {pid}")
            if exit_code != 0:
                print(f"Error killing airserv-ng process {pid}: {stderr}")
            
            # Remove monitor interface
            stdout, stderr, exit_code = ssh_mgr.execute_command(f"iw dev {monitor_interface} del")
            if exit_code != 0:
                print(f"Error deleting monitor interface {monitor_interface}: {stderr}")

            # Bring up original radio interface (if it was brought down)
            # This is a best-effort attempt. A more robust solution would save the state before modifying.
            print(f"Attempting to bring up original radio interface {original_radio_interface}...")
            ssh_mgr.execute_command(f"ifconfig {original_radio_interface} up")
            ssh_mgr.execute_command(f"wifi reload") # Reload wifi config to restore APs
            
            del self.airserv_processes[key]
            print(f"airserv-ng stopped and monitor interface {monitor_interface} removed for AP ID {ap_id}, {frequency}.")
            return True
        else:
            print(f"No active airserv-ng process found for AP ID {ap_id}, {frequency}.")
            return False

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
            self.airserv_processes[(ap_id, frequency)] = {'pid': pid, 'monitor_interface': monitor_interface, 'port': port, 'channel': channel, 'original_radio_interface': radio_interface}
            print(f"airserv-ng started on AP ID {ap_id}, {frequency} with PID {pid} on interface {monitor_interface}, port {port}, channel {channel}")
            if callback: callback("Success", {"pid": pid, "monitor_interface": monitor_interface, "port": port, "channel": channel})
        else:
            print(f"Error starting airserv-ng: {stderr}")
            if callback: callback("Error", f"Failed to start airserv-ng: {stderr}")

    def start_airserv_ng(self, ap_id, frequency, radio_interface, channel, port, callback=None):
        """Starts airserv-ng on the remote AP in a separate thread."""
        # Check if airserv-ng is already running for this AP/frequency
        if (ap_id, frequency) in self.airserv_processes:
            print(f"Airserv-ng already running for AP ID {ap_id}, {frequency}.")
            if callback: callback("Info", "Airserv-ng already running.")
            return False

        thread = threading.Thread(target=self._run_airserv_ng_task,
                                  args=(ap_id, frequency, radio_interface, channel, port, callback))
        thread.daemon = True
        thread.start()
        # Store the thread for potential monitoring/joining if needed, but not for stopping the process itself
        # self.active_scan_threads[(ap_id, frequency, "airserv")] = thread 
        return True

    def stop_airserv_ng(self, ap_id, frequency):
        """Stops the airserv-ng process and cleans up monitor interface."""
        ssh_mgr = self.get_ssh_session(ap_id)
        if not ssh_mgr:
            print("SSH connection not available to stop airserv-ng.")
            return False
        return self._stop_airserv_ng_process(ssh_mgr, ap_id, frequency)

    def _parse_airodump_csv_data(self, csv_data):
        """
        Parses airodump-ng CSV data.
        Airodump-ng CSV has two main sections separated by a blank line:
        1. BSSIDs (Access Points)
        2. STATIONS (Clients)
        Returns a dictionary of { (ap_essid, ap_bssid, ap_channel): [client_info_dict, ...] }
        """
        lines = csv_data.strip().splitlines()
        if not lines:
            return {}

        bssids_section = True
        ap_headers = []
        client_headers = []
        aps_raw = []
        clients_raw = []

        for line in lines:
            if not line.strip(): # Blank line separates sections
                bssids_section = False
                continue

            if bssids_section:
                if line.startswith("BSSID,"): # This is the header line for APs
                    ap_headers = [h.strip() for h in line.split(',')]
                elif ap_headers: # Data lines for APs
                    values = [v.strip() for v in line.split(',')]
                    if len(values) == len(ap_headers):
                        aps_raw.append(dict(zip(ap_headers, values)))
            else:
                if line.startswith("Station MAC,"): # This is the header line for Clients
                    client_headers = [h.strip() for h in line.split(',')]
                elif client_headers: # Data lines for Clients
                    values = [v.strip() for v in line.split(',')]
                    if len(values) == len(client_headers):
                        clients_raw.append(dict(zip(client_headers, values)))

        # Now, link clients to their respective APs
        linked_data = {}
        for ap in aps_raw:
            ap_bssid = ap.get('BSSID')
            ap_essid = ap.get('ESSID')
            ap_channel = ap.get('Channel')
            # Use a tuple as key for uniqueness and easy lookup
            ap_key = (ap_essid, ap_bssid, ap_channel) 
            linked_data[ap_key] = [] 

            for client in clients_raw:
                # Airodump-ng links clients to APs via BSSID
                if client.get('BSSID') == ap_bssid:
                    linked_data[ap_key].append({
                        "Station MAC": client.get('Station MAC'),
                        "Signal": client.get('PWR') # PWR is signal strength in airodump-ng
                    })
        return linked_data


    def _run_airodump_ng_task(self, ap_id, frequency, remote_ip, remote_port, callback=None):
        """Internal task to run airodump-ng locally, reading from airserv-ng."""
        temp_prefix = f"airodump_output_{ap_id}_{frequency.replace('.', '')}"
        output_path = f"/tmp/{temp_prefix}" # Local path on Kali
        csv_file = f"{output_path}-01.csv" # Airodump-ng appends -01.csv etc.

        # Ensure previous files are cleaned up
        for f in os.listdir('/tmp'):
            if f.startswith(temp_prefix):
                try:
                    os.remove(os.path.join('/tmp', f))
                except OSError as e:
                    print(f"Error removing old airodump file {f}: {e}")

        command = ["airodump-ng", "--manufacturer", "--output-format", "csv", "-w", output_path, remote_ip + ":" + str(remote_port)]
        print(f"Starting airodump-ng locally: {' '.join(command)}")

        process = None
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.active_scan_threads[(ap_id, frequency, "airodump")] = process # Store process for termination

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
                # Check if the process is still alive or if it has been explicitly stopped
                if (ap_id, frequency, "airodump") not in self.active_scan_threads or self.active_scan_threads[(ap_id, frequency, "airodump")].poll() is not None:
                    print("Airodump-ng process stopped or terminated externally.")
                    break

                try:
                    with open(csv_file, 'r', encoding='utf-8', errors='ignore') as f:
                        f.seek(last_read_position)
                        new_data = f.read()
                        last_read_position = f.tell()

                        if new_data:
                            parsed_results = self._parse_airodump_csv_data(new_data)
                            if parsed_results:
                                # Store in DB and send to callback
                                for (ap_ssid, ap_bssid, ap_channel), client_info_list in parsed_results.items():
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
                    try:
                        os.remove(os.path.join('/tmp', f))
                    except OSError as e:
                        print(f"Error removing temp file {f}: {e}")
            if callback: callback("Finished", "Airodump-ng scan finished.")


    def start_airodump_ng_scan(self, ap_id, frequency, remote_ip, remote_port, callback=None):
        """Starts airodump-ng locally, reading from airserv-ng, in a separate thread."""
        if (ap_id, frequency, "airodump") in self.active_scan_threads and self.active_scan_threads[(ap_id, frequency, "airodump")].poll() is None:
            print(f"Airodump-ng scan already running for AP ID {ap_id}, {frequency}.")
            if callback: callback("Info", "Scan already running.")
            return False

        thread = threading.Thread(target=self._run_airodump_ng_task,
                                  args=(ap_id, frequency, remote_ip, remote_port, callback))
        thread.daemon = True
        thread.start()
        self.active_scan_threads[(ap_id, frequency, "airodump")] = thread
        return True

    def stop_airodump_ng_scan(self, ap_id, frequency):
        """Stops the local airodump-ng process."""
        key = (ap_id, frequency, "airodump")
        if key in self.active_scan_threads and self.active_scan_threads[key].poll() is None:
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
                        try:
                            os.remove(os.path.join('/tmp', f))
                        except OSError as e:
                            print(f"Error removing temp file {f}: {e}")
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
        return sorted_results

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
                for row in results:
                    writer.writerow(row)
            print(f"Airodump-ng scan results exported to {filename}")
            return True
        except Exception as e:
            print(f"Error exporting airodump-ng results to CSV: {e}")
            return False

    # --- Aireplay-ng Attack functions ---
    def _run_aireplay_ng_task(self, ap_id, frequency, remote_ip, remote_port, bssid, client_mac, attack_type, packets, callback=None):
        """Internal task to run aireplay-ng locally."""
        # We need a local monitor interface on Kali to run aireplay-ng
        # This is a critical point: airodump-ng is reading from airserv-ng,
        # but aireplay-ng needs a local monitor interface to inject packets.
        # This means we need to put a local Kali wireless adapter into monitor mode.
        # For simplicity, I'll assume a 'wlan0mon' interface exists or can be created on Kali.
        # In a real scenario, the user would select their local Kali monitor interface.
        
        # For this implementation, we'll assume the user has a monitor interface set up on Kali
        # and will pass its name. Let's use a placeholder for now.
        kali_monitor_interface = "wlan0mon" # This needs to be dynamically selected by the user in GUI

        # Example: Deauthentication attack
        # aireplay-ng --deauth <packets> -a <AP_BSSID> -c <Client_MAC> <monitor_interface>
        command = ["aireplay-ng", "--deauth", str(packets), "-a", bssid, "-c", client_mac, kali_monitor_interface]
        command_str = " ".join(command)
        print(f"Executing aireplay-ng locally: {command_str}")

        process = None
        try:
            # Use subprocess.Popen to run aireplay-ng in the background
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.aireplay_processes[(ap_id, frequency, bssid, client_mac)] = process
            
            # Read stdout/stderr in real-time
            for line in process.stdout:
                if callback: callback("LiveOutput", line.strip())
            for line in process.stderr:
                if callback: callback("LiveError", line.strip())

            process.wait() # Wait for the process to finish
            if process.returncode == 0:
                if callback: callback("Finished", f"Aireplay-ng attack finished successfully for {client_mac} on {bssid}.")
            else:
                if callback: callback("Error", f"Aireplay-ng attack failed with exit code {process.returncode} for {client_mac} on {bssid}.")

        except FileNotFoundError:
            if callback: callback("Error", "aireplay-ng command not found. Please ensure it's installed and in your PATH.")
        except Exception as e:
            if callback: callback("Error", f"Error running aireplay-ng: {e}")
        finally:
            if (ap_id, frequency, bssid, client_mac) in self.aireplay_processes:
                del self.aireplay_processes[(ap_id, frequency, bssid, client_mac)]


    def start_aireplay_ng_attack(self, ap_id, frequency, remote_ip, remote_port, bssid, client_mac, attack_type, packets, callback=None):
        """Starts an aireplay-ng attack in a separate thread."""
        key = (ap_id, frequency, bssid, client_mac)
        if key in self.aireplay_processes and self.aireplay_processes[key].poll() is None:
            print(f"Aireplay-ng attack already running for {client_mac} on {bssid}.")
            if callback: callback("Info", "Attack already running.")
            return False

        thread = threading.Thread(target=self._run_aireplay_ng_task,
                                  args=(ap_id, frequency, remote_ip, remote_port, bssid, client_mac, attack_type, packets, callback))
        thread.daemon = True
        thread.start()
        # Store the thread for potential monitoring/joining if needed
        # self.active_scan_threads[key] = thread # Not using this for aireplay, using aireplay_processes instead
        return True

    def stop_aireplay_ng_attack(self, ap_id, frequency, bssid, client_mac):
        """Stops a running aireplay-ng attack."""
        key = (ap_id, frequency, bssid, client_mac)
        if key in self.aireplay_processes and self.aireplay_processes[key].poll() is None:
            process = self.aireplay_processes[key]
            print(f"Stopping aireplay-ng attack for {client_mac} on {bssid}.")
            try:
                process.terminate()
                process.wait(timeout=5)
                print("Aireplay-ng process terminated.")
            except Exception as e:
                print(f"Error terminating aireplay-ng process: {e}")
            finally:
                del self.aireplay_processes[key]
                return True
        else:
            print(f"No active aireplay-ng process found for {client_mac} on {bssid}.")
            return False

    def cleanup_all_sessions(self):
        """Closes all active SSH sessions and stops all running processes."""
        for ap_id in list(self.active_ssh_sessions.keys()):
            self.close_ssh_session(ap_id)
        
        # Stop any running airserv-ng processes
        for (ap_id, freq) in list(self.airserv_processes.keys()):
            self.stop_airserv_ng(ap_id, freq)
        
        # Stop any running airodump-ng processes
        for (ap_id, freq, type) in list(self.active_scan_threads.keys()):
            if type == "airodump":
                self.stop_airodump_ng_scan(ap_id, freq)
            # iwinfo threads are short-lived, no explicit stop needed
        
        # Stop any running aireplay-ng processes
        for key in list(self.aireplay_processes.keys()):
            ap_id, frequency, bssid, client_mac = key
            self.stop_aireplay_ng_attack(ap_id, frequency, bssid, client_mac)