# CSV Sales Data Cleanup — v4.1.1

[Read in Español](README_ES.md)

A conservative Python utility for cleaning sales CSV files. It preserves all rows and extra columns, flags values that need human review, and never deletes records automatically.

## Related portfolio project

**[Sales Report Automation v1.2.1](https://github.com/juanjoserodriguezjara0-star/Sales-Report-Automation)** — a Python CLI that validates sales CSV files and generates CSV summaries and an HTML report. Its automated test suite also passes in GitHub Actions.

## What's new in v4.1.1

- **Safer rollback:** if publishing an output fails and restoration also fails, the `.bak` recovery file is retained. The publication error and rollback errors are reported separately, with the exact manual-recovery path.
- **Output-path validation:** rejects directory destinations, identical output paths, and overwrite attempts without explicit permission.
- **Optional raw-value preservation:** `--preserve-originals` adds `cliente_original`, `email_original`, `telefono_original`, and `producto_original` columns.
- **Conservative text normalization:** names and products only have whitespace trimmed/collapsed. Product and brand casing is not changed.
- **Phone extensions (v4.1):** markers are detected with hyphens and trailing residual text (for example, `300-123-ext-10`); extension digits are excluded from the main number and residual text is flagged.
- **Amounts:** supports integers, explicit decimals, thousands grouping, and selected currency codes/symbols. Currency codes attached directly to digits are flagged.
- **Dates:** ISO timestamps are supported, and two-digit years are flagged rather than guessed.
- **Date metrics:** pending, ambiguous, invalid, unsupported, and two-digit-year dates are counted separately. The combined pending/ambiguous metric now matches its name.
- **48 automated tests**, including edge-case phone extensions and failure to remove a newly published output during rollback.

## Requirements

- Python 3.10+
- Python standard library only; no external packages required.

## Run

```powershell
python limpiar_ventas.py ventas_sucias.csv
python limpiar_ventas.py ventas_sucias.csv --delimiter ';'
python limpiar_ventas.py ventas_sucias.csv --encoding cp1252
python limpiar_ventas.py ventas_sucias.csv --preserve-originals
```

Existing outputs require explicit authorization:

```powershell
python limpiar_ventas.py ventas_sucias.csv --overwrite
```

Custom output paths:

```powershell
python limpiar_ventas.py ventas_sucias.csv --output out/clean.csv --summary out/summary.csv
```

Default outputs are `<input>_limpio.csv` and `<input>_resumen.csv`, next to the source file.

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Cleaning policies

For phone values, a marker such as `ext` without extension digits is flagged as residual text, not as a complete detected extension.

- Names and products have whitespace normalized only; capitalization and brand casing are preserved.
- Emails are lowercased for normalization. Email validation is basic syntax only and does not verify domain or mailbox existence.
- Phone output contains digits from the main number. Common extension markers (`ext`, `extension`, `anexo`, `int`, `x`, `#`) are detected in spaced, attached, and hyphenated forms, including `300123x99` and `300-123-ext-10`. Extension digits are excluded; residual text before or after the extension is flagged.
- Thousands grouping: `1.000` means `1000`, `0.000` means `0`, `USD 1,250` means `1250`, and `COP 45,000` means `45000`.
- One- or two-digit decimal endings are accepted (`1.25`, `1,25`). Mixed grouping/decimal formats such as `1,234.56` and `1.234,56` are accepted.
- Currency codes `COP`, `USD`, `INR`, `EUR`, and `GBP` must be separated from the amount by whitespace. `COP1000USD` is flagged. `$`, `€`, and `£` are allowed at the amount boundaries.
- Negative amounts, including accounting parentheses, are flagged and not converted to positive values. Explicit plus signs are not accepted. Ambiguous amounts are left blank for review. Fixed-point output preserves all significant digits in long values.
- Dates support ISO date values, four-digit numeric dates, and ISO timestamps. Timestamp timezone offsets are not converted; the written date is retained. Two-digit years are rejected for review.
- Possible duplicates require non-empty email, date, product, and amount. Product casing is ignored for this comparison only. If any key field is missing, the row is not grouped. Duplicate groups are candidates, not proof.
- Required columns: `id_venta`, `cliente`, `email`, `telefono`, `fecha`, `monto`, and `producto`. Extra columns are preserved verbatim.
- UTF-8 BOM, CP1252, and Latin-1 encodings are supported. A one-character delimiter can be supplied. Empty files are rejected; header-only files are valid and produce zero rows.

## Safety and scope

Use copies of source files and inspect the summary before relying on outputs. If rollback restoration fails, the `.bak` file is retained and its location is printed for manual recovery. Publishing two files to separate paths is not a filesystem-atomic transaction against hardware or power failures; maintain external backups for valuable data.

CSV only. **XLSX is not supported in v4.** Sample data is fictional; do not publish real customer data without permission and appropriate anonymization.
