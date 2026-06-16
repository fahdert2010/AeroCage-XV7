"""AirodumpService — Per-session local airodump-ng management.

Implements AR-2026-002: each APSession owns its own airodump-ng subprocess,
CSV files, and parsing state. NO shared engine. NO shared CSV.
"""

import os
import subprocess
import time
from typing import Optional, Callable


class CSVParseError(Exception):
    """Raised when CSV parsing fails."""
    pass


class AirodumpService:
    """Per-session airodump-ng process manager.
    
    Each APSession owns:
    - subprocess.Popen (local airodump-ng)
    - CSV file path (survives restarts per Requirement 8)
    - CSV history (rotation tracking)
    
    Owns: Local airodump-ng subprocess (one per session)
    Does NOT own: Watchdog thread (WatchdogService), remote processes
    """
    
    def __init__(self, session_manager):
        self._session_manager = session_manager
        self._csv_prefixes: dict[int, str] = {}  # ap_id -> csv_prefix (survives restarts)

    # === CSV Path Management ===

    def _frequency_safe(self, frequency: str) -> str:
        """Convert frequency to safe string for filename."""
        return frequency.replace(".", "").replace(" ", "_")

    def _get_csv_prefix(self, ap_id: int, frequency: str) -> str:
        """Get the CSV prefix for an AP/frequency pair.
        
        The prefix persists across restarts (Requirement 8).
        """
        if ap_id not in self._csv_prefixes:
            freq_safe = self._frequency_safe(frequency)
            prefix = f"/tmp/airodump_ap_{ap_id}_{freq_safe}"
            self._csv_prefixes[ap_id] = prefix
        return self._csv_prefixes[ap_id]

    def get_csv_file(self, ap_id: int) -> Optional[str]:
        """Get the current CSV file path for an AP."""
        session = self._session_manager.get_session(ap_id)
        if session:
            return session.airodump_csv_file
        return None

    # === Airodump-ng Process Management ===

    def start(self, ap_id: int, remote_ip: str, port: int) -> bool:
        """Start a PER-SESSION local airodump-ng subprocess.
        
        Guards against:
        - Double start: if process already exists, refuses (logs warning)
        - Process leak: kills any existing process before overwriting
        
        Args:
            ap_id: Access Point ID
            remote_ip: Remote AP IP (where airserv-ng is running)
            port: Remote AP port (airserv-ng port)
            
        Returns:
            True if process was started successfully
        """
        session = self._session_manager.get_session(ap_id)
        if not session:
            print(f"AirodumpService: No session for AP {ap_id}")
            return False

        # GUARD: Prevent double start
        if session.airodump_process is not None:
            # Check if process is still running
            poll_result = session.airodump_process.poll()
            if poll_result is None:
                # Process is still running — refuse double start
                print(f"AirodumpService: DUPLICATE START BLOCKED — "
                      f"Airodump-ng already running for AP {ap_id} "
                      f"(PID: {session.airodump_process.pid})")
                # Log duplicate attempt info
                print(f"AirodumpService: To restart, call restart({ap_id}) or "
                      f"stop({ap_id}) first")
                return False
            else:
                # Process died but reference remains — clean up
                print(f"AirodumpService: Cleaning up stale process reference "
                      f"for AP {ap_id} (exit code: {poll_result})")
                session.airodump_process = None

        # Generate CSV prefix (persists across restarts)
        csv_prefix = self._get_csv_prefix(ap_id, session.frequency)
        csv_file = f"{csv_prefix}-01.csv"

        # Build command
        command = [
            "airodump-ng",
            "--output-format", "csv",
            "-w", csv_prefix,
            f"{remote_ip}:{port}"
        ]
        command_str = " ".join(command)
        
        print(f"AirodumpService: Starting airodump-ng for AP {ap_id}: {command_str}")

        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                # Use creationflags to hide window on Windows
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0
            )
        except Exception as e:
            print(f"AirodumpService: Failed to start airodump-ng for AP {ap_id}: {e}")
            return False

        # Store in session
        session.airodump_process = process
        session.airodump_csv_file = csv_file
        session.touch()

        # Track CSV history
        session.csv_history.append({
            'filepath': csv_file,
            'started_at': time.time(),
            'ended_at': None,
            'bytes_read': 0
        })

        print(f"AirodumpService: Started airodump-ng for AP {ap_id} (PID: {process.pid}, CSV: {csv_file})")
        return True

    def stop(self, ap_id: int) -> bool:
        """Stop the per-session airodump-ng process and clean up CSV artifacts.
        
        Returns:
            True if process was stopped or not running
        """
        session = self._session_manager.get_session(ap_id)
        if not session or not session.airodump_process:
            return False

        process = session.airodump_process
        pid = process.pid

        try:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        except Exception as e:
            print(f"AirodumpService: Error stopping process for AP {ap_id}: {e}")

        # Clean up CSV artifacts
        self.cleanup_csv_files(ap_id)

        # Clear session references
        session.airodump_process = None
        session.airodump_csv_file = None
        session.touch()

        # Mark CSV history entry as ended
        if session.csv_history:
            session.csv_history[-1]['ended_at'] = time.time()

        print(f"AirodumpService: Stopped airodump-ng for AP {ap_id} (PID: {pid})")
        return True

    def restart(self, ap_id: int) -> bool:
        """Restart airodump-ng with the SAME CSV prefix (Requirement 8).
        
        Does NOT affect:
        - Active aireplay-ng attacks (they continue on remote AP)
        - SSH connection
        - Monitor interface
        - Airserv-ng process
        
        Returns:
            True if restart was successful
        """
        session = self._session_manager.get_session(ap_id)
        if not session:
            return False

        # Kill old process
        if session.airodump_process:
            try:
                session.airodump_process.terminate()
                try:
                    session.airodump_process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    session.airodump_process.kill()
            except Exception:
                pass

        # Extract remote_ip:port from airserv_process
        if not session.airserv_process:
            print(f"AirodumpService: Cannot restart — no airserv process for AP {ap_id}")
            return False

        remote_ip = self._extract_remote_ip(ap_id)
        port = session.airserv_process.get('port', 666)

        # Get existing CSV prefix (survives restart)
        csv_prefix = self._csv_prefixes.get(ap_id)
        if not csv_prefix:
            csv_prefix = self._get_csv_prefix(ap_id, session.frequency)

        # Calculate next CSV file name (rotate: -01, -02, -03...)
        next_csv = self._find_next_csv(csv_prefix)
        csv_file = next_csv if next_csv else f"{csv_prefix}-01.csv"

        # Build command
        command = [
            "airodump-ng",
            "--output-format", "csv",
            "-w", csv_prefix,
            f"{remote_ip}:{port}"
        ]
        command_str = " ".join(command)

        print(f"AirodumpService: Restarting airodump-ng for AP {ap_id}: {command_str}")

        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0
            )
        except Exception as e:
            print(f"AirodumpService: Restart failed for AP {ap_id}: {e}")
            return False

        # Update session
        session.airodump_process = process
        session.airodump_csv_file = csv_file
        session.restart_counter += 1
        session.touch()

        # Track CSV history
        session.csv_history.append({
            'filepath': csv_file,
            'started_at': time.time(),
            'ended_at': None,
            'bytes_read': 0
        })

        print(f"AirodumpService: Restarted airodump-ng for AP {ap_id} "
              f"(PID: {process.pid}, CSV: {csv_file}, Restart #{session.restart_counter})")
        return True

    def _extract_remote_ip(self, ap_id: int) -> str:
        """Extract remote IP from session's SSH manager."""
        session = self._session_manager.get_session(ap_id)
        if session and session.ssh_manager:
            try:
                return session.ssh_manager.hostname
            except AttributeError:
                pass
        return "127.0.0.1"

    def _find_next_csv(self, prefix: str) -> Optional[str]:
        """Find the next available CSV file in the rotation sequence.
        
        Scans /tmp for existing -NN.csv files matching the prefix
        and returns the next one in sequence.
        """
        import glob
        pattern = f"{prefix}-*.csv"
        existing = glob.glob(pattern)
        
        if not existing:
            return None

        max_num = 0
        for f in existing:
            try:
                # Extract number from -NN.csv
                base = f.replace(prefix, "").replace(".csv", "")
                if base.startswith("-") and base[1:].isdigit():
                    num = int(base[1:])
                    max_num = max(max_num, num)
            except (ValueError, IndexError):
                continue

        return f"{prefix}-{max_num + 1:02d}.csv"

    def is_running(self, ap_id: int) -> bool:
        """Check if airodump-ng process is running for an AP."""
        session = self._session_manager.get_session(ap_id)
        if not session or not session.airodump_process:
            return False
        return session.airodump_process.poll() is None

    def get_process_info(self, ap_id: int) -> Optional[dict]:
        """Get process info for an AP's airodump-ng.
        
        Returns:
            dict with pid, csv_file, running status, or None
        """
        session = self._session_manager.get_session(ap_id)
        if not session or not session.airodump_process:
            return None
        
        process = session.airodump_process
        return {
            'pid': process.pid,
            'csv_file': session.airodump_csv_file,
            'running': process.poll() is None,
            'restart_count': session.restart_counter
        }

    # === CSV Cleanup ===

    def cleanup_csv_files(self, ap_id: int) -> bool:
        """Remove all CSV files for an AP.
        
        Returns:
            True if files were cleaned up
        """
        import glob
        prefix = self._csv_prefixes.pop(ap_id, None)
        if not prefix:
            return False

        pattern = f"{prefix}-*.csv"
        removed = 0
        for f in glob.glob(pattern):
            try:
                os.remove(f)
                removed += 1
            except OSError as e:
                print(f"AirodumpService: Error removing {f}: {e}")

        print(f"AirodumpService: Cleaned up {removed} CSV files for AP {ap_id}")
        return True