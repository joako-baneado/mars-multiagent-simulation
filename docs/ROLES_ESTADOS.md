# Roles activos y estados confirmados

Rama: `fix/roles-estados-obligatorios`. Base: PR #6 fusionado.

## Actividad antes de la fase final

Los exploradores de A/B/C/D repiten sus circuitos en lugar de entrar en espera
permanente tras el primer barrido. C vuelve a recorrer el anillo elegido por su
política, sin excluir definitivamente exploradores por índice o por haber terminado
el circuito. A/B/D conservan sus generadores de patrulla y su identidad espacial.
Las políticas pueden cambiar rutas y utilidades, pero no desactivar el rol antes
de la fase final del entorno.

Los rovers sanos sin recurso conocido continúan buscando después de los antiguos
límites de tick. Utilizan un circuito privado de 16 puntos del mapa, con rotación
determinista por ID y avance al alcanzar cada punto. No se consulta un mapa de
cobertura global. La selección energética posterior unifica la búsqueda de respaldo en este
circuito; B conserva además su primer destino de despliegue. La búsqueda
continua sustituye la espera terminal sin objetivo. Ante un conflicto de reserva,
un rover vacío y sano puede continuar buscando sin ejecutar la tarea ajena.

B ya no utiliza cuotas de hielo para retirar unidades ni mantiene una élite que
abandona tareas por un modo de reposo. Se retiraron sus límites de cuota y la
dependencia estratégica del acumulador compartido de hielo en base. Su gobierno
colectivo sigue pendiente del plan correspondiente: estas FSM no se presentan
como un mecanismo de elección social.

## Prioridades y saldo efectivo

Las cuatro facciones aplican las siguientes prioridades:

1. Un rover con batería <=25 %, o ya detenido esperando recarga, solicita auxilio
   mediante el protocolo acotado y emite `solicitar_recarga` o `esperar`. Los
   contratos y la presencia de hielo no autorizan extracción o movimiento en ese estado.
2. Un dron con margen de retorno insuficiente vuelve a base. Se usa ahora el umbral
   `25 + retorno energético estimado + 2`, además del umbral obligatorio.
   El retorno se mantiene hasta que el motor confirma recarga a 100 % y, para el
   recargador, carga de servicio disponible. El [modelo de utilidad y energía](UTILIDAD_ENERGIA.md) separa el movimiento
   nominal de los riesgos de pulso y empuje; no certifica energía suficiente
   ante tormentas o empujes desconocidos.
3. El recargador registra el servicio efectivamente realizado y vuelve a reponer
   su carga antes de admitir otra misión. Sin misión, se dirige a base; si está
   cargado y sano, ese traslado puede interrumpirse para aceptar un rescate válido.
4. Un rover con carga llena retorna y deposita antes de consumir restos opcionales.
   En fase final también retorna con carga parcial. La batería crítica conserva
   prioridad: el motor no permite depositar a un rover detenido esperando recarga.
5. Un dron en fase final vuelve a base y recarga si hace falta; un rover vacío
   espera o evade tormentas, sin emprender una búsqueda nueva.

El saldo se actualiza con cada envío directo y con los helpers de comunicación.
Antes de emitir la acción se reevalúa ese saldo, pues `UnidadVista` representa el
inicio de la decisión y no cambia cuando la API cobra un mensaje. Los envíos
opcionales no pueden consumir el margen de batería baja o de retorno. Se permiten
los mensajes necesarios de auxilio del rover y las notificaciones terminales con
el piso energético del protocolo. Un dron crítico ya no gasta su último margen
en contestar negativas a múltiples solicitudes.

Los efectos ya observados de un contrato —hielo extraído, combustible incorporado
o carga de recarga utilizada— se confirman antes de cancelar por retorno o por
entrada en fase final. Un servicio completado no se registra como fracaso solo
porque después corresponde volver a base.

## Tabla de estados y transiciones

Las cuatro estrategias, incluida B, tienen estados explícitos por rol. Los
selectores internos producen acciones candidatas; el estado y el contador de
transiciones se confirman una sola vez sobre la acción final, tras comprobar
seguridad y reservas. Viajar a un recurso no se etiqueta como extraerlo o consumirlo.

| Rol | Estado confirmado | Condición / acción | Salida habitual |
|---|---|---|---|
| Rover | `EXPLORANDO` | Movimiento de búsqueda sin recurso adjudicado | Objetivo descubierto o batería crítica |
| Rover | `YENDO_HIELO` | Movimiento hacia una veta reservada/contratada | Llegada, agotamiento o cancelación |
| Rover | `RECOLECTANDO` | Acción `extraer` | Más extracción, retorno o cambio de tarea |
| Rover | `YENDO_RESTOS` | Movimiento hacia restos | Consumo, desaparición o cancelación |
| Rover | `CONSUMIENDO_CARRONA` | Iniciar consumo o esperar que termine | Efecto confirmado por el motor |
| Rover | `RETORNANDO` | Movimiento hacia base con carga | Depósito o auxilio |
| Rover | `DEPOSITANDO` | Acción `depositar` en base | Búsqueda o espera final |
| Rover | `ESPERANDO_RECARGA` | Solicitar recarga o continuar detenido | Batería restaurada |
| Rover | `EVADIENDO` | Evasión táctica previa de D o evasión final sin carga | Nueva selección segura |
| Rover | `OCIOSO` | Espera transitoria que no habilita búsqueda | Revalidación posterior |
| Rover | `ESPERA_FINAL` | Espera sin carga en fase final | Evasión si corresponde |
| Explorador | `PATRULLANDO` | Movimiento de patrulla | Repetir circuito o retornar |
| Explorador | `RETORNANDO_BASE` | Retorno obligatorio | Recarga |
| Explorador | `RECARGANDO_BASE` | Acción `recargar_en_base` | Patrulla a 100 % o espera final |
| Explorador | `ESPERA_FINAL` | Espera en base durante fase final | Recarga si corresponde |
| Recargador | `EN_ESPERA` | Sin misión, cargado y en base | Solicitud válida |
| Recargador | `REUBICANDO_BASE` | Traslado sin misión y con carga disponible | Misión válida o llegada a base |
| Recargador | `EN_RESCATE` | Desplazamiento de misión o `recargar_aliado` | Servicio, fracaso o retorno seguro |
| Recargador | `RETORNANDO_BASE` | Retorno obligatorio por batería/carga/fase final | Recarga |
| Recargador | `RECARGANDO_BASE` | Reponer batería y carga de servicio | Espera o fase final |
| Recargador | `ESPERA_FINAL` | Espera segura al finalizar | Recarga si corresponde |

El estado describe la decisión de la estrategia; el motor conserva sus propios
estados físicos (`activo`, `consumiendo`, etc.). Los tests también ejecutan acciones
en el motor para comprobar que la etiqueta no sustituye un efecto real.

## D: táctica antes del consumo y sesgo residual del motor

CUERVO decide antes de consumir si prioriza una veta cercana ganable o evita
comprometerse con restos mientras observa rivales. Esta decisión usa percepción,
reservas y `paso_alejarse`, bajo cualquiera de las letras A/B/C/D. Ya no utiliza
interrupciones tácticas de un consumo iniciado para conseguir una oportunidad
que las demás letras no tienen. El profiling publica `tactica_previa`, sin
contadores `hook_d`. El benchmark comprueba selección previa con las cuatro letras.

**La plantilla oficial conserva un sesgo reproducible.** En `_tick_logico`, un
rover de la letra D que está consumiendo y ve rivales recibe una llamada de decisión;
después el motor hace `continue` antes de procesar el decremento del consumo.
Si la estrategia emite `esperar`, ese turno no avanza el consumo. En las demás
letras el motor procesa directamente el consumo, sin consultar a la estrategia.

La prueba `test_official_letter_d_consumption_bias_is_explicitly_reproduced`
inicia un consumo real y presenta un rival: en un turno se descuenta un tick para
A/B/C y cero para D. No se usa `expectedFailure`, no se modifica la plantilla y
no se cuenta esa comprobación como una corrección del motor. Elegir antes del
consumo reduce la exposición a rivales ya visibles, pero no evita que aparezcan
después. Por ello no se afirma paridad del consumo disputado ni cumplimiento de
la batería crítica cuando el motor ni siquiera consulta al agente. Las rotaciones
y los casos disputados deben mantenerse separados en la evaluación experimental.

## Verificación

```bash
python -m unittest tests.test_roles -v
python -m unittest discover -s tests -t . -v
python -m verification.integrity --reference-dir ..
```

Validación local: 122 pruebas aprobadas (16 nuevas de roles con múltiples subcasos),
Windows, Python 3.11.9 y Pygame 2.6.1. La matriz incluye estrategias bajo las cuatro
letras, búsqueda prolongada, repetición de patrulla, retorno hasta recarga real,
umbral 25 % y 24,5 %, fase final, rescate y reposición de carga, extracción/consumo
con estados distintos de viaje, y cruce del umbral por comunicaciones terminales.
Las regresiones de contratos, rescates, reservas, memoria y entrega aislada se
mantienen. Se conserva el cotejo de las plantillas originales por hash.

Integración adicional a 200 unidades, seed 100 y corte en tick 240: las cuatro
estrategias terminaron sin excepción y registraron transiciones confirmadas.

| Facción | Celdas observadas | Exclusivas de exploradores | Transiciones distintas | Máximo interno de decisión (ms) |
|---|---:|---:|---:|---:|
| A | 1721 | 633 | 43 | 54,31 |
| B | 1350 | 234 | 46 | 65,48 |
| C | 1274 | 229 | 33 | 31,27 |
| D | 1581 | 397 | 41 | 43,02 |

Es un corte de integración, no una comparación estadística con planes anteriores
ni una partida reglamentaria. A/B/D superaron 40 ms; esos resultados se conservan
como pendientes del plan de rendimiento.

No se acredita latencia <40 ms ni mejora de Ratio. La política activa cambia los
costos y las trayectorias, y requiere nuevas mediciones. Los parámetros históricos
de espera de exploradores ya no autorizan retirar el rol; el entrenamiento, los
resultados y el informe históricos deben reevaluarse en sus planes específicos.
