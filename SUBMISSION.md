# Module 6: The Catalogue Pipeline

What is in this document:

1. Pipeline design (figure + definition sheet)
2. My 7 Dec table, worked out by hand before coding
3. `ingest.py`
4. Output of `python ingest.py` (all four runs)
5. Answers to the six questions
6. How I checked it, and what I did not do

---

## 1. Pipeline design

### The figure

![Catalogue pipeline](pipeline_diagram.jpg)

(Same picture as a vector file: `pipeline_diagram.svg`.)

How to read it: start at the top and go down the middle. Each night one file comes in, and it goes through six steps. The boxes on the sides are where things go when they are not part of the main path.

### Explanation of the design

**What the pipeline does, in simple words.** Every night Merchandising sends us the whole product catalogue as a CSV file. The support assistant needs to answer questions like "Can I return these headphones?", so it needs a good copy of the product information. The pipeline reads the file, checks it, and updates a product index (a JSON file) that the assistant searches. Only good data is allowed into the index.

**Why price and stock are not in the index.** Descriptions and return rules change slowly, so they are fine to store in the index. Price and stock change all the time. If I stored them, the assistant could give an old price. So they are not stored. The assistant asks the live pricing service and the live stock service when the customer asks. That is why the two boxes on the left say "not in the index".

**The steps:**

1. **Check the header.** The pipeline first looks at the column names. If one of the nine columns is missing (like `description` in the 8 Dec file), it stops straight away. It reads no rows and does not touch the index. Nothing is half done.
2. **Check each row.** Spaces are trimmed, then the rules are checked: sku, name and description must not be empty, category must be one of the five, returnable must be yes or no, and the return window must be 0 to 30 (and 0 if it is not returnable). A row that breaks a rule is *rejected* and goes to the quarantine list with the reason. The other rows carry on.
3. **Look for duplicates.** If the same SKU appears twice and the rows are exactly the same, the first one is used and the others are marked *duplicate*. If the rows are different, I can't tell which one is right, so all of them are *rejected* and go to quarantine.
4. **Compare with the index.** For each good row I make a hash (a fingerprint) of the five fields that are stored, and compare it with the one in the index. Not in the index is *new*. A different fingerprint is *changed*. The same fingerprint is *unchanged*, even if the price, stock or `updated_at` is different.
5. **Deletions.** Any product that is in the index but missing from the file is removed. A product whose row was rejected is still in the file, so it is kept.
6. **Save the index.** All the changes are made on a copy first. Only at the end is the copy written to a temp file and swapped in for the real one. So the index is either fully old or fully new, never half written.

After that the run report is created (every row's status, the deleted SKUs and the counts). The assistant then uses the product index for descriptions and return rules, and the live services for price and stock.

**Where things go.** Good product information goes to the **product index**. Price and stock go to the **live services**. Bad rows go to the **quarantine list** so that Merchandising can fix them. Nothing bad is let into the index and nothing is thrown away without a reason.

**An example from the real files (7 Dec).** HP-4710's return window changed from 10 to 7 days, so its fingerprint is different and it is *changed*. KT-4588's price dropped, but price is not part of the fingerprint, so it is *unchanged*. BP-5100 has a window of 45, which breaks the rule in step 2, so it is *rejected* and the index keeps 15. The two SP-8000 rows are different from each other, so step 3 rejects both. LP-3300 is not in the file, so step 5 deletes it. On 8 Dec the header check in step 1 fails, so nothing else happens and the index stays as it was.

**Why I designed it this way.**

* I use a hash to find changes instead of `updated_at`, because a product can be re-saved with a new date and no real change (see Q2).
* I reject conflicting rows instead of keeping the first or last, because I can't prove either one is right (see Q4).
* I save the index last, so a failed run can't damage it.
* A bad header stops the whole run, but a bad row only sets that one row aside. A bad header means I can't trust the file. A bad row is just one bad product.

**What the figure leaves out.** To keep the picture simple, it only shows the part inside `ingest()`. The things around it (the scheduler that starts it at 01:30 and retries, the alerts, and the dashboard) are in the definition sheet below. They are part of the design but I did not write code for them, because the assignment only asks for the `ingest()` function. One extra safety check I would add in real life is to make sure the file looks complete before deleting anything (see Q5). That is also not in the code.

### Definition sheet

| Field | My answer |
|---|---|
| Owner | Merchandising owns the catalogue content: the products, the category list and the return rules, and they fix any row that gets rejected. The Data/AI platform team (the team behind the support assistant) owns the pipeline itself: the code, the schedule, the alerts. One named person from that team is on call. |
| Source | The nightly catalogue export from Merchandising. It is a CSV called `catalogue_YYYY-MM-DD.csv`, created at 01:00 and put in a shared folder. One row per product, header on line 1. |
| Schema | Nine columns arrive: `sku, name, category, description, returnable, return_window_days, price_inr, stock, updated_at`. Into the product index (key is `sku`) go `name`, `category`, `description`, `returnable` (as true/false), `return_window_days`, plus a `hash` that my code makes from those five. The other columns go elsewhere. `price_inr` belongs to the live pricing service and `stock` to the live stock service, so neither is stored. `updated_at` is only kept in the run log, for tracing. I never use it to decide whether something changed. |
| Destination(s) | (1) Product index, the knowledge base: descriptions and return rules, which change slowly. (2) Live pricing service: price, looked up at answer time. (3) Live stock service: stock, looked up at answer time. (4) Quarantine list: every rejected row with its row number, SKU and reason. (5) Run report / audit log: statuses, counts, deleted SKUs and the source `updated_at`. |
| Cadence | Nightly batch. A scheduler starts `ingest()` at about 01:30, after the 01:00 export is ready. It can also be started by hand to replay an older file. Running a file twice is safe, so a re-run never does harm. |
| SLA / freshness target | A valid change in the 01:00 export should be searchable by 03:00, so before the shop's working day. If the last good sync is more than 26 hours old, that is a freshness alert (one missed night plus some slack). Price and stock are live, so they have no catalogue delay. |
| Failure policy | **Retried:** problems that can go away by themselves: the file isn't there yet, the shared folder times out, a disk error while saving. The scheduler tries again after 1, 2, 4 and 8 minutes and then gives up and alerts. **Stops the whole run:** a required column missing from the header (this is what the 8 Dec file does), a file that can't be read, or an index file that can't be read. Nothing is processed and the index file is not touched. **Put aside with a reason:** a row that breaks a rule, or any copy of a SKU that has conflicting rows, is marked `rejected` and goes to the quarantine list. The run carries on, and the index keeps its old entry for that SKU. **Protecting the last good index:** I build the new index in memory and only at the very end write it to a temp file and swap it in with `os.replace`. So a crash can't leave a half-written index. A sensible extra, which is not in my code, is to keep yesterday's index file as a backup. |
| Observability | **Dashboard:** time of the last good sync, how old that is, file name, run status and error, number of rows read, counts of new / changed / unchanged / duplicate / rejected / deleted, how many rows are in quarantine and for how long, number of products in the index. **Alerts:** run failed (for example `missing column: description`) goes to the on-call engineer and to Merchandising, because the index is now stale. No good sync for 26 hours goes to on-call. Any rejected row goes to the Merchandising catalogue owner with the SKU and the reason; if it's a return-rule field it is marked high priority. More than 5% of rows rejected, or more than 10% of the index deleted in one run, goes to on-call and Merchandising, because that smells like a bad export. |

---

## 2. The 7 Dec file, worked out by hand

I did this before writing any code. Starting point is the index after the 6 Dec load: ten products (HP-4710, SH-4521, KT-4588, EB-1001, BL-2203, LP-3300, BP-5100, SL-0907, CR-6100, SP-8000). TW-0001 is **not** in it, because its 6 Dec row was rejected (category `Bath`).

For each row I trimmed the values, looked at duplicates and conflicts first, then checked the rules, then compared the five stored fields with the index. Price, stock and `updated_at` are ignored in the comparison.

| Row | SKU | Expected status | Why |
|---|---|---|---|
| 2 | HP-4710 | changed | Return window went from 10 to 7. |
| 3 | SH-4521 | unchanged | Only `updated_at` is different. That isn't stored, so nothing changed. |
| 4 | KT-4588 | unchanged | Price (1299 to 1199) and stock (25 to 19) changed, but neither is stored. |
| 5 | EB-1001 | unchanged | Looks changed because of `No ` with a capital and a trailing space. After trimming and ignoring case it is `no`, window 0, which is valid and matches the index (false, 0). |
| 6 | BL-2203 | changed | The description now ends with "and a 2-year warranty". |
| 7 | BP-5100 | rejected | Window 45 is over the maximum of 30. The index keeps 15. The SKU is still in the file, so it is not deleted. |
| 8 | SL-0907 | unchanged | Stock went to 0 (sold out), but stock isn't stored. |
| 9 | CR-6100 | unchanged | First copy of two identical rows, so it is handled normally. It is valid and the same as the index. |
| 10 | CR-6100 | duplicate | Identical in all nine columns to row 9. |
| 11 | SP-8000 | rejected | Two SP-8000 rows that don't match (different description, price and timestamp), so every copy is rejected. The index keeps the 12-hour-battery version. |
| 12 | SP-8000 | rejected | The other half of the same conflict. |
| 13 | TW-0001 | new | Category is now `Home`, which is valid. It was never in the index, so it is new (not "changed"). |
| 14 | MT-7700 | rejected | `Fitness` isn't one of the five categories. Not added to the index. |
| 15 | KN-2400 | rejected | Description is empty. Not added. |
| 16 | AF-9100 | new | Valid, and not in the index yet. |

**Deleted:** LP-3300. It is in the index but not in the 7 Dec file at all. Every other SKU in the index appears in the file (BP-5100 and SP-8000 appear even though their rows were rejected, so they stay).

**Counts I expected:** new 2, changed 2, unchanged 5, duplicate 1, rejected 5, deleted 1. That is 15 data rows (2+2+5+1+5) and one deletion.

**Second 7 Dec run:** the index now has 11 products. The nine good SKUs are all `unchanged`, row 10 is still `duplicate`, and the five bad rows are still `rejected`. No new, no changed, no deleted.

**8 Dec:** the column is called `product_description`, so `description` is missing and the run fails. No rows, no deletions, index not touched.

**Compared with the program:** I ran it afterwards (section 4) and it agrees with this table on every row and on all counts, so I have no differences to explain.

---

## 3. `ingest.py`

```python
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
```

---

## 4. Output of `python ingest.py`

This is the real output of the four runs, in order: 6 Dec, 7 Dec, 7 Dec again, 8 Dec. It is also saved as `run_output.txt`.

Short version first:

| Run | File | Result | new | changed | unchanged | duplicate | rejected | deleted |
|---|---|---|---|---|---|---|---|---|
| 1 | 2026-12-06 | success | 10 | 0 | 0 | 0 | 1 | 0 |
| 2 | 2026-12-07 | success | 2 | 2 | 5 | 1 | 5 | 1 (LP-3300) |
| 3 | 2026-12-07 again | success | 0 | 0 | 9 | 1 | 5 | 0 |
| 4 | 2026-12-08 | failed: `missing column: description` | 0 | 0 | 0 | 0 | 0 | 0 |

Full output:

```text
{
  "file": "catalogue_2026-12-06.csv",
  "status": "success",
  "error": null,
  "rows": [
    {
      "row": 2,
      "sku": "HP-4710",
      "status": "new",
      "reason": ""
    },
    {
      "row": 3,
      "sku": "SH-4521",
      "status": "new",
      "reason": ""
    },
    {
      "row": 4,
      "sku": "KT-4588",
      "status": "new",
      "reason": ""
    },
    {
      "row": 5,
      "sku": "EB-1001",
      "status": "new",
      "reason": ""
    },
    {
      "row": 6,
      "sku": "BL-2203",
      "status": "new",
      "reason": ""
    },
    {
      "row": 7,
      "sku": "LP-3300",
      "status": "new",
      "reason": ""
    },
    {
      "row": 8,
      "sku": "BP-5100",
      "status": "new",
      "reason": ""
    },
    {
      "row": 9,
      "sku": "SL-0907",
      "status": "new",
      "reason": ""
    },
    {
      "row": 10,
      "sku": "CR-6100",
      "status": "new",
      "reason": ""
    },
    {
      "row": 11,
      "sku": "SP-8000",
      "status": "new",
      "reason": ""
    },
    {
      "row": 12,
      "sku": "TW-0001",
      "status": "rejected",
      "reason": "category 'Bath' is not an approved category"
    }
  ],
  "deleted": [],
  "counts": {
    "new": 10,
    "changed": 0,
    "unchanged": 0,
    "duplicate": 0,
    "rejected": 1,
    "deleted": 0
  }
}
{
  "file": "catalogue_2026-12-07.csv",
  "status": "success",
  "error": null,
  "rows": [
    {
      "row": 2,
      "sku": "HP-4710",
      "status": "changed",
      "reason": ""
    },
    {
      "row": 3,
      "sku": "SH-4521",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 4,
      "sku": "KT-4588",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 5,
      "sku": "EB-1001",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 6,
      "sku": "BL-2203",
      "status": "changed",
      "reason": ""
    },
    {
      "row": 7,
      "sku": "BP-5100",
      "status": "rejected",
      "reason": "return_window_days must be 0 to 30, got 45"
    },
    {
      "row": 8,
      "sku": "SL-0907",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 9,
      "sku": "CR-6100",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 10,
      "sku": "CR-6100",
      "status": "duplicate",
      "reason": "same as the earlier row 9"
    },
    {
      "row": 11,
      "sku": "SP-8000",
      "status": "rejected",
      "reason": "conflicting rows: 2 rows for this sku and they are not identical"
    },
    {
      "row": 12,
      "sku": "SP-8000",
      "status": "rejected",
      "reason": "conflicting rows: 2 rows for this sku and they are not identical"
    },
    {
      "row": 13,
      "sku": "TW-0001",
      "status": "new",
      "reason": ""
    },
    {
      "row": 14,
      "sku": "MT-7700",
      "status": "rejected",
      "reason": "category 'Fitness' is not an approved category"
    },
    {
      "row": 15,
      "sku": "KN-2400",
      "status": "rejected",
      "reason": "description is empty"
    },
    {
      "row": 16,
      "sku": "AF-9100",
      "status": "new",
      "reason": ""
    }
  ],
  "deleted": [
    "LP-3300"
  ],
  "counts": {
    "new": 2,
    "changed": 2,
    "unchanged": 5,
    "duplicate": 1,
    "rejected": 5,
    "deleted": 1
  }
}
{
  "file": "catalogue_2026-12-07.csv",
  "status": "success",
  "error": null,
  "rows": [
    {
      "row": 2,
      "sku": "HP-4710",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 3,
      "sku": "SH-4521",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 4,
      "sku": "KT-4588",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 5,
      "sku": "EB-1001",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 6,
      "sku": "BL-2203",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 7,
      "sku": "BP-5100",
      "status": "rejected",
      "reason": "return_window_days must be 0 to 30, got 45"
    },
    {
      "row": 8,
      "sku": "SL-0907",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 9,
      "sku": "CR-6100",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 10,
      "sku": "CR-6100",
      "status": "duplicate",
      "reason": "same as the earlier row 9"
    },
    {
      "row": 11,
      "sku": "SP-8000",
      "status": "rejected",
      "reason": "conflicting rows: 2 rows for this sku and they are not identical"
    },
    {
      "row": 12,
      "sku": "SP-8000",
      "status": "rejected",
      "reason": "conflicting rows: 2 rows for this sku and they are not identical"
    },
    {
      "row": 13,
      "sku": "TW-0001",
      "status": "unchanged",
      "reason": ""
    },
    {
      "row": 14,
      "sku": "MT-7700",
      "status": "rejected",
      "reason": "category 'Fitness' is not an approved category"
    },
    {
      "row": 15,
      "sku": "KN-2400",
      "status": "rejected",
      "reason": "description is empty"
    },
    {
      "row": 16,
      "sku": "AF-9100",
      "status": "unchanged",
      "reason": ""
    }
  ],
  "deleted": [],
  "counts": {
    "new": 0,
    "changed": 0,
    "unchanged": 9,
    "duplicate": 1,
    "rejected": 5,
    "deleted": 0
  }
}
{
  "file": "catalogue_2026-12-08.csv",
  "status": "failed",
  "error": "missing column: description",
  "rows": [],
  "deleted": [],
  "counts": {
    "new": 0,
    "changed": 0,
    "unchanged": 0,
    "duplicate": 0,
    "rejected": 0,
    "deleted": 0
  }
}
```

The `product_index.json` it leaves behind has 11 products. Each one has only `name`, `category`, `description`, `returnable`, `return_window_days` and `hash`; there is no price, stock or `updated_at` anywhere. BP-5100 still says 15 days and SP-8000 still has the 12-hour-battery description. After the failed 8 Dec run the file was byte for byte the same as before it (one of my tests checks this).

```json
{
  "AF-9100": {
    "name": "Air fryer",
    "category": "Kitchen",
    "description": "4-litre air fryer with 8 cooking presets.",
    "returnable": true,
    "return_window_days": 10,
    "hash": "d8e261d4cbea13689723026b5e534c5b822374f8553c230a5428b50a9afd72dc"
  },
  "BL-2203": {
    "name": "Mixer grinder",
    "category": "Kitchen",
    "description": "750 W mixer grinder with three steel jars and a 2-year warranty.",
    "returnable": true,
    "return_window_days": 10,
    "hash": "94b20c84c9cb62759c96102f8048c917d3e866516d03302874220e3adeed8f4b"
  },
  "BP-5100": {
    "name": "Laptop backpack",
    "category": "Bags",
    "description": "Water-resistant backpack with a padded 15.6-inch laptop sleeve.",
    "returnable": true,
    "return_window_days": 15,
    "hash": "d14e6ad6f52ab1cc92349325dff1fb89fee7d88277a740078cbf92565e4128d9"
  },
  "CR-6100": {
    "name": "Ceramic mug set",
    "category": "Kitchen",
    "description": "Set of four 350 ml ceramic mugs.",
    "returnable": true,
    "return_window_days": 7,
    "hash": "0567803385df0be8f1e68184b38cbd99e37e10207b2439c7a4ea63cfa36c2178"
  },
  "EB-1001": {
    "name": "Wireless earbuds",
    "category": "Audio",
    "description": "True wireless earbuds with a charging case. Not returnable for hygiene reasons.",
    "returnable": false,
    "return_window_days": 0,
    "hash": "ef500044aa6bfb9f53170b72e45d94ae1b8bff1d5c22b50f400fbb08c376d5f1"
  },
  "HP-4710": {
    "name": "Bluetooth headphones",
    "category": "Audio",
    "description": "Over-ear wireless headphones with a 30-hour battery and USB-C charging.",
    "returnable": true,
    "return_window_days": 7,
    "hash": "b9d1b37a63d0809f23eadb2211b0fee4c45a2121421759ef1f57de45f9bee49c"
  },
  "KT-4588": {
    "name": "Electric kettle",
    "category": "Kitchen",
    "description": "1.5-litre stainless steel kettle with auto shut-off.",
    "returnable": true,
    "return_window_days": 10,
    "hash": "6880d9d80c7aaf9550b3b0b3ffc1b2849c9b157ee0d85d1a1d6b292be96da762"
  },
  "SH-4521": {
    "name": "Running shoes",
    "category": "Footwear",
    "description": "Lightweight running shoes with a cushioned sole. Sizes 6 to 11.",
    "returnable": true,
    "return_window_days": 15,
    "hash": "4a39e96a49dea91b381954d5c2fcaf78fdb42b1496400f063399508a0f6d1764"
  },
  "SL-0907": {
    "name": "Flip-flops",
    "category": "Footwear",
    "description": "Rubber flip-flops for everyday use.",
    "returnable": true,
    "return_window_days": 7,
    "hash": "797dfa3ab146100b573c39d45f3e9a02662a880fdc064d57215e91232bf4b138"
  },
  "SP-8000": {
    "name": "Bluetooth speaker",
    "category": "Audio",
    "description": "Portable waterproof speaker with a 12-hour battery.",
    "returnable": true,
    "return_window_days": 10,
    "hash": "0e5c34da4a692a24de1a63be50e58d34fa1b9e7008b6b9efbef8c553b180b5bc"
  },
  "TW-0001": {
    "name": "Bath towel",
    "category": "Home",
    "description": "Cotton bath towel. 70 x 140 cm.",
    "returnable": true,
    "return_window_days": 7,
    "hash": "06ec080ef3a16ede10fe150b260abfcd34648efb6e9a2cb8dd53f47aeaaecfa4"
  }
}
```

---

## 5. Answers to the six questions

**1. Price and stock.**
It is right because the index only keeps things the assistant searches by meaning: name, category, description and return rules. The kettle's price drop and the flip-flops selling out don't touch any of those five fields, so there is nothing in the index to update. Price and stock change all the time, and a copy in the index would be out of date within hours. So the assistant doesn't read them from the index. When it answers, it calls the live pricing service for today's price and the live stock service for today's stock.

**2. Timestamps vs hashes.**
A pipeline that trusts `updated_at` would see the new timestamp on SH-4521, think the product changed, and process it again (re-embed the description, rewrite the index entry) even though not one word is different. If all 50,000 products were re-saved every night, it would redo 50,000 products every night: a lot of embedding cost and compute, a long run that could miss the morning deadline, and the two or three real changes would be lost in the noise. With a hash of the five fields, a re-save gives the same hash, so the row is `unchanged` and costs almost nothing.

**3. A rejected update.**
The index still says 15 days, so the assistant would tell the customer 15 days. That is the safe fallback, because 15 was a value Merchandising had approved and the bad 45 didn't get in. But it is only fine if 45 was a typo. If Merchandising really did change the policy, the assistant is giving the old rule without knowing it. (45 is also over our own limit of 30, so maybe the rule itself needs a look.) The alert is a quarantine alert for a return-rule field, so high priority. It goes to the Merchandising catalogue owner, with the pipeline on-call copied in. What happens next: Merchandising confirms what the right number is and fixes it in the source (or the business decides to change the 0 to 30 limit), and the corrected file goes through in the next nightly run or a manual re-run. The row then comes in as `changed` and the index is updated. Until then the row stays in quarantine so it doesn't get forgotten.

**4. Conflicting rows.**
The two SP-8000 rows disagree about the product itself (12-hour or 20-hour battery, price 2799 or 2999), and nothing in the file tells me which one is right. Picking the first or the last is only a guess. The newer timestamp is tempting, but the newer row could be a mistaken edit and the older one the correct one. A wrong guess would put a wrong specification into the knowledge base and nobody would notice. Rejecting both keeps the old known-good entry and shows the problem to a human. For the pipeline to choose safely, the source would have to send one row per SKU, or give a clear tiebreaker: a version number, a "current" flag, or an effective-from date, together with a written rule such as "highest version wins".

**5. A broken file.**
The real 8 Dec file is missing the `description` header, so my function stops at the header check. It processes nothing, deletes nothing and leaves the index alone. The imagined case is different. The header is fine but the export stopped halfway and only 3 rows arrived. My function would find 3 valid rows and then see that the other 8 products in the index are not in the file, so it would **delete all 8**. The assistant would suddenly know nothing about them, and nobody would be told. The guard I would add is a completeness check before any deletions are applied. For example, the export could write a manifest or a `.done` marker with the expected row count, and the pipeline would only go ahead if the file matches it. Another option is a sanity check against the last run: if the file has far fewer SKUs than the index (say under half), or would delete more than 10% of the index, stop and alert a person instead of deleting. This is an extra guard on top of the header check. It is not in my code, because the assignment says SKUs that are missing from the file must be deleted, and I didn't want to change the rules.

**6. Which return window applies?**
No, it can't answer correctly. My index only keeps the latest return window (7 days). It has no history and no date saying when a rule started, and it doesn't know when the customer bought the item either. So for someone who bought on 2 Dec it would say 7 days, but the 10-day rule may be the one that applied on the day of purchase. The two answers really do differ: 10 days from 2 Dec ends on 12 Dec, and 7 days ends on 9 Dec. Whether an old purchase keeps the old rule is a business and legal decision for ShopCo; the assignment doesn't say. To support either answer I would do one or both of these. One, save the return window on the order itself at checkout (a snapshot), so the assistant reads the rule that applied from the order. Two, keep a separate history table with SKU, return window, from-date and to-date, and add a row to it whenever a product comes in as `changed`. It has to be separate because the index is fixed at six fields.

---

## 6. How I checked it, and what I left out

### What I actually ran

* `python ingest.py` gave the four reports in section 4. They match my hand-worked table. The 6 Dec self-check (10 new, 1 rejected) passes.
* `python -m unittest -v test_ingest.py` gave `Ran 22 tests ... OK` (saved in `test_output.txt`). The tests cover: all the validation rules and their edges (0, 30, 31, negative, decimal, text, empty, a huge number), duplicates versus conflicts (including two rows that only differ in price), rejected rows keeping the old entry, deletion, running the same file twice, the failed 8 Dec run leaving the index file byte for byte unchanged, and the full 6, 7, 7, 8 Dec sequence. Most of them use made-up SKUs, to make sure nothing depends on the sample data.

### Where each requirement is in the code

| Requirement | Where |
|---|---|
| Standard library only | imports at the top of `ingest.py`: csv, hashlib, json, os, tempfile |
| Signature `ingest(csv_path, index_path) -> dict` | `ingest()` |
| Entry has exactly six fields, no price/stock/updated_at | the dict built in `check_row()` plus `hash` in `ingest()` |
| Hash of the five fields | `make_hash()` (SHA-256 of a JSON list of the five values) |
| Missing index file means empty index | `load_index()` |
| Trim every value | `c.strip()` in `ingest()` |
| Rules 1 to 4 | `check_row()` |
| Rule 5: price, stock, updated_at ignored | they are never read after the trim |
| Duplicates and conflicts, using all columns | the `copies` / `conflicting` part of `ingest()` |
| Statuses new / changed / unchanged / rejected | the main loop in `ingest()`, always compared with the *old* index |
| Deleted SKUs; rejected SKUs count as present | the loop after the main loop (`sku not in copies`) |
| Missing column fails the run, index untouched | header check in `ingest()`, before the index is even loaded |
| Report shape, `row` = line number with header = 1 | `report` dict, `read_csv()` |
| Safe to run twice | same input gives the same statuses; the index is written the same way each time |
| Safe to fail, atomic write | `save_index()`: temp file, then `os.replace`, only at the end |
| No hard-coding | everything comes from the file and the index. The `__main__` part is just the demo from the starter code. |

### Small extra things I added (not in the assignment)

* A UTF-8 BOM and spaces around header names are ignored, extra columns are fine, and columns can be in any order. `product_description` is **not** treated as `description`.
* If several columns are missing, they are all listed in the error.
* If the CSV can't be opened or read, or the existing index file is broken JSON, I return a `failed` report in the same shape and leave the index alone.
* Blank lines in the CSV are skipped (they are not data rows). Row numbers are real line numbers, even if a cell has a line break inside quotes.
* A row that is too short is padded with empty values, and a row with an empty SKU is rejected.
* An empty (0 byte) index file counts as an empty index.

### Limits

* SKUs are compared exactly (after trimming); I don't ignore upper and lower case there.
* "Whole number" allows leading zeros (`07` is 7) but not signs, decimals or non-English digits.
* Retries, the quarantine list, alerts and the dashboard are in the design, not in the code. The code only returns the report that they would read.
* The "is the file complete?" guard from Q5 and the history of return windows from Q6 are not built.
* Two runs at the same time on the same index are not protected against. The scheduler should only run one at a time.
