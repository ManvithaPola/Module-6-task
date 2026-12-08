"""ShopCo catalogue pipeline: ingest one catalogue file into the product index."""
import csv
import hashlib
import json
import os
import tempfile

CATEGORIES = ["Audio", "Bags", "Footwear", "Home", "Kitchen"]
REQUIRED_COLUMNS = [
    "sku", "name", "category", "description", "returnable",
    "return_window_days", "price_inr", "stock", "updated_at"
]


def make_hash(name, category, description, returnable, days):
    # Only the five fields that go in the index. No sku, price, stock or updated_at.
    text = json.dumps([name, category, description, returnable, days])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_csv(csv_path):
    """Return (header, rows). Each row is (line number, list of cells)."""
    rows = []
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        last_line = reader.line_num
        for cells in reader:
            start = last_line + 1  # line where this row starts (header is line 1)
            last_line = reader.line_num
            if cells:  # skip completely blank lines
                rows.append((start, cells))
    return [h.strip() for h in header], rows


def load_index(index_path):
    if not os.path.exists(index_path):
        return {}
    with open(index_path, "r", encoding="utf-8") as f:
        text = f.read()
    if text.strip() == "":
        return {}
    index = json.loads(text)
    if not isinstance(index, dict):
        raise ValueError("index file is not a JSON object")
    return index


def save_index(index_path, index):
    # Write to a temp file next to the real one, then swap it in. If anything
    # goes wrong half way, the old index file is still there untouched.
    folder = os.path.dirname(os.path.abspath(index_path))
    fd, temp_path = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dict(sorted(index.items())), f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, index_path)
    except BaseException:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


def check_row(row):
    """Return (clean values, None) if the row is OK, otherwise (None, reason)."""
    if row["sku"] == "":
        return None, "sku is empty"
    if row["name"] == "":
        return None, "name is empty"
    if row["description"] == "":
        return None, "description is empty"

    category = None
    for c in CATEGORIES:
        if c.lower() == row["category"].lower():
            category = c
    if category is None:
        return None, "category '%s' is not an approved category" % row["category"]

    answer = row["returnable"].lower()
    if answer != "yes" and answer != "no":
        return None, "returnable must be yes or no, got '%s'" % row["returnable"]
    returnable = (answer == "yes")

    days = row["return_window_days"]
    if not (days.isascii() and days.isdigit()):
        return None, "return_window_days must be a whole number, got '%s'" % days
    if len(days.lstrip("0")) > 2 or int(days) > 30:
        return None, "return_window_days must be 0 to 30, got %s" % days
    days = int(days)
    if not returnable and days != 0:
        return None, "return_window_days must be 0 when returnable is no, got %d" % days

    return {
        "name": row["name"],
        "category": category,
        "description": row["description"],
        "returnable": returnable,
        "return_window_days": days,
    }, None


def ingest(csv_path: str, index_path: str) -> dict:
    """Ingest one catalogue file into the product index at index_path. Return the run report."""
    report = {
        "file": os.path.basename(csv_path),
        "status": "success",
        "error": None,
        "rows": [],
        "deleted": [],
        "counts": {"new": 0, "changed": 0, "unchanged": 0,
                   "duplicate": 0, "rejected": 0, "deleted": 0},
    }

    def fail(message):
        report["status"] = "failed"
        report["error"] = message
        report["rows"] = []
        report["deleted"] = []
        report["counts"] = {key: 0 for key in report["counts"]}
        return report

    # Read the whole file and check the header before anything else.
    try:
        header, lines = read_csv(csv_path)
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        return fail("could not read file: %s" % e)

    missing = [c for c in REQUIRED_COLUMNS if c not in header]
    if missing:
        return fail("missing column: " + ", ".join(missing))

    try:
        old_index = load_index(index_path)
    except (OSError, ValueError) as e:
        return fail("could not read index: %s" % e)

    # Trim every value. Keep all cells (for the duplicate check) and the named columns.
    rows = []
    for line_no, cells in lines:
        cells = [c.strip() for c in cells]
        cells = cells + [""] * (len(header) - len(cells))
        named = {col: cells[header.index(col)] for col in REQUIRED_COLUMNS}
        rows.append((line_no, tuple(cells), named))

    # Group the copies of each sku. If the copies are not all identical
    # in every column, the sku is conflicting.
    copies = {}
    for line_no, cells, named in rows:
        if named["sku"] != "":
            copies.setdefault(named["sku"], []).append((line_no, cells))
    conflicting = set()
    for sku, group in copies.items():
        for line_no, cells in group:
            if cells != group[0][1]:
                conflicting.add(sku)

    # Work out a status for every row. Changes go into new_index, so the
    # old index stays as it was until everything has worked.
    new_index = dict(old_index)
    for line_no, cells, named in rows:
        sku = named["sku"]
        reason = ""

        if sku in conflicting:
            status = "rejected"
            reason = "conflicting rows: %d rows for this sku and they are not identical" % len(copies[sku])
        elif sku != "" and copies[sku][0][0] != line_no:
            status = "duplicate"
            reason = "same as the earlier row %d" % copies[sku][0][0]
        else:
            values, problem = check_row(named)
            if problem:
                status = "rejected"
                reason = problem
            else:
                new_hash = make_hash(values["name"], values["category"], values["description"],
                                     values["returnable"], values["return_window_days"])
                old = old_index.get(sku)
                if old is None:
                    status = "new"
                else:
                    # hash is worked out from the stored values, not read from the file
                    old_hash = make_hash(old.get("name"), old.get("category"), old.get("description"),
                                         old.get("returnable"), old.get("return_window_days"))
                    status = "unchanged" if old_hash == new_hash else "changed"
                if status != "unchanged":
                    new_index[sku] = dict(values, hash=new_hash)

        report["counts"][status] += 1
        report["rows"].append({"row": line_no, "sku": sku, "status": status, "reason": reason})

    # A sku that is in the index but not anywhere in the file gets deleted.
    # (A rejected sku is still in the file, so it is kept.)
    for sku in sorted(old_index):
        if sku not in copies:
            del new_index[sku]
            report["deleted"].append(sku)
    report["counts"]["deleted"] = len(report["deleted"])

    try:
        save_index(index_path, new_index)
    except OSError as e:
        return fail("could not write index: %s" % e)

    return report


if __name__ == "__main__":
    if os.path.exists("product_index.json"):
        os.remove("product_index.json")  # start from an empty index each time

    for name in [
        "catalogue_2026-12-06.csv",
        "catalogue_2026-12-07.csv",
        "catalogue_2026-12-07.csv",
        "catalogue_2026-12-08.csv"
    ]:
        report = ingest(name, "product_index.json")
        print(json.dumps(report, indent=2))
