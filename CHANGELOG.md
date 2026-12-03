# Changelog

## v4.1.1

- Actualizada la identificación de versión en el módulo y en la documentación.
- Definido explícitamente el comportamiento de marcadores de extensión sin dígitos: se conservan los dígitos del teléfono principal y se registra `TELEFONO_TEXTO_ADICIONAL`, sin afirmar que se detectó una extensión completa.
- Añadida una prueba de regresión para `300123 ext`.
- Se mantiene la heurística conservadora de duplicados (correo, fecha, producto e importe deben estar presentes); esta limitación está documentada y no elimina filas.

# Changelog

## v4.1 — 2026-12-03

- Fixes phone-extension detection for hyphenated markers and markers followed by residual text; extension digits are no longer concatenated into the main phone number in these cases.
- Flags residual text both before and after a detected extension.
- Adds regression tests for `300-123-ext-10`, `300123 ext. 10 ABC`, `300123 ext 10 (operadora)`, and text before an extension.
- Adds a rollback test where deletion of a newly published output fails; the remaining path and rollback error must be reported.
- Avoids Decimal.normalize() context rounding and preserves all significant digits in long monetary values.
- Adds regression coverage for a high-precision large amount.
- Expands the automated suite from 44 to 47 tests.

## v4 — 2026-12-03

- Fixes the rollback cleanup defect: a backup that could not be restored is retained and its path is reported.
- Adds `OutputTransactionError` with separate publication and rollback details.
- Cleans unused backups only when their target was not published; cleans successful-transaction backups only after both outputs were committed.
- Adds explicit validation for output directories and non-regular output paths.
- Adds optional raw columns through `--preserve-originals`.
- Stops title-casing names and products; whitespace is normalized without changing brand/product casing.
- Detects common phone extension markers and residual text; extension digits are not appended to the main number.
- Improves amount parsing for clear decimals and mixed thousands/decimal separators; currency codes require whitespace boundaries.
- Supports ISO timestamps and explicitly rejects two-digit years.
- Splits date-quality metrics and corrects the meaning of `filas_con_fecha_pendiente_o_ambigua`.
- Documents the duplicate heuristic, its missing-field behavior, and basic-only email validation.
- Expands the suite from 26 to 44 automated tests.
- Keeps CSV-only scope; XLSX support is not included.

## v3 (preserved in the original project)

- Rejects duplicate, blank, and reserved headers.
- Preserves unexpected/additional columns.
- Flags accounting negatives and ambiguous dates.
- Adds basic email syntax warnings.
- Supports explicit delimiter and selected encodings.
- Stages output files and attempts rollback if the second output commit fails.

## v2 (preserved)

- Conservative CSV cleaning, possible duplicate marking, and overwrite protection.
- Nine original tests.
