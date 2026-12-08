"""parse_email_thread(participants=True): every name and address in the quoted From/To/Cc headers, so a
PII masker can seed its name detection from them."""

import json
import time
from pathlib import Path

from jsonschema import Draft202012Validator

from email_thread_mcp.server import parse_email_thread as parse_email_thread_tool
from email_thread_mcp.thread import parse_email_thread

THREAD_CONTRACT = json.loads((Path(__file__).parents[1] / "src" / "email_thread_mcp" / "contracts" / "thread.schema.json").read_text())
SENT = "Sent: Monday, October 5, 2026 9:15 AM"

OUTLOOK_DESKTOP_PLAIN = f"""Hello Ms. Keller,

Payment for invoice 9000002 will be made on 15.10.2026.

Best regards
Peter Novak

From: AR Team <ar@example.com>
{SENT}
To: Peter Novak <p.novak@customer.example>
Subject: Overdue invoice 9000002

Dear Mr. Novak,

Invoice 9000002 is overdue.

Kind regards,
Anna Keller
"""


def test_participants_are_absent_unless_asked() -> None:
    assert "participants" not in parse_email_thread(OUTLOOK_DESKTOP_PLAIN, ["ar@example.com"])


def test_participants_list_names_and_addresses_from_quoted_headers() -> None:
    r = parse_email_thread(OUTLOOK_DESKTOP_PLAIN, ["ar@example.com"], participants=True)
    assert r["participants"] == [
        {"name": "AR Team", "address": "ar@example.com"},
        {"name": "Peter Novak", "address": "p.novak@customer.example"},
    ]


def test_cc_and_outlook_surname_first_are_read() -> None:
    body = (f"ok\n\nFrom: Hollis, Mira <mira.hollis@c.example>\n{SENT}\n"
            "To: ar@example.com\nCc: Owen Pratt <o.pratt@c.example>\nSubject: s\n\nhello")
    names = [p["name"] for p in parse_email_thread(body, participants=True)["participants"]]
    assert names == ["Mira Hollis", None, "Owen Pratt"]


def test_one_entry_per_address_keeping_the_name() -> None:
    body = (f"ok\n\nFrom: lena@x.example\n{SENT}\nTo: ar@example.com\nSubject: s\n\nhi\n\n"
            "From: Lena Brandt <Lena@X.example>\nSent: Sunday, October 4, 2026 9:15 AM\n"
            "To: ar@example.com\nSubject: s\n\nhi")
    ps = parse_email_thread(body, participants=True)["participants"]
    assert [p for p in ps if p["address"] == "lena@x.example"] == [{"name": "Lena Brandt", "address": "lena@x.example"}]


def test_bare_addresses_separated_by_commas_are_each_listed() -> None:
    body = f"ok\n\nFrom: a@c.example\n{SENT}\nTo: b@c.example, c@c.example\nSubject: s\n\nhi"
    ps = parse_email_thread(body, participants=True)["participants"]
    assert [p["address"] for p in ps] == ["a@c.example", "b@c.example", "c@c.example"]


def test_no_quoted_headers_gives_an_empty_list() -> None:
    r = parse_email_thread("Thanks, noted.\n\nBest,\nPeter", participants=True)
    assert r["participants"] == []


def test_participants_are_capped_with_a_warning() -> None:
    to = ", ".join(f"P{i} Q <p{i}@c.example>" for i in range(400))
    body = f"ok\n\nFrom: a <a@c.example>\n{SENT}\nTo: {to}\nSubject: s\n\nhi"
    start = time.perf_counter()
    r = parse_email_thread(body, participants=True)
    assert time.perf_counter() - start < 2
    assert len(r["participants"]) == 50
    assert "participants truncated to 50" in r["parse_info"]["warnings"]


def test_participants_match_the_contract() -> None:
    r = parse_email_thread(OUTLOOK_DESKTOP_PLAIN, ["ar@example.com"], participants=True)
    Draft202012Validator(THREAD_CONTRACT).validate(r)


def test_the_tool_passes_the_flag() -> None:
    r = parse_email_thread_tool(OUTLOOK_DESKTOP_PLAIN, '["ar@example.com"]', participants=True)
    assert r["participants"]
