"""ExclusionEngine — Pluggable network/client filtering.

Stateless service that filters networks and clients based on configurable rules.
Default rule: exclude networks where ESSID contains "Fahd".
Rules can be added or removed at runtime.
"""

from typing import Callable, Any


class ExclusionEngine:
    """Pluggable filtering engine for networks and clients.
    
    Stateless — no owned resources. All state is in the rules list.
    Thread-safe by design (rules are read-only during filtering).
    """
    
    def __init__(self):
        self._rules: list[tuple[str, Callable]] = []  # (rule_id, rule_fn)
        self._add_default_rules()

    def _add_default_rules(self) -> None:
        """Add default exclusion rules."""
        # Rule: Exclude networks with "Fahd" in ESSID
        self.add_rule(
            "exclude_fahd",
            lambda network_key: not (network_key[0] and "Fahd" in network_key[0])
        )

    def add_rule(self, rule_id: str, rule_fn: Callable[[tuple], bool]) -> str:
        """Add an exclusion rule.
        
        Args:
            rule_id: Unique identifier for the rule
            rule_fn: Function that takes a network key (essid, bssid, channel)
                     and returns True to KEEP, False to EXCLUDE
        
        Returns:
            The rule_id
        """
        # Remove existing rule with same ID if present
        self._rules = [(rid, fn) for rid, fn in self._rules if rid != rule_id]
        self._rules.append((rule_id, rule_fn))
        return rule_id

    def remove_rule(self, rule_id: str) -> bool:
        """Remove an exclusion rule by ID.
        
        Returns:
            True if rule was found and removed, False otherwise
        """
        initial_count = len(self._rules)
        self._rules = [(rid, fn) for rid, fn in self._rules if rid != rule_id]
        return len(self._rules) < initial_count

    def get_rules(self) -> list[dict]:
        """Get list of active rules (metadata only, not the callable)."""
        return [{"rule_id": rid, "active": True} for rid, _ in self._rules]

    def filter_networks(self, networks: dict) -> dict:
        """Filter networks based on exclusion rules.
        
        Args:
            networks: dict keyed by (essid, bssid, channel) with client lists
            
        Returns:
            Filtered dict with only allowed networks
        """
        if not self._rules:
            return networks

        filtered = {}
        for network_key, clients in networks.items():
            # A network is kept if ALL rules return True
            keep = all(rule_fn(network_key) for _, rule_fn in self._rules)
            if keep:
                filtered[network_key] = clients
        
        return filtered

    def filter_clients(self, clients: list[dict]) -> list[dict]:
        """Filter clients based on exclusion rules.
        
        Currently passes all clients through. Can be extended with
        client-specific rules (e.g., exclude by MAC prefix).
        
        Args:
            clients: list of client dicts with 'Station MAC' and 'Signal'
            
        Returns:
            Filtered list
        """
        # No client-specific rules by default
        return clients