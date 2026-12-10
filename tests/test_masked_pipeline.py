"""The checks after email-pii-mask-service: in the workflow, assemble_output and check_language run on
text whose personal data is already tokens (`PERSON_2`, `SAP_DOC_ID_1`, `email_1@masked.invalid`)."""

import pytest

from email_thread_mcp.assemble import assemble_output
from email_thread_mcp.language import check_language, detect_language
from email_thread_mcp.validate import validate_output

MASKED_THREAD = {
    "latest_message": {"text": "Payment follows.", "greeting_name": "Ms PERSON_3",
                       "signer_name": "PERSON_1 PERSON_2", "signature": None},
    "thread_context": [], "reply_to_name": "PERSON_1 PERSON_2",
    "reply_to_greeting": "Mr PERSON_2", "our_signature": None,
}


def _draft(body: str, invoices: list[str] | None = None) -> dict:
    return {"draft_response": {"draft_body": body}, "extracted_data": {"invoice_numbers": invoices}}


def _greeting_issues(result: dict) -> list[dict]:
    return [i for i in result["issues"] if i["check"] == "greeting_matches_reply_to"]


def test_greeting_the_masked_reply_to_is_accepted() -> None:
    r = validate_output(_draft("Dear Mr PERSON_2,\n\nThanks."), [], MASKED_THREAD)
    assert _greeting_issues(r) == []


@pytest.mark.parametrize("wrong", ["Dear Mr Smith,", "Dear Ms PERSON_3,"])  # a stranger; ourselves
def test_a_wrong_greeting_is_corrected_to_the_masked_greeting(wrong: str) -> None:
    r = validate_output(_draft(f"{wrong}\n\nThanks."), [], MASKED_THREAD)
    assert r["output"]["draft_response"]["draft_body"].startswith("Dear Mr PERSON_2,")
    assert [i["corrected"] for i in _greeting_issues(r)] == [True]


def test_a_first_name_token_greeting_is_accepted() -> None:
    r = validate_output(_draft("Hello PERSON_1,\n\nThanks."), [], MASKED_THREAD)
    assert _greeting_issues(r) == []


def test_masked_values_in_invoice_numbers_are_left_alone() -> None:
    values = ["SAP_DOC_ID_1", "INV-2026-001", "email_1@masked.invalid"]
    r = validate_output(_draft("Dear Mr PERSON_2,", values), [], MASKED_THREAD)
    assert r["output"]["extracted_data"]["invoice_numbers"] == values
    assert not [i for i in r["issues"] if i["check"] == "invoice_numbers"]


GERMAN_MASKED = ("Sehr geehrte Frau PERSON_2, vielen Dank für Ihre Nachricht. PERSON_1 PERSON_3 "
                 "IBAN_CODE_1 PHONE_NUMBER_2 email_1@masked.invalid")


def test_tokens_do_not_turn_german_into_english() -> None:
    assert detect_language(GERMAN_MASKED)["language"] == "de"
    assert check_language([GERMAN_MASKED], "de")["language_status"] == "ok"


def test_assemble_on_a_masked_envelope_corrects_the_greeting() -> None:
    env = {"email_id": "e1", "classification": {"categories": [{"category": "Payment Plan"}]},
           "draft_response": {"draft_subject": "Re: invoice", "draft_body": "Dear Mr Smith,\n\nThanks.",
                              "requires_human_review": True}}
    r = assemble_output(env, None, [{"name": "Payment Plan"}], MASKED_THREAD)
    assert r["draft_response"]["draft_body"].startswith("Dear Mr PERSON_2,")
