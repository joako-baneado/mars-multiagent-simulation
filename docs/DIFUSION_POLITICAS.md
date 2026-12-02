# Difusión verificable de políticas

P10, rama `feature/difusion-politicas-colectivas`, sobre PR #9 fusionado.
Las cuatro facciones conservan memoria privada y transmiten mediante CommsAPI.
La difusión está incluida en cada archivo individual de estrategia.

## Certificado, versión y vigencia

Cada elección completada conserva un certificado con autoridad original, ronda,
fase, boletas válidas, ganador y tick original de cierre. El receptor vuelve a
validar las boletas y recalcula el resultado al conocer un certificado nuevo.
La evidencia histórica se valida en el cierre original, no en la recepción tardía:
esto permite replicar una decisión sin fingir que sus observaciones son actuales.
El certificado vence 384 ticks después del cierre. Un marco de transporte admite
hasta 32 ticks de demora. Reenviar no modifica las boletas, fecha, autoridad ni TTL.

Se mantiene el orden de P09: generación mayor, prioridad determinista de autoridad,
ronda más reciente. Se rechazan versiones inferiores y términos inferiores a una
autoridad ya conocida, incluso si el certificado viejo coincide con la caché.
Una repetición exacta de un certificado previamente validado evita repetir los
cálculos de elección; solo cuenta como duplicado. No renueva el TTL, la fecha de
adopción ni el presupuesto de difusión espontánea. Un camino más corto puede
reducir su contador de saltos. El resultado directo del líder tiene distancia cero.

Se exige identidad de aliado de la misma facción según el emisor real de la API.
Los relés transportan el certificado; no suplantan al moderador para emitir CFP o
renovar autoridad. No hay firmas criptográficas ni tolerancia a agentes bizantinos:
se conserva el modelo de agentes honestos de P09. Una autoridad histórica recibida
no se convierte en un lease nuevo; la sucesión sigue usando las fechas originales.

## Transporte acotado y reparación

| Canal | Regla |
|---|---|
| Consejo | Conserva RESULTADO directo de P09, máximo dos intentos de gobierno por decisión. |
| Relé local | Cada adopción intenta contactar como máximo dos vecinos visibles; el emisor previo ocupa un contacto. Solo usa IDs percibidos localmente. Un fallo consume ese intento. |
| Adjuntos | Mensajes ACL directos existentes pueden llevar `_politica`. Máximo dos adjuntos preparados por decisión y uno por destinatario/versión cada 48 ticks; tabla de hasta 64 destinatarios. Los helpers colectivos no se modifican. |
| Consulta | Cada unidad recorre las ocho direcciones del consejo. Empieza en tick 24 + ordinal % 24, con destino inicial escalonado por ID. Consulta cada 24 ticks sin certificado vigente y cada 48 con él. Incluye su versión conocida para evitar respuestas iguales. |
| Respuesta | Solo si la versión difiere y existe certificado vigente. Cola deduplicada de 32 solicitantes, hasta 96 ticks. Repara también desde réplicas que llegaron al límite de saltos. |

Los relés espontáneos y los adjuntos incrementan saltos hasta un máximo de tres;
una réplica en tres saltos deja de propagar espontáneamente. Puede responder a una
consulta pagada explícita manteniendo el contador en tres: el límite corta el
flooding, no la reparación solicitada. El TTL original nunca se reinicia. Así, la
muerte del líder no inutiliza una última réplica que alcanzó ese límite.

Consultas, respuestas y relés comparten **un solo intento adicional por unidad y
decisión**, separado de los dos intentos de gobierno. Las consultas vencidas tienen
prioridad; después se atiende la cola y finalmente el relé espontáneo. Un envío
fallido no inventa entrega y se recupera mediante consultas posteriores. Se respetan
saldo efectivo y prioridades de rol: retorno, consumo, fase final y batería crítica
pueden suspender comunicaciones opcionales. Recibir una política no requiere enviar.

El motor cobra 0,5 puntos porcentuales a cada extremo por mensaje directo.
El adjunto mantiene ese mismo envío y costo; no se atribuye un ahorro contrafactual
sin comparación experimental. Se preserva íntegro el contenido original de tareas,
hallazgos y reservas. Los auxiliares espaciales no interpretan `_politica` como
observación. El parser separado aplica la misma validación de certificados.

## Plazo y comportamiento sin conectividad

Un solicitante sin certificado recorre todas las direcciones en como máximo
8*24 = 192 ticks, suponiendo decisiones con cadencia normal, energía y presupuesto
para enviar. Con certificado vigente, el ciclo máximo es de 384 ticks. Una cola de
32 respuestas puede necesitar hasta 72 ticks con un rover que decide cada dos ticks
y reserva turnos para sus propias consultas; su vencimiento de 96 evita descartarla
antes por esa cadencia. El caso de prueba con cola completa exige atender los 32.
Estos plazos presuponen entregas exitosas y una réplica que puede comunicar y
conserva o recibe certificados vigentes durante la reparación. No garantizan
adopción con pérdida indefinida, todas las réplicas muertas, sobrecarga persistente,
certificados ya vencidos ni agentes que no pueden gastar batería. Con elecciones
periódicas, versiones consecutivas pueden coexistir durante su propagación.

Desde tick 96, quien carece de certificado vigente usa la política conservadora
local: ahorro en A/B/D y anillo interno en C. Retiene la versión conocida para
rechazar retrocesos. Una versión nueva válida sustituye ese modo al reconectar.
La fase final percibida tiene prioridad inmediata y no puede ser revertida por
un resultado ordinario. El quorum insuficiente de P09 sigue sin fabricar elección;
el fallback por falta de información es ahora una transición local distinta.

## Medición y pruebas

`verification.policy.PolicyObserver` observa fuera de las estrategias:
versión electa más reciente, versiones conocidas por unidad viva, adopción vigente
por rol, fracción que no alcanzó la última versión, demora desde cierre original y
costo real registrado alrededor de llamadas a la API. No oculta a unidades sin
memoria ni a las que dejaron de comunicar por seguridad. Distingue energía de
mensajes dedicados de energía de mensajes existentes con adjunto. API True no
prueba por sí solo supervivencia o entrega al receptor. No inyecta conocimiento
en las decisiones. El benchmark añade `policy_adoption` a cada facción.

```bash
python -m unittest tests.test_policy_dissemination tests.test_policy_observer -v
python -m unittest discover -s tests -t . -v
python -m verification.policy_scenarios --output difusion.json
python -m verification.integrity --reference-dir ..
```

La batería completa suma 165 pruebas. Incluye entrega a 50 miembros de tres roles,
partición y recuperación, incorporación tardía tras muerte del líder, rotación
hasta la última réplica superviviente (incluso a tres saltos), cola llena, versiones
viejas frente a autoridad nueva, duplicados sin refrescar fechas, certificados
alterados, identidad extranjera, límites de salto, preservación de hallazgos con
adjunto, costo API y cambios reales de pesos/cooldowns en un miembro no consejero de B.

Los escenarios controlados fijan posiciones y usan costos y bandejas del motor
original. Después de la primera elección congelan elecciones posteriores para
medir una única versión, sin confundirla con una versión recién emitida. En los ocho
casos (A/B/C/D, con/sin partición de rover_29 hasta tick 120), los 50 miembros
alcanzan esa versión al tick 180. No se considera esto un torneo ni una mejora de Ratio.
Las pérdidas de la partición ocurren después del cobro real en ambos extremos.

| Estrategia | Demora máxima sin/con partición (ticks) | Energía dedicada sin/con partición |
|---|---:|---:|
| A | 44 / 58 | 351 / 352 |
| B | 60 / 76 | 334 / 335 |
| C | 60 / 76 | 334 / 335 |
| D | 60 / 76 | 334 / 335 |

La energía suma puntos porcentuales en emisor y receptor de los mensajes dedicados
de difusión durante los 180 ticks. No incluye gobierno ni otros protocolos.


La validación con movimiento real y sus límites se registran a continuación; los
informes y resultados históricos permanecen sin regenerar. P11/P12 conservan la
validación reglamentaria de 400 unidades y el presupuesto estricto de latencia.

## Integración con movimiento real

Semilla 100, rotación 0, 200 unidades y corte en tick 240, Windows/Python 3.11.9,
Pygame 2.6.1. El observador añade costo a las llamadas que instrumenta; los tiempos
son observaciones de esta máquina, no una garantía de tiempo real.

| Facción | Vivas | Con última versión | Sin última versión | Demora máxima observada (ticks) | Energía de mensajes dedicados | Máximo interno (ms) |
|---|---:|---:|---:|---:|---:|---:|
| A | 42 | 34 | 19,05% | 34 | 321 | 97,19 |
| B | 41 | 4 | 90,24% | 98 | 254 | 128,98 |
| C | 47 | 25 | 46,81% | 84 | 345 | 81,66 |
| D | 40 | 26 | 35,00% | 46 | 279 | 99,87 |

Todas las unidades vivas conservaban algún certificado vigente; esto no equivale
a tener la última versión. Las elecciones siguen ocurriendo durante la partida:
por ejemplo, B emitió la última ronda en tick 214 y su ventana de votos de 20 ticks
dejó muy poco tiempo de entrega antes del corte. Se reporta la fracción que aún
conserva otra versión en lugar de excluirla del denominador. Las demoras máximas
de la tabla incluyen versiones anteriores aún conservadas, no solo la más reciente.

Los máximos exceden 40 ms. Una integración anterior de desarrollo, ejecutada junto
a pruebas, llegó hasta 166,77 ms; motivó limitar adjuntos por destinatario y evitar
recontar certificados idénticos. La ejecución final sigue incumpliendo ese umbral.
P12 debe medir y resolver el presupuesto de latencia; P10 no lo acredita ni atribuye
una mejora competitiva a estos cambios. Tampoco es una partida completa o el ensayo
reglamentario de 400 unidades. Los escenarios de una versión congelada prueban
reparación; esta fotografía de versiones continuas muestra su límite práctico.
