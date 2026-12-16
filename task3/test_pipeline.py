import csv
from pathlib import Path

import pipeline

HERE = Path(__file__).parent


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------- normalization ----------

def test_normalize_name():
    assert pipeline.normalize_name(" john SMITH ") == "John Smith"
    assert pipeline.normalize_name("ali   raza") == "Ali Raza"
    assert pipeline.normalize_name("") == ""


def test_normalize_email_lowercases_and_trims():
    assert pipeline.normalize_email(" John.Smith@Acme.COM ") == "john.smith@acme.com"


# ---------- validation ----------

def test_email_validation():
    assert pipeline.is_valid_email("a.b@example.com")
    assert pipeline.is_valid_email("x@mail.example.co.uk")
    assert not pipeline.is_valid_email("sara@@globex.io")   # two @
    assert not pipeline.is_valid_email("tom.hardy@gmail")   # no dot / TLD
    assert not pipeline.is_valid_email("a b@example.com")   # space
    assert not pipeline.is_valid_email("a@example.c")       # TLD too short
    assert not pipeline.is_valid_email("@example.com")      # no local part


def test_date_validation():
    assert pipeline.parse_date("2026-11-01") == "2026-11-01"
    assert pipeline.parse_date("2026-1-5") == "2026-01-05"  # normalized
    assert pipeline.parse_date("not-a-date") is None
    assert pipeline.parse_date("2026-02-30") is None
    assert pipeline.parse_date("") is None


def test_rejection_reason_order():
    index = {"id": 0, "full_name": 1, "email": 2, "company": 3, "updated_at": 4}
    # missing email wins even though the date is also bad
    assert pipeline.process_row(["1", "A", "", "C", "bad"], index)[2] == "missing_email"
    # invalid email wins over invalid date
    assert pipeline.process_row(["1", "A", "x@y", "C", "bad"], index)[2] == "invalid_email"
    assert pipeline.process_row(["1", "A", "x@y.com", "C", "bad"], index)[2] == "invalid_date"


# ---------- merge logic ----------

def test_merge_newer_wins_but_empty_is_filled_from_older():
    older = {"full_name": "Maria Lopez", "email": "m@u.org", "domain": "u.org",
             "company": "", "updated_at": "2026-10-01"}
    newer = {"full_name": "", "email": "m@u.org", "domain": "u.org",
             "company": "Umbrella Corp", "updated_at": "2026-11-05"}
    merged = pipeline.merge_records(older, newer)
    assert merged["full_name"] == "Maria Lopez"      # filled from older
    assert merged["company"] == "Umbrella Corp"      # newer wins
    assert merged["updated_at"] == "2026-11-05"


def test_dedupe_does_not_depend_on_file_order():
    a = {"full_name": "Ali", "email": "a@b.co", "domain": "b.co",
         "company": "Old", "updated_at": "2026-01-01"}
    b = {"full_name": "Ali", "email": "a@b.co", "domain": "b.co",
         "company": "New", "updated_at": "2026-02-01"}
    assert pipeline.dedupe_by_email([a, b])[0]["company"] == "New"
    assert pipeline.dedupe_by_email([b, a])[0]["company"] == "New"


# ---------- end to end on the assignment file ----------

def test_assignment_file(tmp_path):
    clean_count, rejected_count = pipeline.run(HERE / "contacts.csv", tmp_path)
    # 10 rows - 4 rejected = 6 valid rows, merged into 3 people.
    assert (clean_count, rejected_count) == (3, 4)

    rejected = read_csv(tmp_path / "rejected.csv")
    assert [(r["id"], r["reason"]) for r in rejected] == [
        ("2", "invalid_email"),
        ("7", "invalid_email"),
        ("9", "invalid_date"),
        ("10", "missing_email"),
    ]

    clean = read_csv(tmp_path / "clean.csv")
    assert list(clean[0].keys()) == ["full_name", "email", "domain", "company", "updated_at"]
    by_email = {row["email"]: row for row in clean}
    assert [row["email"] for row in clean] == sorted(by_email)  # sorted by email

    john = by_email["john.smith@acme.com"]
    assert john == {"full_name": "John Smith", "email": "john.smith@acme.com",
                    "domain": "acme.com", "company": "Acme Inc",
                    "updated_at": "2026-11-20"}
    ali = by_email["ali.raza@initech.co"]
    assert ali["company"] == "Initech LLC" and ali["updated_at"] == "2026-12-01"
    maria = by_email["maria@umbrella.org"]
    assert maria["full_name"] == "Maria Lopez" and maria["company"] == "Umbrella Corp"


# ---------- malformed input must never crash ----------

def test_wrong_column_count_is_rejected_and_run_continues(tmp_path):
    src = tmp_path / "in.csv"
    src.write_text(
        "id,full_name,email,company,updated_at\n"
        "1,Too,Few\n"
        "2,Too,Many,Cells,2026-01-01,extra\n"
        "3,Good Person,good@ok.com,Co,2026-01-01\n",
        encoding="utf-8",
    )
    assert pipeline.run(src, tmp_path / "out") == (1, 2)
    rejected = read_csv(tmp_path / "out" / "rejected.csv")
    assert [r["reason"] for r in rejected] == ["malformed_row", "malformed_row"]


def test_empty_file_and_header_only(tmp_path):
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    assert pipeline.run(empty, tmp_path / "o1") == (0, 0)
    assert (tmp_path / "o1" / "clean.csv").read_text().strip() == "full_name,email,domain,company,updated_at"

    header_only = tmp_path / "h.csv"
    header_only.write_text("id,full_name,email,company,updated_at\n")
    assert pipeline.run(header_only, tmp_path / "o2") == (0, 0)


def test_missing_columns_in_header(tmp_path):
    src = tmp_path / "in.csv"
    src.write_text("id,full_name\n1,Bob\n2,Amy\n")
    assert pipeline.run(src, tmp_path / "out") == (0, 2)


def test_bad_encoding_row_is_rejected(tmp_path):
    src = tmp_path / "in.csv"
    src.write_bytes(
        b"id,full_name,email,company,updated_at\n"
        b"1,Bad \xff\xfe Name,bad@ok.com,Co,2026-01-01\n"
        b"2,Good,good@ok.com,Co,2026-01-01\n"
    )
    assert pipeline.run(src, tmp_path / "out") == (1, 1)


def test_blank_lines_and_bom(tmp_path):
    src = tmp_path / "in.csv"
    src.write_bytes(
        b"\xef\xbb\xbfid,full_name,email,company,updated_at\n\n"
        b"1,Amy,amy@ok.com,Co,2026-01-01\n\n"
    )
    assert pipeline.run(src, tmp_path / "out") == (1, 0)
