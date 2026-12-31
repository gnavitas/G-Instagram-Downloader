"""Position a dialog over its parent window."""


def center_over(window, parent):
    window.update_idletasks()
    parent.update_idletasks()
    width, height = window.winfo_width(), window.winfo_height()
    x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
    window.geometry(f"+{max(0, x)}+{max(0, y)}")

    def account_for_title_bar():
        if not window.winfo_exists() or not parent.winfo_exists():
            return
        dx = parent.winfo_rootx() + parent.winfo_width() // 2 - (window.winfo_rootx() + window.winfo_width() // 2)
        dy = parent.winfo_rooty() + parent.winfo_height() // 2 - (window.winfo_rooty() + window.winfo_height() // 2)
        window.geometry(f"+{max(0, window.winfo_x() + dx)}+{max(0, window.winfo_y() + dy)}")

    parent.after(50, account_for_title_bar)
