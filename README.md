# ShopCo catalogue pipeline (Module 6)

Loads a nightly product catalogue CSV into a JSON product index. Python 3 only, no packages to install.

## Files

- `SUBMISSION.md` - the document to hand in (design, 7 Dec table, code, run output, answers)
- `pipeline_diagram.jpg` / `pipeline_diagram.svg` - the pipeline figure
- `ingest.py` - the code
- `test_ingest.py` - tests
- `catalogue_2026-12-06.csv`, `catalogue_2026-12-07.csv`, `catalogue_2026-12-08.csv` - the three input files
- `requirements.txt` - empty on purpose (standard library only)
- `product_index.json`, `run_output.txt`, `test_output.txt` - created when you run things

## How to run (Windows PowerShell, from this folder)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python ingest.py
python -m unittest -v test_ingest.py
```

## What you should see

`python ingest.py` prints four JSON reports:

1. 6 Dec: success, 10 new, 1 rejected
2. 7 Dec: success, 2 new, 2 changed, 5 unchanged, 1 duplicate, 5 rejected, 1 deleted (LP-3300)
3. 7 Dec again: success, nothing new / changed / deleted (9 unchanged, 1 duplicate, 5 rejected)
4. 8 Dec: failed, `missing column: description`, index not touched

The tests end with `Ran 22 tests ... OK`.
