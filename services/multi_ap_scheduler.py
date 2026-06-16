"""MultiAPScheduler — Concurrent per-AP scheduling.

Schedules and manages periodic operations across multiple APs concurrently.
Supports pause/resume per AP.
"""

import threading
import time
from typing import Optional, Callable


class APSchedule:
    """Schedule definition for a single AP."""
    
    def __init__(self, ap_id: int, interval_sec: float, callback: Callable):
        self.ap_id: int = ap_id
        self.interval_sec: float = interval_sec
        self.callback: Callable = callback
        self.last_run: Optional[float] = None  # timestamp
        self.next_run: Optional[float] = None   # timestamp
        self.paused: bool = False
        self.run_count: int = 0


class MultiAPScheduler:
    """Concurrent per-AP operation scheduler.
    
    Shared service. Manages schedule definitions per AP.
    Owns: Scheduler thread
    Does NOT own: Callbacks (they belong to the registering service)
    """
    
    def __init__(self, event_log_service=None):
        self._event_log = event_log_service
        self._lock = threading.Lock()
        self._schedules: dict[int, APSchedule] = {}
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def schedule(self, ap_id: int, interval_sec: float, callback: Callable):
        """Schedule a periodic operation for an AP.
        
        Args:
            ap_id: Access Point ID
            interval_sec: Interval between runs in seconds
            callback: Function to call
        """
        with self._lock:
            schedule = APSchedule(ap_id, interval_sec, callback)
            schedule.next_run = time.time() + interval_sec
            self._schedules[ap_id] = schedule
            
            if self._event_log:
                self._event_log.log(ap_id, "info",
                    f"Scheduled every {interval_sec}s")

    def unschedule(self, ap_id: int) -> bool:
        """Remove a schedule for an AP.
        
        Returns:
            True if schedule was found and removed
        """
        with self._lock:
            if ap_id in self._schedules:
                del self._schedules[ap_id]
                return True
            return False

    def run_now(self, ap_id: int) -> bool:
        """Execute a scheduled operation immediately.
        
        Returns:
            True if schedule was found and executed
        """
        with self._lock:
            schedule = self._schedules.get(ap_id)
            if schedule and not schedule.paused:
                schedule.next_run = time.time()
                return True
            return False

    def pause(self, ap_id: int) -> bool:
        """Pause scheduling for an AP.
        
        Returns:
            True if schedule was found and paused
        """
        with self._lock:
            schedule = self._schedules.get(ap_id)
            if schedule:
                schedule.paused = True
                return True
            return False

    def resume(self, ap_id: int) -> bool:
        """Resume scheduling for an AP.
        
        Returns:
            True if schedule was found and resumed
        """
        with self._lock:
            schedule = self._schedules.get(ap_id)
            if schedule:
                schedule.paused = False
                schedule.next_run = time.time() + schedule.interval_sec
                return True
            return False

    def is_scheduled(self, ap_id: int) -> bool:
        """Check if an AP has an active schedule."""
        with self._lock:
            return ap_id in self._schedules

    def is_paused(self, ap_id: int) -> bool:
        """Check if an AP's schedule is paused."""
        with self._lock:
            schedule = self._schedules.get(ap_id)
            return schedule is not None and schedule.paused

    def start(self):
        """Start the scheduler loop."""
        if self._running:
            return

        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="MultiAPScheduler")
        self._thread.start()

        if self._event_log:
            self._event_log.log(0, "info", "Scheduler started")

    def stop(self):
        """Stop the scheduler loop."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None

        if self._event_log:
            self._event_log.log(0, "info", "Scheduler stopped")

    def _run(self):
        """Main scheduler loop. Runs in a daemon thread."""
        while self._running:
            now = time.time()
            tasks_to_run = []

            with self._lock:
                for ap_id, schedule in list(self._schedules.items()):
                    if (not schedule.paused 
                        and schedule.next_run is not None 
                        and now >= schedule.next_run):
                        tasks_to_run.append(schedule)

            # Execute tasks outside lock
            for schedule in tasks_to_run:
                try:
                    schedule.callback()
                    schedule.run_count += 1
                    schedule.last_run = now
                    schedule.next_run = now + schedule.interval_sec
                except Exception as e:
                    if self._event_log:
                        self._event_log.log(schedule.ap_id, "error",
                            f"Scheduled task failed: {e}")

            time.sleep(0.5)  # Check every 500ms

    def get_status(self, ap_id: int) -> Optional[dict]:
        """Get schedule status for an AP."""
        with self._lock:
            schedule = self._schedules.get(ap_id)
            if not schedule:
                return None
            return {
                'ap_id': schedule.ap_id,
                'interval': schedule.interval_sec,
                'paused': schedule.paused,
                'run_count': schedule.run_count,
                'last_run': schedule.last_run,
                'next_run': schedule.next_run
            }

    def get_all_status(self) -> list[dict]:
        """Get status for all scheduled APs."""
        with self._lock:
            return [{
                'ap_id': s.ap_id,
                'interval': s.interval_sec,
                'paused': s.paused,
                'run_count': s.run_count
            } for s in self._schedules.values()]