"""Edit per-account story lists and check them periodically while the app runs."""

import json
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from app.config import list_saved_sessions
from app.runner import InstaloaderRunner
from app.story_tray_ui import story_command, tray_event
from app.story_watch import load_watchlists, parse_users, save_watchlists
from app.theme import ACCENT, ACCENT_TEXT, BG_CONTROL, BG_CONTROL_HOVER, BG_WINDOW, TEXT_PRIMARY
from app.window_position import center_over


class StoryWatchScheduler:
    def __init__(self, app):
        self.app = app
        self.runner = InstaloaderRunner()
        self.queue = []
        self.job = app.after(3000, self.tick)
        self.closed = False
        self.status = "Ready"
        self.window = None
        self.forced_account = ""

    def tick(self):
        self.job = None
        if self.closed:
            return
        try:
            lists = load_watchlists()
            valid_accounts = {account.casefold() for account in list_saved_sessions()}
            self.queue.extend((key, "") for key, entry in lists.items()
                              if key.casefold() in valid_accounts
                              if entry.get("enabled") and entry.get("users"))
            self._next()
        except (OSError, ValueError) as exc:
            self.status = str(exc)
            self._schedule()

    def _schedule(self):
        if not self.closed:
            self.job = self.app.after(15 * 60 * 1000, self.tick)

    def check(self, key):
        if self.runner.is_running or self.queue:
            return
        if self.job:
            self.app.after_cancel(self.job)
            self.job = None
        self.queue = [key]
        self._next()

    def _next(self):
        if self.closed:
            return
        if not self.queue:
            self._schedule()
            return
        queued = self.queue.pop(0)
        key, saved_account = queued if isinstance(queued, tuple) else (queued, "")
        entry = load_watchlists().get(key, {})
        users = entry.get("users") or []
        if not users:
            self._next()
            return
        output = self.app.output_dir_var.get().strip()
        if not output:
            self.status = "Choose an output folder first."
            self._next()
            return
        mode = "session"
        login_account = key
        self.forced_account = ""
        request = dict(action="watch", login_mode=mode, username=login_account, users=users, folder=output)
        if mode == "session":
            request["expected_account"] = login_account
        self.status = f"Checking {key}..."
        self._notify()
        try:
            self.runner.start(story_command(), output,
                              lambda line: self.app.after(0, self._event, line),
                              lambda rc, stopped: self.app.after(0, self._finished, rc))
            self.runner.send_input(json.dumps(request))
        except (OSError, RuntimeError) as exc:
            self.status = str(exc)
            self._notify()
            self._next()

    def _event(self, line):
        event = tray_event(line)
        if event.get("type") == "watch-progress":
            self.status = f"Checked {event['current']} / {event['total']}"
        elif event.get("type") == "done":
            self.status = f"Downloaded {event['count']} · Failed {event['failures']}"
        elif event.get("type") == "error":
            self.status = event["text"]
            if event.get("logged_out") and event.get("account"):
                self.status = f"Session @{event['account']} may be logged out. Use Refresh in Account."
        self._notify()

    def _finished(self, rc):
        if not self.closed:
            self._next()

    def _notify(self):
        if self.window and self.window.winfo_exists():
            self.window.status.configure(text=self.status)

    def close(self):
        self.closed = True
        if self.job:
            self.app.after_cancel(self.job)
        self.runner.stop()


class StoryWatchWindow(ctk.CTkToplevel):
    def __init__(self, app, scheduler):
        super().__init__(app)
        self.scheduler = scheduler
        self.data = load_watchlists()
        self.accounts = [name.casefold() for name in list_saved_sessions()]
        self.key = self.accounts[0] if self.accounts else ""
        self.title("Story watchlists")
        self.geometry("500x480")
        self.configure(fg_color=BG_WINDOW)
        self.transient(app)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=14, pady=10)
        ctk.CTkLabel(header, text="Account", text_color=TEXT_PRIMARY).pack(side="left", padx=4)
        self.account = ctk.StringVar(value=self.key or "No saved sessions")
        account_menu = ctk.CTkOptionMenu(
            header, variable=self.account, values=self.accounts or ["No saved sessions"], command=self._load,
            state="normal" if self.accounts else "disabled",
        )
        account_menu.pack(side="left")
        self.enabled = ctk.BooleanVar()
        self.enabled_box = ctk.CTkCheckBox(header, text="Auto download", variable=self.enabled)
        self.enabled_box.pack(side="left", padx=8)
        ctk.CTkLabel(self, text="Usernames, one per line", text_color=TEXT_PRIMARY).grid(
            row=1, column=0, sticky="w", padx=16)
        self.editor = ctk.CTkTextbox(self)
        self.editor.grid(row=2, column=0, sticky="nsew", padx=14, pady=6)
        self.status = ctk.CTkLabel(self, text=scheduler.status, text_color=TEXT_PRIMARY, wraplength=400)
        self.status.grid(row=3, column=0, padx=12)
        file_buttons = ctk.CTkFrame(self, fg_color="transparent")
        file_buttons.grid(row=4, column=0, pady=(8, 0))
        for label, callback, width in (("Export JSON", self.export_json, 108),
                                       ("Export Excel", self.export_excel, 108),
                                       ("Import JSON/Excel", self.import_file, 142)):
            ctk.CTkButton(file_buttons, text=label, width=width, fg_color=BG_CONTROL,
                          hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                          command=callback).pack(side="left", padx=4)
        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=5, column=0, pady=8)
        for label, callback, width in (("Save list", self.save, 76), ("Check now", self.check, 76),
                                       ("Download now", self.download_now, 84),
                                       ("Open folder", self.open_folder, 84), ("Close", self.close, 60)):
            ctk.CTkButton(buttons, text=label, width=width, fg_color=BG_CONTROL,
                          hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                          command=callback).pack(side="left", padx=4)
        if self.accounts:
            self._load(self.key)
        else:
            self.status.configure(text="Save a session under Account to create a story watchlist.")
        scheduler.window = self
        self.protocol("WM_DELETE_WINDOW", self.close)
        center_over(self, app)
        self.grab_set()

    def _load(self, key):
        if key != self.key:
            self.save()
        self.key = key
        entry = self.data.get(key, {})
        self.enabled.set(bool(entry.get("enabled")))
        self.enabled_box.configure(state="normal")
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", "\n".join(entry.get("users", [])))

    def save(self):
        if not self.key:
            return
        users = parse_users(self.editor.get("1.0", "end"))
        self.data[self.key] = dict(users=users, enabled=self.enabled.get())
        save_watchlists(self.data)
        self.status.configure(text="List saved." if self.key else "Choose a saved session first.")

    def export_json(self):
        if not self.key:
            self.status.configure(text="Choose a saved session first.")
            return
        self.save()
        path = filedialog.asksaveasfilename(
            parent=self, title="Export story watchlist", defaultextension=".json",
            initialfile=f"{self.key}-story-watchlist.json",
            filetypes=[("JSON files", "*.json")],
        )
        if not path:
            return
        payload = {"account": self.key, **self.data[self.key]}
        try:
            Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            self.status.configure(text=f"Exported JSON for {self.key}.")
        except OSError as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)

    def export_excel(self):
        if not self.key:
            self.status.configure(text="Choose a saved session first.")
            return
        self.save()
        path = filedialog.asksaveasfilename(
            parent=self, title="Export story watchlist", defaultextension=".xlsx",
            initialfile=f"{self.key}-story-watchlist.xlsx",
            filetypes=[("Excel workbook", "*.xlsx")],
        )
        if not path:
            return
        try:
            from openpyxl import Workbook

            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Story watchlist"
            sheet.append(["Account", "Username", "Auto download"])
            entry = self.data[self.key]
            for username in entry["users"]:
                sheet.append([self.key, username, bool(entry["enabled"])])
            if not entry["users"]:
                sheet.append([self.key, "", bool(entry["enabled"])])
            sheet.column_dimensions["A"].width = 22
            sheet.column_dimensions["B"].width = 32
            sheet.column_dimensions["C"].width = 18
            workbook.save(path)
            self.status.configure(text=f"Exported Excel for {self.key}.")
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)

    def import_file(self):
        if not self.key:
            self.status.configure(text="Choose a saved session first.")
            return
        path = filedialog.askopenfilename(
            parent=self, title="Import story watchlist",
            filetypes=[("Story watchlist files", "*.json *.xlsx"), ("JSON files", "*.json"),
                       ("Excel workbooks", "*.xlsx")],
        )
        if not path:
            return
        try:
            if Path(path).suffix.casefold() == ".json":
                payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
                if isinstance(payload, list):
                    users, enabled = payload, self.enabled.get()
                elif isinstance(payload, dict):
                    users, enabled = payload.get("users", []), bool(payload.get("enabled", False))
                else:
                    raise ValueError("JSON must contain a users list or an exported watchlist.")
            else:
                from openpyxl import load_workbook

                workbook = load_workbook(path, read_only=True, data_only=True)
                sheet = workbook.active
                rows = list(sheet.iter_rows(values_only=True))
                workbook.close()
                if not rows:
                    users, enabled = [], self.enabled.get()
                else:
                    headers = [str(value or "").strip().casefold() for value in rows[0]]
                    user_column = headers.index("username") if "username" in headers else 0
                    enabled_column = headers.index("auto download") if "auto download" in headers else None
                    data_rows = rows[1:] if "username" in headers else rows
                    users = [row[user_column] for row in data_rows if len(row) > user_column and row[user_column]]
                    enabled_values = [row[enabled_column] for row in data_rows
                                      if enabled_column is not None and len(row) > enabled_column
                                      and row[enabled_column] is not None]
                    enabled = bool(enabled_values[0]) if enabled_values else self.enabled.get()
            if not isinstance(users, (list, tuple)):
                raise ValueError("The file does not contain a list of usernames.")
            clean_users = parse_users("\n".join(str(user) for user in users))
            if not messagebox.askyesno(
                "Replace watchlist?", f"Import {len(clean_users)} usernames for {self.key}?\n\n"
                "This replaces the current list for the selected account.", parent=self,
            ):
                return
            self.enabled.set(enabled)
            self.editor.delete("1.0", "end")
            self.editor.insert("1.0", "\n".join(clean_users))
            self.save()
            self.status.configure(text=f"Imported {len(clean_users)} usernames for {self.key}.")
        except Exception as exc:
            messagebox.showerror("Import failed", str(exc), parent=self)

    def check(self):
        self.save()
        self.scheduler.check(self.key)

    def download_now(self):
        self.save()
        key = self.key
        account = key
        if account not in list_saved_sessions():
            messagebox.showinfo("Choose session", "Choose a saved session to download this list.", parent=self)
            return
        self.scheduler.forced_account = ""
        self.scheduler.check(key)

    def open_folder(self):
        output = self.scheduler.app.output_dir_var.get().strip()
        if not output:
            self.status.configure(text="Choose an output folder first.")
            return
        self.scheduler.app._open_in_explorer(output)

    def close(self):
        self.scheduler.window = None
        self.destroy()
