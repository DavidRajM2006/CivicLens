# CSV import

311 exports differ in column names, categories, dates and status values. The importer therefore never guesses: every file needs a mapping, and a missing column stops the import before anything is saved.

```
python -m scripts.import_csv FILE.csv --mapping MAPPING.json --dry-run
python -m scripts.import_csv FILE.csv --mapping MAPPING.json --match
```

`--dry-run` checks every row and saves nothing. `--limit N` reads only the first N rows. `--match` looks for possible duplicates afterwards.

## Template

`data/import_template.csv` has these columns, and `data/mappings/sample.json` maps them:

| Column | Required | Notes |
|---|---|---|
| `external_id` | yes | Unique within the source. Repeats are skipped, so a file can be imported again safely. |
| `description` | yes | The original text. Remove personal details before importing. |
| `category` | yes | The source's own value, translated by `category_map`. |
| `occurred_at` | yes | Read using `date_format`. |
| `latitude`, `longitude` | no | Decimal degrees. `0, 0` is treated as unknown. |
| `area` | no | Up to 100 characters. |
| `landmark` | no | Street or landmark, up to 200 characters. |
| `status` | no | Translated by `status_map`. |

## Mapping file

| Field | Meaning |
|---|---|
| `source`, `licence` | Required, and stored with the import. State what permits your use. |
| `source_url`, `attribution` | Optional, and stored with the import. |
| `synthetic` | `true` marks every row as DEMO. Never set `false` for made-up data. |
| `columns` | Which CSV column feeds each field. `description` and `location_text` accept a list of columns to join. |
| `category_map` | Source category to CivicLens slug, such as `pothole`. |
| `unmapped_category` | `skip`, or a slug to use for every other category. |
| `status_map` | Source status to `new`, `under_review`, `in_progress` or `resolved`. An unlisted value skips the row. |
| `date_format` | `iso`, or a Python `strptime` pattern such as `%d/%m/%Y %H:%M`. |
| `timezone` | Used for times without an offset, for example `Asia/Kolkata`. |

Skipped rows are counted by reason and printed. The import date, file name, mapping and row counts are kept in `import_batches`, and the source and licence appear on each imported report.

## Included mappings

- `sample.json`: the synthetic `data/sample_reports.csv`. Two of its eight rows are wrong on purpose, to show skipped rows.
- `chicago_311.json`: City of Chicago 311 Service Requests.
- `nyc_311.json`: NYC 311 Service Requests from 2020 to Present.

The Chicago and NYC column names were checked against the live datasets on 21 December 2026. Their category and status lists are partial, so start with a dry run. Neither dataset has a citizen's free-text description; the mappings use the request type instead, so text matching has little to work with. Check each portal's current terms before reusing its data.
