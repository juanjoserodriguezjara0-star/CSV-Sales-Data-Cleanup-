# CSV Sales Data Cleanup — v4.1.1

[Read in English](README.md)

Herramienta conservadora en Python para limpiar archivos CSV de ventas. Conserva todas las filas, preserva columnas adicionales y marca valores que requieren revisión humana. No elimina registros automáticamente.

## Otro proyecto del portafolio

**[Sales Report Automation v1.2.1](https://github.com/juanjoserodriguezjara0-star/Sales-Report-Automation)** — una herramienta CLI en Python que valida archivos CSV de ventas y genera resúmenes CSV y un reporte HTML. Su suite de pruebas también se ejecuta correctamente en GitHub Actions.

## Novedades de v4.1.1

- **Rollback seguro:** si falla la publicación de una salida y también falla la restauración, el respaldo `.bak` se conserva. El error de publicación y los errores del rollback se informan por separado, junto con la ruta exacta para recuperación manual.
- **Validación de rutas:** rechaza destinos que sean directorios, destinos duplicados y sobrescrituras no autorizadas.
- **Conservación opcional de valores originales:** `--preserve-originals` agrega `cliente_original`, `email_original`, `telefono_original` y `producto_original`.
- **Normalización de texto conservadora:** nombres y productos solo recortan y compactan espacios. No se aplica `.title()` ni se cambia el casing de marcas.
- **Teléfonos (v4.1):** detecta marcadores de extensión incluso con guiones, texto adicional posterior o formatos como `300-123-ext-10`; excluye siempre los dígitos de la extensión del número principal y marca el texto residual.
- **Importes:** reconoce importes enteros, decimales explícitos, agrupación de miles y códigos/símbolos monetarios admitidos. Los códigos unidos a cifras sin separación se marcan como ambiguos.
- **Fechas:** admite timestamps ISO y marca los años de dos dígitos sin inferir el siglo.
- **Métricas de fechas:** separa fechas pendientes, ambiguas, inválidas, con formato no admitido y años de dos dígitos. La métrica conjunta `filas_con_fecha_pendiente_o_ambigua` ahora cuenta solo pendientes y ambiguas.
- **48 pruebas automatizadas** que incluyen extensiones telefónicas con formatos límite y un fallo de eliminación durante el rollback de un destino nuevo.

## Requisitos

- Python 3.10 o posterior.
- Biblioteca estándar de Python; no requiere `pip install`.

## Ejecución

Con separador coma:

```powershell
python limpiar_ventas.py ventas_sucias.csv
```

Con separador punto y coma:

```powershell
python limpiar_ventas.py ventas_sucias.csv --delimiter ';'
```

Con otra codificación admitida:

```powershell
python limpiar_ventas.py ventas_sucias.csv --encoding cp1252
```

Conservando los valores originales de cliente, correo, teléfono y producto:

```powershell
python limpiar_ventas.py ventas_sucias.csv --preserve-originals
```

Para reemplazar salidas existentes, se requiere autorización explícita:

```powershell
python limpiar_ventas.py ventas_sucias.csv --overwrite
```

Rutas personalizadas:

```powershell
python limpiar_ventas.py ventas_sucias.csv --output salida/limpio.csv --summary salida/resumen.csv
```

Las salidas predeterminadas son `<archivo>_limpio.csv` y `<archivo>_resumen.csv`, junto al archivo de entrada.

## Pruebas automáticas

Desde la raíz del proyecto:

```powershell
python -m unittest discover -s tests -v
```

## Políticas de limpieza

### Texto, nombres y productos

- Se eliminan espacios iniciales/finales y se compactan secuencias de espacios.
- No se cambia automáticamente entre mayúsculas y minúsculas. Así se preservan marcas como `iPhone` o siglas.
- `email` se convierte a minúsculas para normalizar la comparación.
- El valor de origen puede preservarse mediante `--preserve-originals`.

### Teléfonos

- Se conservan únicamente los dígitos del número principal.
- Se reconocen marcadores de extensión como `ext`, `extension`, `anexo`, `int`, `x` y `#` (con o sin espacio antes del marcador) cuando aparecen antes del número de extensión.
- Los dígitos de la extensión se excluyen del número principal y se agrega `TELEFONO_EXTENSION_DETECTADA`, incluso en formatos como `300-123-ext-10`, `300123 ext. 10 ABC` y `300123 ext 10 (operadora)`.
- Texto residual no reconocido antes o después de la extensión genera `TELEFONO_TEXTO_ADICIONAL`.
- Si aparece un marcador como `ext` sin dígitos asociados (por ejemplo, `300123 ext`), se conserva el número principal y se marca como texto adicional; no se afirma que se haya detectado una extensión completa.
- No se valida el país, la longitud ni la existencia de la línea.

### Importes

- Se admiten enteros sin separador, como `45000`.
- Un separador único seguido de grupos de tres dígitos representa miles: `1.000` → `1000`, `0.000` → `0`, `USD 1,250` → `1250`, `COP 45,000` → `45000`.
- Se admiten decimales con uno o dos dígitos finales, como `1.25` o `1,25` → `1.25`.
- Se admiten formatos mixtos con agrupación de miles y decimal final, como `1,234.56` y `1.234,56`.
- Códigos `COP`, `USD`, `INR`, `EUR` y `GBP` deben separarse de la cifra mediante espacios. Ejemplos: `USD 1,250` y `45000 COP`. `COP1000USD` se marca como `MONTO_CODIGO_MONEDA_SIN_SEPARADOR`.
- Los símbolos `$`, `€` y `£` se admiten en los extremos del importe.
- Los negativos, incluidos paréntesis contables, no se convierten en positivos: se marcan para revisión.
- El signo positivo explícito se marca como no admitido.
- Formatos ambiguos o no reconocidos se mantienen vacíos y se marcan; no se adivina su valor.
- La salida es una cadena decimal normalizada y conserva todos los dígitos significativos, incluso en importes largos. La herramienta no determina la moneda cuando el archivo mezcla divisas.

### Fechas

- Admite `YYYY-MM-DD`, `YYYY/MM/DD`, fechas numéricas con año de cuatro dígitos y timestamps ISO como `2026-02-14T15:30:00Z`.
- En timestamps se conserva la fecha escrita; no se convierte la zona horaria.
- Si el orden día/mes puede interpretarse de dos maneras distintas, se marca `FECHA_AMBIGUA`.
- Los años de dos dígitos se marcan `FECHA_ANIO_DOS_DIGITOS_NO_ADMITIDO`; no se inventa un siglo.
- Las fechas no válidas y formatos no admitidos se identifican por separado.

### Correos y duplicados

- La validación de correo es sintáctica básica; no confirma que el dominio o buzón existan.
- La heurística de posibles duplicados usa correo + fecha + producto + importe, todos no vacíos.
- El producto se compara sin distinguir mayúsculas/minúsculas para la heurística, pero el texto exportado conserva su casing.
- Si falta cualquiera de los cuatro campos clave, esa fila no entra en un grupo de duplicados.
- Los grupos son candidatos de revisión, no pruebas de duplicación. Nunca se eliminan filas automáticamente.

### CSV y columnas

- Requiere las columnas `id_venta`, `cliente`, `email`, `telefono`, `fecha`, `monto` y `producto`.
- Rechaza encabezados vacíos, duplicados, reservados o ausentes, y filas con cantidad desigual de valores.
- Conserva literalmente las columnas adicionales.
- Acepta UTF-8 con BOM por defecto; también `cp1252` y `latin-1` mediante `--encoding`.
- Permite un delimitador de un carácter mediante `--delimiter`.
- Un archivo sin contenido o sin encabezados se rechaza. Un archivo que solo tenga encabezados es válido y produce cero filas procesadas.

## Seguridad y límites

- Trabaja sobre copias de los archivos originales y revisa el resumen antes de usar los resultados.
- Las salidas existentes requieren `--overwrite`.
- Si un rollback no puede restaurar un destino, se conserva el `.bak` y se informa su ruta. La recuperación manual debe hacerse con cuidado y verificando el archivo de destino.
- La escritura de dos archivos en rutas distintas no es una transacción atómica de sistema de archivos frente a fallos de hardware o pérdida de energía. El rollback cubre errores detectables durante la publicación; no sustituye copias de seguridad externas.
- Procesa exclusivamente CSV. **No implementa XLSX**.
- Los datos de ejemplo son ficticios. No publiques datos reales de clientes sin autorización y anonimización apropiada.
