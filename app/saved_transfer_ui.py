"""Assign saved posts to destination accounts in groups."""

from collections import Counter
from tkinter import messagebox

import customtkinter as ctk
from PIL import Image

from app.range_selection import bind_shift_click, range_ids
from app.theme import (
    ACCENT, ACCENT_HOVER, ACCENT_TEXT, BG_CONTROL, BG_CONTROL_HOVER,
    BG_SURFACE, BG_WINDOW, TEXT_PRIMARY,
)
from app.window_position import center_over


class TransferChooser(ctk.CTkToplevel):
    def __init__(self, parent, records, accounts, on_confirm, partial=False, on_preview=None):
        super().__init__(parent)
        self.title("Copy saved posts to accounts")
        self.geometry("650x620")
        self.configure(fg_color=BG_WINDOW)
        self.transient(parent)
        self._parent = parent
        self._confirm_callback = on_confirm
        self._rows = []
        self._records = {record["id"]: record for record in records}
        self._draft_accounts = {}
        self._checks = {}
        self._row_widgets = {}
        self._images = []
        self._anchor = None
        self._accounts = accounts
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        self._heading = "Assign currently loaded posts" if partial else "Assign saved posts"
        self.heading_label = ctk.CTkLabel(self, text="", text_color=TEXT_PRIMARY,
                                         font=ctk.CTkFont(size=18, weight="bold"))
        self.heading_label.grid(row=0, column=0, sticky="w", padx=14, pady=(10, 4))
        bulk = ctk.CTkFrame(self, fg_color="transparent")
        bulk.grid(row=1, column=0, sticky="ew", padx=14, pady=4)
        self._bulk = ctk.StringVar(value="Choose account")
        ctk.CTkOptionMenu(bulk, variable=self._bulk, values=["Choose account", *accounts],
                          fg_color=BG_CONTROL, button_color=BG_CONTROL,
                          button_hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY).pack(side="left")
        self._button(bulk, "Assign selected", self._assign_selected).pack(side="left", padx=6)
        self._button(bulk, "Assign all", self._assign_all).pack(side="left")
        selection = ctk.CTkFrame(self, fg_color="transparent")
        selection.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 6))
        for label, callback in (("Select all", lambda: self._select("all")),
                                ("Select assigned", lambda: self._select("assigned")),
                                ("Unassigned", lambda: self._select("unassigned")),
                                ("Clear selection", lambda: self._select("none"))):
            button = self._button(selection, label, callback)
            if label == "Select assigned":
                button.configure(width=110)
            button.pack(side="left", padx=(0, 5))
        self.selection_label = ctk.CTkLabel(selection, text="0 selected", text_color=TEXT_PRIMARY)
        self.selection_label.pack(side="left", padx=5)
        gallery = ctk.CTkScrollableFrame(self, fg_color=BG_SURFACE)
        gallery.grid(row=3, column=0, sticky="nsew", padx=14)
        gallery.grid_columnconfigure(1, weight=1)
        for index, record in enumerate(records):
            media_id = record["id"]
            image = None
            if record.get("thumbnail"):
                try:
                    with Image.open(record["thumbnail"]) as source:
                        picture = source.copy()
                    image = ctk.CTkImage(light_image=picture, dark_image=picture, size=(48, 40))
                    self._images.append(image)
                except OSError:
                    pass
            thumb = ctk.CTkLabel(gallery, text="" if image else str(index + 1), image=image, width=52, height=42)
            thumb.grid(row=index, column=0, padx=4, pady=3)
            if on_preview:
                thumb.bind("<Button-1>", lambda e, r=record: on_preview(self, r))
            else:
                thumb.bind("<Button-1>", lambda e, mid=media_id: self._click(mid, False))
            thumb.bind("<Shift-Button-1>", lambda e, mid=media_id: self._click(mid, True))
            selected = ctk.BooleanVar(value=False)
            self._checks[media_id] = selected
            label = f"@{record['owner']} · {record.get('code', media_id)}"
            checkbox = ctk.CTkCheckBox(gallery, text=label, variable=selected,
                                       fg_color=ACCENT, checkmark_color=ACCENT_TEXT,
                                       command=lambda mid=media_id: self._clicked(mid))
            checkbox.grid(row=index, column=1, sticky="w", padx=6)
            bind_shift_click(checkbox, lambda mid=media_id: self._range(mid))
            target = ctk.StringVar(value="Unassigned")
            target_label = ctk.CTkLabel(gallery, textvariable=target, width=120, text_color=TEXT_PRIMARY)
            target_label.grid(row=index, column=2, padx=6)
            self._row_widgets[media_id] = (thumb, checkbox, target_label)
            self._rows.append((media_id, target))
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=4, column=0, sticky="ew", padx=14, pady=10)
        self.summary = ctk.CTkLabel(footer, text="", text_color=TEXT_PRIMARY, wraplength=610, justify="left")
        self.summary.pack(anchor="w", pady=(0, 6))
        self._remove = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(footer, text="Remove from original after verification", variable=self._remove,
                        fg_color=ACCENT, checkmark_color=ACCENT_TEXT).pack(anchor="w", pady=(0, 8))
        buttons = ctk.CTkFrame(footer, fg_color="transparent")
        buttons.pack(anchor="w")
        self.copy_button = ctk.CTkButton(buttons, text="Copy saved posts", fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                         text_color=ACCENT_TEXT, command=self._confirm)
        self.copy_button.pack(side="left")
        self._button(buttons, "Cancel", self._close).pack(side="left", padx=8)
        self._update_summary()
        self.protocol("WM_DELETE_WINDOW", self._close)
        center_over(self, parent)
        self.grab_set()

    @staticmethod
    def _button(parent, text, command):
        return ctk.CTkButton(parent, text=text, width=95, height=28, fg_color=BG_CONTROL,
                             hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY, command=command)

    def _clicked(self, media_id):
        self._anchor = media_id
        self._update_summary()

    def _click(self, media_id, shift):
        if shift:
            self._range(media_id)
        else:
            var = self._checks[media_id]
            var.set(not var.get())
            self._clicked(media_id)
        return "break"

    def _range(self, media_id):
        for item in range_ids(self._checks, self._anchor, media_id):
            self._checks[item].set(True)
        if self._anchor not in self._checks:
            self._anchor = media_id
        self._update_summary()

    def _select(self, mode):
        for media_id, target in self._rows:
            self._checks[media_id].set(
                mode == "all" or (mode == "unassigned" and target.get() == "Unassigned")
                or (mode == "assigned" and target.get() != "Unassigned")
            )
        self._anchor = None
        self._update_summary()

    def _assign_selected(self):
        account = self._bulk.get()
        if account not in self._accounts:
            messagebox.showinfo("Choose account", "Choose a destination account first.", parent=self)
            return
        for media_id, target in self._rows:
            if self._checks[media_id].get():
                target.set(account)
                self._draft_accounts.pop(media_id, None)
                self._checks[media_id].set(False)
        self._anchor = None
        self._update_summary()

    def _assign_all(self):
        self._select("all")
        self._assign_selected()

    @property
    def accounts(self):
        return tuple(self._accounts)

    def assigned_account(self, media_id):
        return next((target.get() for item, target in self._rows if item == media_id), "Unassigned")

    def next_record(self, media_id):
        ids = [item for item, _ in self._rows]
        if media_id not in ids or ids.index(media_id) + 1 >= len(ids):
            return None
        return self._records[ids[ids.index(media_id) + 1]]

    def previous_record(self, media_id):
        ids = [item for item, _ in self._rows]
        if media_id not in ids or ids.index(media_id) == 0:
            return None
        return self._records[ids[ids.index(media_id) - 1]]

    def preview_account(self, media_id):
        return self._draft_accounts.get(media_id, self.assigned_account(media_id))

    def remember_preview_account(self, media_id, account):
        if account in self._accounts:
            self._draft_accounts[media_id] = account

    def assign_post(self, media_id, account):
        if account not in self._accounts:
            return False
        for item, target in self._rows:
            if item == media_id:
                target.set(account)
                self._draft_accounts.pop(media_id, None)
                self._checks[item].set(False)
                self._update_summary()
                return True
        return False

    def remove_post(self, media_id):
        if media_id not in self._row_widgets:
            return False
        for widget in self._row_widgets.pop(media_id):
            widget.destroy()
        self._rows = [(item, target) for item, target in self._rows if item != media_id]
        self._checks.pop(media_id, None)
        self._draft_accounts.pop(media_id, None)
        if self._anchor == media_id:
            self._anchor = None
        self._update_summary()
        return True

    def _update_summary(self):
        self.heading_label.configure(text=f"{self._heading} · {len(self._rows)} posts")
        self.copy_button.configure(state="normal" if self._rows else "disabled")
        selected = sum(var.get() for var in self._checks.values())
        counts = Counter(target.get() for _, target in self._rows)
        self.selection_label.configure(text=f"{selected} selected")
        parts = [f"{account} · {counts[account]}" for account in self._accounts if counts[account]]
        parts.append(f"Unassigned · {counts['Unassigned']}")
        self.summary.configure(text="   ".join(parts))

    def _confirm(self):
        assignments = [dict(id=media_id, target=target.get()) for media_id, target in self._rows
                       if target.get() in self._accounts]
        if not assignments:
            messagebox.showinfo("Choose accounts", "Assign at least one post to a destination account.", parent=self)
            return
        remove = self._remove.get()
        if remove and not messagebox.askyesno(
            "Remove originals?", "Remove these bookmarks from the original account after each destination save is verified?",
            parent=self, default=messagebox.NO,
        ):
            return
        self._close()
        self._confirm_callback(assignments, remove)

    def _close(self):
        self.destroy()
        if self._parent.winfo_exists():
            self._parent.grab_set()
