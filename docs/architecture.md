# Architecture

> Demo, not tax advice. All results are on synthetic data.

**In one line:** rules decide what they can, an AI is asked about the rest, code checks its answer, a person approves, and only then does a separate program pay.

```mermaid
flowchart TB
    subgraph read [Reads only]
        A[Purchase register] --> M[Matcher: plain rules]
        B[GSTR-2B and filings] --> M
        M -->|cannot settle| L[AI: proposes an answer<br/>3 read-only tools, one invoice]
        L --> V[Verifier: 12 code checks]
    end
    subgraph decide [Decides, moves nothing]
        M -->|settled| P[Policy and money limits]
        V -->|all checks pass| P
        V -->|any check fails| H[A person sorts it out]
        P --> Q[Approval queue]
    end
    subgraph pay [Pays]
        Q -->|signed-in person approves<br/>two above ₹5 lakh| X[Executor: checks every limit again]
        X <--> G[Simulated bank<br/>or RazorpayX test mode]
    end
    X -->|GST still held, a month later| F[Follow-up batch]
    F --> M
    decide -.-> Z[(Audit log: each entry<br/>carries the last one's hash)]
    pay -.-> Z
```

## Why it is split this way

| Choice | Reason | What it costs |
|---|---|---|
| Rules first, AI second | Rules are free, instant and give the same answer every time | Two paths to maintain |
| The AI can only propose | It can be wrong, or be fooled by text inside an invoice. A wrong answer has to get past code and then a person | Some right answers are refused too |
| The verifier re-reads the records | It never trusts what the AI says it saw | Every check has to be written by hand |
| Approval covers a fingerprint of the page | If the decision changes after you looked, your approval no longer fits | The reviewer sometimes has to look again |
| Paying is a separate program | A bug in the web app can't send money by itself | One more command to run |
| Limits are checked twice, by different code | One bug can't break both | A little repeated work |
| Money is whole paise, never decimals | `0.1 + 0.2` is not `0.3` in floating point | None worth naming |
| A follow-up is just another batch | Held GST gets every rule above with no shortcut of its own | A second batch number to explain (1 becomes 101) |

## If something goes wrong

| What | What happens |
|---|---|
| The bank doesn't answer | The intent was saved first. The next run looks the payment up by its key before trying again |
| The AI makes something up | A named row or value that isn't in the records fails a check, and a person decides |
| Someone edits the database | The document no longer matches its fingerprint, or the audit log's chain breaks |
| One person tries to approve a large payment twice | Refused: the name comes from the signed-in account |
| The first payment is returned after GST was found safe | The GST payment is refused until a person looks |

## What a real company would still need

- `check-books` tried on a real GSTR-2B file. It reads the portal's JSON as public documentation describes it, and was tested on made-up files only ([own_books.md](own_books.md)).
- GSTR-2B and GSTR-3B status fetched automatically (through a licensed GST provider), TDS, held GST re-checked against a real later GSTR-2B, and invoice reading from PDFs.
- RazorpayX tried live. It is written and tested against a copy built from their docs only.
- Postgres instead of SQLite, company-wide sign-in with a second factor, and an outside security test.
- The audit log's last hash stored somewhere else. Today someone with full database access could rebuild the whole chain.
- A contract term with each supplier that allows holding GST. The law gives the buyer no such right.
