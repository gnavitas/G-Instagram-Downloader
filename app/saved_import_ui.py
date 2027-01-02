"""Review local bookmark links before saving them to Instagram."""

import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk

from app.theme import ACCENT, ACCENT_TEXT, BG_CONTROL, BG_CONTROL_HOVER, BG_WINDOW, TEXT_PRIMARY
from app.window_position import center_over


class ImportChooser(ctk.CTkToplevel):
    def __init__(self, parent, records, skipped, account, on_confirm):
        super().__init__(parent)
        self.title("Import saved posts")
        self.geometry("560x500")
        self.configure(fg_color=BG_WINDOW)
        self.transient(parent)
        self.parent_window = parent
        self.records = records
        self.account = account
        self.on_confirm = on_confirm
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(self, text=f"Review {len(records)} links for @{account}",
                     text_color=TEXT_PRIMARY, font=ctk.CTkFont(size=16, weight="bold")).grid(
                         row=0, column=0, sticky="w", padx=14, pady=10)
        frame = ctk.CTkFrame(self)
        frame.grid(row=1, column=0, sticky="nsew", padx=14)
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(0, weight=1)
        dark = ctk.get_appearance_mode() == "Dark"
        self.listbox = tk.Listbox(frame, selectmode="extended", exportselection=False,
                                 bg="#262626" if dark else "#ffffff", fg="#f5f5f5" if dark else "#171717",
                                 selectbackground="#555555" if dark else "#cccccc", borderwidth=0,
                                 highlightthickness=0)
        self.listbox.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        scrollbar = ctk.CTkScrollbar(frame, command=self.listbox.yview)
        scrollbar.grid(row=0, column=1, sticky="ns", pady=6)
        self.listbox.configure(yscrollcommand=scrollbar.set)
        for record in records:
            self.listbox.insert("end", f"{record['owner']}  {record['link']}")
        self.listbox.selection_set(0, "end")
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=14, pady=10)
        ctk.CTkLabel(footer, text=f"{skipped} invalid rows skipped. Use Shift or Ctrl to select.",
                     text_color=TEXT_PRIMARY).pack(anchor="w", pady=(0, 8))
        ctk.CTkButton(footer, text="Select all", width=80, fg_color=BG_CONTROL,
                      hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                      command=lambda: self.listbox.selection_set(0, "end")).pack(side="left", padx=3)
        ctk.CTkButton(footer, text="Import selected", fg_color=ACCENT, text_color=ACCENT_TEXT,
                      command=self._confirm).pack(side="left", padx=3)
        ctk.CTkButton(footer, text="Cancel", width=80, fg_color=BG_CONTROL,
                      hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY,
                      command=self.close).pack(side="left", padx=3)
        self.protocol("WM_DELETE_WINDOW", self.close)
        center_over(self, parent)
        self.grab_set()

    def _confirm(self):
        codes = [self.records[index]["code"] for index in self.listbox.curselection()]
        if not codes:
            return
        if messagebox.askyesno("Import bookmarks?", f"Save {len(codes)} posts to @{self.account}?",
                               parent=self, default=messagebox.NO):
            self.close()
            self.on_confirm(codes)

    def close(self):
        self.destroy()
        if self.parent_window.winfo_exists():
            self.parent_window.grab_set()
