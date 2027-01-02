"""Saved-post browser and management window."""

from __future__ import annotations

import json
import tempfile
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image

from app.runner import InstaloaderRunner
from app.range_selection import bind_shift_click, range_ids
from app.saved import SAVED_EVENT
from app.window_position import center_over
from app.theme import (
    ACCENT, ACCENT_TEXT, BG_ACTIVE_TAB, BG_CONTROL, BG_CONTROL_HOVER, BG_SURFACE,
    BG_WINDOW, DANGER_RED, TEXT_PRIMARY,
)


class SavedManager(ctk.CTkToplevel):
    PAGE_SIZE = 40

    def __init__(self, parent, command: list[str], request: dict, output_dir: str):
        super().__init__(parent)
        self.title("Manage saved posts")
        self.geometry("780x620")
        self.configure(fg_color=BG_WINDOW)
        self.transient(parent)
        self._parent = parent
        self._command = command
        self._request = request
        self._output_dir = output_dir
        self._temp = tempfile.TemporaryDirectory(prefix="gplus-saved-")
        self._runner = InstaloaderRunner()
        self._closed = False
        self._busy = False
        self._refreshing = False
        self._action = ""
        self._cursor = ""
        self._all = False
        self._selected = set()
        self._excluded = set()
        self._checks = {}
        self._anchor = None
        self._export_runner = InstaloaderRunner()
        self._export_busy = False
        self._export_result = None
        self._export_error = ""
        self._transfer_runner = InstaloaderRunner()
        self._transfer_busy = False
        self._transfer_result = None
        self._transfer_error = ""
        self._transfer_warnings = []
        self._records = []
        self._page_index = 0
        self._listing_complete = False
        self._saw_last_page = False
        self._pending_action = None
        self._preview_delete = None
        self._resume_cursor = None
        self._removed_ids = set()
        self._removing_everything = False
        self._images = []
        self._result = None
        self._error = ""
        self._operation_warnings = []
        self._account = ""
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=14, pady=10)
        self.all_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(header, text="Select all saved", variable=self.all_var, fg_color=ACCENT,
                        checkmark_color=ACCENT_TEXT, command=self._toggle_all).pack(side="left", padx=4)
        self.more_btn = self._button(header, "Retry loading", self._more)
        self.more_btn.pack(side="left", padx=8)
        self.refresh_btn = self._button(header, "Refresh", self._refresh_saved)
        self.refresh_btn.pack(side="left", padx=4)
        self.status = ctk.CTkLabel(header, text="Connecting...", text_color=TEXT_PRIMARY)
        self.status.pack(side="left", padx=8)

        self.gallery = ctk.CTkScrollableFrame(self, fg_color=BG_SURFACE)
        self.gallery.grid(row=1, column=0, sticky="nsew", padx=12)
        self.gallery.grid_columnconfigure((0, 1, 2, 3), weight=1)
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=12, pady=12)
        footer.grid_columnconfigure((0, 1, 2, 3), weight=1)
        actions = (
            ("Download selected", lambda: self._operate("download", False), False),
            ("Download all", lambda: self._operate("download", True), False),
            ("Remove selected", lambda: self._operate("remove", False), True),
            ("Remove all", lambda: self._operate("remove", True), True),
        )
        self._action_buttons = []
        for index, (label, callback, danger) in enumerate(actions):
            btn = self._button(footer, label, callback, danger)
            btn.grid(row=0, column=index, sticky="ew", padx=3)
            self._action_buttons.append(btn)
        export_row = ctk.CTkFrame(footer, fg_color="transparent")
        export_row.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        self._export_buttons = []
        for label, fmt in (("Export JSON", "json"), ("Export CSV", "csv"), ("Export Excel", "xlsx")):
            btn = self._button(export_row, label, lambda f=fmt: self._export(f))
            btn.pack(side="left", padx=3)
            self._export_buttons.append(btn)
        self.import_btn = self._button(export_row, "Import JSON/CSV", self._import_file)
        self.import_btn.pack(side="left", padx=3)
        self._export_buttons.append(self.import_btn)
        self.export_status = ctk.CTkLabel(export_row, text="", text_color=TEXT_PRIMARY)
        self.export_status.pack(side="left", padx=8)
        navigation = ctk.CTkFrame(footer, fg_color="transparent")
        navigation.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        self.prev_btn = self._button(navigation, "Previous", lambda: self._change_page(-1))
        self.prev_btn.pack(side="left")
        self.page_label = ctk.CTkLabel(navigation, text="Page 1", text_color=TEXT_PRIMARY)
        self.page_label.pack(side="left", padx=10)
        self.next_btn = self._button(navigation, "Next", lambda: self._change_page(1))
        self.next_btn.pack(side="left")
        self.transfer_btn = self._button(navigation, "Copy to accounts", self._open_transfer)
        self.transfer_btn.pack(side="right", padx=4)
        self._action_buttons.append(self.transfer_btn)
        self.transfer_status = ctk.CTkLabel(navigation, text="Shift-click to select a range", text_color=TEXT_PRIMARY)
        self.transfer_status.pack(side="left", padx=10)
        self._update_pages()
        center_over(self, parent)
        self._start("list")
        self.grab_set()

    def _button(self, parent, label, callback, danger=False):
        return ctk.CTkButton(parent, text=label, width=100, height=30,
                             fg_color=DANGER_RED if danger else BG_CONTROL,
                             hover_color=BG_ACTIVE_TAB if danger else BG_CONTROL_HOVER,
                             text_color="#ffffff" if danger else TEXT_PRIMARY, command=callback)

    def _set_busy(self, busy):
        self._busy = busy
        self._refresh_actions()
        self.more_btn.configure(state="normal" if not busy and self._cursor else "disabled")

    def _can_act(self):
        return not self._refreshing and (not self._busy or (
            self._action == "list" and bool(self._account) and self._pending_action is None))

    def _refresh_actions(self):
        can_refresh = (not self._busy or (self._action == "list" and self._account
                       and self._pending_action is None))
        self.refresh_btn.configure(state="normal" if can_refresh and not self._refreshing
                                   and not self._transfer_busy else "disabled")
        for btn in self._action_buttons:
            btn.configure(state="normal" if self._can_act() else "disabled")
        if self._transfer_busy:
            self.transfer_btn.configure(state="disabled")
        for btn in self._export_buttons:
            btn.configure(state="normal" if self._account and not self._export_busy else "disabled")
        self.import_btn.configure(state="normal" if self._account and self._can_act() else "disabled")

    def _request_action(self, action, **values):
        if not self._can_act():
            return
        if self._busy:
            self._pending_action = (action, values)
            (Path(self._temp.name) / "pause-list").touch()
            self._refresh_actions()
            self.status.configure(text="Pausing loading for your action...")
        else:
            self._start(action, **values)

    def _start(self, action, **values):
        self._action = action
        self._result = None
        self._error = ""
        self._operation_warnings = []
        if action == "list":
            self._listing_complete = False
            self._saw_last_page = False
            (Path(self._temp.name) / "pause-list").unlink(missing_ok=True)
        elif action in ("remove", "transfer"):
            self._removed_ids.clear()
            self._removing_everything = bool(values.get("all") and not values.get("excluded"))
        self._set_busy(True)
        self.status.configure(text={"list": "Loading saved posts...", "download": "Downloading...",
                                    "remove": "Removing saved items...", "export": "Exporting all saved posts...",
                                    "transfer": "Copying saved posts to accounts...",
                                    "import": "Importing saved posts..."}[action])
        request = dict(self._request, action=action, folder=self._temp.name, expected_account=self._account, **values)
        try:
            self._runner.start(
                self._command, self._output_dir if action == "download" else self._temp.name,
                lambda line: self._parent.after(0, self._event, line),
                lambda rc, stopped: self._parent.after(0, self._finish, rc),
            )
            self._runner.send_input(json.dumps(request))
        except (OSError, RuntimeError) as exc:
            self._error = str(exc)
            self._set_busy(False)
            self.status.configure(text=self._error)
            if action == "remove" and self._preview_delete:
                _, callback = self._preview_delete
                self._preview_delete = None
                callback(False, self._error)

    def _event(self, line):
        if self._closed or not line.startswith(SAVED_EVENT):
            return
        try:
            event = json.loads(line[len(SAVED_EVENT):])
        except json.JSONDecodeError:
            return
        kind = event["type"]
        if kind == "account":
            self._account = event["username"]
            self.title(f"Saved posts · @{event['username']}")
            self._refresh_actions()
        elif kind == "item":
            self._add_item(event)
        elif kind == "page":
            self._cursor = event["cursor"]
            self._saw_last_page = not self._cursor
        elif kind == "progress":
            total = event["total"]
            self.status.configure(text=f"{event['current']} / {total}" if total else f"Processed {event['current']}")
        elif kind == "done":
            self._result = event
        elif kind == "removed":
            self._removed_ids.add(event["id"])
        elif kind in ("error", "warning"):
            self._error = event["text"]
            if self._action == "transfer" or self._preview_delete:
                self._operation_warnings.append(self._error)
            self.status.configure(text=self._error[:90])

    def _add_item(self, event):
        media_id = event["id"]
        if media_id in self._checks:
            return
        index = len(self._records)
        self._records.append(event)
        self._checks[media_id] = ctk.BooleanVar(
            value=media_id not in self._excluded if self._all else media_id in self._selected)
        if index // self.PAGE_SIZE == self._page_index:
            self._draw_card(event, index % self.PAGE_SIZE)
        self._update_pages()
        if self._busy and self._action == "list" and self._pending_action is None:
            self.status.configure(text=f"Loaded {len(self._checks)} saved posts...")

    def _update_pages(self):
        total = max(1, (len(self._records) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.page_label.configure(text=f"Page {self._page_index + 1} of {total}")
        self.prev_btn.configure(state="normal" if self._page_index > 0 else "disabled")
        self.next_btn.configure(state="normal" if self._page_index + 1 < total else "disabled")

    def _change_page(self, delta):
        target = self._page_index + delta
        if target < 0 or target * self.PAGE_SIZE >= len(self._records):
            return
        self._page_index = target
        for child in self.gallery.winfo_children():
            child.destroy()
        self._images.clear()
        start = target * self.PAGE_SIZE
        for index, event in enumerate(self._records[start:start + self.PAGE_SIZE]):
            self._draw_card(event, index)
        self.gallery._parent_canvas.yview_moveto(0)
        self._update_pages()

    def _draw_card(self, event, index):
        media_id = event["id"]
        card = ctk.CTkFrame(self.gallery, fg_color=BG_CONTROL)
        card.grid(row=index // 4, column=index % 4, padx=4, pady=4, sticky="n")
        image = None
        if event.get("thumbnail"):
            try:
                with Image.open(Path(event["thumbnail"])) as source:
                    picture = source.copy()
                image = ctk.CTkImage(light_image=picture, dark_image=picture, size=picture.size)
                self._images.append(image)
            except OSError:
                pass
        preview = ctk.CTkLabel(card, text="" if image else "No preview", image=image, width=150, height=110)
        preview.pack(padx=3, pady=3)
        preview.bind("<Button-1>", lambda e, mid=media_id: self._click_preview(mid, False))
        preview.bind("<Shift-Button-1>", lambda e, mid=media_id: self._click_preview(mid, True))
        var = self._checks[media_id]
        label = f"@{event['owner']}" + (" · video" if event.get("video") else "")
        checkbox = ctk.CTkCheckBox(card, text=label[:23], variable=var, fg_color=ACCENT, checkmark_color=ACCENT_TEXT,
                                   checkbox_width=16, checkbox_height=16,
                                   command=lambda mid=media_id: self._check_item(mid))
        checkbox.pack(padx=4, pady=5)
        bind_shift_click(checkbox, lambda mid=media_id: self._select_range(mid))
        date = (event.get("date") or "")[:10]
        ctk.CTkLabel(card, text=(event.get("name") or "")[:24] + (" · " if event.get("name") else "") + date,
                     text_color=TEXT_PRIMARY, font=ctk.CTkFont(size=11)).pack(padx=3)
        if event.get("link"):
            ctk.CTkButton(card, text="Open post", width=85, height=22, fg_color="transparent",
                          text_color=ACCENT, command=lambda url=event["link"]: webbrowser.open(url)).pack(pady=(0, 4))

    def _check_item(self, media_id):
        self._anchor = media_id
        checked = self._checks[media_id].get()
        if self._all:
            (self._excluded.discard if checked else self._excluded.add)(media_id)
        else:
            (self._selected.add if checked else self._selected.discard)(media_id)
        self._selection_status()

    def _select_range(self, media_id):
        ids = (record["id"] for record in self._records)
        for item in range_ids(ids, self._anchor, media_id):
            self._checks[item].set(True)
            if self._all:
                self._excluded.discard(item)
            else:
                self._selected.add(item)
        if self._anchor not in self._checks:
            self._anchor = media_id
        self._selection_status()

    def _click_preview(self, media_id, shift):
        if shift:
            self._select_range(media_id)
        else:
            var = self._checks[media_id]
            var.set(not var.get())
            self._check_item(media_id)
        return "break"

    def _toggle_all(self):
        self._anchor = None
        self._all = self.all_var.get()
        self._selected.clear()
        self._excluded.clear()
        for var in self._checks.values():
            var.set(self._all)
        self._selection_status()

    def _selection_status(self):
        selection = f"All saved ({len(self._excluded)} excluded)" if self._all else f"{len(self._selected)} selected"
        state = "Loading complete" if self._listing_complete else "Loading saved posts"
        text = f"{state} · {len(self._checks)} posts · {selection}"
        self.status.configure(text=text)

    def _more(self):
        if not self._busy:
            if not self._cursor:
                self._reset_gallery()
            self._start("list", cursor=self._cursor)

    def _refresh_saved(self):
        if self._refreshing or self._transfer_busy:
            return
        if self._busy:
            if self._action != "list" or self._pending_action:
                return
            self._pending_action = ("refresh", {})
            (Path(self._temp.name) / "pause-list").touch()
            self._refresh_actions()
            self.status.configure(text="Refreshing saved posts...")
            return
        selected, excluded, all_saved = set(self._selected), set(self._excluded), self._all
        self._reset_gallery()
        self._selected, self._excluded, self._all = selected, excluded, all_saved
        self.all_var.set(all_saved)
        self._resume_cursor = None
        self._refreshing = True
        self._start("list")

    def _export(self, fmt):
        if self._export_busy or not self._account:
            return
        destination = filedialog.asksaveasfilename(
            parent=self, title="Export all saved posts", defaultextension="." + fmt,
            initialfile="instagram_saved." + fmt,
            filetypes=[({"json": "JSON", "csv": "CSV", "xlsx": "Excel workbook"}[fmt], "*." + fmt)],
        )
        if destination:
            self._export_result = None
            self._export_error = ""
            self._export_busy = True
            self._refresh_actions()
            self.export_status.configure(text="Exporting...")
            request = dict(self._request, action="export", folder=self._temp.name,
                           expected_account=self._account, destination=destination, format=fmt)
            try:
                self._export_runner.start(
                    self._command, self._temp.name,
                    lambda line: self._parent.after(0, self._export_event, line),
                    lambda rc, stopped: self._parent.after(0, self._export_finish, rc),
                )
                self._export_runner.send_input(json.dumps(request))
            except (OSError, RuntimeError) as exc:
                self._export_busy = False
                self._refresh_actions()
                self.export_status.configure(text=str(exc)[:60])

    def _export_event(self, line):
        if self._closed or not line.startswith(SAVED_EVENT):
            return
        try:
            event = json.loads(line[len(SAVED_EVENT):])
        except json.JSONDecodeError:
            return
        if event["type"] == "progress":
            self.export_status.configure(text=f"Exported {event['current']} posts...")
        elif event["type"] == "done":
            self._export_result = event
        elif event["type"] == "error":
            self._export_error = event["text"]

    def _export_finish(self, rc):
        self._export_busy = False
        if self._closed:
            if not self._busy and not self._transfer_busy:
                self._temp.cleanup()
            return
        self._refresh_actions()
        if rc == 0 and self._export_result:
            result = self._export_result
            self.export_status.configure(text=f"Export successful · {result['count']} posts")
            messagebox.showinfo("Export successful",
                                f"Exported {result['count']} posts. Images unavailable: {result['failures']}.\n"
                                f"{result['path']}", parent=self)
        else:
            self.export_status.configure(text=(self._export_error or "Export failed.")[:70])

    def _operate(self, action, all_items):
        if not self._can_act():
            return
        use_all = all_items or self._all
        ids = [] if use_all else sorted(self._selected)
        excluded = sorted(self._excluded) if self._all and not all_items else []
        if not use_all and not ids:
            self.status.configure(text="Select at least one post.")
            return
        if action == "remove":
            scope = ("ALL saved posts" if all_items else
                     f"all saved posts except {len(excluded)} excluded" if use_all else f"{len(ids)} selected posts")
            if not messagebox.askyesno("Remove from Instagram Saved?",
                                       f"Remove {scope} from your Instagram Saved list?\nDownloaded files and original posts stay intact.",
                                       parent=self, default=messagebox.NO):
                return
        self._request_action(action, all=use_all, ids=ids, excluded=excluded)

    def _open_transfer(self):
        if not self._can_act() or not self._account or self._transfer_busy:
            return
        records = [record for record in self._records
                   if (record["id"] not in self._excluded if self._all else record["id"] in self._selected)]
        if not records:
            self.status.configure(text="Select posts to copy first.")
            return
        from app.config import list_saved_sessions
        accounts = [name for name in list_saved_sessions() if name.casefold() != self._account.casefold()]
        if not accounts:
            messagebox.showinfo("Destination account needed",
                                "Save a session for another account on the Account tab, then return here.",
                                parent=self)
            return
        from app.saved_transfer_ui import TransferChooser
        TransferChooser(self, records, accounts, self._copy_selected, partial=self._all and not self._listing_complete,
                        on_preview=self._open_saved_preview)

    def _open_saved_preview(self, parent, record):
        from app.saved_preview_ui import SavedPreview
        request = dict(self._request, expected_account=self._account)
        next_record = parent.next_record(record["id"])
        previous_record = parent.previous_record(record["id"])

        def open_record(destination):
            if destination and parent.winfo_exists():
                parent.after_idle(lambda: self._open_saved_preview(parent, destination)
                                  if parent.winfo_exists() else None)

        def open_previous(account):
            parent.remember_preview_account(record["id"], account)
            open_record(previous_record)

        def delete_bookmark(done):
            def finished(success, error):
                if success and parent.winfo_exists():
                    parent.remove_post(record["id"])
                done(success, error)
            return self._delete_from_preview(record["id"], finished)

        SavedPreview(parent, self._command, request, record, accounts=parent.accounts,
                     assigned=parent.preview_account(record["id"]),
                     on_assign=lambda account: parent.assign_post(record["id"], account),
                     on_remove=lambda: parent.remove_post(record["id"]),
                     on_next=lambda: open_record(next_record),
                     on_previous=open_previous if previous_record else None, on_delete=delete_bookmark)

    def _delete_from_preview(self, media_id, callback):
        if not self._can_act() or self._preview_delete or self._transfer_busy:
            return False
        self._preview_delete = (media_id, callback)
        self._request_action("remove", ids=[media_id], all=False, excluded=[])
        return True

    def _import_file(self):
        if not self._can_act() or not self._account:
            return
        from pathlib import Path
        from csv import Error as CSVError
        from app.saved_import import read_import
        from app.saved_import_ui import ImportChooser
        filename = filedialog.askopenfilename(parent=self, title="Import saved posts",
                                              filetypes=[("JSON or CSV", "*.json *.csv"), ("JSON", "*.json"),
                                                         ("CSV", "*.csv")])
        if not filename:
            return
        try:
            records, skipped = read_import(Path(filename))
        except (OSError, ValueError, UnicodeError, CSVError) as exc:
            messagebox.showerror("Import failed", str(exc), parent=self)
            return
        if not records:
            messagebox.showinfo("No posts found", "The file contains no valid Instagram post links.", parent=self)
            return
        ImportChooser(self, records, skipped, self._account,
                      lambda codes: self._request_action("import", codes=codes))

    def _copy_selected(self, assignments, remove):
        if remove:
            # Removing originals changes the feed, so pause listing first.
            self._request_action("transfer", assignments=assignments, remove_original=True)
            return
        self._transfer_result = None
        self._transfer_error = ""
        self._transfer_warnings = []
        self._transfer_busy = True
        self._refresh_actions()
        self.transfer_status.configure(text="Copying in background...")
        request = dict(self._request, action="transfer", folder=self._temp.name,
                       expected_account=self._account, assignments=assignments, remove_original=False)
        try:
            self._transfer_runner.start(
                self._command, self._temp.name,
                lambda line: self._parent.after(0, self._transfer_event, line),
                lambda rc, stopped: self._parent.after(0, self._transfer_finish, rc),
            )
            self._transfer_runner.send_input(json.dumps(request))
        except (OSError, RuntimeError) as exc:
            self._transfer_busy = False
            self._refresh_actions()
            self.transfer_status.configure(text=str(exc)[:50])

    def _transfer_event(self, line):
        if self._closed or not line.startswith(SAVED_EVENT):
            return
        try:
            event = json.loads(line[len(SAVED_EVENT):])
        except json.JSONDecodeError:
            return
        if event["type"] == "progress":
            self.transfer_status.configure(text=f"Verified {event['current']} / {event['total']}")
        elif event["type"] == "done":
            self._transfer_result = event
        elif event["type"] in ("error", "warning"):
            self._transfer_error = event["text"]
            self._transfer_warnings.append(self._transfer_error)

    def _show_copy_result(self, text, failures, warnings):
        if failures:
            details = "\n".join(dict.fromkeys(warnings[:3])) or "Instagram did not verify the destination saves."
            messagebox.showwarning("Copy finished with errors", f"{text}\n\n{details}", parent=self)
        else:
            messagebox.showinfo("Copy complete", text, parent=self)

    def _transfer_finish(self, rc):
        self._transfer_busy = False
        if self._closed:
            if not self._busy and not self._export_busy:
                self._temp.cleanup()
            return
        self._refresh_actions()
        if self._transfer_result:
            result = self._transfer_result
            text = f"Copied and verified: {result['count']}. Failed: {result['failures']}."
            self.transfer_status.configure(text=text)
            self._show_copy_result(text, result["failures"], self._transfer_warnings)
        else:
            self.transfer_status.configure(text=(self._transfer_error or "Copy failed.")[:60])
            messagebox.showerror("Copy failed", self._transfer_error or "The copy worker stopped unexpectedly.", parent=self)

    def _finish(self, rc):
        self._busy = False
        if self._closed:
            if not self._export_busy and not self._transfer_busy:
                self._temp.cleanup()
            return
        self._set_busy(False)
        if self._action in ("remove", "transfer"):
            self._remove_from_gallery(self._removed_ids)
        if self._action == "remove" and self._preview_delete:
            media_id, callback = self._preview_delete
            self._preview_delete = None
            success = media_id in self._removed_ids
            callback(success, "" if success else (self._error or "Instagram did not confirm removal."))
            self._resume_listing()
            return
        if self._action == "list":
            if self._pending_action:
                action, values = self._pending_action
                self._pending_action = None
                if action == "refresh":
                    self._refresh_saved()
                    return
                self._resume_cursor = None if self._saw_last_page else self._cursor
                self._listing_complete = self._saw_last_page
                self._start(action, **values)
                return
            if self._refreshing:
                self._refreshing = False
                if not rc:
                    self._selected.intersection_update(self._checks)
                    self._excluded.intersection_update(self._checks)
                self._refresh_actions()
            if rc:
                self.more_btn.configure(state="normal")
                self.status.configure(text=(self._error or "Could not load saved posts.")[:90])
            else:
                self._listing_complete = True
                self._selection_status()
            return
        if self._result:
            result = self._result
            if result["action"] == "export":
                text = (f"Exported {result['count']} posts. Images unavailable: {result['failures']}.\n"
                        f"{result['path']}")
                messagebox.showinfo("Saved posts export", text, parent=self)
                self.status.configure(text=f"Exported {result['count']} posts")
                self._resume_listing()
                return
            if result["action"] == "transfer":
                text = (f"Copied and verified: {result['count']}. Removed from original: {result['removed']}. "
                        f"Failed: {result['failures']}.")
                self._show_copy_result(text, result["failures"], self._operation_warnings)
                self.status.configure(text=text)
                self._resume_listing()
                return
            if result["action"] == "import":
                text = f"Imported and verified: {result['count']}. Failed: {result['failures']}."
                messagebox.showinfo("Import complete", text, parent=self)
                self._resume_cursor = None
                self._reset_gallery()
                self._start("list")
                return
            if result["action"] == "remove":
                text = f"Removed: {result['count']}. Failed: {result['failures']}."
                title = "Saved posts"
            else:
                text = f"Download complete. Processed: {result['count']}. Failed: {result['failures']}."
                title = "Download complete" if not result["failures"] else "Download finished with errors"
            messagebox.showinfo(title, text, parent=self)
            if result["action"] == "remove":
                if self._removing_everything and not result["failures"]:
                    self._resume_cursor = None
                    self._listing_complete = True
                self.status.configure(text=text)
                self._resume_listing()
            else:
                self.status.configure(text=text)
                self._resume_listing()
        else:
            self.status.configure(text=(self._error or "Operation failed.")[:90])
            self._resume_listing()

    def _remove_from_gallery(self, removed):
        """Update the current gallery using confirmed removals only."""
        if not removed:
            return
        canvas = self.gallery._parent_canvas
        scroll = canvas.yview()[0]
        self._records = [record for record in self._records if record["id"] not in removed]
        for media_id in removed:
            self._checks.pop(media_id, None)
            self._selected.discard(media_id)
            self._excluded.discard(media_id)
        if self._anchor in removed:
            self._anchor = None
        last_page = max(0, (len(self._records) - 1) // self.PAGE_SIZE)
        self._page_index = min(self._page_index, last_page)
        for child in self.gallery.winfo_children():
            child.destroy()
        self._images.clear()
        start = self._page_index * self.PAGE_SIZE
        for index, record in enumerate(self._records[start:start + self.PAGE_SIZE]):
            self._draw_card(record, index)
        self._update_pages()
        self.after_idle(lambda: canvas.yview_moveto(scroll) if self.winfo_exists() else None)

    def _resume_listing(self):
        if self._resume_cursor is not None:
            cursor, self._resume_cursor = self._resume_cursor, None
            self._start("list", cursor=cursor)

    def _reset_gallery(self):
        for child in self.gallery.winfo_children():
            child.destroy()
        self._checks.clear()
        self._anchor = None
        self._records.clear()
        self._page_index = 0
        self._listing_complete = False
        self._images.clear()
        self._selected.clear()
        self._excluded.clear()
        self._all = False
        self.all_var.set(False)
        self._cursor = ""
        self._update_pages()

    def _close(self):
        if self._busy and self._action == "remove":
            if not messagebox.askyesno("Stop removal?", "Some saved posts may already have been removed. Stop now?", parent=self):
                return
        self._closed = True
        if self._runner.is_running:
            self._runner.stop()
        if self._export_runner.is_running:
            self._export_runner.stop()
        if self._transfer_runner.is_running:
            self._transfer_runner.stop()
        if not self._busy and not self._export_busy and not self._transfer_busy:
            self._temp.cleanup()
        self.destroy()
