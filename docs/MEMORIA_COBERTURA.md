# Memoria fresca y cobertura observable

Rama: `fix/memoria-cobertura-frescas`. Base: PR #5 fusionado.

## Fechas, revisitas y agotamiento

Cada reporte de hielo o restos incluye `tick_obs`, la fecha de observación del
recurso. Un lote lleva una fecha por elemento. El envío, la retransmisión y el
ACCEPT de un contrato conservan esa fecha; la recepción no rejuvenece el dato.
Solo una observación local posterior actualiza su antigüedad. Los reportes sin
fecha, futuros, caducados, duplicados o anteriores a una confirmación se descartan.
Se validan coordenadas, cantidades y combustible de 10 o 20 unidades.

Cada agente mantiene versiones privadas por recurso. A igual fecha prevalece
una ausencia confirmada; la percepción local del turno tiene prioridad sobre
mensajes remotos. Una revisita actualiza tanto presencia como ausencia. Observar
que un recurso conocido desapareció invalida la creencia y su objetivo; en C
también elimina la celda de la ruta y del buffer de lotes. Las adjudicaciones
atrasadas no reinstalan una observación anterior a una confirmación de agotamiento.
Las fechas de las creencias instaladas por contratos también participan en el
control de versiones.

La ausencia local genera un aviso INFORM `status=depleted`, con fecha y clave
del recurso. Se procesa como máximo una alerta por decisión y se eligen hasta
dos destinatarios conocidos: la fuente del reporte y/o vecinos visibles. El
mensaje pasa por la API original y paga el costo de envío y recepción. Se exige
saldo superior al umbral de batería baja más 2 antes de avisar. Las alertas sin
contacto se conservan como máximo 12 ticks; un envío efectivo retira la alerta.
No se difunde gratuitamente una tabla global ni se garantiza que un agente sin
contacto reciba inmediatamente el aviso.

El vencimiento de una creencia remota expresa incertidumbre y **no** produce un
aviso falso de agotamiento. Se conservan los TTL de hielo de cada estrategia
(A:120, B:125, C:90, D:125 ticks) y 70 ticks para restos. Las compuertas de
confianza pueden descartar hielo antes de su TTL. Las confirmaciones se conservan
hasta el mayor TTL más un tick: después de ese horizonte el reporte original ya
es demasiado antiguo para aceptarse. Las pruebas incluyen mensajes reordenados,
repeticiones, revisitas y consumo real de cadáveres de rover y dron mediante el
motor original, con combustible de 20 y 10 unidades respectivamente.

## Tormentas

Cada unidad conserva anclas `(x, y, vx, vy, radio, tick_obs)` correspondientes a
observaciones reales y un historial corto. Las nuevas observaciones estiman
velocidad respecto del ancla anterior, usando el tiempo realmente transcurrido.
Las posiciones predichas se calculan desde el ancla, sin desplazarla repetidamente
ni cambiar su fecha. La extrapolación se limita a seis ticks y al mapa; las trazas
caducan según `TTL_TORMENTA` de la estrategia.

Los boletines que transportan tormentas incluyen la fecha original como sexto
campo. Se rechazan las trazas antiguas de cinco campos que no permiten saber su
edad. Una retransmisión no renueva el TTL. Se guardan hasta 16 anclas y 64 muestras
históricas recientes por agente. La asociación entre observaciones utiliza
proximidad a la posición prevista: es una heurística, pues la percepción oficial
no proporciona IDs de tormenta. No constituye predicción perfecta de cruces o
cambios de dirección.

## Cotas de memoria privada

Las estructuras se depuran en las decisiones de la propia unidad. Los topes son
defensivos; al alcanzarlos se conservan los registros más recientes. La pérdida
de una entrada por presión de capacidad puede reducir conocimiento o deduplicación;
no se presenta como garantía frente a emisores adversarios que saturen el protocolo.

| Registro | Tope | Vencimiento |
|---|---:|---|
| Versiones de recursos | 4096 | mayor TTL de recursos + 1 |
| Fuentes de recursos | 4096 | 180 ticks |
| Alertas pendientes | 16 | 12 ticks |
| Restos recordados | 512 | 70 ticks |
| Contactos de cada rol | 256 | hasta 95 ticks; CNP exige hasta 40 |
| Cooldowns | 2048 | 600 ticks |
| Deduplicación heredada | 2048 | 180 ticks |
| Conversaciones terminales de contrato | 2048 | 240 ticks |
| Incidentes de rescate cerrados | 1024 | 240 ticks |
| Cierres de reservas | 4096 | plazo original del cierre |
| Anclas / historial de tormentas | 16 / 64 | TTL de tormentas |

La depuración ocurre antes de las acciones de ese turno; estas pueden añadir
un número acotado de registros que se depuran en la siguiente decisión. El hielo
y las posiciones visitadas están limitados por las celdas del mapa. Las rondas y
propuestas mantienen los límites de los protocolos anteriores; los reintentos de
auxilio conservan el máximo de seis envíos por episodio. Los conjuntos de bajas
locales se restringen a las unidades del mundo finito del simulador.

El gestor se incluye en cada archivo de equipo para conservar la entrega
autocontenida. Las cuatro facciones usan solo sus creencias, percepción y mensajes;
no importan el observador de evaluación.

## Cobertura y frescura de la exploración

`verification.coverage.CoverageObserver` registra las percepciones efectivamente
solicitadas para decisiones de unidades vivas. Se instala desde los benchmarks,
fuera de las estrategias, y no altera sus argumentos ni acciones. Usa la misma
visión Chebyshev y los mismos radios del motor: rover 5, explorador 9, recargador 7,
con recorte en los bordes del mapa.

Los dos benchmarks exportan `coverage` con:

- Cobertura total: unión de celdas observadas por cualquier rol de la facción.
- Cobertura acumulada de cada rol y cobertura **exclusiva de exploradores**:
  celdas vistas por exploradores que ningún otro rol ha visto hasta ese momento.
- Contribución incremental: primeras observaciones de celdas atribuidas por rol.
  La atribución sigue el orden de decisión del motor; si dos roles descubren la
  misma celda en el mismo tick, ese orden decide la atribución. La cobertura exclusiva
  y las uniones no dependen de ese orden.
- Redundancia: `1 - celdas únicas / visitas de observación a celdas`. Incluye
  solapamientos entre unidades y revisitas; no equivale por sí sola a ineficiencia.
- Frescura: celdas observadas en los últimos 30 ticks, edad media y percentil 95
  desde la última percepción local. Esto mide observación, no frescura de rumores.
- Curvas cada 10 ticks y una muestra final, con un máximo de 512 muestras por
  facción. En partidas más largas la curva conserva su tramo reciente, mientras
  los acumuladores mantienen la cobertura desde el comienzo.

El observador conserva tres mapas por rol y la unión, todos acotados por el tamaño
del mundo. Se eliminó el contador interno de A que mezclaba cobertura de todos los
roles con exploración. El benchmark de A conserva `cobertura_por_tick` por
compatibilidad, ahora derivado del observador; su exportación completa y las curvas
de figuras distinguen total, roles y exclusividad de exploradores. El costo del
observador está fuera del cronómetro interno de decisiones y sí consume tiempo
de evaluación. Las mediciones estrictas de rendimiento conservan su plan propio.

## Verificación

```bash
python -m unittest tests.test_memory_freshness tests.test_coverage -v
python -m unittest discover -s tests -t . -v
python -m verification.integrity --reference-dir ..
```

Validación local: 106 pruebas aprobadas, incluidas las regresiones de contratos,
subastas, rescates, reservas e importación aislada. Los tests de cobertura usan
huellas calculables manualmente en bordes, roles solapados, revisitas, cambios de
orden y curvas acotadas. También ejecutan ambos benchmarks con partidas cortas
para comprobar la exportación sin depender de atributos internos de A.

Integración adicional: seed 100, 200 unidades, corte en tick 240, Windows,
Python 3.11.9 y Pygame 2.6.1. Las cuatro estrategias terminaron sin excepción y
exportaron curvas por rol. Esta es evidencia de integración, no un torneo completo:

| Facción | Celdas observadas | Exclusivas de exploradores | Vistas en últimos 30 ticks | Máximo interno de decisión (ms) |
|---|---:|---:|---:|---:|
| A | 2102 | 1224 | 844 | 51,00 |
| B | 1533 | 580 | 807 | 57,26 |
| C | 603 | 54 | 598 | 54,45 |
| D | 1234 | 366 | 795 | 49,97 |

Los picos exceden 40 ms; no se consideran aprobados. La baja cobertura de C en
este corte tampoco se oculta ni se atribuye a una mejora de exploración. Los
planes de roles, rendimiento y experimentos deben evaluar estos resultados.

Esta corrección no acredita la actividad continua de los roles ni un nivel mínimo
de cobertura: esos requisitos se abordan en el siguiente plan de roles. Tampoco
certifica latencia inferior a 40 ms ni reemplaza los experimentos reglamentarios.
Los resultados e informes históricos no se regeneran aquí.
