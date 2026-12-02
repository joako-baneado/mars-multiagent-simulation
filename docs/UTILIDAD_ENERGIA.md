# Utilidad y navegación con costos energéticos

Rama: `fix/utilidad-costos-energeticos`. Base: PR #7 fusionado.

## Modelo que ejecutan las estrategias

A/B/C/D utilizan la misma descomposición energética para elegir recursos, pujar,
revalidar adjudicaciones y comprobar cada acción de un contrato. Conservan sus
políticas locales, límites de anillo de C, prioridad recolectora de B y selección
rival-aware de D. El modelo se incluye en cada archivo de equipo; no importa el
motor, el evaluador ni información espacial compartida.

```mermaid
flowchart TD
    A[Prioridades obligatorias de rol] --> B[Hasta 8 vetas y 4 restos conocidos]
    B --> C[Rutas acotadas con tormentas recordadas]
    C --> D[Movimiento nominal separado de pulso y empuje estimados]
    D --> E{Viabilidad de ida y retorno completos}
    E -- No --> F[Descartar objetivo]
    E -- Sí --> G[Ganancia extraíble y energía útil normalizadas]
    G --> H[Comparar utilidad del desvío y modalidad de consumo]
    H --> I{Hay oportunidad positiva}
    I -- Sí --> J[Reservar y mover, extraer o consumir]
    I -- No --> K[Retornar con carga o continuar búsqueda]
```

Las prioridades de batería, carga llena y fase final se aplican antes de esta
selección. Un contrato válido no autoriza ejecutar una ruta que perdió viabilidad
tras aparecer una tormenta. La revalidación usa el saldo actualizado después de
comunicar, no una batería anterior al cobro.

## Costos calculables y límites de predicción

El movimiento se expresa en **puntos porcentuales de batería**. En el motor
original, un paso no nulo cuesta 1 punto fuera de tormenta y 5 cuando el origen
**o** el destino está dentro de alguna tormenta. Las tormentas superpuestas no
multiplican ese cobro. Un movimiento nulo no consume batería. Extraer, depositar,
iniciar consumo y recargar a un aliado no tienen un cobro directo de movimiento.

El costo nominal de una ruta es la suma de esos pasos sobre la geometría de
tormentas conocida al decidir. Es exacto para esa ruta y ese mapa congelado; no
es una garantía del gasto futuro. El motor puede mover tormentas, aplicar pulsos
y empujar unidades entre decisiones, por lo que se vuelve a planificar cada turno.
Una observación nueva de tormenta invalida también la caché del turno actual.

Los pulsos del motor descuentan 3 puntos y empujan como máximo una celda por
pulso, sin acumular tormentas superpuestas. Su intervalo es 0,85 segundos frente
a ticks de 0,12 segundos. Sin conocer la fase del pulso, se usa este proxy:

`pulsos_estimados = ticks_expuestos / (0,85 / 0,12)`

Se separan `pulso_estimado = 3 × pulsos_estimados` y
`margen_empuje = 5 × pulsos_estimados`. El segundo término reserva el costo de
una posible celda de recuperación cara por empuje. **Es una penalización de
incertidumbre, no un débito observado ni una cota matemática de todo desvío futuro.**
La fase del pulso, movimientos futuros y encuentros desconocidos pueden producir
un resultado diferente. Los pulsos y el empuje nunca se mezclan con el contador
del movimiento nominal como si ya hubieran ocurrido.

La exposición aproxima la ocupación del destino de cada paso durante 2 ticks
para rovers y 1 para drones. Agrega permanencia para la tarea: 2 ticks por unidad
de hielo, 8 ticks para los cuatro turnos de consumo de un rover y 1 para el
servicio de recarga. Es una planificación con el mapa conocido, no percepción del
estado global o una predicción perfecta de tormentas.

El consumo de restos y la recarga de un aliado se pueden iniciar a distancia
Chebyshev <=1. Se planifica hasta una celda adyacente, sin cobrar un paso ficticio
hasta la posición exacta. La navegación y la evaluación usan esa misma aproximación.
El retorno termina en el perímetro legal de base de distancia <=2.

## Viabilidad, retorno y costo del desvío

La batería inicial es el menor valor entre `UnidadVista.bateria` y el saldo
contabilizado de envíos. Se exige:

`batería - ida_estimada - 2 > 25`

`batería - ida_estimada + combustible_propio_útil - vuelta_estimada - 2 > 25`

Ida y vuelta incluyen movimiento y las dos penalizaciones de exposición. Los
2 puntos son una provisión inicial de coordinación, **no** una afirmación de que
todo protocolo cueste exactamente dos puntos. Los cobros reales siguen pasando
por la API y el control del saldo de roles. El presupuesto se reevalúa al aceptar
y al ejecutar; un objetivo puede rechazarse aunque tenga alta ganancia.

El retorno nunca se rebaja con un factor arbitrario 0,15/0,35 para certificar
viabilidad. Solo en la **comparación marginal de utilidad** se descuenta el
retorno directo que ya era obligatorio para un rover cargado o un recargador.
Un rover vacío paga en su evaluación toda la ida y vuelta. Ese descuento no
reduce la batería exigida para terminar el trayecto completo.

La cuota extraíble es `min(cantidad, capacidad libre)`. En un lote se ordenan los
objetivos por cercanía e ID de posición y se deja de añadir trayectos cuando se
llena la capacidad. No se atribuye ganancia por hielo que no cabe ni se cobra una
visita a una celda del lote que ya no se necesita. El agotamiento y la capacidad
se vuelven a comprobar durante la ejecución.

## Utilidad normalizada y pesos iniciales

La puntuación adimensional es:

`U = wH × hielo_esperado / capacidad + wE × energía_útil / 100 + bono_reactivación`

`    - wC × (movimiento_del_desvío + 2) / 100 - wR × riesgo_del_desvío / 100`

D añade la penalización rival especificada debajo de la tabla de pesos.

La confianza temporal del hielo usa decaimiento exponencial de su fecha original;
es un coeficiente heurístico de frescura, no una probabilidad calibrada. La utilidad
no es una variación exacta del Ratio global: cada agente desconoce el inventario
y gasto globales de los demás.

Los pesos de referencia son wH=1, wE=1,25, wC=1 y wR=1. Una carga completa de
hielo aporta una unidad de utilidad; 100 puntos de energía útil aportan 1,25, y
100 puntos de movimiento restan una. El factor energético inicial da valor al
denominador de gasto y a la continuidad operativa, sin presentarse como un óptimo.
Un aliado detenido que supera 25 % gracias al combustible añade 0,15 de utilidad,
un bono explícito por reactivación. En rescate se añade hasta 0,05 por la carga
del rover indicada en la solicitud (0–5 unidades), preservando el triaje de
recursos en riesgo sin consultar carga oculta.

| Facción / política inicial | wH | wE | wC | wR |
|---|---:|---:|---:|---:|
| A, expansión | 1,30 | 1,125 | 0,85 | 0,90 |
| B | 1,15 | 1,25 | 1,00 | 1,00 |
| C, anillo interno | 1,00 | 1,25 | 1,00 | 1,10 |
| D, flanqueo | 1,00 | 1,25 | 1,00 | 1,00 |

A normaliza sus pesos históricos por (3,8; 1,65; 0,28; 2,6) y conserva los ajustes
de política. D los normaliza por (4,3; 1,8; 0,30; 2,7), aplica la captura rival
estimada al hielo y una penalización de presión de hasta `0,10 × gamma`.
Esta presión es una preferencia táctica adimensional, no batería gastada.
C usa el factor de costo de su política dividido por 0,30 y conserva los límites
de anillo. B incrementa wH para su prioridad recolectora.

Son **pesos iniciales justificados por escala**, sin una nueva calibración RL
acreditada. Los parámetros históricos `chain_bonus`, `chain_radius`,
`storm_penalty` y los límites de espera retirados ya no gobiernan esta utilidad;
se conservan por compatibilidad con configuraciones históricas. La nueva búsqueda
y el A* usan las reglas descritas aquí. Los resultados de entrenamiento anteriores
no certifican la política modificada y deben recalibrarse en su plan experimental.

En la fórmula, ese bono de carga se suma al de reactivación para rescates.

Las pujas A/B/D transmiten `100 × U` cuando U>0. C transmite `-U` como costo neto
normalizado y elige el menor. Ese campo no representa puntos de batería puros ni
un mecanismo de pagos. El rescate valora una recuperación conservadora común de
75 puntos para una solicitud crítica; evita que el orden de recepción de las
propuestas cambie la prioridad por sus cobros en la misma ronda.

## Consumo propio y transferencia

Los restos aportan como máximo 10 o 20 puntos y nunca más que el déficit útil.
Para consumo propio se proyecta el déficit con el movimiento nominal de ida,
sin fingir que el margen incierto de empuje ya se gastó. Para transferir se usa
la batería observada de un aliado crítico visible y a no más de siete celdas
de la posición de consumo. Esa cercanía es una restricción de la estrategia;
el motor no verifica una distancia de transferencia al terminar el consumo.

Se comparan ambas modalidades, incluida la reactivación del aliado. La donación
solo es viable si el donante puede retornar **sin** recibir ese combustible. Se
revalida el modo al llegar. La ejecución utiliza la tupla real `transferir` de la
API del motor, y la confirmación del contrato observa la energía propia o la del
destinatario visible tras terminar. Si el destinatario deja de ser observable,
no se inventa una transferencia confirmada. El fallback del motor si muere el
destinatario puede devolver el combustible al consumidor.

D conserva su rechazo previo del consumo con rivales visibles, bajo cualquier
letra, para evitar depender de la interrupción exclusiva de D. El sesgo residual
del motor descrito en [roles](ROLES_ESTADOS.md) permanece sin modificar la plantilla.

## Búsqueda acotada y calibración separada

La navegación comparte un presupuesto total de 24 expansiones A* por agente
y tick entre todas sus rutas, con costos de paso 1/5 más el proxy de exposición.
Si no alcanza la meta dentro del presupuesto, conserva un prefijo de frontera
y añade una cola directa, cuyo costo también se evalúa. Agotado el presupuesto,
se elige un primer paso por gradiente local de ocho vecinos y se evalúa su cola
directa; no se abre otra búsqueda A* en ese tick. No se afirma
optimalidad global ni una ruta completamente libre de tormentas en todos los casos.
Sin tormentas relevantes se usa la ruta directa. Cada trayectoria tiene hasta
83 pasos en este mapa; la caché privada conserva hasta 64 planes por tick y se
invalida al recibir nuevas observaciones de tormenta.

La selección local considera como máximo ocho vetas y cuatro restos cercanos.
Las subastas mantienen sus límites de candidatos y lotes anteriores. B conserva
su primer destino de despliegue central/cuadrante y continúa después el circuito
de búsqueda. No se consulta hielo oculto, posición global de tormentas ni memoria
de otro agente. Estos límites de trabajo no certifican por sí solos 40 ms.

`verification.energy_scenarios` define siete escenarios de **desarrollo**: veta
pequeña cercana, veta rica distante, desvío con carga, margen de retorno, combustible
cercano, donante con margen estrecho y corredor con tormenta. Emite la descomposición
para cuatro estrategias (28 filas), sin optimizar ni cambiar pesos.
`tests/test_energy.py` contiene escenarios de prueba distintos, con comparaciones
contra acciones del motor; no se carga desde la calibración. Para una calibración
posterior deben fijarse pesos usando solo desarrollo, congelarlos y después ejecutar
las pruebas y el torneo multisemilla. No se presenta esta separación de regresiones
como una demostración estadística de generalización.

## Verificación

```bash
python -m verification.energy_scenarios
python -m unittest tests.test_energy -v
python -m unittest discover -s tests -t . -v
python -m verification.integrity --reference-dir ..
```

Validación local: 139 pruebas aprobadas, incluidas 17 nuevas de energía con subcasos
por facción. Se contrastan pasos normales, entrada/salida de tormenta, solapamiento,
movimiento nulo, pulso y empuje reales. Se comprueban ruta segura, capacidad del lote,
rechazo de inviabilidad, retorno temprano, beneficio de restos, transferencia sin
dejar insolvente al donante, confirmación de transferencia de contrato, desempate de lotes coherente con su
presupuesto, límite total de expansiones, triaje estable por carga de la solicitud
y replanteo al aparecer una tormenta. Las regresiones previas y la entrega individual aislada
siguen pasando. No se modifican el simulador ni la interfaz base oficiales.

Integración adicional: seed 100, 200 unidades, corte en tick 240, Windows,
Python 3.11.9 y Pygame 2.6.1. Las cuatro facciones terminaron sin excepción. La
verificación previa de táctica de D bajo las cuatro letras también pasó; los
28 escenarios de desarrollo se exportaron sin cambiar pesos.

| Facción | Celdas observadas | Máximo interno de decisión (ms) |
|---|---:|---:|
| A | 1946 | 37,75 |
| B | 1464 | 54,22 |
| C | 1641 | 32,21 |
| D | 1715 | 38,89 |

El máximo de B excede 40 ms. Este corte no acredita el requisito reglamentario,
una partida completa, estrés a 400 unidades ni una mejora estadística de Ratio.
Una primera integración de desarrollo mostró picos mayores; antes de publicar se
limitó el presupuesto A* conjunto, en lugar de permitir 24 expansiones por cada
ruta candidata. Las mediciones definitivas de rendimiento y la recalibración
multisemilla conservan sus planes específicos. Los informes y datos históricos
no se regeneran en este cambio.

## Integración posterior de gobernanza (P09)

B aplica ahora la política elegida por Condorcet/Copeland a los pesos normalizados:
expansión favorece hielo; ahorro aumenta costo/riesgo; supervivencia aumenta energía;
repliegue reduce hielo y eleva costo/riesgo. Los multiplicadores y límites están
explicados en [GOBIERNO_RECUPERABLE.md](GOBIERNO_RECUPERABLE.md). La viabilidad
energética y las prioridades obligatorias siguen siendo previas a la utilidad.
Las cifras de la sección anterior corresponden exclusivamente a P08; la integración
P09 registra sus propias mediciones y no recalibra los pesos con el torneo.
