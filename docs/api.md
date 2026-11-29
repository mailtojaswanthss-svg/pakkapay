# API

Start it with `uv run fastapi dev`. Interactive docs are at http://127.0.0.1:8000/docs. It is built for one reviewer on localhost: there is no login, and uploads are handled one at a time.

| Method and path | What it does | Answers |
|---|---|---|
| `POST /invoices` | Upload one invoice (`file`: PDF, PNG or JPG, up to 10 MB). It is read, checked and stored, and waits for a decision. | `201` the review · `413` too large · `415` wrong type, or content that doesn't match the extension · `422` empty or unreadable |
| `GET /invoices` | The queue, newest first: id, status, invoice number, total, risk, error and warning counts | `200` |
| `GET /invoices/{id}` | One review: fields read with confidence, findings with explanations and verdicts, risk with reasons, PO and payment match, the decision so far, the audit trail | `200` · `404` · `422` malformed id |
| `POST /invoices/{id}/decision` | **The only way to approve.** Body: `{"decision": "approve" \| "reject" \| "needs_fix", "reviewer": "...", "note": "..."}` | `200` · `404` · `409` already approved or rejected (final) · `422` approving despite errors, or without checks, needs a note |
| `GET /audit/verify` | Recomputes the audit log's hash chain and reports the first broken link | `200` `{"ok": true, "checked": n}` |
| `GET /health` | Reference data in use, whether a risk model is loaded, whether the second reading is on | `200` |

**Statuses:**
- `needs_human_extraction`: OCR wasn't confident, so no checks ran.
- `needs_review`.
- `approved`, `rejected`: final.
- `needs_fix`: can be decided again.

**What an upload is checked against:** the reference dataset in `config/settings.yaml` (`api.reference_data`, default `data/synthetic/sample`). That means its suppliers, purchase orders, bank lines, and its invoices dated before the upload, followed by every earlier upload. Uploading the same file twice is caught as a duplicate.

**Second reading:** for findings on images only, and only with the local Ollama model, because an upload may be a real invoice. If Ollama isn't running, each verdict says "unsure" and explains why.
