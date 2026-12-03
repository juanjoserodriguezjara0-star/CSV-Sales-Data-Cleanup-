"""Limpieza conservadora de CSV de ventas (v4.1.1).

No elimina filas automáticamente. Conserva columnas adicionales, permite
preservar los valores originales y mantiene respaldos cuando falla el rollback.

Uso:
    python limpiar_ventas.py ventas_sucias.csv
    python limpiar_ventas.py ventas_sucias.csv --delimiter ';'
    python limpiar_ventas.py ventas_sucias.csv --preserve-originals
    python limpiar_ventas.py ventas_sucias.csv --overwrite
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import shutil
import sys
import tempfile
import warnings
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable

REQUIRED_COLUMNS = (
    "id_venta", "cliente", "email", "telefono", "fecha", "monto", "producto"
)
STATUS_COLUMN = "estado_revision"
ORIGINAL_COLUMNS = {
    "cliente": "cliente_original",
    "email": "email_original",
    "telefono": "telefono_original",
    "producto": "producto_original",
}
RESERVED_COLUMNS = {STATUS_COLUMN, *ORIGINAL_COLUMNS.values()}
SUPPORTED_ENCODINGS = ("utf-8-sig", "cp1252", "latin-1")
CURRENCY_CODES = ("COP", "USD", "INR", "EUR", "GBP")
CURRENCY_SYMBOLS = "$€£"


class OutputTransactionError(RuntimeError):
    """Error de publicación con detalle separado del rollback y recuperación."""

    def __init__(
        self,
        original_error: Exception,
        rollback_errors: list[str],
        recovery_paths: list[Path],
    ) -> None:
        self.original_error = original_error
        self.rollback_errors = tuple(rollback_errors)
        self.recovery_paths = tuple(str(path) for path in recovery_paths)
        message = f"Falló la publicación de las salidas: {original_error}"
        if rollback_errors:
            message += " | Errores durante rollback: " + " ; ".join(rollback_errors)
        if recovery_paths:
            message += " | Archivos conservados para recuperación manual: " + ", ".join(
                str(path) for path in recovery_paths
            )
        super().__init__(message)


def clean_text(value: str | None) -> str:
    return " ".join((value or "").strip().split())


def clean_name(value: str | None) -> str:
    """Recorta y compacta espacios sin cambiar el uso de mayúsculas/minúsculas."""
    return clean_text(value)


def clean_email(value: str | None) -> str:
    return clean_text(value).lower()


def is_valid_email_syntax(value: str) -> bool:
    """Validación sintáctica básica; no verifica que el buzón exista."""
    if not value or len(value) > 254:
        return False
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value))


def parse_phone(value: str | None) -> tuple[str, list[str]]:
    """Devuelve el teléfono principal y advertencias por extensiones/texto.

    Los dígitos de una extensión nunca se concatenan al número principal.
    """
    raw = clean_text(value)
    if not raw:
        return "", []

    issues: list[str] = []
    # Busca el marcador en cualquier posición, no solo al final. Esto permite
    # separar extensiones aunque haya texto residual después o guiones alrededor.
    extension_pattern = re.compile(
        r"(?i)(?:(?<![A-Za-z])(?:ext(?:ension)?|anexo|int)\.?|(?<![A-Za-z])x|#)"
        r"\s*[-:#]?\s*(\d+)"
    )
    match = extension_pattern.search(raw)
    main_part = raw
    trailing_part = ""
    if match:
        main_part = raw[:match.start()].strip(" -:#")
        trailing_part = raw[match.end():]
        issues.append("TELEFONO_EXTENSION_DETECTADA")

    # Signos de presentación habituales; letras u otros caracteres se marcan.
    # Se revisan tanto el prefijo como el texto posterior a la extensión.
    residual = re.sub(r"[\d\s+()./-]", "", main_part + trailing_part)
    if residual:
        issues.append("TELEFONO_TEXTO_ADICIONAL")

    digits = re.sub(r"\D", "", main_part)
    return digits, issues


def clean_phone(value: str | None) -> str:
    """Compatibilidad: devuelve solo los dígitos del número principal."""
    return parse_phone(value)[0]


def clean_product(value: str | None) -> str:
    """Normaliza espacios, pero preserva el casing de marcas y productos."""
    return clean_text(value)


def parse_date(value: str | None) -> tuple[str, str | None]:
    """Devuelve (fecha ISO, advertencia), sin adivinar formatos ambiguos.

    Acepta fechas ISO, fechas numéricas de cuatro dígitos y timestamps ISO.
    Los años de dos dígitos se dejan para revisión explícita.
    """
    raw = clean_text(value)
    if not raw:
        return "", "FECHA_PENDIENTE"

    # Fechas ISO sin hora.
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat(), None
        except ValueError:
            pass

    # Timestamp ISO: se conserva la fecha local escrita, sin convertir zona horaria.
    if re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?",
        raw,
        flags=re.IGNORECASE,
    ):
        try:
            normalized = raw[:-1] + "+00:00" if raw[-1:].upper() == "Z" else raw
            return datetime.fromisoformat(normalized).date().isoformat(), None
        except ValueError:
            return "", "FECHA_INVALIDA"

    # No inferir el siglo de una fecha numérica con año de dos dígitos.
    if re.fullmatch(r"\d{1,2}[/-]\d{1,2}[/-]\d{2}", raw):
        return "", "FECHA_ANIO_DOS_DIGITOS_NO_ADMITIDO"

    patterns = (
        (r"\d{1,2}/\d{1,2}/\d{4}", "%d/%m/%Y", "%m/%d/%Y"),
        (r"\d{1,2}-\d{1,2}-\d{4}", "%d-%m-%Y", "%m-%d-%Y"),
    )
    for pattern, day_first, month_first in patterns:
        if not re.fullmatch(pattern, raw):
            continue
        parsed_day = parsed_month = None
        try:
            parsed_day = datetime.strptime(raw, day_first).date()
        except ValueError:
            pass
        try:
            parsed_month = datetime.strptime(raw, month_first).date()
        except ValueError:
            pass
        if parsed_day and parsed_month:
            if parsed_day != parsed_month:
                return "", "FECHA_AMBIGUA"
            return parsed_day.isoformat(), None
        if parsed_day:
            return parsed_day.isoformat(), None
        if parsed_month:
            return parsed_month.isoformat(), None
        return "", "FECHA_INVALIDA"

    # Formato similar a timestamp no ISO o timestamp numérico no admitido.
    if re.match(r"^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}[ T]", raw):
        return "", "FECHA_FORMATO_NO_ADMITIDO"
    return "", "FECHA_FORMATO_NO_ADMITIDO"


def _strip_currency_tokens(raw: str) -> tuple[str, str | None]:
    """Retira códigos solo si hay separación por espacios con la cifra."""
    result = raw.strip()
    codes = "|".join(CURRENCY_CODES)
    prefix = re.match(rf"(?i)^({codes})\s+", result)
    if prefix:
        result = result[prefix.end():]
    suffix = re.search(rf"\s+({codes})$", result, flags=re.IGNORECASE)
    if suffix:
        result = result[:suffix.start()]
    # Los códigos pegados a dígitos/letras no se limpian silenciosamente.
    if re.search(r"[A-Za-z]", result):
        return "", "MONTO_CODIGO_MONEDA_SIN_SEPARADOR"
    return result.strip(), None


def parse_amount(value: str | None) -> tuple[str, str | None]:
    """Normaliza importes y admite decimales claros sin adivinar formatos.

    Regla de miles: un separador único seguido por grupos de tres dígitos
    representa miles (1.000 -> 1000). Decimales admiten uno o dos dígitos
    finales (1.25 o 1,25). Formatos mixtos admiten agrupación de miles y un
    separador decimal final. Valores negativos se marcan, no se convierten.
    """
    raw = clean_text(value)
    if not raw:
        return "", "MONTO_PENDIENTE"

    if raw.startswith("(") or raw.endswith(")"):
        if raw.startswith("(") and raw.endswith(")"):
            return "", "MONTO_NEGATIVO_NO_ADMITIDO"
        return "", "MONTO_FORMATO_NO_ADMITIDO"

    compact, currency_issue = _strip_currency_tokens(re.sub(r"\s+", " ", raw))
    if currency_issue:
        return "", currency_issue

    # Símbolos monetarios únicamente en los extremos.
    compact = compact.strip()
    compact = re.sub(r"^[$€£]\s*", "", compact)
    compact = re.sub(r"\s*[$€£]$", "", compact)
    if any(symbol in compact for symbol in CURRENCY_SYMBOLS):
        return "", "MONTO_SIMBOLO_MONEDA_NO_ADMITIDO"

    compact = re.sub(r"\s+", "", compact)
    if compact.startswith("-") or "-" in compact:
        return "", "MONTO_NEGATIVO_NO_ADMITIDO"
    if compact.startswith("+") or "+" in compact:
        return "", "MONTO_SIGNO_NO_ADMITIDO"
    if not compact:
        return "", "MONTO_FORMATO_NO_ADMITIDO"

    normalized: str | None = None
    # Entero simple.
    if re.fullmatch(r"\d+", compact):
        normalized = compact
    # Miles con un único separador y grupos de tres.
    elif re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", compact):
        separators = set(re.findall(r"[.,]", compact))
        if len(separators) == 1:
            normalized = compact.replace(".", "").replace(",", "")
    # Agrupación de miles y decimal final: 1,234.56 o 1.234,56.
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d{1,2}", compact):
        normalized = compact.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d{1,2}", compact):
        normalized = compact.replace(".", "").replace(",", ".")
    # Decimal simple, uno o dos dígitos: 1.25 o 1,25.
    elif re.fullmatch(r"\d+[.,]\d{1,2}", compact):
        normalized = compact.replace(",", ".")

    if normalized is None:
        return "", "MONTO_AMBIGUO_O_FORMATO_NO_ADMITIDO"

    try:
        amount = Decimal(normalized)
    except InvalidOperation:
        return "", "MONTO_FORMATO_NO_ADMITIDO"
    if amount < 0:
        return "", "MONTO_NEGATIVO_NO_ADMITIDO"

    # No usar Decimal.normalize(): aplica la precisión del contexto decimal y
    # puede redondear importes con muchos dígitos significativos. El formato
    # fijo conserva todos los dígitos; después se quitan ceros fraccionarios.
    if not amount:
        return "0", None
    formatted = format(amount, "f")
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted, None


def add_issue(existing: str, issue: str | None) -> str:
    if not issue:
        return existing or "OK"
    parts = [] if not existing or existing == "OK" else existing.split("|")
    if issue not in parts:
        parts.append(issue)
    return "|".join(parts)


def _header_mapping(fieldnames: list[str] | None) -> tuple[dict[str, str], list[str]]:
    if not fieldnames:
        raise ValueError("El CSV está vacío o no contiene encabezados.")

    normalized_seen: dict[str, str] = {}
    mapping: dict[str, str] = {}
    extras: list[str] = []
    blank_positions: list[int] = []

    for index, original in enumerate(fieldnames, start=1):
        header = (original or "").strip()
        if not header:
            blank_positions.append(index)
            continue
        normalized = header.casefold()
        if normalized in normalized_seen:
            previous = normalized_seen[normalized]
            raise ValueError(
                f"Encabezado duplicado: '{previous}' y '{header}' "
                "(no se distinguen por mayúsculas/minúsculas o espacios)."
            )
        normalized_seen[normalized] = header
        canonical = normalized
        if canonical in REQUIRED_COLUMNS:
            mapping[original] = canonical
        elif canonical in {column.casefold() for column in RESERVED_COLUMNS}:
            raise ValueError(f"La columna '{header}' está reservada para la salida.")
        else:
            mapping[original] = header
            extras.append(header)

    if blank_positions:
        raise ValueError(
            "Hay encabezados vacíos o compuestos solo por espacios en las posiciones: "
            + ", ".join(map(str, blank_positions))
        )

    missing = set(REQUIRED_COLUMNS).difference(mapping.values())
    if missing:
        raise ValueError("Faltan columnas obligatorias: " + ", ".join(sorted(missing)))
    return mapping, extras


def load_rows(
    path: Path, delimiter: str = ",", encoding: str = "utf-8-sig"
) -> tuple[list[dict[str, str]], list[str]]:
    if len(delimiter) != 1:
        raise ValueError("El delimitador debe ser exactamente un carácter.")
    if encoding not in SUPPORTED_ENCODINGS:
        raise ValueError("Codificación no admitida. Usa: " + ", ".join(SUPPORTED_ENCODINGS))

    with path.open("r", encoding=encoding, newline="") as file:
        reader = csv.DictReader(file, delimiter=delimiter)
        mapping, extras = _header_mapping(reader.fieldnames)
        rows: list[dict[str, str]] = []
        for line_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(f"La fila {line_number} tiene más valores que columnas.")
            if any(value is None for value in row.values()):
                raise ValueError(f"La fila {line_number} tiene menos valores que columnas.")
            normalized_row: dict[str, str] = {}
            for original_key, value in row.items():
                normalized_key = mapping[original_key]
                normalized_row[normalized_key] = value or ""
            rows.append(normalized_row)
        return rows, extras


def mark_possible_duplicates(rows: list[dict[str, str]]) -> int:
    """Heurística estricta: email + fecha + producto + monto no vacíos.

    Si falta cualquiera de esos cuatro campos, la fila no entra en este grupo.
    Los grupos son candidatos para revisión, nunca duplicados confirmados.
    """
    groups: dict[tuple[str, str, str, str], list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        email = row["email"]
        if email and row["fecha"] and row["producto"] and row["monto"]:
            groups[(email, row["fecha"], clean_product(row["producto"]).casefold(), row["monto"])].append(index)

    duplicate_rows = 0
    for indexes in groups.values():
        if len(indexes) > 1:
            duplicate_rows += len(indexes)
            for index in indexes:
                rows[index][STATUS_COLUMN] = add_issue(
                    rows[index][STATUS_COLUMN], "REVISAR_POSIBLE_DUPLICADO"
                )
    return duplicate_rows


def clean_rows(
    raw_rows: Iterable[dict[str, str]],
    extra_columns: list[str] | None = None,
    preserve_originals: bool = False,
) -> tuple[list[dict[str, str]], dict[str, int]]:
    extra_columns = extra_columns or []
    rows: list[dict[str, str]] = []
    for raw in raw_rows:
        email = clean_email(raw.get("email"))
        fecha, date_issue = parse_date(raw.get("fecha"))
        monto, amount_issue = parse_amount(raw.get("monto"))
        telefono, phone_issues = parse_phone(raw.get("telefono"))

        row = {
            "id_venta": clean_text(raw.get("id_venta")),
            "cliente": clean_name(raw.get("cliente")),
            "email": email,
            "telefono": telefono,
            "fecha": fecha,
            "monto": monto,
            "producto": clean_product(raw.get("producto")),
            STATUS_COLUMN: "OK",
        }
        if preserve_originals:
            for source_column, original_column in ORIGINAL_COLUMNS.items():
                row[original_column] = raw.get(source_column, "")

        issues: list[str] = []
        if not email:
            issues.append("EMAIL_FALTANTE")
        elif not is_valid_email_syntax(email):
            issues.append("EMAIL_FORMATO_INVALIDO")
        if not telefono:
            issues.append("TELEFONO_FALTANTE")
        issues.extend(phone_issues)
        if date_issue:
            issues.append(date_issue)
        if amount_issue:
            issues.append(amount_issue)
        row[STATUS_COLUMN] = "|".join(dict.fromkeys(issues)) if issues else "OK"

        # Las columnas adicionales se conservan literalmente; no se interpretan.
        for column in extra_columns:
            row[column] = raw.get(column, "")
        rows.append(row)

    duplicate_rows = mark_possible_duplicates(rows)
    date_issues = [row[STATUS_COLUMN].split("|") for row in rows]
    summary = {
        "filas_iniciales": len(rows),
        "filas_exportadas": len(rows),
        "filas_en_grupos_posible_duplicado": duplicate_rows,
        "filas_con_email_faltante": sum(not row["email"] for row in rows),
        "filas_con_email_formato_invalido": sum(
            "EMAIL_FORMATO_INVALIDO" in row[STATUS_COLUMN].split("|") for row in rows
        ),
        "filas_con_telefono_faltante": sum(not row["telefono"] for row in rows),
        "filas_con_extension_telefono": sum(
            "TELEFONO_EXTENSION_DETECTADA" in row[STATUS_COLUMN].split("|") for row in rows
        ),
        "filas_con_texto_adicional_telefono": sum(
            "TELEFONO_TEXTO_ADICIONAL" in row[STATUS_COLUMN].split("|") for row in rows
        ),
        "filas_con_fecha_pendiente": sum("FECHA_PENDIENTE" in issues for issues in date_issues),
        "filas_con_fecha_ambigua": sum("FECHA_AMBIGUA" in issues for issues in date_issues),
        "filas_con_fecha_invalida": sum("FECHA_INVALIDA" in issues for issues in date_issues),
        "filas_con_fecha_formato_no_admitido": sum(
            "FECHA_FORMATO_NO_ADMITIDO" in issues for issues in date_issues
        ),
        "filas_con_fecha_anio_dos_digitos_no_admitido": sum(
            "FECHA_ANIO_DOS_DIGITOS_NO_ADMITIDO" in issues for issues in date_issues
        ),
        # El nombre legado ahora coincide exactamente con lo que cuenta.
        "filas_con_fecha_pendiente_o_ambigua": sum(
            "FECHA_PENDIENTE" in issues or "FECHA_AMBIGUA" in issues for issues in date_issues
        ),
        "filas_con_monto_pendiente_o_no_admitido": sum(
            any(issue.startswith("MONTO_") for issue in issues) for issues in date_issues
        ),
        "filas_eliminadas_automaticamente": 0,
    }
    return rows, summary


def output_columns(
    extra_columns: list[str], preserve_originals: bool = False
) -> list[str]:
    columns = [*REQUIRED_COLUMNS, *extra_columns]
    if preserve_originals:
        columns.extend(ORIGINAL_COLUMNS.values())
    columns.append(STATUS_COLUMN)
    return columns


def validate_output_paths(output: Path, summary_path: Path) -> None:
    """Rechaza destinos que sean directorios o apunten al mismo archivo."""
    if output.resolve() == summary_path.resolve():
        raise ValueError("El CSV limpio y el resumen deben tener rutas diferentes.")
    for target in (output, summary_path):
        if target.exists() and target.is_dir():
            raise IsADirectoryError(f"La ruta de salida apunta a un directorio: {target}")
        if target.exists() and not target.is_file():
            raise ValueError(f"La ruta de salida no es un archivo regular: {target}")


def _write_temp_csv(target: Path, rows: list[dict[str, str]], fieldnames: list[str]) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8-sig", newline="", delete=False,
        dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="raise")
            writer.writeheader()
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        return temp_path
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _create_backup(target: Path) -> Path:
    handle = tempfile.NamedTemporaryFile(
        delete=False, dir=target.parent, prefix=f".{target.name}.", suffix=".bak"
    )
    backup = Path(handle.name)
    handle.close()
    try:
        shutil.copy2(target, backup)
    except Exception:
        backup.unlink(missing_ok=True)
        raise
    return backup


def write_outputs_transactional(
    output: Path,
    clean_rows_data: list[dict[str, str]],
    summary_path: Path,
    summary: dict[str, int],
    columns: list[str],
    overwrite: bool = False,
) -> None:
    validate_output_paths(output, summary_path)
    existing = [path for path in (output, summary_path) if path.exists()]
    if existing and not overwrite:
        raise FileExistsError(
            "Ya existen archivos de salida: " + ", ".join(str(path) for path in existing)
            + ". Usa --overwrite para reemplazarlos."
        )

    clean_temp: Path | None = None
    summary_temp: Path | None = None
    backups: dict[Path, Path | None] = {}
    committed: list[Path] = []
    try:
        clean_temp = _write_temp_csv(output, clean_rows_data, columns)
        summary_rows = [{"metrica": key, "valor": value} for key, value in summary.items()]
        summary_temp = _write_temp_csv(summary_path, summary_rows, ["metrica", "valor"])

        if overwrite:
            for target in (output, summary_path):
                backups[target] = _create_backup(target) if target.exists() else None
        else:
            backups = {output: None, summary_path: None}

        os.replace(clean_temp, output)
        clean_temp = None
        committed.append(output)
        os.replace(summary_temp, summary_path)
        summary_temp = None
        committed.append(summary_path)

    except Exception as original_error:
        rollback_errors: list[str] = []
        recovery_paths: list[Path] = []

        # Revertir solo los destinos que llegaron a publicarse, en orden inverso.
        for target in reversed(committed):
            backup = backups.get(target)
            if backup is not None and backup.exists():
                try:
                    os.replace(backup, target)
                    backups[target] = None
                except Exception as rollback_error:  # conservar el .bak para recuperación manual
                    rollback_errors.append(f"{target}: {type(rollback_error).__name__}: {rollback_error}")
                    recovery_paths.append(backup)
            else:
                try:
                    target.unlink(missing_ok=True)
                except Exception as rollback_error:
                    rollback_errors.append(f"{target}: {type(rollback_error).__name__}: {rollback_error}")
                    recovery_paths.append(target)

        # Respaldos de destinos no publicados no son necesarios para rollback.
        for target, backup in backups.items():
            if target not in committed and backup is not None and backup.exists():
                try:
                    backup.unlink()
                    backups[target] = None
                except OSError as cleanup_error:
                    rollback_errors.append(
                        f"No se pudo retirar respaldo no utilizado {backup}: {cleanup_error}"
                    )
                    recovery_paths.append(backup)

        raise OutputTransactionError(
            original_error, rollback_errors, recovery_paths
        ) from original_error

    else:
        # La publicación completa terminó. Solo ahora se pueden retirar backups.
        for backup in backups.values():
            if backup is not None and backup.exists():
                try:
                    backup.unlink()
                except OSError as cleanup_error:
                    warnings.warn(
                        f"Las salidas se publicaron, pero no se pudo borrar el respaldo "
                        f"{backup}: {cleanup_error}", RuntimeWarning,
                    )

    finally:
        for temp in (clean_temp, summary_temp):
            if temp is not None and temp.exists():
                try:
                    temp.unlink()
                except OSError as cleanup_error:
                    warnings.warn(
                        f"No se pudo limpiar el archivo temporal {temp}: {cleanup_error}",
                        RuntimeWarning,
                    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Limpia un CSV conservando filas y columnas adicionales."
    )
    parser.add_argument("input", type=Path, help="Ruta del CSV de entrada")
    parser.add_argument("--output", type=Path, help="Ruta del CSV limpio")
    parser.add_argument("--summary", type=Path, help="Ruta del resumen CSV")
    parser.add_argument("--delimiter", default=",", help="Separador de una sola letra (por defecto: coma)")
    parser.add_argument(
        "--encoding", choices=SUPPORTED_ENCODINGS, default="utf-8-sig",
        help="Codificación del archivo (por defecto: utf-8-sig)"
    )
    parser.add_argument("--overwrite", action="store_true", help="Autoriza reemplazar salidas existentes")
    parser.add_argument(
        "--preserve-originals", action="store_true",
        help="Agrega columnas *_original para cliente, email, telefono y producto",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    source = args.input
    if not source.is_file():
        print(f"No se encontró el archivo: {source}", file=sys.stderr)
        return 1

    output = args.output or source.with_name(f"{source.stem}_limpio.csv")
    summary_file = args.summary or source.with_name(f"{source.stem}_resumen.csv")
    resolved_source = source.resolve()
    if resolved_source in {output.resolve(), summary_file.resolve()}:
        print("Error: una ruta de salida no puede ser la misma que el archivo de entrada.", file=sys.stderr)
        return 1

    try:
        validate_output_paths(output, summary_file)
        raw_rows, extras = load_rows(source, delimiter=args.delimiter, encoding=args.encoding)
        cleaned, summary = clean_rows(
            raw_rows, extra_columns=extras, preserve_originals=args.preserve_originals
        )
        write_outputs_transactional(
            output, cleaned, summary_file, summary,
            output_columns(extras, preserve_originals=args.preserve_originals),
            overwrite=args.overwrite,
        )
    except OutputTransactionError as exc:
        print(f"Error transaccional: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, csv.Error, UnicodeError) as exc:
        print(f"Error al procesar el archivo: {exc}", file=sys.stderr)
        return 1

    print("Limpieza completada. No se eliminó ninguna fila automáticamente.")
    print(f"Archivo limpio: {output}")
    print(f"Resumen: {summary_file}")
    for key, value in summary.items():
        print(f"- {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
