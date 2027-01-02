"""Helpers for contiguous selection in thumbnail galleries."""

from tkinter import Event


def range_ids(ordered_ids, anchor, target):
    """Return the inclusive range, or just the target if the anchor is absent."""
    ids = list(ordered_ids)
    if target not in ids:
        return []
    if anchor not in ids:
        return [target]
    first, last = sorted((ids.index(anchor), ids.index(target)))
    return ids[first:last + 1]


def bind_shift_click(checkbox, callback):
    def handle(event: Event):
        callback()
        return "break"
    checkbox.bind("<Shift-Button-1>", handle)
