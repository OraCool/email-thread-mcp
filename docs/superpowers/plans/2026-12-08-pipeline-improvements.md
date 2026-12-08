# Pipeline Improvements (0.11.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make email-thread-mcp safer to change and more useful in the parse → detect → mask → LLM → assemble → restore pipeline it runs in next to email-pii-mask-service: CI on every push, tests that pin behaviour on masked text, an opt-in `participants` list for the PII masker, read-only tool annotations, an argument size limit, and real published output schemas.

**Architecture:** All changes stay in the one `email-thread-mcp` package on mcp 2.x; no package split. Logic changes go in `thread.py`, MCP-facing changes in `server.py`. The JSON contracts move into the package so the server can publish them as `outputSchema`. Two small follow-ups land in other repos (PII service, workflow template) after the release.

**Tech Stack:** Python ≥3.11, mcp 2.3 (`MCPServer`), pytest, jsonschema, ruff, uv, GitHub Actions.

**Spec:** No separate spec document. Scope was agreed in conversation on 2026-12-08: keep mcp 2.x, put pipeline improvements first, defer the core/server package split and `parse_message_thread`.

## Global Constraints

- mcp stays `>=2.3,<3`. Nothing in this plan may require mcp 1.x.
- `requires-python = ">=3.11"`; CI covers 3.11, 3.12, 3.13, 3.14.
- Every tool stays pure: no network, no file writes, no state between calls.
- `thread.schema.json` `schema_version` stays `"1.1"`: `participants` is an optional, opt-in property, not a breaking change.
- `participants` holds personal data. It is off by default, so a workflow that upgrades without opting in gets exactly the 0.10.2 output.
- GitHub Actions are pinned by commit SHA, with the same SHAs as `.github/workflows/publish.yml`.
- `tests/fixtures/` (real customer mail) stays out of every build and every CI log.
- Version after this plan: `0.11.0`.

## Review Focus

1. **Opting into participants on a thread with no quoted headers** (plain reply, `plain-text-no-quotes`): expect `participants: []` and no warning, not a missing key. Test in Task 3.
2. **The same address with different spellings across messages** (`Lena@X.example` vs `lena@x.example`, with a name in one place and a bare address in another): expect one entry, holding the name. Test in Task 3.
3. **A hostile header with hundreds of recipients**: expect at most 50 participants plus a warning, and the parse stays under 2 s. Test in Task 3.
4. **A coerced argument just over the size limit, sent as a string**: expect a `ToolError` naming the argument and the limit, before any parsing starts. A dict of the same size is not checked, because the SDK already parsed it. Test in Task 5.
5. **A tool result that no longer matches its published contract**: expect a failing test in CI, not a client-side validation error in production. Test in Task 6.

---

### Task 1: CI on every push, with ruff

**Files:**
- Create: `.github/workflows/ci.yml`
- Modify: `pyproject.toml` (dev group, `[tool.ruff]`)
- Modify: whatever `ruff check` reports (known today: two unsorted import blocks, one literal bidi character, one literal zero-width space)

**Interfaces:**
- Produces: `uv run --frozen ruff check` and `uv run --frozen pytest -q` both pass locally; later tasks keep them passing.

- [ ] **Step 1: Add ruff to the dev group and configure it**

In `pyproject.toml`: `[dependency-groups] dev = ["pytest>=8", "ruff>=0.11"]`, then:

```toml
[tool.ruff]
target-version = "py311"
line-length = 130

[tool.ruff.lint]
select = ["E4", "E7", "E9", "F", "I", "B", "PLE"]
```

Run `uv lock`. The project config overrides any user-level ruff config. Locally `ruff` currently also picks up BLE/TRY/SIM rules from somewhere outside the repo, and those are out of scope.

- [ ] **Step 2: Run ruff to see the findings**

Run: `uv run ruff check src tests`
Expected: a short list, including I001 (2), PLE2502 (1) and PLE2515 (1).

- [ ] **Step 3: Fix the findings**

`uv run ruff check --fix` for the import order. Replace each literal invisible character in a string with its `\uXXXX` escape (the security tests need the character, not its literal form in the source file). For B-rule findings, fix the code; use `# noqa: <code>` only with a reason on the same line.

- [ ] **Step 4: Write `.github/workflows/ci.yml`**

Triggers: `push` and `pull_request`. `permissions: contents: read`. One job `test`, `runs-on: ubuntu-latest`, `strategy.matrix.python: ["3.11", "3.12", "3.13", "3.14"]`, `fail-fast: false`. Steps: checkout (same SHA as publish.yml, `persist-credentials: false`), `astral-sh/setup-uv` (same SHA, `python-version: ${{ matrix.python }}`), `uv run --frozen ruff check`, `uv run --frozen pytest -q`. The ruff step can run on 3.13 only (`if: matrix.python == '3.13'`).

- [ ] **Step 5: Verify locally on the oldest and newest Python**

Run: `uv run --frozen --python 3.11 pytest -q && uv run --frozen --python 3.14 pytest -q && uv run --frozen ruff check`
Expected: all tests pass (2 xfailed), `All checks passed!`

- [ ] **Step 6: Commit**

```bash
git add .github/workflows/ci.yml pyproject.toml uv.lock src tests
git commit -m "ci: run ruff and pytest on 3.11-3.14 on every push and pull request"
```

---

### Task 2: Pin behaviour on PII-masked text

The workflow runs `assemble_output` and `check_language` on text that email-pii-mask-service has already masked. Today this works (checked by hand on 2026-12-08); these tests keep it working. Token format, from the service's `masking.py`: `<KIND>_<n>` (`PERSON_1`, `SAP_DOC_ID_1`, `IBAN_CODE_2`), and e-mail addresses become `email_<n>@masked.invalid`.

**Files:**
- Create: `tests/test_masked_pipeline.py`

**Interfaces:**
- Consumes: `validate_output(output, categories, thread, ...)` from `email_thread_mcp.validate`, `assemble_output(envelope, schema, allowed_categories, thread, ...)` from `email_thread_mcp.assemble`, `check_language(texts, expected)` and `detect_language(text, fallback)` from `email_thread_mcp.language`.

- [ ] **Step 1: Write the tests**

```python
MASKED_THREAD = {
    "latest_message": {"text": "Payment follows.", "greeting_name": "Ms PERSON_3",
                       "signer_name": "PERSON_1 PERSON_2", "signature": None},
    "thread_context": [], "reply_to_name": "PERSON_1 PERSON_2",
    "reply_to_greeting": "Mr PERSON_2", "our_signature": None,
}

def _draft(body, invoices=None):
    return {"draft_response": {"draft_body": body}, "extracted_data": {"invoice_numbers": invoices}}

def _greeting_issues(result):
    return [i for i in result["issues"] if i["check"] == "greeting_matches_reply_to"]

def test_greeting_the_masked_reply_to_is_accepted():
    r = validate_output(_draft("Dear Mr PERSON_2,\n\nThanks."), [], MASKED_THREAD)
    assert _greeting_issues(r) == []

@pytest.mark.parametrize("wrong", ["Dear Mr Smith,", "Dear Ms PERSON_3,"])  # a stranger; ourselves
def test_a_wrong_greeting_is_corrected_to_the_masked_greeting(wrong):
    r = validate_output(_draft(f"{wrong}\n\nThanks."), [], MASKED_THREAD)
    assert r["output"]["draft_response"]["draft_body"].startswith("Dear Mr PERSON_2,")
    assert [i["corrected"] for i in _greeting_issues(r)] == [True]

def test_a_first_name_token_greeting_is_accepted():
    r = validate_output(_draft("Hello PERSON_1,\n\nThanks."), [], MASKED_THREAD)
    assert _greeting_issues(r) == []

def test_masked_values_in_invoice_numbers_are_left_alone():
    values = ["SAP_DOC_ID_1", "INV-2026-001", "email_1@masked.invalid"]
    r = validate_output(_draft("Dear Mr PERSON_2,", values), [], MASKED_THREAD)
    assert r["output"]["extracted_data"]["invoice_numbers"] == values
    assert not [i for i in r["issues"] if i["check"] == "invoice_numbers"]

GERMAN_MASKED = ("Sehr geehrte Frau PERSON_2, vielen Dank für Ihre Nachricht. PERSON_1 PERSON_3 "
                 "IBAN_CODE_1 PHONE_NUMBER_2 email_1@masked.invalid")

def test_tokens_do_not_turn_german_into_english():
    assert detect_language(GERMAN_MASKED)["language"] == "de"
    assert check_language([GERMAN_MASKED], "de")["language_status"] == "ok"

def test_assemble_on_a_masked_envelope_corrects_the_greeting():
    env = {"email_id": "e1", "classification": {"categories": [{"category": "Payment Plan"}]},
           "draft_response": {"draft_subject": "Re: invoice", "draft_body": "Dear Mr Smith,\n\nThanks.",
                              "requires_human_review": True}}
    r = assemble_output(env, None, [{"name": "Payment Plan"}], MASKED_THREAD)
    assert r["draft_response"]["draft_body"].startswith("Dear Mr PERSON_2,")
```

- [ ] **Step 2: Run them**

Run: `uv run --frozen pytest tests/test_masked_pipeline.py -v`
Expected: all PASS (they describe current behaviour). If one fails, stop and report it: that is a real bug in the masked pipeline, and fixing it is out of this task's scope.

- [ ] **Step 3: Commit**

```bash
git add tests/test_masked_pipeline.py
git commit -m "test: validate, assemble and language checks on PII-masked text"
```

---

### Task 3: Opt-in `participants` list

The PII service seeds name detection from `greeting_name`, `signer_name` and `reply_to_name`, and finds From/To display names again with its own regex. The parser already reads every From/To/Cc header in the quoted history, so it can hand over the names and addresses directly.

**Files:**
- Modify: `src/email_thread_mcp/thread.py` (new `collect_participants`, `parse_email_thread` / `_parse_email_thread` signature, result dict)
- Modify: `src/email_thread_mcp/server.py` (`parse_email_thread` tool parameter and docstring)
- Modify: `contracts/thread.schema.json` (optional `participants` property; this file moves in Task 6)
- Test: `tests/test_participants.py`

**Interfaces:**
- Produces: `collect_participants(messages: list[Message], warnings: list[str]) -> list[dict[str, str | None]]` in `thread.py`. Each item is `{"name": str | None, "address": str | None}`, and at least one of them is not None.
- Produces: `parse_email_thread(body: str, ar_mailboxes: list[str] | None = None, participants: bool = False) -> dict[str, Any]`. With `participants=True` the result has a top-level `"participants"` key (oldest message first); without it, the key is absent.
- Produces: `MAX_PARTICIPANTS = 50` in `thread.py`.

- [ ] **Step 1: Write the failing tests**

Reuse `OUTLOOK_DESKTOP_PLAIN` and `GERMAN_OUTLOOK` by importing them from `tests/test_thread.py`, or copy them into the new file if importing between test files is awkward.

```python
def test_participants_are_absent_unless_asked():
    assert "participants" not in parse_email_thread(OUTLOOK_DESKTOP_PLAIN, ["ar@example.com"])

def test_participants_list_names_and_addresses_from_quoted_headers():
    r = parse_email_thread(OUTLOOK_DESKTOP_PLAIN, ["ar@example.com"], participants=True)
    assert r["participants"] == [
        {"name": "AR Team", "address": "ar@example.com"},
        {"name": "Peter Novak", "address": "p.novak@customer.example"},
    ]

def test_cc_and_outlook_surname_first_are_read():
    body = ("ok\n\nFrom: Hollis, Mira <mira.hollis@c.example>\nSent: Monday, October 5, 2026 9:15 AM\n"
            "To: ar@example.com\nCc: Owen Pratt <o.pratt@c.example>\nSubject: s\n\nhello")
    names = [p["name"] for p in parse_email_thread(body, participants=True)["participants"]]
    assert names == ["Mira Hollis", None, "Owen Pratt"]

def test_one_entry_per_address_keeping_the_name():
    body = ("ok\n\nFrom: lena@x.example\nSent: Monday, October 5, 2026 9:15 AM\nTo: ar@example.com\nSubject: s\n\nhi\n\n"
            "From: Lena Brandt <Lena@X.example>\nSent: Sunday, October 4, 2026 9:15 AM\nTo: ar@example.com\nSubject: s\n\nhi")
    ps = parse_email_thread(body, participants=True)["participants"]
    assert [p for p in ps if p["address"] == "lena@x.example"] == [{"name": "Lena Brandt", "address": "lena@x.example"}]

def test_no_quoted_headers_gives_an_empty_list():
    r = parse_email_thread("Thanks, noted.\n\nBest,\nPeter", participants=True)
    assert r["participants"] == []

def test_participants_are_capped_with_a_warning():
    to = ", ".join(f"P{i} Q <p{i}@c.example>" for i in range(400))
    body = f"ok\n\nFrom: a <a@c.example>\nSent: Monday, October 5, 2026 9:15 AM\nTo: {to}\nSubject: s\n\nhi"
    start = time.perf_counter()
    r = parse_email_thread(body, participants=True)
    assert time.perf_counter() - start < 2
    assert len(r["participants"]) == 50
    assert "participants truncated to 50" in r["parse_info"]["warnings"]

def test_participants_match_the_contract():
    r = parse_email_thread(OUTLOOK_DESKTOP_PLAIN, ["ar@example.com"], participants=True)
    Draft202012Validator(THREAD_CONTRACT).validate(r)

def test_the_tool_passes_the_flag(): # server-level
    r = parse_email_thread_tool(OUTLOOK_DESKTOP_PLAIN, "ar@example.com", participants=True)
    assert r["participants"]
```

`THREAD_CONTRACT` is loaded from `contracts/thread.schema.json`; Task 6 changes the path.

- [ ] **Step 2: Run to verify they fail**

Run: `uv run --frozen pytest tests/test_participants.py -v`
Expected: FAIL with `TypeError: ... unexpected keyword argument 'participants'`.

- [ ] **Step 3: Implement `collect_participants`**

For each quoted message, oldest first, read `headers["from"]`, then `"to"`, then `"cc"`. Split each header value into recipients exactly as `_display_names` does (`re.split(r"[;\n]|(?<=>)\s*,", ...)`, skipping parts over `_DISPLAY_PART_MAX`). From each part, take the name with `_DISPLAY_NAME` and the Outlook "Surname, First" flip, and the address with `_EMAIL` (lowercased). Pull the shared per-part logic out of `_display_names` into one helper that both functions use, rather than duplicating it.

Bare addresses separated by plain commas (`a@x, b@y`) are split by `_EMAIL.finditer` on the part. Dedupe by address; an entry without an address dedupes by casefolded name. A later occurrence fills in a `None` name. Stop at `MAX_PARTICIPANTS` and append the warning `"participants truncated to 50"` once.

- [ ] **Step 4: Thread the flag through**

`parse_email_thread(body, ar_mailboxes=None, participants=False)` passes the flag to `_parse_email_thread`. That function adds `"participants": collect_participants(quoted_oldest_first, warnings)` to the result before `parse_info` is built, so the warning reaches `parse_info.warnings`. The tool in `server.py` gets `participants: bool = False`. Docstring line: "participants: also return `participants`, every name and address in the quoted From/To/Cc headers (personal data: mask it with the rest of the thread)."

- [ ] **Step 5: Extend the contract**

In `contracts/thread.schema.json` add an optional top-level property (not in `required`): `participants`, an array of max 50 objects with `additionalProperties: false` and properties `name` and `address` (both `["string","null"]`), plus a description that says it is personal data, opt-in, oldest first and unverified.

- [ ] **Step 6: Run the full suite**

Run: `uv run --frozen pytest -q && uv run --frozen ruff check`
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add src/email_thread_mcp/thread.py src/email_thread_mcp/server.py contracts/thread.schema.json tests/test_participants.py
git commit -m "feat: parse_email_thread can list the thread's participants for PII masking"
```

---

### Task 4: Read-only tool annotations

**Files:**
- Modify: `src/email_thread_mcp/server.py`
- Test: `tests/test_tool_metadata.py` (new; Task 6 adds to it)

**Interfaces:**
- Produces: `_PURE = ToolAnnotations(read_only_hint=True, open_world_hint=False)` in `server.py`, passed to all six `@mcp.tool(annotations=_PURE)`. `idempotent_hint` is left out on purpose: the spec ignores it when `readOnlyHint` is true.

- [ ] **Step 1: Write the failing test**

```python
async def test_every_tool_is_read_only_and_closed_world():
    tools = await mcp.list_tools()
    assert len(tools) == 6
    for t in tools:
        assert t.annotations.model_dump(by_alias=True, exclude_none=True) == {
            "readOnlyHint": True, "openWorldHint": False}, t.name
```

The project has no pytest-asyncio. Wrap the call in `asyncio.run(...)` inside a sync test rather than adding a dependency.

- [ ] **Step 2: Run, expect FAIL** (`'NoneType' object has no attribute 'model_dump'`)

Run: `uv run --frozen pytest tests/test_tool_metadata.py -v`

- [ ] **Step 3: Add `_PURE` and pass it to every `@mcp.tool(...)`**

- [ ] **Step 4: Run, expect PASS**

- [ ] **Step 5: Commit**

```bash
git add src/email_thread_mcp/server.py tests/test_tool_metadata.py
git commit -m "feat: mark every tool read-only and closed-world"
```

---

### Task 5: Size limit on coerced string arguments

**Files:**
- Modify: `src/email_thread_mcp/server.py` (`_coerce`)
- Test: `tests/test_security.py`

**Interfaces:**
- Produces: `MAX_ARGUMENT_CHARS = 1_000_000` in `server.py`, checked in `_coerce` before `json.loads`. A parse result passed back as `thread` (at most 300k text plus headers) stays well under it.

- [ ] **Step 1: Write the failing tests**

```python
def test_an_oversized_string_argument_is_refused_before_parsing(monkeypatch):
    calls = []
    monkeypatch.setattr(server.json, "loads", lambda *a, **k: calls.append(1))
    with pytest.raises(ToolError, match=r"output is too long: 1000001 characters, the limit is 1000000"):
        _coerce("x" * 1_000_001, "output")
    assert calls == []

def test_an_argument_at_the_limit_is_parsed():
    assert _coerce('"' + "x" * 999_998 + '"', "output") == "x" * 999_998

def test_an_oversized_dict_is_not_checked_here():
    big = {"k": "x" * 2_000_000}
    assert _coerce(big, "output") is big
```

- [ ] **Step 2: Run, expect FAIL** (the first test reaches `json.loads`)

Run: `uv run --frozen pytest tests/test_security.py -k "argument or oversized_dict" -v`

- [ ] **Step 3: Add the length check at the top of `_coerce`'s string branch**

Measure `len(value)` before `.strip()`. The message is exactly `f"{name} is too long: {len(value)} characters, the limit is {MAX_ARGUMENT_CHARS}"`, raised as `ToolError` (a plain exception's text is hidden from the caller).

- [ ] **Step 4: Run the full suite, expect PASS**

- [ ] **Step 5: Commit**

```bash
git add src/email_thread_mcp/server.py tests/test_security.py
git commit -m "fix: refuse a string argument over 1,000,000 characters before parsing it"
```

---

### Task 6: Publish the contracts as output schemas

Today every tool publishes `{"type":"object","additionalProperties":true}`. In mcp 2.3, `FuncMetadata.output_schema` is read on every `list_tools` and may be reassigned. Results are still validated against the `dict[str, Any]` return type, not the published schema. So publishing the contract cannot fail a call; only the test below catches drift.

**Files:**
- Move: `contracts/*.schema.json` → `src/email_thread_mcp/contracts/` (`git mv`, so they ship in the wheel and sdist)
- Modify: `src/email_thread_mcp/server.py`
- Modify: tests that read `Path(__file__).parents[1] / "contracts"` (`test_request.py`, `test_assemble.py`, `test_detect_language.py`, `test_participants.py`) to the new path
- Modify: `README.md` links to `contracts/...`
- Modify: `pyproject.toml`: confirm the hatch wheel `packages` and sdist `only-include` pick the JSON up (they include `src/email_thread_mcp`, so they should; Step 5 checks)
- Test: `tests/test_tool_metadata.py`

**Interfaces:**
- Consumes: `_PURE` from Task 4; the `participants` contract change from Task 3.
- Produces: `TOOL_CONTRACTS: dict[str, str]` in `server.py`, mapping tool name → contract file: `validate_request→request`, `parse_email_thread→thread`, `validate_output→validation`, `assemble_output→assemble`, `check_language→language`, `detect_language→detect_language` (each `<name>.schema.json`).
- Produces: `_publish_contracts() -> None`, called once at import after the tools are registered. It loads each file with `importlib.resources.files("email_thread_mcp") / "contracts" / ...` and sets `mcp._tool_manager.get_tool(name).fn_metadata.output_schema` to the parsed contract.

- [ ] **Step 1: Write the failing tests**

```python
def test_each_tool_publishes_its_contract():
    for t in asyncio.run(mcp.list_tools()):
        contract = json.loads((CONTRACTS / TOOL_CONTRACTS[t.name]).read_text())
        assert t.output_schema == contract, t.name

def test_every_contract_is_published():
    assert sorted(TOOL_CONTRACTS.values()) == sorted(p.name for p in CONTRACTS.glob("*.schema.json"))

def test_a_structured_result_matches_its_published_schema():
    result = asyncio.run(mcp.call_tool("parse_email_thread", {"body": "Hello,\n\nok.\n\nBest,\nPeter"}))
    schema = next(t for t in asyncio.run(mcp.list_tools()) if t.name == "parse_email_thread").output_schema
    Draft202012Validator(schema).validate(result.structured_content)
```

`CONTRACTS = Path(email_thread_mcp.__file__).parent / "contracts"`. Check the actual return shape of `MCPServer.call_tool` in mcp 2.3 and adjust the attribute name if it is not `structured_content`.

- [ ] **Step 2: Run, expect FAIL**

Run: `uv run --frozen pytest tests/test_tool_metadata.py -v`

- [ ] **Step 3: `git mv contracts src/email_thread_mcp/contracts`, fix the test and README paths**

- [ ] **Step 4: Implement `TOOL_CONTRACTS` and `_publish_contracts()`**

If `get_tool(name)` returns None, raise `RuntimeError` at import: a renamed tool must fail loudly, not publish nothing. `_tool_manager` is private SDK API, so put a comment next to it naming mcp 2.3 and this test as its guard.

- [ ] **Step 5: Verify the build ships the contracts**

Run: `uv build && unzip -l dist/*.whl | grep schema.json && tar tzf dist/*.tar.gz | grep schema.json`
Expected: six files in each.

- [ ] **Step 6: Run the full suite and ruff, expect PASS**

- [ ] **Step 7: Commit**

```bash
git add -A src/email_thread_mcp/contracts contracts src/email_thread_mcp/server.py tests README.md pyproject.toml
git commit -m "feat: publish each tool's contract as its output schema"
```

---

### Task 7: Release 0.11.0

**Files:**
- Modify: `pyproject.toml` (`version = "0.11.0"`), `uv.lock` (`uv lock`)
- Modify: `CHANGELOG.md`
- Modify: `README.md`

- [ ] **Step 1: Bump the version and lock**

Run: `uv version 0.11.0 && uv lock`

- [ ] **Step 2: CHANGELOG entry `## 0.11.0`**

One bullet each:
- `participants` (opt-in, personal data, capped at 50);
- read-only annotations;
- published output schemas, with contracts now inside the package at `email_thread_mcp/contracts/`;
- the 1,000,000-character argument limit;
- CI.

State that `thread.schema.json` stays at 1.1.

- [ ] **Step 3: README**

Document the `participants` argument under `parse_email_thread`. Add a short "Running with a PII masker" section: the order parse → detect → mask → LLM → assemble → restore, that the checks work on masked tokens (Task 2 pins this), and that `participants` must go into the masker's input whenever it is turned on.

- [ ] **Step 4: Final verification**

Run: `uv run --frozen ruff check && uv run --frozen --python 3.11 pytest -q && uv run --frozen --python 3.14 pytest -q && uv build`
Expected: all clean.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock CHANGELOG.md README.md
git commit -m "release: 0.11.0"
```

Publishing (GitHub release `v0.11.0`) is a separate, outward-facing step. Ask before doing it.

---

### Task 8: Follow-ups in other repositories (after 0.11.0 is on PyPI)

These are not committed in this repo. Each needs the owner's go-ahead for that repo.

**8a. email-pii-mask-service** (`serrala-ai/email-pii-mask-service`)

- Files: `src/email_pii_mask/service.py`, `tests/test_service.py`
- Add `"participants"` to `MASKED_FIELDS`. In `_parser_names`, also collect `p["name"]` for each participant whose name is a string.
- Test: a `mask` call whose `parsed["participants"]` names "Mira Hollis" masks "Mira Hollis" in `masked_subject` and in `latest_message.text`, and returns `participants` with both name and address masked. Without `participants`, the result equals today's.
- Deploy this **before** the workflow starts passing `participants=true`. Otherwise the unmasked list sits in the workflow context, and no masked copy replaces it.

**8b. Workflow template** (`codemie-iac`, the real template, not `tmp/wt-email-mask-once`)

- Change every `email-thread-mcp@0.9.0` to `@0.11.0`. 0.9.0 is missing the 0.10.1/0.10.2 security fixes.
- `parse-thread`: add `participants: true`.
- `mask-request`: add `"participants": participants` to the `parsed_thread` dict.
