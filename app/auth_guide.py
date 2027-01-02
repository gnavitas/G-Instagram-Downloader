"""Account help for the desktop interface."""

import webbrowser

import customtkinter as ctk

from app.theme import (
    ACCENT, ACCENT_HOVER, ACCENT_TEXT, BG_CONTROL, BG_CONTROL_HOVER,
    BG_SURFACE, BG_WINDOW, TEXT_PRIMARY,
)


GUIDE_TEXT = """Authentication modes

Anon
Downloads publicly accessible content without signing in. Stories, saved posts and some other features require a login.

Session
Uses a saved Instaloader session for the username selected on the Account tab. To create one, enter your username and use Login / Test Session, or save a sessionid cookie below.

Browser
Imports cookies from the selected browser where you are already signed in to Instagram. Select the browser, then use Import Browser Cookies.

Get your own sessionid

1. Sign in to your own Instagram account in your browser.
2. Press F12 to open Developer Tools.
3. In Chrome, Edge or Brave, open Application → Storage → Cookies → https://www.instagram.com.
   In Firefox, open Storage → Cookies → https://www.instagram.com.
4. Find the row named sessionid and copy its Value.
5. Return to Account in this app. Paste the value into the masked Cookie field and select Save.

Keep the sessionid private. It can grant access to your account. Never send it to anyone or paste it into a chat. If it is missing, sign in again or use Browser mode.
"""


class AccountGuide(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self._guide_parent = parent
        self.title("Account and session guide")
        self.geometry("540x550")
        self.minsize(420, 380)
        self.configure(fg_color=BG_WINDOW)
        self.transient(parent)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(self, text="Account and session guide", text_color=TEXT_PRIMARY,
                     font=ctk.CTkFont(size=19, weight="bold")).grid(row=0, column=0, sticky="w", padx=16, pady=12)
        guide = ctk.CTkTextbox(self, wrap="word", fg_color=BG_SURFACE, text_color=TEXT_PRIMARY,
                               font=ctk.CTkFont(size=13))
        guide.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))
        guide.insert("1.0", GUIDE_TEXT)
        guide.configure(state="disabled")
        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 12))
        ctk.CTkButton(buttons, text="Open Instagram", fg_color=BG_CONTROL, hover_color=BG_CONTROL_HOVER,
                      text_color=TEXT_PRIMARY, command=lambda: webbrowser.open("https://www.instagram.com/")).pack(side="left")
        ctk.CTkButton(buttons, text="Close", width=80, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      text_color=ACCENT_TEXT, command=self.destroy).pack(side="right")

    def destroy(self):
        if getattr(self._guide_parent, "_account_guide", None) is self:
            self._guide_parent._account_guide = None
        super().destroy()
