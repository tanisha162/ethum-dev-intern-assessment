"""Task 3: Messy Contact Data Pipeline.

Usage:  python pipeline.py contacts.csv [output_dir]

Writes two files into output_dir (default: current folder):
  clean.csv     full_name, email, domain, company, updated_at
  rejected.csv  id, reason
"""

import csv
import io
import re
import sys
from datetime import datetime
from pathlib import Path

EXPECTED_COLUMNS = ["id", "full_name", "email", "company", "updated_at"]
CLEAN_COLUMNS = ["full_name", "email", "domain", "company", "updated_at"]

# Strict email check, applied AFTER trimming and lowercasing:
#   - exactly one "@"  (the local part and the domain cannot contain "@")
#   - no spaces
#   - the domain has at least one dot and ends in a TLD of 2+ letters
EMAIL_RE = re.compile(r"[a-z0-9._%+\-]+@[a-z0-9\-]+(\.[a-z0-9\-]+)*\.[a-z]{2,}")


# ---------- small helper functions (each easy to unit test) ----------

def normalize_name(name):
    """' john SMITH ' -> 'John Smith' (trim, collapse spaces, Title Case)."""
    words = name.split()  # split() also removes extra spaces
    return " ".join(word.capitalize() for word in words)


def normalize_email(email):
    return email.strip().lower()


def is_valid_email(email):
    return EMAIL_RE.fullmatch(email) is not None


def parse_date(text):
    """Return the date as 'YYYY-MM-DD', or None if it is not a valid date."""
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None
    # Re-format so "2026-1-5" becomes "2026-01-05" and sorting by text works.
    return parsed.strftime("%Y-%m-%d")


def process_row(row, column_index):
    """Check one CSV row.

    Returns ("ok", record) for a good row, or ("rejected", row_id, reason).
    """
    # The row must have exactly as many cells as the header.
    if len(row) != len(column_index):
        return ("rejected", guess_id(row), "malformed_row")
    # Bad encoding: the decoder put a replacement character in the text.
    if any("�" in cell for cell in row):
        return ("rejected", guess_id(row), "malformed_row")

    # Trim whitespace everywhere.
    cells = [cell.strip() for cell in row]
    row_id = cells[column_index["id"]]
    name = cells[column_index["full_name"]]
    email = normalize_email(cells[column_index["email"]])
    company = cells[column_index["company"]]
    date_text = cells[column_index["updated_at"]]

    # Reason order: missing_email, then invalid_email, then invalid_date.
    if email == "":
        return ("rejected", row_id, "missing_email")
    if not is_valid_email(email):
        return ("rejected", row_id, "invalid_email")
    date = parse_date(date_text)
    if date is None:
        return ("rejected", row_id, "invalid_date")

    record = {
        "full_name": normalize_name(name),
        "email": email,
        "domain": email.split("@")[1],
        "company": company,
        "updated_at": date,
    }
    return ("ok", record)


def guess_id(row):
    """Best-effort id for a malformed row (first cell, or empty)."""
    if row:
        return row[0].strip()
    return ""


def merge_records(older, newer):
    """Newer record wins field by field, but an empty newer field is
    filled from the older record."""
    merged = {}
    for field in CLEAN_COLUMNS:
        if newer[field] != "":
            merged[field] = newer[field]
        else:
            merged[field] = older[field]
    return merged


def dedupe_by_email(records):
    """records: list of dicts in file order. Returns list of merged dicts.

    We sort by updated_at (oldest first; for equal dates the row that
    appears later in the file counts as newer), then fold each record into
    the one we already have for that email.
    """
    indexed = list(enumerate(records))
    indexed.sort(key=lambda pair: (pair[1]["updated_at"], pair[0]))

    by_email = {}
    for _, record in indexed:
        email = record["email"]
        if email in by_email:
            by_email[email] = merge_records(by_email[email], record)
        else:
            by_email[email] = record
    return list(by_email.values())


# ---------- reading and writing ----------

def read_text(path):
    """Read the file as text without ever crashing on bad bytes."""
    raw = Path(path).read_bytes()
    # utf-8-sig removes a BOM if Excel added one.
    # errors="replace" turns bad bytes into U+FFFD; process_row rejects those rows.
    return raw.decode("utf-8-sig", errors="replace")


def build_column_index(header):
    """Map column name -> position. Returns None if a column is missing."""
    names = [cell.strip().lower() for cell in header]
    index = {}
    for column in EXPECTED_COLUMNS:
        if column not in names:
            return None
        index[column] = names.index(column)
    return index


def run(input_path, output_dir="."):
    """Run the whole pipeline. Returns (clean_count, rejected_count)."""
    text = read_text(input_path)
    # StringIO(newline="") lets csv handle newlines inside quoted cells correctly.
    rows = list(csv.reader(io.StringIO(text, newline="")))

    good_records = []
    rejected = []  # list of (id, reason)

    if rows:
        header = rows[0]
        column_index = build_column_index(header)
        for row in rows[1:]:
            if len(row) == 0:  # skip completely blank lines
                continue
            if column_index is None:
                # Header is missing required columns: we cannot trust any row.
                rejected.append((guess_id(row), "malformed_row"))
                continue
            try:
                result = process_row(row, column_index)
            except Exception:  # safety net: one bad row must never stop the run
                result = ("rejected", guess_id(row), "malformed_row")
            if result[0] == "ok":
                good_records.append(result[1])
            else:
                rejected.append((result[1], result[2]))

    clean = dedupe_by_email(good_records)
    clean.sort(key=lambda record: record["email"])  # deterministic output

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "clean.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CLEAN_COLUMNS)
        writer.writeheader()
        writer.writerows(clean)
    with open(out / "rejected.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "reason"])
        writer.writerows(rejected)
    return len(clean), len(rejected)


def main():
    if len(sys.argv) < 2:
        print("Usage: python pipeline.py contacts.csv [output_dir]")
        sys.exit(1)
    output_dir = sys.argv[2] if len(sys.argv) > 2 else "."
    try:
        clean_count, rejected_count = run(sys.argv[1], output_dir)
    except FileNotFoundError:
        print("File not found:", sys.argv[1])
        sys.exit(1)
    print("clean rows:", clean_count, "| rejected rows:", rejected_count)


if __name__ == "__main__":
    main()
