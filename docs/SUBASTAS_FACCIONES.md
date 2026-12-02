# CNP en las cuatro facciones

Rama: `feature/subastas-cuatro-facciones`. Base: PR #4 fusionado.

## Cobertura funcional

| Facción | Hielo | Restos | Rescate |
|---|---|---|---|
| A | Puja de utilidad, veta individual | Puja de necesidad y ruta | Recargadores con carga disponible |
| B | CNP selectivo, vetas de al menos 3 unidades en descubrimiento | CNP selectivo, restos de 20 unidades en descubrimiento | CNP entre dos recargadores conocidos |
| C | CNP de costo por lotes de 1–4 vetas | CNP de costo por resto | CNP de triaje, también para rovers sin hielo |
| D | Mercado `hielo_sigilo` | Mercado `soporte_carrona` | CNP, también para rovers sin hielo |

La matriz automatizada utiliza dos postores válidos por cada una de las doce
combinaciones. Observa CFP, PROPOSE, ACCEPT_PROPOSAL y REJECT_PROPOSAL enviados
mediante la CommsAPI original, con su descuento energético real. El ganador se
mueve y extrae, consume restos o recarga al rover mediante acciones del motor.
El perdedor elimina su propuesta, registra el rechazo y respeta la reserva recibida.
Las pruebas de descubrimiento de B/C verifican además que se emiten CFP reales
desde la decisión ordinaria del explorador, antes de cualquier adjudicación.

## Decisiones y límites

Cada administrador selecciona hasta dos candidatos a partir de su propia agenda
de contactos percibidos. Se descartan direcciones con observación de más de 40
ticks o estado incompatible. El orden de preselección usa distancia e ID. Solo
pueden responder los destinatarios efectivos del CFP, una vez por conversación.
Hay como máximo dos rondas activas por administrador, sin objetivos solapados.
Las conversaciones de las cuatro facciones distinguen la tarea para evitar colisiones al abrir
dos rondas diferentes en el mismo tick.

La puja considera distancia, batería y tormentas conocidas por el postor. En hielo
también intervienen cantidad extraíble y carga libre; en restos se exige carga
vacía y se considera la necesidad energética; en rescate se exige carga de recarga
y viabilidad de ida y retorno. D conserva su término de presión rival; C conserva
su evaluación de ruta por lotes. Son heurísticas, no una certificación del costo
energético exacto. El [modelo de utilidad y energía](UTILIDAD_ENERGIA.md)
explica ahora la descomposición de ida, retorno, exposición y ganancia útil.

Las rondas de recursos cierran tras 4 ticks; las de rescate, tras 3. Pueden cerrar
antes cuando respondieron todos los destinatarios. A/B/D eligen mayor utilidad,
después mayor batería y menor ID. C elige menor costo, después mayor batería y
menor ID. Se rechazan valores no finitos, baterías fuera de [0,100] y propuestas
que no contienen el campo de puntuación del protocolo (`bid` o `cost`).

El fallo de un envío al ganador prueba al siguiente postor válido. ACCEPT crea
una adjudicación provisional; la adopción requiere el acuse pagado de reserva.
Si falta en 6 ticks se cancela el contrato huérfano. Los contratos y sus reservas
duran como máximo 120 ticks, con cancelación y liberación por fracaso o término.
Una ronda sin propuestas no inventa ganador y puede volver a intentarse mediante
los filtros ordinarios de descubrimiento/auxilio. La exclusión y las limitaciones
bajo desconexión siguen descritas en [reservas](RESERVAS_TAREAS.md).

B conserva la selección agresiva de vetas ricas y el máximo de dos destinatarios;
sus descubrimientos ya no usan asignaciones directas como sustituto de subastas.
Cuando solo se conoce un candidato de recursos, la ronda sigue pasando por CFP,
PROPOSE y ACCEPT. El auxilio sin dos recargadores conocidos conserva el REQUEST
acotado y correlacionado del plan de rescates. `disable_cnp` permite probar esa
ruta de REQUEST separadamente en las cuatro facciones.

El ciclo de contratos se incluye dentro de `equipoB.py` para mantener la entrega
individual autocontenida. No se importan estrategias de otras facciones ni se
agrega una dependencia externa. La memoria de cada unidad sigue siendo privada;
las estadísticas agregadas se emplean solo para evaluación.

## Denominación y evidencia

C implementa CNP por lotes basado en costo. Se retiraron de su código activo las
afirmaciones de Vickrey, segundo precio y puja veraz: no existen transferencias
ni un mecanismo que permita esas garantías. La ontología pasa a `cnp-bundle`,
las funciones y contadores usan `cnp` y el resumen de profiling exporta `cnp`.
El benchmark y las pruebas consumen este nuevo nombre; no hay alias que presente
la implementación actual como Vickrey. Los resultados JSON y el informe/PDF
históricos corresponden al código anterior y conservan sus nombres originales;
su regeneración y corrección integral siguen pendientes en los planes de entrega.

El benchmark rápido ahora exige CFP de lotes efectivos para C: un contador de
boletines INFORM ya no satisface esa comprobación. Esta comprobación no sustituye
la matriz completa de pruebas ni acredita las seis sesiones de la rúbrica.

## Verificación

```bash
python -m unittest tests.test_auctions tests.test_contracts tests.test_reservations tests.test_rescues -v
python -m unittest discover -s tests -t . -v
python -m verification.integrity --reference-dir ..
python benchmark_torneo.py --quick
```

La matriz cubre adjudicación y ejecución, rechazo aplicado, desempates, propuestas
tardías, cierre sin propuestas, ganador muerto antes del ACCEPT, acuse ausente,
puntajes inválidos y preselección acotada con contactos caducados. Las regresiones
de contratos y reservas antes limitadas a A/C/D también se ejecutan ahora para B;
el consumo remoto de restos se verifica para las cuatro facciones.

Validación local: 86 pruebas aprobadas, Windows, Python 3.11.9 y Pygame 2.6.1. La integración aislada
por archivo y el cotejo con las plantillas originales se mantienen en la suite.
El benchmark rápido a 200 unidades completó la simulación hasta su corte en tick
1400, pero **falló** su aserción de latencia: C registró **41,21 ms** máximos,
superando 40 ms. No se afirma latencia reglamentaria, mejora de Ratio ni evaluación
completa a 400 unidades. Ese fallo se conserva visible para el plan de rendimiento.
