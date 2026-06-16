"""AttackRegistry — Centralized attack lifecycle management.

Thread-safe registry that tracks all active attacks across all AP sessions.
Enforces attack lifecycle rules: only explicit user action stops attacks.
"""

import threading
from datetime import datetime
from typing import Optional, Callable


class AttackRecord:
    """Represents an active attack against a target client."""
    
    def __init__(self, attack_id: str, ap_id: int, bssid: str, 
                 client_mac: str, callback: Optional[Callable] = None):
        self.attack_id: str = attack_id
        self.ap_id: int = ap_id
        self.bssid: str = bssid
        self.client_mac: str = client_mac
        self.status: str = "active"       # active | completed | failed | stopped
        self.created_at: datetime = datetime.now()
        self.callback: Optional[Callable] = callback

    def __repr__(self) -> str:
        return (f"Attack({self.attack_id}: AP{self.ap_id} "
                f"{self.bssid} → {self.client_mac} [{self.status}])")


class AttackRegistry:
    """Centralized attack tracking. Thread-safe."""
    
    def __init__(self):
        self._lock = threading.Lock()
        self._attacks: dict[str, AttackRecord] = {}  # attack_id -> record
        self._next_id: int = 1

    def _generate_id(self, ap_id: int, bssid: str, client_mac: str) -> str:
        """Generate a unique attack ID."""
        with self._lock:
            aid = self._next_id
            self._next_id += 1
        return f"attack_{ap_id}_{aid}"

    def register(self, ap_id: int, bssid: str, client_mac: str,
                 callback: Optional[Callable] = None) -> str:
        """Register a new attack.
        
        Returns:
            Unique attack_id string
        """
        attack_id = self._generate_id(ap_id, bssid, client_mac)
        record = AttackRecord(attack_id, ap_id, bssid, client_mac, callback)
        with self._lock:
            self._attacks[attack_id] = record
        return attack_id

    def unregister(self, attack_id: str) -> bool:
        """Remove an attack from the registry.
        
        Returns:
            True if attack was found and removed
        """
        with self._lock:
            if attack_id in self._attacks:
                del self._attacks[attack_id]
                return True
            return False

    def get_attack(self, attack_id: str) -> Optional[AttackRecord]:
        """Get attack record by ID."""
        with self._lock:
            return self._attacks.get(attack_id)

    def get_attacks_for_ap(self, ap_id: int) -> list[AttackRecord]:
        """Get all attacks for a given AP."""
        with self._lock:
            return [a for a in self._attacks.values() if a.ap_id == ap_id]

    def get_all_attacks(self) -> list[AttackRecord]:
        """Get all registered attacks across all APs."""
        with self._lock:
            return list(self._attacks.values())

    def set_status(self, attack_id: str, status: str) -> bool:
        """Update the status of an attack.
        
        Returns:
            True if attack was found and updated
        """
        with self._lock:
            if attack_id in self._attacks:
                self._attacks[attack_id].status = status
                return True
            return False

    def stop_all_for_ap(self, ap_id: int) -> int:
        """Stop (remove) all attacks for a given AP.
        
        Returns:
            Number of attacks stopped
        """
        with self._lock:
            to_remove = [aid for aid, a in self._attacks.items() 
                        if a.ap_id == ap_id]
            for aid in to_remove:
                del self._attacks[aid]
            return len(to_remove)

    def stop_all(self) -> int:
        """Stop (remove) all attacks across all APs.
        
        Returns:
            Number of attacks stopped
        """
        with self._lock:
            count = len(self._attacks)
            self._attacks.clear()
            return count

    def has_active_attacks(self, ap_id: int) -> bool:
        """Check if an AP has any active attacks."""
        with self._lock:
            return any(a.ap_id == ap_id and a.status == "active" 
                      for a in self._attacks.values())