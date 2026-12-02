# P02 — Ejecución de contratos adjudicados

Rama: `fix/p02-ejecucion-contratos`. Base: merge de P01, PR #1.

A aceptaba una adjudicación remota actualizando el objetivo, pero no su memoria;
después elegía entre las creencias existentes y podía quedarse esperando. C y D
incorporaban datos, pero podían sustituir el objetivo asignado por una oportunidad
autónoma sin cerrar ni notificar el contrato. Ninguno correlacionaba de forma
completa la adjudicación con una propuesta vigente del receptor.

## Comportamiento resultante

Los tres equipos conservan un ciclo privado por unidad:

`propuesto → adjudicado → ejecutando → completado / fallido / expirado`.

El rechazo de una propuesta también cierra esa conversación. Se conservan:

- Emisor real del motor, destinatario, conversación, tarea normalizada y plazos.
- Propuestas solo tras un envío exitoso de PROPOSE; hasta 8 pendientes por unidad.
- Una tarea activa por unidad; una segunda adjudicación incompatible se rechaza
  con FAILURE sin reemplazar el contrato en ejecución.
- Adjudicaciones emitidas por el administrador para correlacionar resultados y
  liberar sus reservas correspondientes, sin borrar reservas de otra adjudicación.
- Cierres temporales contra duplicados y reproducción de conversaciones vencidas.

Los mensajes CNP directos incluyen `destinatario`, `emitido_tick` y `vence_tick`.
Las propuestas caducan como máximo en 12 ticks; los contratos, en 120. Los cierres
se retienen 240 ticks; un mensaje original reproducido después sigue vencido por
su sello temporal. Los duplicados no renuevan plazos ni reinsertan objetivos.

Una adjudicación necesita una propuesta enviada a ese administrador, con igual
conversación y contenido de tarea. ACCEPT sin esa correlación se ignora. Los
datos ajenos al objetivo, como telemetría de gobernanza, no forman parte de su
identidad. Los rechazos tardíos no cancelan contratos ya aceptados.

La tarea adjudicada pasa a las creencias privadas y tiene prioridad frente a la
selección autónoma de otros recursos. Una observación local de agotamiento no se
revive por una adjudicación atrasada. La batería baja y la fase final conservan
prioridad: cancelan el contrato y permiten las acciones obligatorias del rol.

## Confirmación y límites

- Hielo: se cuentan incrementos observados de carga hasta la cuota adjudicada,
  limitada por la capacidad libre. Extraer parcialmente una veta que luego se
  agota no se presenta como cumplimiento completo. C ejecuta también lotes.
- Carroña: A/D incorporan restos remotos, se desplazan y consumen. El cierre
  distingue consumo confirmado por recuperación observada de batería de un
  intento no confirmado. C todavía no subasta carroña: corresponde a P05.
- Rescate: se conserva la lógica de desplazamiento del recargador y se comprueba
  el gasto de su carga después de recargar. Los reintentos del solicitante y la
  confirmación robusta de AGREE siguen perteneciendo a P03.
- El resultado terminal usa un único INFORM o FAILURE dirigido al administrador,
  pagando api. Si no llega, su registro expira; P02 no añade reintentos de resultados.
- Las confirmaciones utilizan observaciones del agente, sin consultar estado oculto.
  No se afirma observabilidad perfecta bajo tormentas o agentes concurrentes.
- La exclusividad entre varios administradores y la reducción medida de viajes
  duplicados siguen siendo trabajo de P04. B recibirá CNP en P05.

El gestor se incluye dentro de cada equipo como `_ContratosMixin`; no hereda de
EquipoBase por sí solo y no interfiere con el cargador. La repetición intencional
permite entregar cada archivo con solo las plantillas oficiales, sin biblioteca
compartida de estrategia ni acceso entre memorias privadas.

## Verificación

```bash
python -m unittest tests.test_contracts -v
python -m unittest discover -s tests -t . -v
python -m verification.integrity
python -m verification.audit_scenarios
python benchmark_torneo.py --quick
```

Las regresiones ejercitan mensajes con costo real y acciones del motor original:
subasta completa, objetivo remoto, extracción completa/parcial, lotes, restos,
recarga, agotamiento, vencimientos, destinatario incorrecto, administrador distinto,
tarea alterada, fallo de envío, duplicados, rechazo y adjudicaciones incompatibles.

El diagnóstico de P02 ahora recorre una subasta válida. El ACCEPT aislado de la
reproducción inicial se ignora correctamente por falta de propuesta; no se usa
ese rechazo como evidencia de que el fallo de ejecución esté resuelto.

El benchmark rápido es una comprobación de integración a 200 unidades con corte
en tick 1400. No acredita un torneo reglamentario ni el máximo de latencia a 400.
Los informes, figuras y JSON previos no se regeneran en P02 y describen el código
anterior; su actualización reproducible pertenece a P13/P14.
