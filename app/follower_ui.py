"""Manage detected unfollowers using saved account sessions."""

import json
import tempfile
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk
from PIL import Image

from app.config import list_saved_sessions
from app.runner import InstaloaderRunner
from app.saved import SAVED_EVENT
from app.theme import ACCENT, ACCENT_TEXT, BG_CONTROL, BG_CONTROL_HOVER, BG_SURFACE, BG_WINDOW, DANGER_RED, TEXT_PRIMARY
from app.window_position import center_over


class FollowerManager(ctk.CTkToplevel):
    def __init__(self, parent, command, preferred=""):
        super().__init__(parent)
        self.parent = parent
        self.command = command
        self.accounts = list_saved_sessions()
        self.runner = InstaloaderRunner()
        self.temp = tempfile.TemporaryDirectory(prefix="gplus-followers-", ignore_cleanup_errors=True)
        self.busy = False
        self.closed = False
        self.rows = {}
        self.row_widgets = {}
        self.row_checks = {}
        self.avatar_labels = {}
        self.avatar_images = {}
        self.listing_rendered = False
        self.listing_status = ""
        self.changed_ids = set()
        self.users = {}
        self.warnings = []
        self.result = None
        self.action = ""
        self.title("Unfollower tracker")
        self.geometry("620x520")
        self.configure(fg_color=BG_WINDOW)
        self.transient(parent)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=12, pady=10)
        self.account = ctk.StringVar(value=next((a for a in self.accounts if a.casefold() == preferred.casefold()),
                                                self.accounts[0] if self.accounts else "No saved sessions"))
        self.account_menu = self._menu(header, self.account, self.accounts or ["No saved sessions"], self._account_changed)
        self.account_menu.pack(side="left", padx=4)
        self.view = ctk.StringVar(value="Unfollowers")
        self.view_menu = self._menu(header, self.view, ["Unfollowers", "Followers", "Following"], self._view_changed)
        self.view_menu.pack(side="left", padx=4)
        self.scan = self._button(header, "Refresh", self.refresh)
        self.scan.pack(side="left", padx=4)
        self.status = ctk.CTkLabel(self, text="Compare followers with the previous local snapshot.",
                                   text_color=TEXT_PRIMARY, wraplength=580)
        self.status.grid(row=1, column=0, sticky="w", padx=16, pady=(0, 8))
        self.gallery = ctk.CTkScrollableFrame(self, fg_color=BG_SURFACE)
        self.gallery.grid(row=2, column=0, sticky="nsew", padx=12)
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=3, column=0, sticky="ew", padx=12, pady=10)
        actions = ctk.CTkFrame(footer, fg_color="transparent")
        actions.pack(fill="x")
        self.select = self._button(actions, "Select all", self._select_all)
        self.select.pack(side="left", padx=3)
        self.mutual = self._button(actions, "Select mutual", self._select_mutual)
        self.mutual.pack(side="left", padx=3)
        self.unfollow = self._button(actions, "Unfollow selected", self._unfollow, danger=True)
        self.unfollow.pack(side="left", padx=3)
        self.move = self._button(actions, "Move selected", self._move)
        self.move.pack(side="left", padx=3)
        destinations = ctk.CTkFrame(footer, fg_color="transparent")
        destinations.pack(fill="x", pady=(5, 0))
        ctk.CTkLabel(destinations, text="Destination", text_color=TEXT_PRIMARY).pack(side="left", padx=3)
        self.destination = ctk.StringVar(value="Choose account")
        self.destination_menu = self._menu(destinations, self.destination, ["Choose account"], None)
        self.destination_menu.pack(side="left", padx=3)
        self.follow = self._button(destinations, "Follow selected", self._follow)
        self.follow.pack(side="left", padx=3)
        self._changed(self.account.get())
        self.protocol("WM_DELETE_WINDOW", self.close)
        center_over(self, parent)
        self.grab_set()
        if self.accounts:
            self.after_idle(self.refresh)

    @staticmethod
    def _button(parent, text, command, danger=False):
        return ctk.CTkButton(parent, text=text, width=100, height=28,
                             fg_color=DANGER_RED if danger else BG_CONTROL, hover_color=BG_CONTROL_HOVER,
                             text_color="#ffffff" if danger else TEXT_PRIMARY, command=command)

    @staticmethod
    def _menu(parent, variable, values, command):
        return ctk.CTkOptionMenu(parent, variable=variable, values=values, command=command, width=135,
                                 fg_color=BG_CONTROL, button_color=BG_CONTROL,
                                 button_hover_color=BG_CONTROL_HOVER, text_color=TEXT_PRIMARY)

    def _changed(self, account):
        others = [a for a in self.accounts if a.casefold() != account.casefold()]
        self.destination_menu.configure(values=["Choose account", *others])
        self.destination.set("Choose account")
        for child in self.gallery.winfo_children():
            child.destroy()
        self.rows.clear()
        self.row_widgets.clear()
        self.row_checks.clear()
        self.avatar_labels.clear()
        self.avatar_images.clear()
        self.users.clear()
        self._controls()
        self.status.configure(text="Refresh to scan this account." if self.accounts else "Save a session under Account first.")

    def _account_changed(self, account):
        self._changed(account)
        self.refresh()

    def _view_changed(self, _):
        self._changed(self.account.get())
        self.refresh()

    def _controls(self):
        active = not self.busy and self.account.get() in self.accounts
        for widget in (self.scan, self.account_menu, self.view_menu, self.destination_menu):
            widget.configure(state="normal" if active else "disabled")
        loading_pictures = self.busy and self.listing_rendered and self.action in ("followers", "current-followers", "following")
        self.scan.configure(text="Stop pictures" if loading_pictures else "Refresh",
                            state="normal" if active or loading_pictures else "disabled")
        for widget in (self.select, self.follow):
            widget.configure(state="normal" if active and self.rows else "disabled")
        for widget in (self.unfollow, self.move):
            actionable = self.view.get() in ("Followers", "Following")
            widget.configure(state="normal" if active and self.rows and actionable else "disabled")
            if actionable:
                if not widget.winfo_manager():
                    widget.pack(side="left", padx=3)
            else:
                widget.pack_forget()
        if self.view.get() == "Followers":
            if not self.mutual.winfo_manager():
                self.mutual.pack(side="left", padx=3, after=self.select)
            self.mutual.configure(state="normal" if active and self.rows else "disabled")
        else:
            self.mutual.pack_forget()

    def _select_all(self):
        selected = not all(var.get() for var in self.rows.values())
        for var in self.rows.values():
            var.set(selected)

    def _select_mutual(self):
        for uid, var in self.rows.items():
            var.set(bool(self.users.get(uid, {}).get("is_following")))

    def refresh(self):
        if self.busy:
            if self.listing_rendered and self.action in ("followers", "current-followers", "following"):
                (Path(self.temp.name) / "stop-avatars").touch()
                self.status.configure(text="Stopping picture downloads...")
            return
        if self.account.get() not in self.accounts:
            return
        action = {"Unfollowers": "followers", "Followers": "current-followers", "Following": "following"}
        self._start(action[self.view.get()], self.account.get())

    def _selected(self):
        return [uid for uid, var in self.rows.items() if var.get()]

    def _can_unfollow_selected(self, ids):
        if self.view.get() == "Followers" and any(not self.users.get(uid, {}).get("is_following") for uid in ids):
            messagebox.showinfo("Select mutuals", "Only followers you also follow can be unfollowed or moved. "
                                "Use Select mutual to select them.", parent=self)
            return False
        return True

    def _unfollow(self):
        self._change("unfollow", self.account.get())

    def _follow(self):
        target = self.destination.get()
        if target not in self.accounts or target == self.account.get():
            messagebox.showinfo("Choose account", "Choose another saved account first.", parent=self)
            return
        self._change("follow", target)

    def _move(self):
        target = self.destination.get()
        source = self.account.get()
        ids = self._selected()
        if self.busy or self.view.get() not in ("Followers", "Following") or not ids:
            return
        if not self._can_unfollow_selected(ids):
            return
        if target not in self.accounts or target == source:
            messagebox.showinfo("Choose account", "Choose another saved destination account first.", parent=self)
            return
        if messagebox.askyesno("Move following?",
                               f"Follow {len(ids)} selected users from @{target}, then unfollow them from @{source} "
                               "only after the destination is confirmed following?",
                               parent=self, default=messagebox.NO):
            self._start("move-following", source, ids=ids, destination=target)

    def _change(self, action, account):
        ids = self._selected()
        if not ids or self.busy:
            return
        if action == "unfollow" and not self._can_unfollow_selected(ids):
            return
        if messagebox.askyesno("Confirm relationship change",
                               f"{action.title()} {len(ids)} selected users using @{account}?",
                               parent=self, default=messagebox.NO):
            self._start("relationships", account, ids=ids, relationship_action=action)

    def _start(self, action, account, **values):
        self.busy = True
        if action in ("followers", "current-followers", "following"):
            self.users.clear()
            self.listing_rendered = False
            (Path(self.temp.name) / "stop-avatars").unlink(missing_ok=True)
        self.action = action
        self.result = None
        self.warnings = []
        self.changed_ids.clear()
        self._controls()
        self.status.configure(text="Scanning relationships..." if action in ("followers", "current-followers", "following")
                              else "Updating relationships...")
        request = dict(action=action, login_mode="session", username=account, expected_account=account,
                       folder=self.temp.name, **values)
        try:
            self.runner.start(self.command, self.temp.name,
                              lambda line: self.parent.after(0, self._event, line),
                              lambda rc, stopped: self.parent.after(0, self._finish, rc))
            self.runner.send_input(json.dumps(request))
        except (OSError, RuntimeError) as exc:
            self.busy = False
            self._controls()
            self.status.configure(text=str(exc))

    def _event(self, line):
        if self.closed or not line.startswith(SAVED_EVENT):
            return
        try:
            event = json.loads(line[len(SAVED_EVENT):])
        except json.JSONDecodeError:
            return
        kind = event["type"]
        if kind == "progress":
            self.status.configure(text=f"Processed {event['count']} users...")
        elif kind in ("unfollower", "following-user", "current-follower"):
            self.users[event["id"]] = event
        elif kind == "listing-ready":
            self._render_listing(event)
            self.listing_rendered = True
            self._controls()
        elif kind == "avatar":
            self._show_avatar(event["id"], event["path"])
        elif kind == "avatar-progress":
            self.status.configure(text=f"Loading pictures · {event['count']} / {event['total']}")
        elif kind == "relationship-changed" and event["action"] == "unfollow":
            self.changed_ids.add(event["id"])
        elif kind == "done":
            self.result = event
        elif kind in ("error", "warning"):
            self.warnings.append(event["text"])

    def _show_avatar(self, uid, path):
        label = self.avatar_labels.get(uid)
        if not label:
            return
        try:
            with Image.open(path) as source:
                picture = source.convert("RGB")
            image = ctk.CTkImage(light_image=picture, dark_image=picture, size=(36, 36))
            self.avatar_images[uid] = image
            label.configure(image=image, text="")
        except (OSError, ValueError):
            pass

    def _render_listing(self, summary):
        for child in self.gallery.winfo_children():
            child.destroy()
        self.rows.clear()
        self.row_widgets.clear()
        self.row_checks.clear()
        self.avatar_labels.clear()
        self.avatar_images.clear()
        for uid, user in self.users.items():
            var = ctk.BooleanVar(value=False)
            self.rows[uid] = var
            date = (user.get("detected") or "")[:10]
            label = f"@{user['username']}" + (f" · detected {date}" if date else "")
            if self.action == "current-followers":
                label += " · mutual" if user["is_following"] else " · follows you only"
            row = ctk.CTkFrame(self.gallery, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=2)
            avatar = ctk.CTkLabel(row, text=user["username"][:1].upper(), width=36, height=36,
                                  corner_radius=18, fg_color=BG_CONTROL, text_color=TEXT_PRIMARY)
            avatar.pack(side="left", padx=(0, 8))
            avatar.bind("<Button-1>", lambda event, value=var: value.set(not value.get()))
            check = ctk.CTkCheckBox(row, text=label, variable=var, fg_color=ACCENT, checkmark_color=ACCENT_TEXT)
            check.pack(side="left")
            self.row_widgets[uid] = row
            self.row_checks[uid] = check
            self.avatar_labels[uid] = avatar
        if self.action == "current-followers":
            text = f"{summary['count']} followers · {summary['mutuals']} mutual"
        elif self.action == "following":
            text = f"{summary['count']} accounts followed"
        else:
            text = ("Baseline saved. Refresh later to detect changes." if summary["baseline"] else
                    f"{len(self.rows)} no longer following · {summary['count']} current followers")
        self.listing_status = text
        self.status.configure(text=text)

    def _finish(self, rc):
        self.busy = False
        if self.closed:
            self.temp.cleanup()
            return
        if self.action in ("followers", "current-followers", "following") and self.result:
            if not self.listing_rendered:
                self._render_listing(self.result)
            self.status.configure(text=self.listing_status)
        elif self.action in ("relationships", "move-following") and self.result:
            if self.view.get() == "Following":
                for uid in self.changed_ids:
                    self.rows.pop(uid, None)
                    self.users.pop(uid, None)
                    self.row_checks.pop(uid, None)
                    self.avatar_labels.pop(uid, None)
                    self.avatar_images.pop(uid, None)
                    widget = self.row_widgets.pop(uid, None)
                    if widget:
                        widget.destroy()
            elif self.view.get() == "Followers":
                for uid in self.changed_ids:
                    user = self.users.get(uid)
                    widget = self.row_checks.get(uid)
                    if user and widget:
                        user["is_following"] = False
                        self.rows[uid].set(False)
                        widget.configure(text=f"@{user['username']} · follows you only")
            pending = self.result.get("pending", 0)
            self.status.configure(text=f"Updated {self.result['count']} · Pending {pending} · Failed {self.result['failures']}")
            if self.warnings:
                messagebox.showwarning("Relationship results", "\n".join(self.warnings[:3]), parent=self)
        else:
            if self.action in ("followers", "current-followers", "following"):
                for child in self.gallery.winfo_children():
                    child.destroy()
                self.rows.clear()
                self.row_widgets.clear()
                self.row_checks.clear()
                self.avatar_labels.clear()
                self.avatar_images.clear()
                self.users.clear()
            self.status.configure(text=self.warnings[0] if self.warnings else "Request failed.")
        self._controls()

    def close(self):
        if self.busy and self.action in ("relationships", "move-following") and not messagebox.askyesno(
            "Stop changes?", "Some relationship changes may already have been made. Stop now?", parent=self,
            default=messagebox.NO,
        ):
            return
        self.closed = True
        if self.busy:
            self.runner.stop()
        else:
            self.temp.cleanup()
        self.destroy()
