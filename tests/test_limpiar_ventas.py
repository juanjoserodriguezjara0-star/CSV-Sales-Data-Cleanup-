import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from limpiar_ventas import (
    OutputTransactionError,
    clean_rows,
    load_rows,
    main,
    output_columns,
    parse_amount,
    parse_date,
    parse_phone,
    validate_output_paths,
    write_outputs_transactional,
)


class CleaningTests(unittest.TestCase):
    def setUp(self):
        self.sample = [
            {"id_venta": "101", "cliente": " juan perez ", "email": "JUAN@EXAMPLE.COM", "telefono": "300-123", "fecha": "2026/11/01", "monto": "$45.000", "producto": "teclado"},
            {"id_venta": "102", "cliente": "Juan Pérez", "email": "juan@example.com", "telefono": "300 123", "fecha": "2026/11/01", "monto": "45000", "producto": "Teclado"},
            {"id_venta": "103", "cliente": "Ana Torres", "email": "", "telefono": "315444", "fecha": "2026-11-04", "monto": "80000", "producto": "Audifonos"},
            {"id_venta": "104", "cliente": "Carlos Ruiz", "email": "carlos@example.com", "telefono": "311111", "fecha": "2026-11-03", "monto": "(45000)", "producto": "Mouse"},
        ]

    def test_normalizes_without_changing_name_or_product_case(self):
        cleaned, _ = clean_rows(self.sample)
        self.assertEqual(cleaned[0]["cliente"], "juan perez")
        self.assertEqual(cleaned[0]["email"], "juan@example.com")
        self.assertEqual(cleaned[0]["telefono"], "300123")
        self.assertEqual(cleaned[0]["fecha"], "2026-11-01")
        self.assertEqual(cleaned[0]["monto"], "45000")
        self.assertEqual(cleaned[0]["producto"], "teclado")

    def test_possible_duplicates_are_flagged_not_deleted(self):
        cleaned, summary = clean_rows(self.sample)
        self.assertEqual(len(cleaned), len(self.sample))
        self.assertEqual(summary["filas_eliminadas_automaticamente"], 0)
        self.assertIn("REVISAR_POSIBLE_DUPLICADO", cleaned[0]["estado_revision"])
        self.assertIn("REVISAR_POSIBLE_DUPLICADO", cleaned[1]["estado_revision"])

    def test_duplicate_detection_skips_rows_with_missing_key_fields(self):
        rows = [
            {"email": "a@example.com", "fecha": "2026-01-01", "producto": "A", "monto": "10", "estado_revision": "OK"},
            {"email": "", "fecha": "2026-01-01", "producto": "A", "monto": "10", "estado_revision": "EMAIL_FALTANTE"},
        ]
        from limpiar_ventas import mark_possible_duplicates
        self.assertEqual(mark_possible_duplicates(rows), 0)
        self.assertNotIn("REVISAR_POSIBLE_DUPLICADO", rows[1]["estado_revision"])

    def test_multiple_warnings_are_preserved(self):
        cleaned, _ = clean_rows([dict(self.sample[0], telefono="", email="not-an-email")])
        status = cleaned[0]["estado_revision"].split("|")
        self.assertIn("EMAIL_FORMATO_INVALIDO", status)
        self.assertIn("TELEFONO_FALTANTE", status)

    def test_invalid_email_is_flagged_syntactically(self):
        cleaned, summary = clean_rows([dict(self.sample[0], email="not-an-email")])
        self.assertIn("EMAIL_FORMATO_INVALIDO", cleaned[0]["estado_revision"])
        self.assertEqual(summary["filas_con_email_formato_invalido"], 1)

    def test_valid_email_is_not_claimed_to_be_deliverable(self):
        cleaned, _ = clean_rows([dict(self.sample[0], email="person@example.com")])
        self.assertNotIn("EMAIL_FORMATO_INVALIDO", cleaned[0]["estado_revision"])

    def test_original_values_can_be_preserved_optionally(self):
        raw = dict(self.sample[0], cliente="  iPhone   USER ", email=" USER@Example.COM ", telefono="+1 212 555 0100 ext 99", producto="iPhone Pro")
        cleaned, _ = clean_rows([raw], preserve_originals=True)
        row = cleaned[0]
        self.assertEqual(row["cliente"], "iPhone USER")
        self.assertEqual(row["email"], "user@example.com")
        self.assertEqual(row["producto"], "iPhone Pro")
        self.assertEqual(row["cliente_original"], raw["cliente"])
        self.assertEqual(row["email_original"], raw["email"])
        self.assertEqual(row["telefono_original"], raw["telefono"])
        self.assertEqual(row["producto_original"], raw["producto"])
        self.assertEqual(output_columns([], preserve_originals=True)[-5:], [
            "cliente_original", "email_original", "telefono_original", "producto_original", "estado_revision"
        ])

    def test_phone_extension_is_not_concatenated_and_is_flagged(self):
        number, issues = parse_phone("+1 (212) 555-0100 ext 99")
        self.assertEqual(number, "12125550100")
        self.assertIn("TELEFONO_EXTENSION_DETECTADA", issues)
        attached_number, attached_issues = parse_phone("300123x99")
        self.assertEqual(attached_number, "300123")
        self.assertIn("TELEFONO_EXTENSION_DETECTADA", attached_issues)
        cleaned, _ = clean_rows([dict(self.sample[0], telefono="+1 (212) 555-0100 ext 99")])
        self.assertEqual(cleaned[0]["telefono"], "12125550100")
        self.assertIn("TELEFONO_EXTENSION_DETECTADA", cleaned[0]["estado_revision"])

    def test_phone_residual_text_is_flagged(self):
        number, issues = parse_phone("300123 ABC")
        self.assertEqual(number, "300123")
        self.assertIn("TELEFONO_TEXTO_ADICIONAL", issues)

    def test_incomplete_extension_marker_without_digits_is_residual_text(self):
        number, issues = parse_phone("300123 ext")
        self.assertEqual(number, "300123")
        self.assertIn("TELEFONO_TEXTO_ADICIONAL", issues)
        self.assertNotIn("TELEFONO_EXTENSION_DETECTADA", issues)

    def test_phone_extensions_with_hyphens_or_trailing_text_are_not_concatenated(self):
        cases = [
            ("300-123-ext-10", "300123", True, False),
            ("300123 ext. 10 ABC", "300123", True, True),
            ("300123 ext 10 (operadora)", "300123", True, True),
            ("300123 ABC ext 10", "300123", True, True),
        ]
        for raw, expected_number, extension_flag, residual_flag in cases:
            with self.subTest(raw=raw):
                number, issues = parse_phone(raw)
                self.assertEqual(number, expected_number)
                self.assertEqual("TELEFONO_EXTENSION_DETECTADA" in issues, extension_flag)
                self.assertEqual("TELEFONO_TEXTO_ADICIONAL" in issues, residual_flag)

    def test_amount_thousands_and_currency_formats_are_supported(self):
        cases = [
            ("45000", "45000"), ("$45.000", "45000"), ("45,000", "45000"),
            ("1.250.000", "1250000"), ("COP 1,250,000", "1250000"),
            ("USD 1,250", "1250"), ("COP 45,000", "45000"),
            ("1.000", "1000"), ("0.000", "0"), ("0", "0"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(parse_amount(raw), (expected, None))

    def test_amount_decimal_formats_are_supported(self):
        for raw, expected in [("1.25", "1.25"), ("1,25", "1.25"), ("1,250.50", "1250.5"), ("1.234,56", "1234.56")]:
            with self.subTest(raw=raw):
                self.assertEqual(parse_amount(raw), (expected, None))

    def test_large_decimal_amount_preserves_all_significant_digits(self):
        raw = "123456789012345678901234567890123456.01"
        self.assertEqual(parse_amount(raw), (raw, None))

    def test_currency_codes_without_separators_are_rejected(self):
        for raw in ("COP1000USD", "USD1250", "1250COP"):
            with self.subTest(raw=raw):
                normalized, issue = parse_amount(raw)
                self.assertEqual(normalized, "")
                self.assertEqual(issue, "MONTO_CODIGO_MONEDA_SIN_SEPARADOR")

    def test_parenthesized_negative_is_flagged(self):
        self.assertEqual(parse_amount("(45000)"), ("", "MONTO_NEGATIVO_NO_ADMITIDO"))

    def test_signed_negative_is_flagged(self):
        self.assertEqual(parse_amount("-45000"), ("", "MONTO_NEGATIVO_NO_ADMITIDO"))

    def test_positive_sign_is_not_silently_removed(self):
        self.assertEqual(parse_amount("+45000"), ("", "MONTO_SIGNO_NO_ADMITIDO"))

    def test_ambiguous_decimal_or_mixed_separator_is_flagged(self):
        for raw in ("45.000,123", "1,25,000", "12.345.67"):
            with self.subTest(raw=raw):
                normalized, issue = parse_amount(raw)
                self.assertEqual(normalized, "")
                self.assertIsNotNone(issue)

    def test_ambiguous_date_is_not_guessed(self):
        self.assertEqual(parse_date("01/02/2026"), ("", "FECHA_AMBIGUA"))

    def test_unambiguous_day_first_date_is_parsed(self):
        self.assertEqual(parse_date("14/02/2026"), ("2026-02-14", None))

    def test_iso_date_is_parsed(self):
        self.assertEqual(parse_date("2026-02-14"), ("2026-02-14", None))

    def test_iso_timestamp_with_time_and_timezone_is_parsed_to_date(self):
        self.assertEqual(parse_date("2026-02-14T15:30:00Z"), ("2026-02-14", None))
        self.assertEqual(parse_date("2026-02-14 15:30:00-05:00"), ("2026-02-14", None))

    def test_two_digit_year_is_rejected_explicitly(self):
        self.assertEqual(parse_date("14/02/26"), ("", "FECHA_ANIO_DOS_DIGITOS_NO_ADMITIDO"))
        self.assertEqual(parse_date("14-02-26"), ("", "FECHA_ANIO_DOS_DIGITOS_NO_ADMITIDO"))

    def test_invalid_date_is_flagged(self):
        self.assertEqual(parse_date("31/02/2026"), ("", "FECHA_INVALIDA"))

    def test_date_summary_metric_matches_its_name(self):
        rows = [
            dict(self.sample[0], fecha=""),
            dict(self.sample[0], id_venta="2", fecha="01/02/2026"),
            dict(self.sample[0], id_venta="3", fecha="31/02/2026"),
            dict(self.sample[0], id_venta="4", fecha="fecha rara"),
        ]
        _, summary = clean_rows(rows)
        self.assertEqual(summary["filas_con_fecha_pendiente"], 1)
        self.assertEqual(summary["filas_con_fecha_ambigua"], 1)
        self.assertEqual(summary["filas_con_fecha_invalida"], 1)
        self.assertEqual(summary["filas_con_fecha_formato_no_admitido"], 1)
        self.assertEqual(summary["filas_con_fecha_pendiente_o_ambigua"], 2)

    def test_extra_columns_are_preserved(self):
        source = [dict(self.sample[0], observaciones="No llamar", region="Tolima")]
        cleaned, _ = clean_rows(source, extra_columns=["observaciones", "region"])
        self.assertEqual(cleaned[0]["observaciones"], "No llamar")
        self.assertEqual(cleaned[0]["region"], "Tolima")
        self.assertEqual(output_columns(["observaciones", "region"])[-3:], ["observaciones", "region", "estado_revision"])

    def test_duplicate_headers_are_rejected_case_and_space_insensitive(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "duplicate_headers.csv"
            path.write_text("id_venta,cliente,email, EMAIL ,telefono,fecha,monto,producto\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Encabezado duplicado"):
                load_rows(path)

    def test_blank_or_whitespace_header_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "blank_header.csv"
            path.write_text("id_venta,cliente,email,telefono,fecha,monto,producto,   \n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "encabezados vacíos"):
                load_rows(path)


    def test_required_headers_with_surrounding_spaces_are_normalized(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "padded_headers.csv"
            path.write_text(
                " id_venta , cliente , email , telefono , fecha , monto , producto \n"
                "1,Ana,ana@example.com,300123,2026-01-01,100,Teclado\n", encoding="utf-8")
            rows, extras = load_rows(path)
            self.assertEqual(rows[0]["cliente"], "Ana")
            self.assertEqual(extras, [])

    def test_missing_required_headers_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing.csv"
            path.write_text("id_venta,cliente\n1,Ana\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Faltan columnas"):
                load_rows(path)

    def test_extra_fields_in_row_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "extra_values.csv"
            path.write_text(
                "id_venta,cliente,email,telefono,fecha,monto,producto\n"
                "1,Ana,ana@example.com,300123,2026-01-01,100,Teclado,EXTRA\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "más valores"):
                load_rows(path)

    def test_short_rows_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "short.csv"
            path.write_text(
                "id_venta,cliente,email,telefono,fecha,monto,producto\n1,Ana,ana@example.com\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "menos valores"):
                load_rows(path)

    def test_empty_csv_is_rejected_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty.csv"
            path.write_text("", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "vacío"):
                load_rows(path)

    def test_header_only_csv_is_valid_and_produces_zero_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "headers.csv"
            path.write_text("id_venta,cliente,email,telefono,fecha,monto,producto\n", encoding="utf-8")
            rows, extras = load_rows(path)
            cleaned, summary = clean_rows(rows, extra_columns=extras)
            self.assertEqual(cleaned, [])
            self.assertEqual(summary["filas_iniciales"], 0)
            self.assertEqual(summary["filas_exportadas"], 0)

    def test_semicolon_delimiter_is_supported_explicitly(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "semicolon.csv"
            path.write_text(
                "id_venta;cliente;email;telefono;fecha;monto;producto\n"
                "1;Ana;ana@example.com;300123;2026-01-01;45000;Teclado\n", encoding="utf-8")
            rows, extras = load_rows(path, delimiter=";")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["cliente"], "Ana")
            self.assertEqual(extras, [])

    def test_cp1252_encoding_is_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "windows.csv"
            path.write_bytes(
                "id_venta,cliente,email,telefono,fecha,monto,producto\n"
                "1,José,josé@example.com,300123,2026-01-01,45000,Café\n".encode("cp1252"))
            rows, _ = load_rows(path, encoding="cp1252")
            self.assertEqual(rows[0]["cliente"], "José")

    def test_utf8_bom_is_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bom.csv"
            path.write_text(
                "id_venta,cliente,email,telefono,fecha,monto,producto\n"
                "1,Ana,ana@example.com,300123,2026-01-01,45000,Teclado\n", encoding="utf-8-sig")
            rows, _ = load_rows(path)
            self.assertEqual(rows[0]["id_venta"], "1")

    def test_output_directory_is_rejected_before_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            output_dir = folder / "is_a_directory"
            output_dir.mkdir()
            with self.assertRaisesRegex(IsADirectoryError, "directorio"):
                validate_output_paths(output_dir, folder / "summary.csv")

    def test_cli_does_not_overwrite_without_permission(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "ventas.csv"
            source.write_text(
                "id_venta,cliente,email,telefono,fecha,monto,producto\n"
                "1,Ana,ana@example.com,300123,2026-11-01,45000,Teclado\n", encoding="utf-8")
            output = folder / "ventas_limpio.csv"
            output.write_text("keep-me", encoding="utf-8")
            self.assertEqual(main([str(source)]), 1)
            self.assertEqual(output.read_text(encoding="utf-8"), "keep-me")

    def test_cli_writes_custom_paths_and_preserves_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "ventas.csv"
            original = (
                "id_venta,cliente,email,telefono,fecha,monto,producto,nota\n"
                "1,Ana,ana@example.com,300123,2026-11-01,45000,Teclado,Original\n")
            source.write_text(original, encoding="utf-8")
            output = folder / "out" / "clean.csv"
            summary = folder / "out" / "summary.csv"
            self.assertEqual(main([str(source), "--output", str(output), "--summary", str(summary)]), 0)
            self.assertEqual(source.read_text(encoding="utf-8"), original)
            with output.open(encoding="utf-8-sig", newline="") as file:
                result = next(csv.DictReader(file))
            self.assertEqual(result["nota"], "Original")
            self.assertTrue(summary.is_file())

    def test_cli_original_preservation_flag_writes_raw_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "ventas.csv"
            source.write_text(
                "id_venta,cliente,email,telefono,fecha,monto,producto\n"
                "1,  iPhone USER  ,USER@EXAMPLE.COM,300-111,2026-11-01,100,iPhone Pro\n", encoding="utf-8")
            output = folder / "clean.csv"
            summary = folder / "summary.csv"
            self.assertEqual(main([str(source), "--output", str(output), "--summary", str(summary), "--preserve-originals"]), 0)
            with output.open(encoding="utf-8-sig", newline="") as file:
                row = next(csv.DictReader(file))
            self.assertEqual(row["cliente"], "iPhone USER")
            self.assertEqual(row["cliente_original"], "  iPhone USER  ")
            self.assertEqual(row["email_original"], "USER@EXAMPLE.COM")

    def test_cli_overwrite_requires_explicit_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "ventas.csv"
            source.write_text(
                "id_venta,cliente,email,telefono,fecha,monto,producto\n"
                "1,Ana,ana@example.com,300123,2026-11-01,45000,Teclado\n", encoding="utf-8")
            output = folder / "ventas_limpio.csv"
            summary = folder / "ventas_resumen.csv"
            output.write_text("old-output", encoding="utf-8")
            summary.write_text("old-summary", encoding="utf-8")
            self.assertEqual(main([str(source), "--overwrite"]), 0)
            self.assertNotEqual(output.read_text(encoding="utf-8"), "old-output")
            self.assertNotEqual(summary.read_text(encoding="utf-8"), "old-summary")
            self.assertEqual(list(folder.glob("*.bak")), [])

    def test_transactional_write_restores_previous_outputs_if_second_replace_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            output = folder / "clean.csv"
            summary_path = folder / "summary.csv"
            output.write_text("old-clean", encoding="utf-8")
            summary_path.write_text("old-summary", encoding="utf-8")
            cleaned, metrics = clean_rows([self.sample[0]])
            real_replace = os.replace
            calls = {"count": 0}

            def fail_second_replace(src, dst):
                calls["count"] += 1
                if calls["count"] == 2:
                    raise OSError("simulated summary replace failure")
                return real_replace(src, dst)

            with patch("os.replace", side_effect=fail_second_replace):
                with self.assertRaises(OutputTransactionError) as captured:
                    write_outputs_transactional(
                        output, cleaned, summary_path, metrics,
                        output_columns([]), overwrite=True,
                    )
            self.assertIn("simulated summary replace failure", str(captured.exception))
            self.assertEqual(output.read_text(encoding="utf-8"), "old-clean")
            self.assertEqual(summary_path.read_text(encoding="utf-8"), "old-summary")
            self.assertEqual(captured.exception.recovery_paths, ())
            self.assertEqual(list(folder.glob(".*.bak")), [])

    def test_failed_rollback_preserves_backup_and_reports_both_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            output = folder / "clean.csv"
            summary_path = folder / "summary.csv"
            output.write_text("old-clean", encoding="utf-8")
            summary_path.write_text("old-summary", encoding="utf-8")
            cleaned, metrics = clean_rows([self.sample[0]])
            real_replace = os.replace
            calls = {"count": 0}

            def fail_commit_and_restore(src, dst):
                calls["count"] += 1
                if calls["count"] == 2:
                    raise OSError("PRIMARY: summary publish failed")
                if calls["count"] == 3:
                    raise OSError("ROLLBACK: backup restore failed")
                return real_replace(src, dst)

            with patch("os.replace", side_effect=fail_commit_and_restore):
                with self.assertRaises(OutputTransactionError) as captured:
                    write_outputs_transactional(
                        output, cleaned, summary_path, metrics,
                        output_columns([]), overwrite=True,
                    )

            error = captured.exception
            self.assertIn("PRIMARY: summary publish failed", str(error))
            self.assertTrue(any("ROLLBACK: backup restore failed" in item for item in error.rollback_errors))
            self.assertEqual(len(error.recovery_paths), 1)
            backup = Path(error.recovery_paths[0])
            self.assertTrue(backup.is_file(), "El respaldo debe sobrevivir al fallo del rollback")
            self.assertEqual(backup.read_text(encoding="utf-8"), "old-clean")
            self.assertNotEqual(output.read_text(encoding="utf-8-sig"), "old-clean")
            self.assertEqual(summary_path.read_text(encoding="utf-8"), "old-summary")

    def test_transaction_removes_newly_created_first_output_on_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            output = folder / "new-clean.csv"
            summary_path = folder / "summary.csv"
            summary_path.write_text("old-summary", encoding="utf-8")
            cleaned, metrics = clean_rows([self.sample[0]])
            real_replace = os.replace
            calls = {"count": 0}

            def fail_summary_replace(src, dst):
                calls["count"] += 1
                if calls["count"] == 2:
                    raise OSError("summary publication failed")
                return real_replace(src, dst)

            with patch("os.replace", side_effect=fail_summary_replace):
                with self.assertRaises(OutputTransactionError):
                    write_outputs_transactional(
                        output, cleaned, summary_path, metrics,
                        output_columns([]), overwrite=True,
                    )
            self.assertFalse(output.exists())
            self.assertEqual(summary_path.read_text(encoding="utf-8"), "old-summary")

    def test_rollback_reports_new_output_when_unlink_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            output = folder / "new-clean.csv"
            summary_path = folder / "summary.csv"
            summary_path.write_text("old-summary", encoding="utf-8")
            cleaned, metrics = clean_rows([self.sample[0]])
            real_replace = os.replace
            real_unlink = Path.unlink
            calls = {"count": 0}

            def fail_summary_replace(src, dst):
                calls["count"] += 1
                if calls["count"] == 2:
                    raise OSError("summary publication failed")
                return real_replace(src, dst)

            def fail_output_unlink(path, missing_ok=False):
                if path == output:
                    raise PermissionError("new output is locked")
                return real_unlink(path, missing_ok=missing_ok)

            with patch("os.replace", side_effect=fail_summary_replace):
                with patch.object(Path, "unlink", fail_output_unlink):
                    with self.assertRaises(OutputTransactionError) as captured:
                        write_outputs_transactional(
                            output, cleaned, summary_path, metrics,
                            output_columns([]), overwrite=True,
                        )

            error = captured.exception
            self.assertIn("summary publication failed", str(error))
            self.assertTrue(any("new output is locked" in item for item in error.rollback_errors))
            self.assertIn(str(output), error.recovery_paths)
            self.assertTrue(output.is_file())
            self.assertEqual(summary_path.read_text(encoding="utf-8"), "old-summary")

    def test_reserved_output_header_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reserved.csv"
            path.write_text(
                "id_venta,cliente,email,telefono,fecha,monto,producto,estado_revision\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "reservada"):
                load_rows(path)


if __name__ == "__main__":
    unittest.main()
