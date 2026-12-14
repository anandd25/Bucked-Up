from decimal import Decimal

from app.domain.normalise import mask_pii, mask_vpa, norm_key, parse_amount, parse_date, parse_statement, parse_upi

from conftest import SAMPLE


def test_parse_upi_p2m():
    p = parse_upi("UPI/412398123456/P2M/ZOMATO/AXIS BANK")
    assert p["kind"] == "P2M" and p["merchant"] == "Zomato" and p["upi_ref"] == "412398123456"


def test_parse_upi_p2p_phone_is_masked():
    p = parse_upi("UPI/P2P/9876543210@ybl/lunch")
    assert p["kind"] == "P2P"
    assert "9876543210" not in p["merchant"] and "98XXXXXX10@ybl" in p["merchant"]


def test_parse_upi_person_vpa_is_p2p_and_merchant_vpa_is_p2m():
    assert parse_upi("UPI/412398123456/ramesh.kumar@okaxis/lunch")["kind"] == "P2P"
    assert parse_upi("UPI/412398123456/P2M/zomato@axis")["kind"] == "P2M"


def test_mask_pii_hides_vpa_and_phone():
    out = mask_pii("paid ramesh.kumar@okaxis and 9876543210 on 98765 43210")
    assert "ramesh.kumar" not in out and "9876543210" not in out
    assert mask_vpa("9876543210@ybl") == "98XXXXXX10@ybl"


def test_norm_key_strips_noise_and_ids():
    assert norm_key("UPI/412398123456/P2M/ZOMATO/AXIS") == "zomato"
    assert norm_key("Swiggy Instamart 88123") == "swiggy instamart"


def test_dates_and_amounts():
    assert str(parse_date("03-12-2026")) == "2026-12-03"
    assert str(parse_date("2026-12-03 14:22:10")) == "2026-12-03"
    assert str(parse_date("03-Dec-2026")) == "2026-12-03"
    assert parse_date("garbage") is None
    assert parse_amount("₹1,23,456.50") == Decimal("123456.50")
    assert parse_amount("(250.00)") == Decimal("-250.00")
    assert parse_amount("") is None and parse_amount("abc") is None


def test_sample_statement_parses_with_quarantine_and_duplicates():
    res = parse_statement(SAMPLE.read_bytes(), "u1")
    assert not res.errors
    assert len(res.quarantine) == 2  # the two deliberately broken rows
    reasons = {q["reason"] for q in res.quarantine}
    assert "missing_or_invalid_date" in reasons and "missing_or_zero_amount" in reasons
    dups = [r for r in res.rows if r["status"] == "duplicate"]
    assert len(dups) == 1 and "duplicate_utr" in dups[0]["flags"]  # same UTR twice
    assert all(r["amount"] > 0 for r in res.rows)
    assert res.closing_balance is not None
    assert len({r["dedupe_hash"] for r in res.rows}) == len(res.rows)  # every row has a distinct key


def test_rows_without_utr_keep_distinct_hashes_but_are_not_dropped():
    csv = b"Date,Narration,Debit,Credit\n01-12-2026,CHAI POINT,20,\n01-12-2026,CHAI POINT,20,\n"
    res = parse_statement(csv, "u1")
    assert len(res.rows) == 2 and res.rows[0]["dedupe_hash"] != res.rows[1]["dedupe_hash"]
    assert all(r["status"] != "duplicate" for r in res.rows)


def test_unparseable_inputs_are_rejected_cleanly():
    assert parse_statement(b"\x00\x01\x02binary", "u1").errors
    assert parse_statement(b"foo,bar\n1,2\n", "u1").errors
    assert parse_statement(b"Date,Narration,Amount\n" + b"01-12-2026,x,5\n" * 5, "u1", max_rows=3).errors


def test_amount_column_with_type_and_semicolon_delimiter():
    csv = b"Txn Date;Details;Amount;Type\n05/12/2026;SWIGGY;250.00;DR\n06/12/2026;SALARY;50000;CR\n"
    res = parse_statement(csv, "u1")
    assert [r["direction"] for r in res.rows] == ["debit", "credit"]
