"""Export saved-post metadata and preview images to local files."""

from __future__ import annotations

import json
import csv
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from itertools import islice
from pathlib import Path


def export_saved(records, destination: Path, format_name: str, fetch_image, progress=lambda count: None):
    if format_name not in ("json", "xlsx", "csv"):
        raise ValueError("Choose JSON, CSV or Excel.")
    destination = destination.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if format_name == "csv":
        return export_csv(records, destination, progress)
    assets = None
    staging = None
    missing = 0
    rows = []
    workbook = sheet = None
    image_buffers = []
    try:
        if format_name == "json":
            assets = Path(tempfile.mkdtemp(prefix=destination.stem + "_images_", dir=destination.parent))
        else:
            from openpyxl import Workbook
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Saved posts"
            sheet.append(["Image", "Link", "Uploaded (UTC)", "Saved (UTC)", "Name", "Username", "Title"])
            sheet.freeze_panes = "B2"
            for column, width in {"A": 24, "B": 45, "C": 28, "D": 28, "E": 25, "F": 22, "G": 35}.items():
                sheet.column_dimensions[column].width = width
        iterator = iter(records)
        with ThreadPoolExecutor(max_workers=4) as pool:
            while batch := list(islice(iterator, 24)):
                images = pool.map(fetch_image, (row.get("preview_url") or row["image_url"] for row in batch))
                for record, image in zip(batch, images):
                    row = dict(record)
                    if not image:
                        missing += 1
                    if format_name == "json":
                        row["image"] = None
                        if image:
                            path = assets / (row["id"] + ".png")
                            path.write_bytes(image)
                            row["image"] = path.relative_to(destination.parent).as_posix()
                        rows.append(row)
                    else:
                        index = len(rows) + 2
                        values = [None, row["link"], row["date_uploaded"], row["date_saved"],
                                  row["name"], row["username"], row["title"]]
                        for col, value in enumerate(values, 1):
                            cell = sheet.cell(index, col, value)
                            if isinstance(value, str):
                                cell.data_type = "s"
                        sheet.cell(index, 2).hyperlink = row["link"]
                        sheet.cell(index, 2).style = "Hyperlink"
                        if image:
                            from openpyxl.drawing.image import Image
                            buffer = BytesIO(image)
                            image_buffers.append(buffer)
                            sheet.add_image(Image(buffer), f"A{index}")
                            sheet.row_dimensions[index].height = 95
                        rows.append(None)
                    progress(len(rows))
        fd, staging = tempfile.mkstemp(suffix="." + format_name, dir=destination.parent)
        os.close(fd)
        if format_name == "json":
            Path(staging).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            sheet.auto_filter.ref = f"B1:G{max(1, len(rows) + 1)}"
            workbook.save(staging)
        os.replace(staging, destination)
        staging = None
        return len(rows), missing
    except Exception:
        if assets is not None:
            shutil.rmtree(assets)
        raise
    finally:
        if staging and os.path.exists(staging):
            os.unlink(staging)


def export_csv(records, destination, progress):
    fields = ["id", "code", "link", "date_uploaded", "date_saved", "name", "username", "title", "image_url"]
    staging = None
    count = 0
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="", suffix=".csv",
                                         dir=destination.parent, delete=False) as file:
            staging = file.name
            writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for record in records:
                # Prevent spreadsheet programs from interpreting user text as a formula.
                row = {key: ("'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r"))
                             else value) for key, value in record.items()}
                writer.writerow(row)
                count += 1
                progress(count)
        os.replace(staging, destination)
        staging = None
        return count, 0
    finally:
        if staging and os.path.exists(staging):
            os.unlink(staging)
