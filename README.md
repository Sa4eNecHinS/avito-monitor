# avito-monitor
Optimized search for avito leads

## Run

From the project directory, configure `config.yaml`, create `data/` if it
does not exist, and run:

```sh
mkdir -p data
uv run avito-monitor
```

The monitor stores listing history in `data/avito.db`. Stdout contains only
the result JSON; progress and errors go to stderr. You can also run it with
`uv run python -m avito_monitor.main`, or with `python src/avito_monitor/main.py`
when the dependencies are already installed.

## Pipeline

1. Search Avito through MCP and deduplicate results by listing ID.
2. Save listings and their versions to SQLite.
3. Fetch and store details according to the existing enrichment rules.
4. Apply the existing filters and export candidates that have not been
   evaluated for the exact combination of `id`, `listing_version`, and
   `detail_version`. Either version changing makes the listing eligible again
   if it still passes the filters.
5. Hermes can look up existing research, use it for several listings, and
   save its research and evaluations for future runs. The monitor itself does
   not call an LLM.

Example stdout from `uv run avito-monitor` (`[]` when there are no candidates):

```json
[
  {
    "id": "1",
    "listing_version": 3,
    "detail_version": 2,
    "title": "Cougar GLE 850W",
    "price": 7500,
    "is_reserved": false,
    "params": {"Мощность": "850 Вт"},
    "description": "Блок питания в комплекте",
    "url": "https://example.test/1"
  }
]
```

## Analysis CLI

Run the commands from the same directory as the monitor so they use the same
`data/avito.db`. Neither command reads `config.yaml` or connects to MCP.
Create `data/` before the first `analysis save` if it does not exist, even
when saving only research. `research get` returns `null` on a fresh checkout.

```sh
uv run avito-monitor research get cougar-gle-850w
uv run avito-monitor analysis save < analysis.json
```

`research get` returns the saved research object or JSON `null` if it is missing.
`analysis save` accepts one UTF-8 JSON object on stdin. Both arrays are
required, but either may be empty. Use the candidate's `id` as `listing_id`
and copy both version numbers from the export.

Example `analysis.json`:

```json
{
  "research": [
    {
      "product_key": "cougar-gle-850w",
      "summary": "Проверить характеристики и комплектацию конкретного экземпляра",
      "sources": [
        {"url": "https://example.test/review", "finding": "Пример заметки об обзоре"}
      ]
    }
  ],
  "evaluations": [
    {
      "listing_id": "1",
      "listing_version": 3,
      "detail_version": 2,
      "product_key": "cougar-gle-850w",
      "decision": "clarify",
      "reason": "Нужно уточнить комплектность",
      "questions": ["Все ли кабели в комплекте?"]
    }
  ]
}
```

`decision` must be `recommend`, `clarify`, or `reject`. Both version fields
must be positive integers. An evaluation can omit `product_key` (or set it
to `null`) when no research applies. Otherwise it must refer to saved research
or research in the same batch. To reuse research without updating it, leave
`research` empty and pass its `product_key` in the evaluations. Research can
optionally include `strengths`, `weaknesses`, and `known_issues`; evaluations
can include `risks` and `questions`.

Research is written first, then evaluations, in one transaction. Saving an
existing key updates that record. Invalid input exits with code 2; a database
error (including a nonexistent listing version, detail version, or product
key) exits with code 1 and rolls back the batch. Neither error produces result
JSON. On success stdout contains the numbers of records written or updated:

```json
{"research_saved": 1, "evaluations_saved": 1}
```

## Package layout

- `main.py` runs the monitor and exposes the analysis CLI.
- `config.py` loads and validates the YAML configuration.
- `listings/` holds the listing models and selection rules.
- `analysis/models.py` defines product research, sources, listing evaluations,
  and the validated input batch.
- `enrichment.py` decides when to refresh details and coordinates MCP requests
  and storage updates.
- `adapters/` holds the MCP client, SQLite storage, and the SQLite-backed
  candidate export. SQLite stores reusable research in `product_research` and
  version-specific results in `listing_evaluations`. Existing listing history
  is preserved when the new tables are initialized.

Run the integration tests with `uv run python -m unittest discover -s tests`.
They use a local MCP test server and temporary SQLite databases.
