# Solicitudes de rescate fiables

Rama: `fix/solicitudes-rescate-fiables`. Base: PR #2 fusionado.

Las cuatro facciones activaban una espera antes de saber si su solicitud se había
enviado. No tenían un plazo completo de confirmación/servicio y aceptaban AGREE
o FAILURE de conversaciones antiguas. Los recargadores podían admitir tareas
inviables o fallar sin avisar al intento correcto.

## Protocolo

Cada rover guarda un incidente privado durante un episodio de batería baja.
Cada intento tiene su propia conversación. Los estados son `pendiente`,
`esperando_agree`, `confirmado` y `sin_presupuesto`.

- Un helper que devuelve None no activa espera ni consume el presupuesto de
  mensajes enviados; se puede volver a intentar después de 24 ticks.
- Un envío exitoso espera AGREE hasta 16 ticks. El silencio permite un nuevo
  intento respetando el cooldown. Una confirmación válida tiene un plazo máximo
  de servicio de 120 ticks desde la solicitud original.
- La respuesta debe coincidir con incidente, conversación, rover y rescatador
  esperado. En CNP, el rescatador esperado es el ganador adjudicado.
- Un AGREE repetido no renueva el plazo. Repetir REQUEST no duplica la misión;
  puede reenviar una confirmación tras 8 ticks. Un intento más reciente del mismo
  incidente se vincula a la misión existente sin ampliar su duración.
- FAILURE libera la espera del intento vigente. Los avisos tardíos se ignoran.
  Una negativa explícita excluye ese recargador durante 48 ticks y permite
  contactar por unicast a otra alternativa conocida por percepción o mensajes.
  Si no se conoce ninguna, se respeta el cooldown antes de volver a buscar;
  no se inventa disponibilidad remota ni se insiste en el rechazado inmediatamente.
  La muerte de un recargador se detecta por restos observados localmente o, si está
  fuera de visión, mediante el plazo de servicio. No se consulta información oculta.
- Al recuperar batería y estado activo, termina el episodio. El recargador confirma
  el uso de su carga y vuelve a su lógica normal de retorno/recarga en base.

Los paquetes conservan `performative`, `sender`, `conversation_id`, `ontology` y
`content`. Las solicitudes incluyen `incidente`, `rover_id`, `pos`,
`solicitado_tick` y `vence_rescate`. Las confirmaciones/fallos conservan el mismo
incidente y conversación. Las solicitudes vencidas, mal formadas o de otro emisor
no crean una misión. Se retienen cierres 240 ticks; las solicitudes originales
siguen vencidas después de esa retención.

## Energía y admisión

El rover puede emitir como máximo seis mensajes de auxilio con costo por episodio:
3 puntos de batería de emisor. Una subasta cuenta sus CFP y ACCEPT/REJECT dentro
de ese mismo límite; una ronda con dos candidatos reserva cuatro envíos. Sin
destinatario no hay consumo, pero sigue aplicándose el cooldown.

Un saldo local por decisión descuenta emisiones directas exitosas antes de otra
respuesta de auxilio. No se emite auxilio con saldo de 1,5 o menos. Esto evita
que varias negativas en el mismo turno agoten una batería crítica. No limita el
costo de mensajes entrantes: el motor lo cobra antes de entregar la percepción.
Otros gastos de movimiento, exposición o mensajería ajena al auxilio conservan
sus mecánicas originales; no se promete una reserva energética global inmutable.

El dron no acepta una segunda misión incompatible ni una misión sin recargador,
con batería baja, en fase final o con presupuesto de ruta insuficiente. La
estimación considera ida, retorno, reserva de batería, mensajería y tormentas
conocidas; se revalida durante el viaje. No garantiza conocer tormentas futuras
ni un costo óptimo exacto: la calibración de utilidad corresponde a su propio plan.

Se conserva CNP de rescate en A/C/D. Si el ganador rechaza o falla, el resultado
CNP correlacionado libera la espera del solicitante. B utiliza REQUEST directo;
su implementación CNP sigue pendiente. El retorno de estado del contrato usa su
canal existente, evitando una segunda notificación de fallo innecesaria.

## Verificación

```bash
python -m unittest tests.test_rescues -v
python -m unittest discover -s tests -t . -v
python -m verification.integrity
python -m verification.audit_scenarios
python benchmark_torneo.py --quick
```

Las pruebas usan la CommsAPI, percepción, descuentos y acciones del motor original.
Las pérdidas de AGREE se simulan después del cobro real de envío/recepción.
Cubren llegada tardía de recargadores, silencio, muerte visible/remota, solicitudes
simultáneas, mensajes duplicados/antiguos, vencimientos, inviabilidad, fallo de ACK,
presupuesto crítico, rondas CNP y recarga efectiva del rover.

La prueba de seis REQUEST sin respuesta verifica 3 puntos de gasto en el rover
y 6 en total entre emisor y receptor. La ronda CNP verifica cuatro envíos del
solicitante. Tras incorporar reservas distribuidas, la ronda mínima completa
incluye nueve mensajes: siete de auxilio/CNP y dos de coordinación de reservas,
con sus costos reales. Véase [reservas de tareas](RESERVAS_TAREAS.md).

El gestor se incluye en cada archivo para conservar las entregas independientes;
no hay registros compartidos de solicitudes ni transferencias gratuitas entre
unidades. Las plantillas oficiales y los resultados experimentales previos no
se modifican. La exclusividad entre varios administradores y las rutas duplicadas
pertenecen al siguiente plan; aquí no se afirma resolverlas.

Validación local: Python 3.11.9 y Pygame 2.6.1 sobre Windows; 57 pruebas
aprobadas, de las cuales 19 comprueban rescates con casos para las cuatro
facciones. Integridad contra las plantillas locales y `git diff --check` correctos.
El benchmark rápido secuencial llegó al corte de 1400 ticks sin errores.
Es una prueba de integración de 200 unidades, no un torneo reglamentario ni
una certificación del umbral de latencia con 400 unidades. Se observó un pico
de A bajo carga concurrente; la evaluación de rendimiento se reserva para su plan
específico, con condiciones de medición controladas.
