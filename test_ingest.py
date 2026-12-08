"""Tests for ingest.py. Run with:  python -m unittest -v test_ingest.py

Most tests build small CSV files in a temp folder with made-up SKUs.
The last class runs the real 6 / 7 / 8 Dec files.
"""
import json
import os
import tempfile
import unittest

from ingest import REQUIRED_COLUMNS, ingest

HEADER = ",".join(REQUIRED_COLUMNS)
HERE = os.path.dirname(os.path.abspath(__file__))


def row(sku, name="Thing", category="Audio", description="A thing.", returnable="yes",
        days="10", price="100", stock="5", updated="2026-01-01"):
    return ",".join([sku, name, category, description, returnable, days, price, stock, updated])


class TestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.index = os.path.join(self.tmp.name, "index.json")

    def make_csv(self, lines, header=HEADER, name="file.csv"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write("\n".join([header] + lines) + "\n")
        return path

    def run_file(self, lines, **kwargs):
        return ingest(self.make_csv(lines, **kwargs), self.index)

    def read_index(self):
        with open(self.index, encoding="utf-8") as f:
            return json.load(f)

    def read_bytes(self):
        with open(self.index, "rb") as f:
            return f.read()

    def statuses(self, report):
        return [r["status"] for r in report["rows"]]


class TestRows(TestCase):
    def test_first_load(self):
        report = self.run_file([row("A-1"), row("B-2")])
        self.assertEqual(report["status"], "success")
        self.assertIsNone(report["error"])
        self.assertEqual(self.statuses(report), ["new", "new"])
        self.assertEqual([r["row"] for r in report["rows"]], [2, 3])
        self.assertEqual(report["counts"]["new"], 2)

    def test_index_entry_fields(self):
        self.run_file([row("A-1", category=" aUDio ", returnable=" YES ")])
        entry = self.read_index()["A-1"]
        self.assertEqual(sorted(entry), ["category", "description", "hash",
                                         "name", "return_window_days", "returnable"])
        self.assertEqual(entry["category"], "Audio")
        self.assertIs(entry["returnable"], True)
        self.assertEqual(len(entry["hash"]), 64)

    def test_price_stock_timestamp_only_is_unchanged(self):
        self.run_file([row("A-1")])
        report = self.run_file([row("A-1", price="1", stock="0", updated="2030-01-01")])
        self.assertEqual(self.statuses(report), ["unchanged"])

    def test_each_stored_field_counts_as_change(self):
        for change in ({"name": "Other"}, {"category": "Home"}, {"description": "New text."},
                       {"returnable": "no", "days": "0"}, {"days": "11"}):
            self.run_file([row("A-1")])
            report = self.run_file([row("A-1", **change)])
            self.assertEqual(self.statuses(report), ["changed"], change)

    def test_bad_rows_are_rejected_with_a_reason(self):
        bad = [
            row(""), row("A-1", name=""), row("A-2", description=""),
            row("A-3", category="Toys"), row("A-4", returnable="maybe"),
            row("A-5", days="31"), row("A-6", days="-1"), row("A-7", days="1.5"),
            row("A-8", days="abc"), row("A-9", days=""),
            row("B-1", returnable="no", days="5"),
            row("B-2", days="9" * 5000),
        ]
        report = self.run_file(bad)
        self.assertEqual(set(self.statuses(report)), {"rejected"})
        self.assertTrue(all(r["reason"] for r in report["rows"]))
        self.assertEqual(self.read_index(), {})

    def test_edges_of_the_window_are_valid(self):
        report = self.run_file([row("A-1", days="0"), row("A-2", days="30"),
                                row("A-3", returnable="NO", days="0")])
        self.assertEqual(self.statuses(report), ["new", "new", "new"])

    def test_identical_copies_are_duplicates(self):
        report = self.run_file([row("A-1"), row(" A-1 "), row("A-1")])
        self.assertEqual(self.statuses(report), ["new", "duplicate", "duplicate"])
        self.assertTrue(report["rows"][1]["reason"])

    def test_copies_differing_only_in_price_are_conflicting(self):
        report = self.run_file([row("A-1"), row("A-1", price="999")])
        self.assertEqual(self.statuses(report), ["rejected", "rejected"])
        self.assertEqual(self.read_index(), {})

    def test_conflict_keeps_old_entry(self):
        self.run_file([row("A-1")])
        before = self.read_index()
        report = self.run_file([row("A-1"), row("A-1", name="Different")])
        self.assertEqual(self.statuses(report), ["rejected", "rejected"])
        self.assertEqual(report["deleted"], [])
        self.assertEqual(self.read_index(), before)

    def test_rejected_row_keeps_old_entry_and_is_not_deleted(self):
        self.run_file([row("A-1", days="10")])
        report = self.run_file([row("A-1", days="45")])
        self.assertEqual(self.statuses(report), ["rejected"])
        self.assertEqual(report["deleted"], [])
        self.assertEqual(self.read_index()["A-1"]["return_window_days"], 10)

    def test_missing_sku_is_deleted(self):
        self.run_file([row("A-1"), row("B-2"), row("C-3")])
        report = self.run_file([row("B-2")])
        self.assertEqual(report["deleted"], ["A-1", "C-3"])
        self.assertEqual(report["counts"]["deleted"], 2)
        self.assertEqual(list(self.read_index()), ["B-2"])
        self.assertEqual(len(report["rows"]), 1)

    def test_sku_rejected_before_can_come_in_as_new(self):
        self.run_file([row("A-1", category="Bath")])
        report = self.run_file([row("A-1", category="Home")])
        self.assertEqual(self.statuses(report), ["new"])

    def test_running_the_same_file_twice(self):
        path = self.make_csv([row("A-1"), row("A-1"), row("B-2", category="x"), row("C-3")])
        ingest(path, self.index)
        first = self.read_bytes()
        report = ingest(path, self.index)
        self.assertEqual(self.read_bytes(), first)
        self.assertEqual(report["counts"]["new"], 0)
        self.assertEqual(report["counts"]["changed"], 0)
        self.assertEqual(report["counts"]["deleted"], 0)

    def test_row_numbers_with_blank_line_and_multiline_cell(self):
        path = os.path.join(self.tmp.name, "file.csv")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(HEADER + "\n" + row("A-1") + "\n\n")
            f.write(row("B-2", description='"two\nlines"') + "\n" + row("C-3") + "\n")
        report = ingest(path, self.index)
        self.assertEqual([(r["row"], r["sku"]) for r in report["rows"]],
                         [(2, "A-1"), (4, "B-2"), (6, "C-3")])

    def test_columns_in_other_order_and_quoted_comma(self):
        order = ["updated_at", "stock", "price_inr", "return_window_days", "returnable",
                 "description", "category", "name", "sku"]
        path = os.path.join(self.tmp.name, "file.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(",".join(order) + "\n")
            f.write('2026,3,9,12,yes,"Soft, warm",Home,Blanket,Z-1\n')
        report = ingest(path, self.index)
        self.assertEqual(self.statuses(report), ["new"])
        self.assertEqual(self.read_index()["Z-1"]["description"], "Soft, warm")


class TestFailures(TestCase):
    def test_missing_column_fails_and_index_is_untouched(self):
        self.run_file([row("A-1"), row("B-2")])
        before = self.read_bytes()
        header = HEADER.replace("description", "product_description")
        report = self.run_file([row("A-1")], header=header)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["error"], "missing column: description")
        self.assertEqual(report["rows"], [])
        self.assertEqual(report["deleted"], [])
        self.assertEqual(sum(report["counts"].values()), 0)
        self.assertEqual(self.read_bytes(), before)

    def test_failed_run_does_not_create_an_index(self):
        report = self.run_file([row("A-1")], header="sku,name")
        self.assertEqual(report["status"], "failed")
        self.assertIn("category", report["error"])
        self.assertFalse(os.path.exists(self.index))

    def test_missing_csv_file(self):
        report = ingest(os.path.join(self.tmp.name, "nope.csv"), self.index)
        self.assertEqual(report["status"], "failed")

    def test_broken_index_file_is_left_alone(self):
        with open(self.index, "w") as f:
            f.write("{not json")
        report = self.run_file([row("A-1")])
        self.assertEqual(report["status"], "failed")
        self.assertEqual(self.read_bytes(), b"{not json")

    def test_no_temp_files_left_behind(self):
        self.run_file([row("A-1")])
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["file.csv", "index.json"])


@unittest.skipUnless(os.path.exists(os.path.join(HERE, "catalogue_2026-12-07.csv")),
                     "the real catalogue files are not in this folder")
class TestRealFiles(TestCase):
    def run_real(self, name):
        return ingest(os.path.join(HERE, name), self.index)

    def test_full_sequence(self):
        r6 = self.run_real("catalogue_2026-12-06.csv")
        r7 = self.run_real("catalogue_2026-12-07.csv")
        r7_again = self.run_real("catalogue_2026-12-07.csv")
        r8 = self.run_real("catalogue_2026-12-08.csv")

        self.assertEqual(r6["counts"]["new"], 10)
        self.assertEqual(r6["counts"]["rejected"], 1)

        self.assertEqual(self.statuses(r7), [
            "changed", "unchanged", "unchanged", "unchanged", "changed", "rejected",
            "unchanged", "unchanged", "duplicate", "rejected", "rejected", "new",
            "rejected", "rejected", "new"])
        self.assertEqual(r7["deleted"], ["LP-3300"])
        self.assertEqual(r7["counts"], {"new": 2, "changed": 2, "unchanged": 5,
                                        "duplicate": 1, "rejected": 5, "deleted": 1})

        self.assertEqual(r7_again["counts"]["new"], 0)
        self.assertEqual(r7_again["counts"]["changed"], 0)
        self.assertEqual(r7_again["counts"]["deleted"], 0)

        self.assertEqual(r8["status"], "failed")
        self.assertEqual(r8["error"], "missing column: description")

        index = self.read_index()
        self.assertEqual(len(index), 11)
        self.assertEqual(index["BP-5100"]["return_window_days"], 15)
        self.assertEqual(index["HP-4710"]["return_window_days"], 7)
        self.assertEqual(index["SP-8000"]["description"],
                         "Portable waterproof speaker with a 12-hour battery.")
        self.assertIs(index["EB-1001"]["returnable"], False)
        self.assertNotIn("LP-3300", index)

    def test_failed_8_dec_run_leaves_the_file_byte_for_byte_the_same(self):
        self.run_real("catalogue_2026-12-06.csv")
        self.run_real("catalogue_2026-12-07.csv")
        before = self.read_bytes()
        self.run_real("catalogue_2026-12-08.csv")
        self.assertEqual(self.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
