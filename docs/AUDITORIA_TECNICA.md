# Auditoría técnica — CSV Sales Data Cleanup v4.1.1

## Base de revisión

Esta versión parte de v4.1, auditada por Gemini mediante lectura directa de `limpiar_ventas.py`, `tests/test_limpiar_ventas.py` y `ventas_sucias.csv`, verificación de hashes y ejecución real de 47 pruebas. El veredicto de Gemini para v4.1 fue **aprobado con observaciones menores, sin defectos críticos ni bloqueantes**.

## Cierre de observaciones menores

| Observación de Gemini | Decisión / resultado en v4.1.1 |
|---|---|
| La cabecera del módulo decía v4. | Actualizada a v4.1.1. |
| `300123 ext` no incluye dígitos de extensión y se marcaba solo como texto adicional. | Se conserva ese comportamiento conservador y ahora queda documentado y cubierto por una prueba: no se afirma que exista una extensión completa. |
| Duplicados con campos clave vacíos pueden no detectarse. | Limitación intencional de la heurística estricta. Se documenta que exige correo, fecha, producto e importe no vacíos y que nunca elimina filas automáticamente. |

## Validación

Comando ejecutado desde la raíz del proyecto:

```bash
python -m unittest discover -s tests -v
```

Resultado esperado de esta edición: 48 pruebas ejecutadas, todas superadas. El resultado real queda registrado en `RESULTADOS_PRUEBAS_V4_1_1.txt`.

La ejecución de muestra debe usar una carpeta temporal para las salidas y no debe modificar `ventas_sucias.csv`.

## Límites conocidos

- La heurística de duplicados puede omitir coincidencias si falta cualquiera de sus cuatro campos clave; también puede marcar compras legítimas idénticas para revisión manual.
- Un marcador de extensión sin dígitos se clasifica como texto residual, no como extensión detectada.
- La regla de un separador seguido de tres dígitos interpreta ese patrón como miles, no como decimal de tres posiciones.
- La publicación de dos destinos no es atómica frente a cortes de energía o fallos externos al proceso.
- No se ha validado con datos reales de producción.
- El alcance sigue limitado a CSV; XLSX está fuera de alcance.

## Veredicto

**Aprobado para demo de portafolio CSV con observaciones conocidas.** v4.1.1 aclara las observaciones documentales y de comportamiento de extensión incompleta de la auditoría de v4.1, manteniendo la lógica conservadora de duplicados y la protección de archivos.
