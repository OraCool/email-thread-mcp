# Changelog

## 0.11.0

For a pipeline that masks personal data between parsing and the model steps.

- `parse_email_thread`: optional `participants` argument (default false). When true, the result has
  `participants`: every `{name, address}` in the quoted From/To/Cc headers, oldest message first, one
  entry per address (lowercased; a name found later fills a missing one), at most 50 with the warning
  "participants truncated to 50". Personal data: pass it to the masker with the rest of the thread.
  Contract: `thread.schema.json` gains the optional property and stays at schema_version 1.1.
- Every tool is marked `readOnlyHint: true`, `openWorldHint: false`.
- Every tool publishes its contract as its `outputSchema` instead of a generic object. MCP clients
  that validate structured results now check them against the contract. The contracts moved into the
  package: `src/email_thread_mcp/contracts/` (they ship in the wheel and sdist).
- A text argument in Python-literal form (a repr, parsed with `ast.literal_eval`) over 1,000,000
  characters is refused with an error before it is parsed. JSON text is parsed by the MCP SDK
  before the tool runs, linearly, like a JSON value.
- `parse_email_thread` participants also come from headers that give names without addresses
  (Outlook's HTML quote header: `Holm, Jan; Berg, Lena` gives Jan Holm and Lena Berg).
- The contracts moved, so links to `contracts/*.schema.json` on GitHub now need
  `src/email_thread_mcp/contracts/`.
- Tests on PII-masked text: greeting correction, invoice numbers and language detection work on
  tokens such as `PERSON_2` and `email_1@masked.invalid`.
- CI: ruff and pytest on Python 3.11 to 3.14 on every push and pull request.

## 0.10.2

Security fixes from a review of 0.10.1.

- `parse_email_thread` / `validate_output`: the greeting match took cubic time on a line of Unicode
  spaces after a greeting word (`Dear` + em spaces): a crafted body stalled the parser for minutes.
  It is now linear, and lines over 200 characters are not read as greetings. A From/To display name
  over 300 characters is not read.
- Hidden text: `<style>` rules that hide a tag, class or id now hide it too, and so do a font under
  2px, opacity under 0.1, zero size with `overflow:hidden`, off-screen offsets, `clip`, `scale(0)`,
  `color:transparent`, `<template>` and `<noscript>`. A hiding rule that cannot be applied (attribute
  or pseudo selector, conditional `@media`) gives a warning for review. Unicode tag characters and
  variation selectors are removed as invisible characters.
- A body hidden as a whole fails closed: `latest_message.text` is empty and a warning asks for
  human review. Before, the hidden text was passed on as the email text.
- Docs and contract: roles and `our_signature` come from quoted text the customer can edit and are
  unverified.

## 0.10.1

- `parse_email_thread`: the "Name, Team" signer match (0.10.0) ran in quadratic time on a line of
  Unicode spaces (em space, `&emsp;`), so a crafted body could stall the parser for minutes. It is now
  linear, and a signature line over 60 characters is never read as a signer.

## 0.10.0

The greeting is formal, and an attached document is described in words, not with a placeholder.

- `validate_output` / `assemble_output`: the `attachment_placeholder` warning (a draft promising a
  document without an `[... attached]` placeholder) is removed; new `attachment_placeholder_present`
  warns when the draft carries such a placeholder. Not auto-corrected; `attachment_required` is the
  drafter's and is never set or changed. Contracts: validation schema_version 1.1, assemble 1.2.
- `parse_email_thread`: a latest message signed with a first name alone gets the surname another
  message gives (a fuller signature, a From/To display name including Outlook's "Surname, First",
  or our titled greeting sent to an address naming both). `reply_to_greeting` is then our titled
  greeting ("Ms Hollis") or the full name; a title is never inferred. With no surname, or two
  different ones, the first name stays.
- `parse_email_thread`: a signature line "<name>, <role>", "<name> | <role>" or "<name> - <role>"
  gives the 2-3 capitalised words before the role as `signer_name` ("Owen Pratt, AP Team" -> "Owen
  Pratt"). A team or company line ("AP Team", "Accounts Payable, Northgate Ltd") is still no signer.

## 0.9.0

The draft reply is written in the incoming email's language; every other free text stays in the
requested `language_preference`.

- New tool `detect_language(text, fallback?)`: names the language of one text, typically
  `parse_email_thread`'s `latest_message.text`. Returns `{schema_version, language, status, ranking,
  resolved_language}`; `status` is `detected` (ISO 639-1 code) or `undecided` (`language` null: under
  four words, under 90% confidence, or a language without an ISO 639-1 code).
  Dialect labels count towards their language (`ary`, `arz` -> `ar`). With the optional `fallback`
  (the request's language preference), `resolved_language` is the detected language, else the
  fallback when it is an ISO 639-1 code, else null: a key of its own, so a workflow engine that merges
  results into one context keeps it when a later step writes `language`. Contract:
  `contracts/detect_language.schema.json`.
- `validate_output` and `assemble_output`: optional `expected_draft_language`, checked against
  `draft_response.language`; `expected_language` is then checked against `language` only. Without it
  the draft follows `expected_language`, as in 0.8.
- `check_language`: a text with a word in a script the expected language does not use (an Arabic or
  Devanagari word in an English or French text) is a drift, even when the detector is sure of the rest.
  Latin is allowed in every language, and texts under four words are still not checked. Entries gain
  `foreign_script` (`"Arabic"`, or null), and `detected` may be null for a drift found by script alone.
  Contract `language.schema.json` is now schema_version 1.1.

## 0.8.0

- New tool `validate_request`: checks the incoming request against a JSON Schema and returns an
  `INVALID_REQUEST` error envelope naming the request's own fields.
- `assemble_output`: `validation.error` is a `PROCESSING_ERROR` envelope when an error remains
  (assemble contract schema_version 1.1).
- JSON Schema `$ref`s resolve only inside the schema, never by URL or file.

## 0.7.1

- Refuse an unrendered or empty email body and an unrendered language code.

## 0.7.0

- New tool `check_language`: `ok`, `drift` or `undecided` per text, 142 languages via py3langid.

## 0.6.1

- No draft is needed when the only suggested action is `No AR Action`.

## 0.6.0

- Categories are matched by integer id when the request's categories carry an `id` and no `name`.
- Optional `expected_language` for `validate_output` and `assemble_output`.

## 0.5.0 – 0.5.4

- `assemble_output` corrects suggested actions against an `allowed_actions` vocabulary, and new
  actions get the vocabulary's form.
- A draft greeting that names someone other than the person to reply to is replaced.
- An empty draft is an error; markup is cleaned from the draft subject.
- A table row of short cells becomes one line.
