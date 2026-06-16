import paramiko
import time

class SSHManager:
    def __init__(self, hostname, username, password, port=22):
        self.hostname = hostname
        self.username = username
        self.password = password
        self.port = port
        self.client = None
        self.sftp = None

    def connect(self):
        """Establishes an SSH connection to the remote host."""
        try:
            self.client = paramiko.SSHClient()
            self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            self.client.connect(hostname=self.hostname, port=self.port,
                                username=self.username, password=self.password,
                                timeout=10)
            self.sftp = self.client.open_sftp()
            return True
        except paramiko.AuthenticationException:
            print(f"Authentication failed for {self.username}@{self.hostname}")
            return False
        except paramiko.SSHException as ssh_exc:
            print(f"SSH connection error for {self.hostname}: {ssh_exc}")
            return False
        except Exception as e:
            print(f"Could not establish SSH connection to {self.hostname}: {e}")
            return False

    def disconnect(self):
        """Closes the SSH connection."""
        if self.sftp:
            self.sftp.close()
        if self.client:
            self.client.close()
        self.client = None
        self.sftp = None

    def execute_command(self, command, sudo=False, get_pty=False, timeout=None):
        """
        Executes a command on the remote host.
        :param command: The command string to execute.
        :param sudo: If True, prepend 'sudo' to the command.
        :param get_pty: If True, request a pseudo-terminal (useful for interactive commands or sudo with password).
        :param timeout: Timeout for command execution.
        :return: Tuple of (stdout, stderr, exit_code)
        """
        if not self.client:
            print("SSH client not connected.")
            return None, "SSH client not connected.", -1

        full_command = f"sudo {command}" if sudo else command
        stdin, stdout, stderr = None, None, None
        exit_code = -1

        try:
            if get_pty:
                # For commands requiring a PTY, like sudo asking for password
                # This is a simplified approach; for real sudo, you'd need to send password to stdin
                # For OpenWrt, often root login is direct or sudo without password for root
                channel = self.client.get_transport().open_session()
                channel.get_pty()
                channel.exec_command(full_command)

                # Read output
                stdout_data = []
                stderr_data = []
                while True:
                    if channel.recv_ready():
                        stdout_data.append(channel.recv(1024).decode('utf-8'))
                    if channel.recv_stderr_ready():
                        stderr_data.append(channel.recv_stderr(1024).decode('utf-8'))
                    if channel.exit_status_ready():
                        break
                    time.sleep(0.1) # Small delay to prevent busy-waiting

                stdout = "".join(stdout_data)
                stderr = "".join(stderr_data)
                exit_code = channel.recv_exit_status()
                channel.close()
            else:
                stdin, stdout_file, stderr_file = self.client.exec_command(full_command, timeout=timeout)
                stdout = stdout_file.read().decode('utf-8')
                stderr = stderr_file.read().decode('utf-8')
                exit_code = stdout_file.channel.recv_exit_status()

            return stdout, stderr, exit_code
        except paramiko.SSHException as ssh_exc:
            print(f"SSH command execution error: {ssh_exc}")
            return None, str(ssh_exc), -1
        except Exception as e:
            print(f"Error executing command '{full_command}': {e}")
            return None, str(e), -1

    def upload_file(self, local_path, remote_path):
        """Uploads a file to the remote host."""
        if not self.sftp:
            print("SFTP client not connected.")
            return False
        try:
            self.sftp.put(local_path, remote_path)
            return True
        except Exception as e:
            print(f"Error uploading file {local_path} to {remote_path}: {e}")
            return False

    def download_file(self, remote_path, local_path):
        """Downloads a file from the remote host."""
        if not self.sftp:
            print("SFTP client not connected.")
            return False
        try:
            self.sftp.get(remote_path, local_path)
            return True
        except Exception as e:
            print(f"Error downloading file {remote_path} to {local_path}: {e}")
            return False

# Example Usage (for testing purposes)
if __name__ == "__main__":
    # Replace with your OpenWrt device details
    HOSTNAME = "192.168.1.1"
    USERNAME = "root"
    PASSWORD = "your_password" # IMPORTANT: Change this to a real password for testing

    ssh_mgr = SSHManager(HOSTNAME, USERNAME, PASSWORD)

    if ssh_mgr.connect():
        print(f"Successfully connected to {HOSTNAME}")

        # Example: Execute a simple command
        stdout, stderr, exit_code = ssh_mgr.execute_command("uname -a")
        if exit_code == 0:
            print(f"Command 'uname -a' output:\n{stdout}")
        else:
            print(f"Command 'uname -a' failed with exit code {exit_code}:\n{stderr}")

        # Example: Execute iwinfo (assuming it's installed)
        # You might need to adjust the interface name
        stdout, stderr, exit_code = ssh_mgr.execute_command("iwinfo wlan0-1 scan")
        if exit_code == 0:
            print(f"\nCommand 'iwinfo wlan0-1 scan' output:\n{stdout[:500]}...") # Print first 500 chars
        else:
            print(f"\nCommand 'iwinfo wlan0-1 scan' failed with exit code {exit_code}:\n{stderr}")

        # Example: Check if a file exists
        stdout, stderr, exit_code = ssh_mgr.execute_command("ls /etc/config/wireless")
        if exit_code == 0:
            print(f"\nFile /etc/config/wireless exists.")
        else:
            print(f"\nFile /etc/config/wireless does not exist or command failed: {stderr}")

        ssh_mgr.disconnect()
        print(f"Disconnected from {HOSTNAME}")
    else:
        print(f"Failed to connect to {HOSTNAME}")