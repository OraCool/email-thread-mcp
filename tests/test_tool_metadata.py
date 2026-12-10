"""What tools/list tells a client about each tool."""

import asyncio
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import email_thread_mcp
from email_thread_mcp.server import TOOL_CONTRACTS, mcp


def _tools() -> list:
    return asyncio.run(mcp.list_tools())


def test_every_tool_is_read_only_and_closed_world() -> None:
    tools = _tools()
    assert len(tools) == 6
    for t in tools:
        assert t.annotations is not None, t.name
        assert t.annotations.model_dump(by_alias=True, exclude_none=True) == {
            "readOnlyHint": True, "openWorldHint": False}, t.name


CONTRACTS = Path(email_thread_mcp.__file__).parent / "contracts"


def test_each_tool_publishes_its_contract() -> None:
    for t in _tools():
        contract = json.loads((CONTRACTS / TOOL_CONTRACTS[t.name]).read_text())
        assert t.output_schema == contract, t.name


def test_every_contract_is_published() -> None:
    assert sorted(TOOL_CONTRACTS.values()) == sorted(p.name for p in CONTRACTS.glob("*.schema.json"))


def test_a_structured_result_matches_its_published_schema() -> None:
    result = asyncio.run(mcp.call_tool("parse_email_thread", {"body": "Hello,\n\nok.\n\nBest,\nPeter"}))
    schema = next(t for t in _tools() if t.name == "parse_email_thread").output_schema
    Draft202012Validator(schema).validate(result.structured_content)


BODY = ("Hello Ms. Keller,\n\nPayment follows.\n\nBest regards\nPeter Novak\n\nFrom: AR Team <ar@example.com>\n"
        "Sent: Monday, October 5, 2026 9:15 AM\nTo: Peter Novak <p.novak@customer.example>\nSubject: s\n\n"
        "Dear Mr. Novak,\n\nInvoice 9000002 is overdue.\n\nKind regards,\nAnna Keller")
ENVELOPE = {"email_id": "e1", "language": "en",
            "classification": {"categories": [{"category": "payment plan"}]},
            "draft_response": {"draft_subject": "Re: s", "draft_body": "Dear Mr Smith,\n\nThanks.", "language": "en"},
            "extracted_data": {"invoice_numbers": ["9000002", "9000002"]}}
CALLS = [
    ("validate_request", {"request": '{"email": {"id": "e1"}}'}),
    ("validate_request", {"request": "not json"}),
    ("parse_email_thread", {"body": BODY, "ar_mailboxes": ["ar@example.com"], "participants": True}),
    ("validate_output", {"output": ENVELOPE, "categories": [{"name": "Payment Plan"}], "expected_language": "de"}),
    ("assemble_output", {"envelope": ENVELOPE, "allowed_categories": [{"name": "Payment Plan"}], "expected_language": "de"}),
    ("check_language", {"texts": ["Bitte zahlen Sie die offene Rechnung bis Freitag.", "ok"], "expected": "en"}),
    ("detect_language", {"text": "Thanks", "fallback": "de"}),
]


@pytest.mark.parametrize(("name", "args"), CALLS, ids=[f"{n}-{i}" for i, (n, _) in enumerate(CALLS)])
def test_every_tool_result_matches_its_published_schema(name: str, args: dict) -> None:
    # MCP clients (the Python SDK's among them) validate structuredContent against outputSchema.
    result = asyncio.run(mcp.call_tool(name, args))
    assert not result.is_error, result.content
    schema = next(t for t in _tools() if t.name == name).output_schema
    Draft202012Validator(schema).validate(result.structured_content)
