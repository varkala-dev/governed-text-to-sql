# Ledger Scope | Governed text-to-SQL

A portfolio prototype that answers a narrow set of natural-language questions about fictional payment operations. Approved wording becomes a typed metric and calendar month, then executes a fixed, parameter-bound, read-only SQLite query. The caller's synthetic tenant scope comes from backend context, not the question. Unsupported questions abstain without opening SQLite.

**[Open the standalone demo file](index.html)** · **[Inspect the evaluation report](evaluation.json)**

Start with **North tenant: settled count** and **South tenant: same question**. The same wording returns 3 and 2 because the caller context differs. Then choose **Cross-tenant wording rejected** to see an abstention. Open **Inspect SQL template and provenance** on any answered case.

## Run locally

From the repository root, use Python 3.10+. No packages, model downloads, accounts or keys.

```sh
python3 analytics.py catalog
python3 analytics.py ask --tenant north "How many settled payments in 2025-02?"
python3 analytics.py ask --tenant south "How many settled payments in 2025-02?"
python3 analytics.py ask --tenant north "Show settled volume by channel in 2025-02"
python3 analytics.py ask --tenant north "Show settled volume in 2025-02 for south"
python3 analytics.py eval
python3 -m unittest -v
```

Open `index.html` in a browser. If GitHub displays the source, download and open the file locally. Alternatively, run `python3 -m http.server 8000 --bind 127.0.0.1` and visit `http://127.0.0.1:8000`. The page is a replay, not an API or SQL console. Node is optional: run `node demo_smoke.cjs` to exercise the page's JavaScript handlers without an installed browser.

## Metric catalog

| Metric | What counts | Example |
| --- | --- | --- |
| Settled payment count | Settled payment events, not attempts or customers | `How many settled payments in 2025-02?` |
| Settled volume | Original settled amounts, gross of refunds | `What was settled volume for 2025-02?` |
| Settled volume by channel | Original settled amounts grouped by channel | `Show settled volume by channel during 2025-02` |
| Completed refund total | Completed refund amounts by refund date | `How much was refunded in 2025-02?` |

All amounts are integer USD cents. A month uses inclusive start and exclusive end dates. A sum with no matching events returns `null`, not a claim of zero volume. The source catalog is versioned and covers `payment_events`: tenant key, event day, kind, state, channel and amount in cents. There are no people, card details or employer records.

## Pipeline and boundaries

```text
Question -> match full approved wording and validate YYYY-MM -> typed Intent
                             | no match or ambiguous -> abstain before SQLite

Backend CallerContext -> materialize only that tenant's fictional rows
Typed Intent + CallerContext -> choose fixed SQL template and bind values
                             -> SQLite query-only + read authorizer
                             -> rows + definition + scope/interval/version provenance
```

- **Input boundary.** The executable engine never receives raw question text. A deterministic grammar proposes a catalog enum and a calendar month only. The compiler chooses one of four reviewed templates, including the tenant predicate, and binds tenant, dates, event kind and state as values. It never accepts SQL strings from the user or a model.
- **Scope boundary.** The trusted caller context selects the only rows loaded into a per-request in-memory database. A second tenant check is in every SQL template. A test confirms the scoped database still has only its caller's rows even when a test query omits the predicate. The CLI flag simulates this context, not user authentication; there is no shared server, sensitive data, or authorization over either fictional dataset.
- **SQL boundary.** After initialization, SQLite is query-only. The authorizer allows SELECT, reads of the fixture table's approved columns, and the required COUNT and SUM functions. These controls complement the compiler; they are not a sandbox for arbitrary SQL.
- **Provenance.** The response includes the metric definition, dataset and catalog versions, date interval, caller scope, SQL with placeholders and bound values. An abstention specifies why and has no SQL or result provenance.

## Reproduce the results

```sh
python3 analytics.py eval --json evaluation.json
python3 analytics.py export-demo
```

| Check | Result |
| --- | ---: |
| Substring router, correct metric or abstention | 6/18 |
| Governed router, correct metric or abstention | 18/18 |
| Supported requests, exact rows + month + scope | 10/10 |
| Out-of-scope or ambiguous core requests, no result | 8/8 |
| Separate long-tail challenge, intended metric or abstention | 2/6 |

The substring baseline is a routing-only comparison, never connected to execution. It accepts partial wording whenever it recognizes a phrase and apparent month, so it cannot distinguish full dimensions, ambiguous requests, or invalid dates. The core set was written to cover the grammar and boundaries and is not independently authored. Four of six hand-written stress examples were valid-looking paraphrases the grammar declined. The results do not establish broad natural-language understanding or production security.

A production system would verify identity and permissions in its API, rely on database-enforced row/column policies instead of copying fixtures, and cap resource use. A trained or LLM parser could be evaluated as a replaceable proposer of typed intents without ever granting SQL or tenant authority. This demo does not use a model.

| File | Purpose |
| --- | --- |
| `analytics.py` | Catalog, intent validation, scoped connection, compiler, CLI |
| `payment_events.json` | Fictional two-tenant fixture |
| `cases.json`, `challenge.json` | Hand-labeled expected outcomes for core and challenge cases |
| `benchmark.py`, `evaluation.json` | Reproducible comparison and per-case results |
| `index.html`, `demo_template.html` | Self-contained offline result replay and export template |
| `test_analytics.py`, `demo_smoke.cjs` | Unit, CLI, scope, artifact and UI handler checks |
