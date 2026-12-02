# Reservas de tareas distribuidas

Rama: `fix/reservas-tareas-distribuidas`. Base: PR #3 fusionado.

Los rovers podían elegir la misma veta pequeña cuando empataban en distancia.
Además, cada administrador adjudicaba sin conocer los contratos emitidos por
otros y registraba una reserva incluso si el envío al ganador había fallado.

## Propiedad y comunicación

Las cuatro facciones mantienen reservas privadas de hielo, restos y rescates.
Cada registro identifica gestor, titular, conversación, versión, vencimiento
y claves de tarea. Se admite un titular por clave: no se presupone cooperación
simultánea en una veta. Los lotes CNP de C se aceptan completos o se rechazan;
no se adquieren parcialmente sus celdas cuando existe un conflicto.

Se resuelven dos casos distintos:

- Sin una reserva conocida, las unidades que se ven usan distancia e ID como
  prioridad determinista. Los objetivos ya seleccionados también se revalidan.
  La guarda final cubre extracción y consumo que saltan la selección normal.
- Entre administradores, las reservas de contratos preceden a intenciones locales;
  después se ordenan por gestor, conversación y titular. Al conocer una reserva
  preferida, el perdedor abandona su contrato antes de emitir otra acción de tarea.

Los anuncios usan INFORM con ontología `task-reservations` mediante la API
original. Se envían como máximo a dos destinatarios por anuncio; los avisos de
conflicto tienen cooldown de 8 ticks por pareja de reservas. Un aliado cooperativo
puede retransmitir conocimiento recibido, conservando versión y vencimiento
originales. Solo gestor o titular pueden autorizar la liberación de su reserva.
No existe un diccionario compartido de recursos, solicitudes o asignaciones.

Las intenciones locales duran 12 ticks y se renuevan cada 8 mientras se ejecutan.
Los contratos duran como máximo 120 ticks. La liberación se refiere a una identidad
y versión concretas; un mensaje antiguo no puede borrar una renovación ni una
asignación distinta. Los cierres duran 240 ticks para evitar resurrecciones por
reproducción de mensajes. Las reservas vencidas se descartan localmente.

## Adjudicación y recuperación

Un ACCEPT enviado no constituye prueba de recepción: el motor puede devolver
True aunque el receptor muera al descontar batería. El administrador guarda una
adjudicación provisional, sin presentarla como reserva confirmada. El titular
adopta el contrato y envía su reserva como acuse explícito.

El administrador espera hasta 6 ticks por ese acuse. Si falta o llega tarde,
retira la adjudicación y envía una liberación al posible titular. El receptor
cancela el contrato huérfano; un acuse posterior no lo revive. Si un envío devuelve
False, se intenta el siguiente postor disponible y solo se cuentan los envíos
efectivos. Un rechazo sin ganador no inventa una reserva anónima con TTL.

No se abren subastas solapadas del mismo administrador, incluidas las del mismo
tick. Se comprueban de nuevo recursos reservados al adjudicar y al ejecutar.
Finalizar, fallar, cambiar de tarea o vencer provoca liberación o expiración.
Si muere un titular sin avisar, el plazo permite recuperar su tarea sin consultar
su estado remoto. El rescate REQUEST también respeta las reservas conocidas de
otros recargadores. El [CNP de las cuatro facciones](SUBASTAS_FACCIONES.md)
completa ahora las subastas de B y las de restos de C.

## Alcance de las garantías

Con niebla de guerra y mensajes asíncronos no puede prometerse exclusividad global
instantánea entre agentes desconectados. Dos adjudicaciones cruzadas pueden
producir una acción transitoria antes de intercambiar reservas. Las pruebas
comprueban convergencia tras la entrega de esos mensajes y recuperación por plazos
si faltan. No se emplea estado global gratuito para ocultar esa limitación.

El desempate visual es conservador: la percepción oficial no revela la carga
de los aliados. No se finge conocer su capacidad libre ni su objetivo oculto.
Se reutilizan contactos y ocupaciones calculados en la memoria de cada unidad,
con invalidación al cambiar reservas; no se comparte información entre agentes.

El campo heredado `duplicados_evitados` permanece en cero por compatibilidad:
rechazar una propuesta no demuestra que se evitó un viaje. Los conflictos locales
se cuentan en `conflictos_reserva` por agente, que tampoco equivale a distancia
ahorrada. Las comparaciones de trayectorias y eficiencia corresponden al plan
de experimentos reproducibles.

## Verificación

```bash
python -m unittest tests.test_reservations -v
python -m unittest discover -s tests -t . -v
python -m verification.integrity
python -m verification.audit_scenarios
python benchmark_torneo.py --quick
```

Las regresiones usan la CommsAPI original con costo real. Cubren ambos órdenes
de decisión en empates, extracción/consumo coincidentes, expiración por muerte,
liberación al retornar, versiones/reproducciones, dos gestores con adjudicaciones
cruzadas, lotes atómicos, fallo del primer ganador, acuse ausente/tardío, emisor
no autorizado y retransmisión que conserva el TTL. Las pruebas de rescate ahora
identifican AGREE por su performativa, sin confundirlo con los nuevos anuncios.

En la ronda CNP mínima de rescate se mantienen cuatro envíos del solicitante;
el total de la ronda pasa a nueve mensajes al incluir acuse de reserva y aviso
al otro vecino. Se conserva el cobro de cada emisor/receptor: no se oculta ese costo.

Las plantillas oficiales, informes PDF y resultados experimentales anteriores no
se modifican. La integración rápida a 200 unidades con corte en tick 1400 no
acredita un torneo reglamentario ni el límite de latencia con 400 unidades.

Validación local: 74 pruebas aprobadas (17 nuevas de reservas), Windows,
Python 3.11.9 y Pygame 2.6.1. Integridad y comprobación de whitespace correctas.
El benchmark rápido terminó sin errores, pero registró 57,60 ms máximos en B;
no se declara cumplida la latencia estricta. Su estudio permanece en el plan
de rendimiento con mediciones controladas. Esta corrección incorpora un costo
comunicacional real que deberá incluirse en las ablaciones posteriores.
