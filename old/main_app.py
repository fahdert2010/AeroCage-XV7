import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import threading
import time
import csv
import os

# Import managers from previous files
from db_manager import DBManager
from ap_manager import APManager
from ssh_manager import SSHManager # Although APManager uses it, good to have it imported if needed directly

class APScannerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Kali SSH AP Scanner")
        self.root.geometry("1000x700")

        self.db_manager = DBManager()
        self.ap_manager = APManager(self.db_manager)

        self._create_notebook()
        self._create_add_ap_tab()
        self._create_iwinfo_scan_tab()
        self._create_airserv_scan_tab()

        self._load_access_points() # Load APs when app starts

        # Ensure cleanup on app close
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)

    def _create_notebook(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(expand=True, fill="both", padx=10, pady=10)

        self.add_ap_frame = ttk.Frame(self.notebook)
        self.iwinfo_scan_frame = ttk.Frame(self.notebook)
        self.airserv_scan_frame = ttk.Frame(self.notebook)

        self.add_ap_frame.pack(fill="both", expand=True)
        self.iwinfo_scan_frame.pack(fill="both", expand=True)
        self.airserv_scan_frame.pack(fill="both", expand=True)

        self.notebook.add(self.add_ap_frame, text="1. إضافة/إدارة نقاط الوصول")
        self.notebook.add(self.iwinfo_scan_frame, text="2. مسح iwinfo")
        self.notebook.add(self.airserv_scan_frame, text="3. مسح Airserv-ng/Airodump-ng")

    # --- Tab 1: Add/Manage Access Points ---
    def _create_add_ap_tab(self):
        # Input fields for AP details
        input_frame = ttk.LabelFrame(self.add_ap_frame, text="بيانات نقطة الوصول الجديدة")
        input_frame.pack(padx=10, pady=10, fill="x")

        labels = ["اسم الاكسس:", "عنوان IP:", "اسم المستخدم:", "كلمة المرور:", "المجموعة (اختياري):"]
        self.ap_entries = {}
        for i, label_text in enumerate(labels):
            ttk.Label(input_frame, text=label_text).grid(row=i, column=0, padx=5, pady=2, sticky="w")
            entry = ttk.Entry(input_frame, width=40)
            entry.grid(row=i, column=1, padx=5, pady=2, sticky="ew")
            self.ap_entries[label_text.replace(":", "").strip()] = entry
            if "كلمة المرور" in label_text:
                entry.config(show="*")

        # Buttons
        button_frame = ttk.Frame(self.add_ap_frame)
        button_frame.pack(pady=5)
        ttk.Button(button_frame, text="إضافة نقطة وصول", command=self._add_access_point).pack(side="left", padx=5)
        ttk.Button(button_frame, text="تحديث نقطة وصول", command=self._update_access_point).pack(side="left", padx=5)
        ttk.Button(button_frame, text="حذف نقطة وصول", command=self._delete_access_point).pack(side="left", padx=5)
        ttk.Button(button_frame, text="مسح الحقول", command=self._clear_ap_entries).pack(side="left", padx=5)

        # List of existing APs
        ap_list_frame = ttk.LabelFrame(self.add_ap_frame, text="نقاط الوصول المضافة")
        ap_list_frame.pack(padx=10, pady=10, fill="both", expand=True)

        self.ap_tree = ttk.Treeview(ap_list_frame, columns=("ID", "Name", "IP", "User", "Group"), show="headings")
        self.ap_tree.heading("ID", text="ID")
        self.ap_tree.heading("Name", text="الاسم")
        self.ap_tree.heading("IP", text="IP")
        self.ap_tree.heading("User", text="المستخدم")
        self.ap_tree.heading("Group", text="المجموعة")

        self.ap_tree.column("ID", width=50, stretch=tk.NO)
        self.ap_tree.column("Name", width=150)
        self.ap_tree.column("IP", width=120)
        self.ap_tree.column("User", width=100)
        self.ap_tree.column("Group", width=100)

        self.ap_tree.pack(fill="both", expand=True)
        self.ap_tree.bind("<<TreeviewSelect>>", self._on_ap_select)

        # Scrollbar for the treeview
        scrollbar = ttk.Scrollbar(ap_list_frame, orient="vertical", command=self.ap_tree.yview)
        self.ap_tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")

    def _load_access_points(self):
        for item in self.ap_tree.get_children():
            self.ap_tree.delete(item)
        aps = self.db_manager.get_access_points()
        for ap in aps:
            self.ap_tree.insert("", "end", values=ap)

    def _add_access_point(self):
        name = self.ap_entries["اسم الاكسس"].get()
        ip = self.ap_entries["عنوان IP"].get()
        username = self.ap_entries["اسم المستخدم"].get()
        password = self.ap_entries["كلمة المرور"].get()
        group = self.ap_entries["المجموعة (اختياري)"].get() or None

        if not all([name, ip, username, password]):
            messagebox.showerror("خطأ", "الرجاء إدخال جميع الحقول المطلوبة (الاسم، IP، اسم المستخدم، كلمة المرور).")
            return

        if self.db_manager.add_access_point(name, ip, username, password, group):
            messagebox.showinfo("نجاح", f"تم إضافة نقطة الوصول {name} بنجاح.")
            self._load_access_points()
            self._clear_ap_entries()
        else:
            messagebox.showerror("خطأ", f"فشل إضافة نقطة الوصول {name}. قد يكون الاسم أو IP موجودًا بالفعل.")

    def _update_access_point(self):
        selected_item = self.ap_tree.focus()
        if not selected_item:
            messagebox.showerror("خطأ", "الرجاء تحديد نقطة وصول لتحديثها.")
            return

        ap_id = self.ap_tree.item(selected_item, "values")[0]
        name = self.ap_entries["اسم الاكسس"].get()
        ip = self.ap_entries["عنوان IP"].get()
        username = self.ap_entries["اسم المستخدم"].get()
        password = self.ap_entries["كلمة المرور"].get()
        group = self.ap_entries["المجموعة (اختياري)"].get() or None

        if not all([name, ip, username, password]):
            messagebox.showerror("خطأ", "الرجاء إدخال جميع الحقول المطلوبة (الاسم، IP، اسم المستخدم، كلمة المرور).")
            return

        if self.db_manager.update_access_point(ap_id, name, ip, username, password, group):
            messagebox.showinfo("نجاح", f"تم تحديث نقطة الوصول {name} بنجاح.")
            self._load_access_points()
            self._clear_ap_entries()
        else:
            messagebox.showerror("خطأ", f"فشل تحديث نقطة الوصول {name}.")

    def _delete_access_point(self):
        selected_item = self.ap_tree.focus()
        if not selected_item:
            messagebox.showerror("خطأ", "الرجاء تحديد نقطة وصول لحذفها.")
            return

        ap_id = self.ap_tree.item(selected_item, "values")[0]
        ap_name = self.ap_tree.item(selected_item, "values")[1]

        if messagebox.askyesno("تأكيد الحذف", f"هل أنت متأكد من حذف نقطة الوصول {ap_name}؟ سيتم حذف جميع نتائج المسح المرتبطة بها."):
            if self.db_manager.delete_access_point(ap_id):
                messagebox.showinfo("نجاح", f"تم حذف نقطة الوصول {ap_name} بنجاح.")
                self._load_access_points()
                self._clear_ap_entries()
            else:
                messagebox.showerror("خطأ", f"فشل حذف نقطة الوصول {ap_name}.")

    def _on_ap_select(self, event):
        selected_item = self.ap_tree.focus()
        if selected_item:
            values = self.ap_tree.item(selected_item, "values")
            # values: (id, name, ip, user, password, group) - password is not retrieved for security
            # We need to fetch password separately if we want to display it for editing,
            # but it's generally not good practice to display passwords.
            # For simplicity, we'll leave password field empty when selecting.
            ap_data = self.db_manager.get_access_point_by_id(values[0]) # Fetch full data including password
            if ap_data:
                self.ap_entries["اسم الاكسس"].delete(0, tk.END)
                self.ap_entries["اسم الاكسس"].insert(0, ap_data[1])
                self.ap_entries["عنوان IP"].delete(0, tk.END)
                self.ap_entries["عنوان IP"].insert(0, ap_data[2])
                self.ap_entries["اسم المستخدم"].delete(0, tk.END)
                self.ap_entries["اسم المستخدم"].insert(0, ap_data[3])
                self.ap_entries["كلمة المرور"].delete(0, tk.END)
                self.ap_entries["كلمة المرور"].insert(0, ap_data[4]) # Display password for editing (be cautious in real app)
                self.ap_entries["المجموعة (اختياري)"].delete(0, tk.END)
                self.ap_entries["المجموعة (اختياري)"].insert(0, ap_data[5] if ap_data[5] else "")

    def _clear_ap_entries(self):
        for entry in self.ap_entries.values():
            entry.delete(0, tk.END)

    # --- Tab 2: iwinfo Scan ---
    def _create_iwinfo_scan_tab(self):
        control_frame = ttk.LabelFrame(self.iwinfo_scan_frame, text="خيارات مسح iwinfo")
        control_frame.pack(padx=10, pady=10, fill="x")

        ttk.Label(control_frame, text="اختر نقطة وصول:").grid(row=0, column=0, padx=5, pady=2, sticky="w")
        self.iwinfo_ap_combobox = ttk.Combobox(control_frame, state="readonly", width=30)
        self.iwinfo_ap_combobox.grid(row=0, column=1, padx=5, pady=2, sticky="ew")
        self.iwinfo_ap_combobox.bind("<<ComboboxSelected>>", self._on_iwinfo_ap_select)

        ttk.Label(control_frame, text="اختر التردد:").grid(row=1, column=0, padx=5, pady=2, sticky="w")
        self.iwinfo_freq_combobox = ttk.Combobox(control_frame, state="readonly", width=30)
        self.iwinfo_freq_combobox.grid(row=1, column=1, padx=5, pady=2, sticky="ew")

        self.iwinfo_start_button = ttk.Button(control_frame, text="بدء المسح", command=self._start_iwinfo_scan)
        self.iwinfo_start_button.grid(row=0, column=2, padx=10, pady=2)
        self.iwinfo_stop_button = ttk.Button(control_frame, text="إيقاف المسح", command=self._stop_iwinfo_scan, state="disabled")
        self.iwinfo_stop_button.grid(row=1, column=2, padx=10, pady=2)

        ttk.Button(control_frame, text="تصدير النتائج (CSV)", command=self._export_iwinfo_results).grid(row=0, column=3, padx=10, pady=2)
        ttk.Button(control_frame, text="عرض الأرشيف", command=self._show_iwinfo_archive).grid(row=1, column=3, padx=10, pady=2)

        # Live results display
        results_frame = ttk.LabelFrame(self.iwinfo_scan_frame, text="نتائج المسح الحية (iwinfo)")
        results_frame.pack(padx=10, pady=10, fill="both", expand=True)

        self.iwinfo_results_tree = ttk.Treeview(results_frame, columns=("Timestamp", "ESSID", "BSSID", "Channel", "Signal", "Noise", "Quality", "Bitrate", "Encryption"), show="headings")
        self.iwinfo_results_tree.heading("Timestamp", text="الوقت")
        self.iwinfo_results_tree.heading("ESSID", text="ESSID")
        self.iwinfo_results_tree.heading("BSSID", text="BSSID")
        self.iwinfo_results_tree.heading("Channel", text="القناة")
        self.iwinfo_results_tree.heading("Signal", text="الإشارة (dBm)")
        self.iwinfo_results_tree.heading("Noise", text="الضوضاء (dBm)")
        self.iwinfo_results_tree.heading("Quality", text="الجودة (%)")
        self.iwinfo_results_tree.heading("Bitrate", text="معدل البت")
        self.iwinfo_results_tree.heading("Encryption", text="التشفير")

        self.iwinfo_results_tree.column("Timestamp", width=120, stretch=tk.NO)
        self.iwinfo_results_tree.column("ESSID", width=150)
        self.iwinfo_results_tree.column("BSSID", width=120)
        self.iwinfo_results_tree.column("Channel", width=60, stretch=tk.NO)
        self.iwinfo_results_tree.column("Signal", width=80, stretch=tk.NO)
        self.iwinfo_results_tree.column("Noise", width=80, stretch=tk.NO)
        self.iwinfo_results_tree.column("Quality", width=80, stretch=tk.NO)
        self.iwinfo_results_tree.column("Bitrate", width=100)
        self.iwinfo_results_tree.column("Encryption", width=100)

        self.iwinfo_results_tree.pack(fill="both", expand=True)
        scrollbar_iwinfo = ttk.Scrollbar(results_frame, orient="vertical", command=self.iwinfo_results_tree.yview)
        self.iwinfo_results_tree.configure(yscrollcommand=scrollbar_iwinfo.set)
        scrollbar_iwinfo.pack(side="right", fill="y")

        self._populate_iwinfo_ap_combobox()

    def _populate_iwinfo_ap_combobox(self):
        aps = self.db_manager.get_access_points()
        self.iwinfo_ap_map = {f"{ap[1]} ({ap[2]})": ap[0] for ap in aps} # {Name (IP): ID}
        self.iwinfo_ap_combobox["values"] = list(self.iwinfo_ap_map.keys())
        if aps:
            self.iwinfo_ap_combobox.set(list(self.iwinfo_ap_map.keys())[0])
            self._on_iwinfo_ap_select() # Trigger selection to load frequencies

    def _on_iwinfo_ap_select(self, event=None):
        selected_ap_text = self.iwinfo_ap_combobox.get()
        if not selected_ap_text:
            self.iwinfo_freq_combobox["values"] = []
            self.iwinfo_freq_combobox.set("")
            return

        ap_id = self.iwinfo_ap_map[selected_ap_text]
        radios = self.ap_manager.get_ap_radios(ap_id)
        self.iwinfo_radio_map = radios # {2.4GHz: wlan0, 5GHz: wlan1}
        self.iwinfo_freq_combobox["values"] = list(radios.keys())
        if radios:
            self.iwinfo_freq_combobox.set(list(radios.keys())[0])
        else:
            self.iwinfo_freq_combobox.set("")
            messagebox.showwarning("تحذير", "لم يتم العثور على واجهات راديو على نقطة الوصول المحددة.")

    def _start_iwinfo_scan(self):
        selected_ap_text = self.iwinfo_ap_combobox.get()
        selected_freq = self.iwinfo_freq_combobox.get()

        if not selected_ap_text or not selected_freq:
            messagebox.showerror("خطأ", "الرجاء اختيار نقطة وصول وتردد.")
            return

        ap_id = self.iwinfo_ap_map[selected_ap_text]
        radio_interface = self.iwinfo_radio_map.get(selected_freq)

        if not radio_interface:
            messagebox.showerror("خطأ", "واجهة الراديو غير متوفرة للتردد المختار.")
            return

        self.iwinfo_start_button.config(state="disabled")
        self.iwinfo_stop_button.config(state="normal")
        self.iwinfo_results_tree.delete(*self.iwinfo_results_tree.get_children()) # Clear previous results

        def callback(status, data):
            if status == "Success":
                self.root.after(0, lambda: self._update_iwinfo_display(data))
                self.root.after(5000, lambda: self._start_iwinfo_scan_periodic(ap_id, selected_freq, radio_interface)) # Reschedule
            elif status == "Error":
                self.root.after(0, lambda: messagebox.showerror("خطأ في المسح", data))
                self.root.after(0, self._reset_iwinfo_buttons)
            elif status == "Info":
                self.root.after(0, lambda: messagebox.showinfo("معلومات المسح", data))
                self.root.after(0, self._reset_iwinfo_buttons)

        # Start initial scan
        self.ap_manager.start_iwinfo_scan(ap_id, selected_freq, radio_interface, callback)

    def _start_iwinfo_scan_periodic(self, ap_id, frequency, radio_interface):
        # This function is called periodically to refresh the scan
        if self.iwinfo_start_button["state"] == "disabled": # Only continue if scan is active
            def callback(status, data):
                if status == "Success":
                    self.root.after(0, lambda: self._update_iwinfo_display(data))
                    self.root.after(5000, lambda: self._start_iwinfo_scan_periodic(ap_id, frequency, radio_interface)) # Reschedule
                elif status == "Error":
                    self.root.after(0, lambda: messagebox.showerror("خطأ في المسح", data))
                    self.root.after(0, self._reset_iwinfo_buttons)
                elif status == "Info":
                    self.root.after(0, lambda: messagebox.showinfo("معلومات المسح", data))
                    self.root.after(0, self._reset_iwinfo_buttons)

            self.ap_manager.start_iwinfo_scan(ap_id, frequency, radio_interface, callback)

    def _stop_iwinfo_scan(self):
        # This is a bit tricky as iwinfo scan is a one-shot command.
        # We just need to stop the periodic rescheduling.
        # The thread will finish its current run.
        self._reset_iwinfo_buttons()
        messagebox.showinfo("إيقاف المسح", "تم إيقاف تحديث مسح iwinfo الدوري.")

    def _reset_iwinfo_buttons(self):
        self.iwinfo_start_button.config(state="normal")
        self.iwinfo_stop_button.config(state="disabled")

    def _update_iwinfo_display(self, data):
        self.iwinfo_results_tree.delete(*self.iwinfo_results_tree.get_children())
        for net in data:
            self.iwinfo_results_tree.insert("", "end", values=(
                net[0], net[1], net[2], net[3], net[4], net[5], net[6], net[7], net[8]
            ))

    def _export_iwinfo_results(self):
        selected_ap_text = self.iwinfo_ap_combobox.get()
        selected_freq = self.iwinfo_freq_combobox.get()

        if not selected_ap_text or not selected_freq:
            messagebox.showerror("خطأ", "الرجاء اختيار نقطة وصول وتردد لتصدير النتائج.")
            return

        ap_id = self.iwinfo_ap_map[selected_ap_text]
        filename = f"iwinfo_scan_results_{ap_id}_{selected_freq.replace('.', '')}_{int(time.time())}.csv"
        if self.ap_manager.export_iwinfo_results_to_csv(ap_id, selected_freq, filename):
            messagebox.showinfo("تصدير", f"تم تصدير نتائج iwinfo إلى {filename}")
        else:
            messagebox.showerror("خطأ", "فشل تصدير نتائج iwinfo.")

    def _show_iwinfo_archive(self):
        selected_ap_text = self.iwinfo_ap_combobox.get()
        selected_freq = self.iwinfo_freq_combobox.get()

        if not selected_ap_text or not selected_freq:
            messagebox.showerror("خطأ", "الرجاء اختيار نقطة وصول وتردد لعرض الأرشيف.")
            return

        ap_id = self.iwinfo_ap_map[selected_ap_text]
        archive_data = self.ap_manager.get_iwinfo_archive_for_display(ap_id, selected_freq)

        if not archive_data:
            messagebox.showinfo("الأرشيف", "لا يوجد أرشيف متاح لهذا التردد ونقطة الوصول.")
            return

        archive_window = tk.Toplevel(self.root)
        archive_window.title(f"أرشيف iwinfo لـ {selected_ap_text} - {selected_freq}")
        archive_window.geometry("900x500")

        archive_tree = ttk.Treeview(archive_window, columns=("Timestamp", "ESSID", "BSSID", "Channel", "Signal", "Noise", "Quality", "Bitrate", "Encryption", "Change Type"), show="headings")
        archive_tree.heading("Timestamp", text="الوقت")
        archive_tree.heading("ESSID", text="ESSID")
        archive_tree.heading("BSSID", text="BSSID")
        archive_tree.heading("Channel", text="القناة")
        archive_tree.heading("Signal", text="الإشارة (dBm)")
        archive_tree.heading("Noise", text="الضوضاء (dBm)")
        archive_tree.heading("Quality", text="الجودة (%)")
        archive_tree.heading("Bitrate", text="معدل البت")
        archive_tree.heading("Encryption", text="التشفير")
        archive_tree.heading("Change Type", text="نوع التغيير")

        archive_tree.column("Timestamp", width=120, stretch=tk.NO)
        archive_tree.column("ESSID", width=120)
        archive_tree.column("BSSID", width=100)
        archive_tree.column("Channel", width=50, stretch=tk.NO)
        archive_tree.column("Signal", width=70, stretch=tk.NO)
        archive_tree.column("Noise", width=70, stretch=tk.NO)
        archive_tree.column("Quality", width=70, stretch=tk.NO)
        archive_tree.column("Bitrate", width=80)
        archive_tree.column("Encryption", width=80)
        archive_tree.column("Change Type", width=80)

        for entry in archive_data:
            archive_tree.insert("", "end", values=(
                entry["Timestamp"], entry["ESSID"], entry["BSSID"], entry["Channel"],
                entry["Signal (dBm)"], entry["Noise (dBm)"], entry["Quality (%)"],
                entry["Bitrate"], entry["Encryption"], entry["Change Type"]
            ))
        archive_tree.pack(fill="both", expand=True, padx=10, pady=10)

        scrollbar_archive = ttk.Scrollbar(archive_window, orient="vertical", command=archive_tree.yview)
        archive_tree.configure(yscrollcommand=scrollbar_archive.set)
        scrollbar_archive.pack(side="right", fill="y")


    # --- Tab 3: Airserv-ng / Airodump-ng Scan ---
    def _create_airserv_scan_tab(self):
        control_frame = ttk.LabelFrame(self.airserv_scan_frame, text="خيارات مسح Airserv-ng/Airodump-ng")
        control_frame.pack(padx=10, pady=10, fill="x")

        ttk.Label(control_frame, text="اختر نقطة وصول:").grid(row=0, column=0, padx=5, pady=2, sticky="w")
        self.airserv_ap_combobox = ttk.Combobox(control_frame, state="readonly", width=30)
        self.airserv_ap_combobox.grid(row=0, column=1, padx=5, pady=2, sticky="ew")
        self.airserv_ap_combobox.bind("<<ComboboxSelected>>", self._on_airserv_ap_select)

        ttk.Label(control_frame, text="اختر التردد:").grid(row=1, column=0, padx=5, pady=2, sticky="w")
        self.airserv_freq_combobox = ttk.Combobox(control_frame, state="readonly", width=30)
        self.airserv_freq_combobox.grid(row=1, column=1, padx=5, pady=2, sticky="ew")

        ttk.Label(control_frame, text="القناة (مثال: 1 لـ 2.4GHz):").grid(row=2, column=0, padx=5, pady=2, sticky="w")
        self.airserv_channel_entry = ttk.Entry(control_frame, width=30)
        self.airserv_channel_entry.grid(row=2, column=1, padx=5, pady=2, sticky="ew")

        ttk.Label(control_frame, text="منفذ Airserv-ng (مثال: 666 لـ 2.4GHz, 777 لـ 5GHz):").grid(row=3, column=0, padx=5, pady=2, sticky="w")
        self.airserv_port_entry = ttk.Entry(control_frame, width=30)
        self.airserv_port_entry.grid(row=3, column=1, padx=5, pady=2, sticky="ew")
        self.airserv_port_entry.insert(0, "666") # Default port

        self.airserv_start_button = ttk.Button(control_frame, text="بدء المسح", command=self._start_airserv_airodump_scan)
        self.airserv_start_button.grid(row=0, column=2, padx=10, pady=2)
        self.airserv_stop_button = ttk.Button(control_frame, text="إيقاف المسح", command=self._stop_airserv_airodump_scan, state="disabled")
        self.airserv_stop_button.grid(row=1, column=2, padx=10, pady=2)

        ttk.Button(control_frame, text="تصدير النتائج (CSV)", command=self._export_airodump_results).grid(row=2, column=2, padx=10, pady=2)

        # Live results display
        results_frame = ttk.LabelFrame(self.airserv_scan_frame, text="نتائج المسح الحية (Airodump-ng)")
        results_frame.pack(padx=10, pady=10, fill="both", expand=True)

        self.airodump_results_text = scrolledtext.ScrolledText(results_frame, wrap=tk.WORD, width=80, height=20)
        self.airodump_results_text.pack(fill="both", expand=True)
        self.airodump_results_text.config(state="disabled") # Make it read-only

        self._populate_airserv_ap_combobox()

    def _populate_airserv_ap_combobox(self):
        aps = self.db_manager.get_access_points()
        self.airserv_ap_map = {f"{ap[1]} ({ap[2]})": ap[0] for ap in aps} # {Name (IP): ID}
        self.airserv_ap_combobox["values"] = list(self.airserv_ap_map.keys())
        if aps:
            self.airserv_ap_combobox.set(list(self.airserv_ap_map.keys())[0])
            self._on_airserv_ap_select() # Trigger selection to load frequencies

    def _on_airserv_ap_select(self, event=None):
        selected_ap_text = self.airserv_ap_combobox.get()
        if not selected_ap_text:
            self.airserv_freq_combobox["values"] = []
            self.airserv_freq_combobox.set("")
            return

        ap_id = self.airserv_ap_map[selected_ap_text]
        radios = self.ap_manager.get_ap_radios(ap_id)
        self.airserv_radio_map = radios # {2.4GHz: wlan0, 5GHz: wlan1}
        self.airserv_freq_combobox["values"] = list(radios.keys())
        if radios:
            self.airserv_freq_combobox.set(list(radios.keys())[0])
            # Set default port based on frequency
            if "2.4GHz" in radios and list(radios.keys())[0] == "2.4GHz":
                self.airserv_port_entry.delete(0, tk.END)
                self.airserv_port_entry.insert(0, "666")
            elif "5GHz" in radios and list(radios.keys())[0] == "5GHz":
                self.airserv_port_entry.delete(0, tk.END)
                self.airserv_port_entry.insert(0, "777")
        else:
            self.airserv_freq_combobox.set("")
            messagebox.showwarning("تحذير", "لم يتم العثور على واجهات راديو على نقطة الوصول المحددة.")

    def _start_airserv_airodump_scan(self):
        selected_ap_text = self.airserv_ap_combobox.get()
        selected_freq = self.airserv_freq_combobox.get()
        channel = self.airserv_channel_entry.get()
        port = self.airserv_port_entry.get()

        if not all([selected_ap_text, selected_freq, channel, port]):
            messagebox.showerror("خطأ", "الرجاء إدخال جميع الحقول المطلوبة (نقطة الوصول، التردد، القناة، المنفذ).")
            return
        try:
            channel = int(channel)
            port = int(port)
        except ValueError:
            messagebox.showerror("خطأ", "القناة والمنفذ يجب أن يكونا أرقامًا صحيحة.")
            return

        ap_id = self.airserv_ap_map[selected_ap_text]
        radio_interface = self.airserv_radio_map.get(selected_freq)
        if not radio_interface:
            messagebox.showerror("خطأ", "واجهة الراديو غير متوفرة للتردد المختار.")
            return

        ap_data = self.db_manager.get_access_point_by_id(ap_id)
        remote_ip = ap_data[2]

        self.airserv_start_button.config(state="disabled")
        self.airserv_stop_button.config(state="normal")
        self.airodump_results_text.config(state="normal")
        self.airodump_results_text.delete(1.0, tk.END)
        self.airodump_results_text.insert(tk.END, "بدء تشغيل Airserv-ng على نقطة الوصول...\n")
        self.airodump_results_text.config(state="disabled")

        # Callback for airserv-ng
        def airserv_callback(status, data):
            self.root.after(0, lambda: self._update_airserv_status(status, data, ap_id, selected_freq, remote_ip, port))

        # Start airserv-ng on the remote AP
        self.ap_manager.start_airserv_ng(ap_id, selected_freq, radio_interface, channel, port, airserv_callback)

    def _update_airserv_status(self, status, data, ap_id, selected_freq, remote_ip, port):
        self.airodump_results_text.config(state="normal")
        if status == "Success":
            self.airodump_results_text.insert(tk.END, f"تم تشغيل Airserv-ng بنجاح. PID: {data['pid']}, Interface: {data['monitor_interface']}, Port: {data['port']}\n")
            self.airodump_results_text.insert(tk.END, "بدء تشغيل Airodump-ng محليًا...\n")
            self.airodump_results_text.config(state="disabled")

            # Callback for airodump-ng
            def airodump_callback(airodump_status, airodump_data):
                self.root.after(0, lambda: self._update_airodump_display(airodump_status, airodump_data, ap_id, selected_freq))

            # Start airodump-ng locally
            self.ap_manager.start_airodump_ng_scan(ap_id, selected_freq, remote_ip, port, airodump_callback)
        else:
            self.airodump_results_text.insert(tk.END, f"خطأ في تشغيل Airserv-ng: {data}\n")
            self.airodump_results_text.config(state="disabled")
            self._reset_airserv_buttons()
            messagebox.showerror("خطأ", f"فشل تشغيل Airserv-ng: {data}")

    def _update_airodump_display(self, status, data, ap_id, frequency):
        self.airodump_results_text.config(state="normal")
        if status == "LiveUpdate":
            self.airodump_results_text.delete(1.0, tk.END) # Clear previous live data
            formatted_output = []
            for (ap_ssid, ap_bssid, ap_channel), clients in data.items():
                formatted_output.append(f"الشبكة: {ap_ssid} ({ap_bssid}) - القناة: {ap_channel} - العملاء: {len(clients)}")
                for client in clients:
                    formatted_output.append(f"  - ماك العميل: {client['Station MAC']} - الإشارة: {client['Signal']} dBm")
            self.airodump_results_text.insert(tk.END, "\n".join(formatted_output) + "\n")
            self.airodump_results_text.see(tk.END) # Scroll to bottom
        elif status == "Error":
            self.airodump_results_text.insert(tk.END, f"خطأ في Airodump-ng: {data}\n")
            self.airodump_results_text.see(tk.END)
            self._reset_airserv_buttons()
            messagebox.showerror("خطأ", f"فشل Airodump-ng: {data}")
        elif status == "Finished":
            self.airodump_results_text.insert(tk.END, "تم إنهاء مسح Airodump-ng.\n")
            self.airodump_results_text.see(tk.END)
            self._reset_airserv_buttons()
        self.airodump_results_text.config(state="disabled")

    def _stop_airserv_airodump_scan(self):
        selected_ap_text = self.airserv_ap_combobox.get()
        selected_freq = self.airserv_freq_combobox.get()

        if not selected_ap_text or not selected_freq:
            messagebox.showerror("خطأ", "لا يوجد مسح نشط لإيقافه.")
            return

        ap_id = self.airserv_ap_map[selected_ap_text]

        # Stop airodump-ng first (local process)
        if self.ap_manager.stop_airodump_ng_scan(ap_id, selected_freq):
            self.airodump_results_text.config(state="normal")
            self.airodump_results_text.insert(tk.END, "تم إيقاف Airodump-ng محليًا.\n")
            self.airodump_results_text.config(state="disabled")
        else:
            self.airodump_results_text.config(state="normal")
            self.airodump_results_text.insert(tk.END, "لم يتم العثور على عملية Airodump-ng نشطة لإيقافها.\n")
            self.airodump_results_text.config(state="disabled")

        # Then stop airserv-ng (remote process)
        if self.ap_manager.stop_airserv_ng(ap_id, selected_freq):
            self.airodump_results_text.config(state="normal")
            self.airodump_results_text.insert(tk.END, "تم إيقاف Airserv-ng على نقطة الوصول.\n")
            self.airodump_results_text.config(state="disabled")
        else:
            self.airodump_results_text.config(state="normal")
            self.airodump_results_text.insert(tk.END, "لم يتم العثور على عملية Airserv-ng نشطة لإيقافها.\n")
            self.airodump_results_text.config(state="disabled")

        self._reset_airserv_buttons()
        messagebox.showinfo("إيقاف المسح", "تم إيقاف مسح Airserv-ng/Airodump-ng.")

    def _reset_airserv_buttons(self):
        self.airserv_start_button.config(state="normal")
        self.airserv_stop_button.config(state="disabled")

    def _export_airodump_results(self):
        selected_ap_text = self.airserv_ap_combobox.get()
        selected_freq = self.airserv_freq_combobox.get()

        if not selected_ap_text or not selected_freq:
            messagebox.showerror("خطأ", "الرجاء اختيار نقطة وصول وتردد لتصدير النتائج.")
            return

        ap_id = self.airserv_ap_map[selected_ap_text]
        filename = f"airodump_scan_results_{ap_id}_{selected_freq.replace('.', '')}_{int(time.time())}.csv"
        if self.ap_manager.export_airodump_results_to_csv(ap_id, selected_freq, filename):
            messagebox.showinfo("تصدير", f"تم تصدير نتائج airodump-ng إلى {filename}")
        else:
            messagebox.showerror("خطأ", "فشل تصدير نتائج airodump-ng.")

    def _on_closing(self):
        if messagebox.askokcancel("خروج", "هل أنت متأكد من رغبتك في الخروج؟ سيتم إغلاق جميع جلسات SSH وعمليات المسح النشطة."):
            self.ap_manager.cleanup_all_sessions()
            self.db_manager.close()
            self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = APScannerApp(root)
    root.mainloop()