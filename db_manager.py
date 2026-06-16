import sqlite3
from datetime import datetime

class DBManager:
    def __init__(self, db_name="ap_scanner.db"):
        self.db_name = db_name
        self.conn = None
        self.cursor = None
        self._connect()
        self._create_tables()

    def _connect(self):
        """Establishes a connection to the SQLite database."""
        try:
            self.conn = sqlite3.connect(self.db_name)
            self.cursor = self.conn.cursor()
        except sqlite3.Error as e:
            print(f"Database connection error: {e}")
            # Consider raising an exception or handling it more robustly in a real application

    def _create_tables(self):
        """Creates necessary tables if they don't exist."""
        if not self.conn:
            print("No database connection to create tables.")
            return

        # Access Points Table
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS access_points (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                ip_address TEXT NOT NULL,
                username TEXT NOT NULL,
                password TEXT NOT NULL,
                ap_group TEXT
            )
        ''')

        # iwinfo Scan Results Table
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS iwinfo_scan_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ap_id INTEGER NOT NULL,
                frequency TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                ssid TEXT,
                bssid TEXT,
                channel INTEGER,
                signal INTEGER,
                noise INTEGER,
                quality INTEGER,
                bitrate TEXT,
                encryption TEXT,
                FOREIGN KEY (ap_id) REFERENCES access_points(id)
            )
        ''')

        # iwinfo Scan Archive Table (for tracking changes)
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS iwinfo_scan_archive (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ap_id INTEGER NOT NULL,
                frequency TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                ssid TEXT,
                bssid TEXT,
                channel INTEGER,
                signal INTEGER,
                noise INTEGER,
                quality INTEGER,
                bitrate TEXT,
                encryption TEXT,
                change_type TEXT, -- e.g., 'added', 'removed', 'updated'
                FOREIGN KEY (ap_id) REFERENCES access_points(id)
            )
        ''')

        # airodump-ng Scan Results Table (for Airserv-ng method)
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS airodump_scan_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ap_id INTEGER NOT NULL,
                frequency TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                ap_ssid TEXT,
                ap_bssid TEXT,
                ap_channel INTEGER,
                client_mac TEXT,
                client_signal INTEGER,
                FOREIGN KEY (ap_id) REFERENCES access_points(id)
            )
        ''')
        self.conn.commit()

    def add_access_point(self, name, ip_address, username, password, ap_group=None):
        """Adds a new access point to the database."""
        try:
            self.cursor.execute(
                "INSERT INTO access_points (name, ip_address, username, password, ap_group) VALUES (?, ?, ?, ?, ?)",
                (name, ip_address, username, password, ap_group)
            )
            self.conn.commit()
            return True
        except sqlite3.IntegrityError:
            print(f"Error: Access point with name '{name}' already exists.")
            return False
        except sqlite3.Error as e:
            print(f"Error adding access point: {e}")
            return False

    def get_access_points(self):
        """Retrieves all access points from the database."""
        self.cursor.execute("SELECT id, name, ip_address, username, password, ap_group FROM access_points")
        return self.cursor.fetchall()

    def get_access_point_by_id(self, ap_id):
        """Retrieves an access point by its ID."""
        self.cursor.execute("SELECT id, name, ip_address, username, password, ap_group FROM access_points WHERE id = ?", (ap_id,))
        return self.cursor.fetchone()

    def update_access_point(self, ap_id, name, ip_address, username, password, ap_group=None):
        """Updates an existing access point."""
        try:
            self.cursor.execute(
                "UPDATE access_points SET name = ?, ip_address = ?, username = ?, password = ?, ap_group = ? WHERE id = ?",
                (name, ip_address, username, password, ap_group, ap_id)
            )
            self.conn.commit()
            return True
        except sqlite3.IntegrityError:
            print(f"Error: Access point with name '{name}' already exists.")
            return False
        except sqlite3.Error as e:
            print(f"Error updating access point: {e}")
            return False

    def delete_access_point(self, ap_id):
        """Deletes an access point and its associated scan results."""
        try:
            self.cursor.execute("DELETE FROM iwinfo_scan_results WHERE ap_id = ?", (ap_id,))
            self.cursor.execute("DELETE FROM iwinfo_scan_archive WHERE ap_id = ?", (ap_id,))
            self.cursor.execute("DELETE FROM airodump_scan_results WHERE ap_id = ?", (ap_id,))
            self.cursor.execute("DELETE FROM access_points WHERE id = ?", (ap_id,))
            self.conn.commit()
            return True
        except sqlite3.Error as e:
            print(f"Error deleting access point: {e}")
            return False

    def add_iwinfo_scan_result(self, ap_id, frequency, ssid, bssid, channel, signal, noise, quality, bitrate, encryption):
        """Adds a single iwinfo scan result."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            self.cursor.execute(
                """INSERT INTO iwinfo_scan_results 
                (ap_id, frequency, timestamp, ssid, bssid, channel, signal, noise, quality, bitrate, encryption) 
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (ap_id, frequency, timestamp, ssid, bssid, channel, signal, noise, quality, bitrate, encryption)
            )
            self.conn.commit()
            return True
        except sqlite3.Error as e:
            print(f"Error adding iwinfo scan result: {e}")
            return False

    def get_iwinfo_scan_results(self, ap_id, frequency=None):
        """Retrieves iwinfo scan results for a given AP and optional frequency."""
        query = "SELECT timestamp, ssid, bssid, channel, signal, noise, quality, bitrate, encryption FROM iwinfo_scan_results WHERE ap_id = ?"
        params = [ap_id]
        if frequency:
            query += " AND frequency = ?"
            params.append(frequency)
        query += " ORDER BY timestamp DESC"
        self.cursor.execute(query, params)
        return self.cursor.fetchall()

    def clear_iwinfo_scan_results(self, ap_id, frequency=None):
        """Clears previous iwinfo scan results for a given AP and optional frequency."""
        query = "DELETE FROM iwinfo_scan_results WHERE ap_id = ?"
        params = [ap_id]
        if frequency:
            query += " AND frequency = ?"
            params.append(frequency)
        try:
            self.cursor.execute(query, params)
            self.conn.commit()
            return True
        except sqlite3.Error as e:
            print(f"Error clearing iwinfo scan results: {e}")
            return False

    def add_iwinfo_archive_entry(self, ap_id, frequency, ssid, bssid, channel, signal, noise, quality, bitrate, encryption, change_type):
        """Adds an entry to the iwinfo scan archive."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            self.cursor.execute(
                """INSERT INTO iwinfo_scan_archive 
                (ap_id, frequency, timestamp, ssid, bssid, channel, signal, noise, quality, bitrate, encryption, change_type) 
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (ap_id, frequency, timestamp, ssid, bssid, channel, signal, noise, quality, bitrate, encryption, change_type)
            )
            self.conn.commit()
            return True
        except sqlite3.Error as e:
            print(f"Error adding iwinfo archive entry: {e}")
            return False

    def get_iwinfo_archive(self, ap_id, frequency=None):
        """Retrieves iwinfo scan archive entries for a given AP and optional frequency."""
        query = "SELECT timestamp, ssid, bssid, channel, signal, noise, quality, bitrate, encryption, change_type FROM iwinfo_scan_archive WHERE ap_id = ?"
        params = [ap_id]
        if frequency:
            query += " AND frequency = ?"
            params.append(frequency)
        query += " ORDER BY timestamp DESC"
        self.cursor.execute(query, params)
        return self.cursor.fetchall()

    def add_airodump_scan_result(self, ap_id, frequency, ap_ssid, ap_bssid, ap_channel, client_mac, client_signal):
        """Adds a single airodump-ng scan result."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            self.cursor.execute(
                """INSERT INTO airodump_scan_results 
                (ap_id, frequency, timestamp, ap_ssid, ap_bssid, ap_channel, client_mac, client_signal) 
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (ap_id, frequency, timestamp, ap_ssid, ap_bssid, ap_channel, client_mac, client_signal)
            )
            self.conn.commit()
            return True
        except sqlite3.Error as e:
            print(f"Error adding airodump scan result: {e}")
            return False

    def get_airodump_scan_results(self, ap_id, frequency=None):
        """Retrieves airodump-ng scan results for a given AP and optional frequency."""
        query = "SELECT timestamp, ap_ssid, ap_bssid, ap_channel, client_mac, client_signal FROM airodump_scan_results WHERE ap_id = ?"
        params = [ap_id]
        if frequency:
            query += " AND frequency = ?"
            params.append(frequency)
        query += " ORDER BY timestamp DESC"
        self.cursor.execute(query, params)
        return self.cursor.fetchall()

    def close(self):
        """Closes the database connection."""
        if self.conn:
            self.conn.close()
            self.conn = None
            self.cursor = None

# Example Usage (for testing purposes)
if __name__ == "__main__":
    db = DBManager("test_ap_scanner.db")

    # Add an access point
    print("Adding AP1:", db.add_access_point("AP1", "192.168.1.1", "root", "password123", "Home"))
    print("Adding AP2:", db.add_access_point("AP2", "192.168.1.2", "admin", "admin", "Office"))
    print("Adding AP1 again (should fail):", db.add_access_point("AP1", "192.168.1.3", "user", "pass", "Test"))

    # Get all access points
    print("\nAll APs:", db.get_access_points())

    # Update an access point
    ap1_id = db.get_access_points()[0][0] # Assuming AP1 is the first one
    print(f"\nUpdating AP1 (ID: {ap1_id}):", db.update_access_point(ap1_id, "AP1_Updated", "192.168.1.1", "root", "newpass", "Home"))
    print("All APs after update:", db.get_access_points())

    # Add iwinfo scan results
    print("\nAdding iwinfo scan result for AP1_Updated:", db.add_iwinfo_scan_result(
        ap1_id, "2.4GHz", "MyWiFi", "AA:BB:CC:DD:EE:FF", 6, -50, -90, 70, "54 Mbit/s", "WPA2 PSK"
    ))
    print("Adding iwinfo scan result for AP1_Updated (5GHz):", db.add_iwinfo_scan_result(
        ap1_id, "5GHz", "MyWiFi_5G", "11:22:33:44:55:66", 36, -45, -90, 80, "300 Mbit/s", "WPA2 PSK"
    ))

    # Get iwinfo scan results
    print("\niwinfo results for AP1_Updated (all frequencies):", db.get_iwinfo_scan_results(ap1_id))
    print("iwinfo results for AP1_Updated (2.4GHz):", db.get_iwinfo_scan_results(ap1_id, "2.4GHz"))

    # Add iwinfo archive entry
    print("\nAdding iwinfo archive entry for AP1_Updated:", db.add_iwinfo_archive_entry(
        ap1_id, "2.4GHz", "MyWiFi", "AA:BB:CC:DD:EE:FF", 6, -50, -90, 70, "54 Mbit/s", "WPA2 PSK", "added"
    ))
    print("iwinfo archive for AP1_Updated:", db.get_iwinfo_archive(ap1_id))

    # Add airodump scan result
    print("\nAdding airodump scan result for AP1_Updated:", db.add_airodump_scan_result(
        ap1_id, "2.4GHz", "MyWiFi", "AA:BB:CC:DD:EE:FF", 6, "00:11:22:33:44:55", -60
    ))
    print("airodump results for AP1_Updated:", db.get_airodump_scan_results(ap1_id))

    # Delete an access point
    ap2_id = db.get_access_points()[1][0] # Assuming AP2 is the second one
    print(f"\nDeleting AP2 (ID: {ap2_id}):", db.delete_access_point(ap2_id))
    print("All APs after deletion:", db.get_access_points())

    db.close()