# P13 — Evaluación competitiva y experimentos reproducibles

La evaluación usa como referencia `main` en `8bf04fd2650d3ef45da561b3cf6fa0f0d5aa91d6`.
El motor, el enunciado y la plantilla base se cotejaron con los archivos entregados
por el usuario. Las cuatro estrategias conservan los bytes de esa revisión. La
instrumentación y las variantes de diagnóstico viven en `verification/`.

## Criterio competitivo

El enunciado (§2.4) ordena por Ratio, calculado como hielo depositado dividido por
batería consumida. El ranking es final cuando llega a cero el hielo del mapa y
terminan los 30 segundos de fase final con dos tormentas adicionales. Los cortes
se guardan con `ranking = null` y muestran la tabla provisional solo para
diagnóstico. Cada partida completa permite publicar su primer lugar local.
Un bloque por semilla requiere las cuatro partidas completas para comparar
facciones con igual exposición a cada esquina. El resultado oficial corresponde
al torneo externo del curso.

## Reproducción

```bash
python -m pip install -r requirements-simulation.txt
export PYTHONHASHSEED=0 PYGAME_HIDE_SUPPORT_PROMPT=1

python benchmark_torneo.py --full --seeds 100 117 --max-ticks 5000 --output torneo400.json
python -m verification.experiments --from-tournament torneo400.json --output tablas_torneo

python -m verification.experiments --seeds 100 117 --ticks 300 --scenarios normal \
  --no-figures --output ablaciones_normal
python -m verification.experiments --seeds 100 117 --ticks 240 \
  --scenarios tormentas mortalidad --variants base sin_gobernanza \
  --no-figures --output ablaciones_estres
```

El torneo devuelve código 2 si alguna partida queda incompleta y conserva sus
datos. Las dos evaluaciones se ejecutaron en procesos distintos en la misma VM,
cada una secuencialmente con un worker. También se ejecutaron pruebas funcionales
durante parte de la evaluación. El entorno local fue Linux x86-64,
CPython 3.12.14, Pygame 2.6.1 en AMD EPYC 9V74 con cuota de dos CPU. Los tiempos
locales son observaciones bajo esa carga. La acreditación estricta de P12
corresponde al runner Linux de CI documentado. [Detalle de P12](LATENCIA_ESTRICTA.md)

Para regenerar las tablas y figuras desde el JSON, instalar `requirements-analysis.txt`
en un entorno de análisis y ejecutar ambos comandos:

```bash
python -m verification.experiments --from-experiment ablaciones_normal/experimentos.json \
  --output figuras_normal
python -m verification.experiments --from-experiment ablaciones_estres/experimentos.json \
  --output figuras_estres
```

Cada manifiesto registra semillas, rotaciones, escenarios, revisión de las
estrategias, parámetros de A, huellas de las fuentes observadas y entorno. Los
casos guardan el cierre nativo o corte, ranking, cobertura por rol, adopción de
políticas, perfil de latencia y métricas de acciones. Las tablas de pares publican
la diferencia `variante − base`, muestra, media, dispersión y rango. Las semillas
históricas de calibración 11, 22, 33 y 44 se excluyeron y no se recalibraron
parámetros durante esta evaluación. Las semillas 100 y 117 ya estaban en la
historia del proyecto y sirven para reproducir el problema. Una futura decisión
competitiva deberá confirmarse también con semillas reservadas.

## Método de observación

- Las ablaciones cambian una facción, **LA AGENCIA**, con las otras tres
  activas en sus versiones normales. Las parejas comparten semilla, rotación 0,
  escenario y huella inicial. En `sin_filtros` se desactivan los filtros
  configurables de la facción. En `sin_cnp` se desactiva CNP con su flag de
  diagnóstico. En `sin_gobernanza` se desactivan elección y difusión. La
  política queda fija en el valor inicial y la FSM conserva el repliegue obligatorio. Las interacciones cambian
  por diseño. La misma semilla no garantiza sorteos posteriores idénticos.
- El escenario de tormentas empieza con cuatro tormentas adicionales y ejecuta
  la física nativa. El de mortalidad aplica al tick 120 el débito letal del motor
  a los primeros diez rovers vivos por letra. Ese débito entra en el gasto y los
  IDs afectados quedan en el JSON. Cada comparación de estrés usa su propio
  control. Las tablas de estrés sirven como diagnóstico de gobernanza.
- La distancia es euclídea en celdas y se calcula sobre los movimientos
  ejecutados, excluyendo el empuje de tormenta. El solapamiento detecta pasos
  simultáneos de aliados hacia el mismo objetivo de carroña o veta de una
  unidad. Cada grupo de `n` pasos cuenta `n−1` pasos extra. Esta cota de
  coincidencias observables no mide todo un viaje ni equivale a rechazos CNP.
- La extracción se verifica por el aumento de carga. El rescate completado se
  verifica por el consumo de la carga del recargador. La carroña consumida se
  cuenta al finalizar el proceso nativo. El costo ACL sale del cambio real en
  el acumulador de batería, incluido el último débito de una unidad que muere.
  Las trazas ACL guardan la conversación, el resultado informado y el éxito de
  la API. Una recepción posterior depende de que el destinatario haya sobrevivido.
- La comparación competitiva se hace por identidad de facción. Cada rotación
  conserva el orden de procesamiento y el callback adicional de consumo asociado
  a la letra D. Rotar las asignaciones reparte esa exposición. Cambian las
  interacciones y la secuencia de eventos posteriores entre corridas.

## Veredicto de la evaluación local

**No hay ganador general acreditado para la versión evaluada.** Cero de ocho
partidas y cero de dos bloques llegaron al fin reglamentario. Las ocho se
cortaron a 5.000 ticks con entre 24 y 49 unidades de hielo
pendientes y sin activar la fase final. En 4 partidas murieron los
240 rovers. Ahí seguir ejecutando el mismo escenario no puede agotar el hielo.
Se registraron pausas del contador de consumo en la letra D en 6
partidas. Los rovers supervivientes y las pausas se conservan por separado para
poder investigar la causa del estancamiento en cada caso.

| Semilla | Rotación | Estado | Hielo restante | Rovers vivos | Primero observado | Hielo depositado | Ratio |
|---:|---:|---|---:|---:|---|---:|---:|
| 100 | 0 | Corte | 35 | 0 | COLMENA | 139 | 0,00325344 |
| 100 | 1 | Corte | 49 | 3 | CUERVO | 139 | 0,00321808 |
| 100 | 2 | Corte | 34 | 15 | LA AGENCIA | 205 | 0,00382024 |
| 100 | 3 | Corte | 40 | 0 | CUERVO | 202 | 0,00340317 |
| 117 | 0 | Corte | 31 | 0 | LA AGENCIA | 186 | 0,00311550 |
| 117 | 1 | Corte | 24 | 7 | RAVAGERS | 165 | 0,00387497 |
| 117 | 2 | Corte | 33 | 1 | LA AGENCIA | 183 | 0,00297704 |
| 117 | 3 | Corte | 48 | 0 | LA AGENCIA | 179 | 0,00328648 |

Las posiciones de la tabla corresponden al corte. Se preservó `ranking = null`
en cada partida y `final_local_standings = null` en cada bloque. En estas
corridas concurrentes, el máximo externo observado fue 174,785 ms por
facción y tick. Es una señal para repetir el perfil estricto en el entorno
objetivo, con la carga controlada. El cierre existente de P12 corresponde
a las condiciones de su runner Linux.

El archivo histórico contiene una victoria local de **COLMENA** en la prueba
de 400 unidades, semilla 100 y rotación 0. El motor llegó al fin en el tick 839,
antes del límite histórico de 1.200. COLMENA depositó 193 unidades, gastó
10.282 puntos de batería y obtuvo un Ratio de 0,01877067. La evidencia corresponde
a una versión anterior y una sola rotación. Las ocho corridas históricas de
200 unidades quedaron al corte con hielo pendiente.
[Resultados históricos](../informe/resultados_torneo_4way.json)

Se conserva la [evidencia compacta de las ejecuciones](../verification/results/experimentos_p13.json),
con los rankings, métricas y huellas SHA-256 de los archivos originales. Las
El cierre de CUERVO pasó 209 pruebas funcionales con las plantillas cotejadas. P13 queda
implementado localmente en la parte experimental y pendiente de aceptación
competitiva. Se conservan los diagnósticos históricos de LA AGENCIA a horizonte fijo.
Las [13 corridas específicas de CUERVO](CIERRE_CUERVO.md) se incorporaron al informe de entrega.
Quedan pendientes la validación en partidas cerradas y el resultado competitivo oficial.

## CUERVO (equipo elegido)

CUERVO corresponde a la estrategia `EquipoD` en `equipoD.py`. Su letra cambia
entre las rotaciones. Sus dos primeros puestos **provisionales** ocurrieron con
las letras C y A, ambos en la semilla 100. Su puesto medio al corte fue 2,625 y
su Ratio medio al corte fue 0,00255514. CUERVO llegó al corte sin rovers vivos en
las ocho corridas. Su mejor Ratio observado fue 0,00340317, con 202 unidades
depositadas. El rango de la última columna describe a CUERVO; otras facciones
sí conservaron rovers en algunas rotaciones.

| Semilla | Rotación | Letra | Puesto al corte | Hielo depositado | Batería usada | Ratio | Rovers vivos |
|---:|---:|:---:|---:|---:|---:|---:|---:|
| 100 | 0 | D | 3 | 159 | 72.443,5 | 0,00219481 | 0 |
| 100 | 1 | C | 1 | 139 | 43.193,5 | 0,00321808 | 0 |
| 100 | 2 | B | 4 | 124 | 68.905,0 | 0,00179958 | 0 |
| 100 | 3 | A | 1 | 202 | 59.356,5 | 0,00340317 | 0 |
| 117 | 0 | D | 4 | 117 | 58.373,5 | 0,00200433 | 0 |
| 117 | 1 | C | 3 | 149 | 59.965,0 | 0,00248478 | 0 |
| 117 | 2 | B | 3 | 167 | 68.670,5 | 0,00243190 | 0 |
| 117 | 3 | A | 2 | 141 | 48.546,5 | 0,00290443 | 0 |

En la partida histórica de 400 unidades, CUERVO **terminó segundo** con 168
unidades depositadas, 11.022,5 puntos de batería consumida y Ratio 0,01524155.
La versión evaluada aquí y el resultado histórico corresponden a ejecuciones
distintas. [Resultados históricos](../informe/resultados_torneo_4way.json)

Para CUERVO, el máximo externo en las corridas largas locales fue 163,068 ms por
turno. Seis de ocho corridas tuvieron al menos una muestra de 40 ms o más. Es un
resultado bajo la carga local descrita arriba. Para el informe académico hay que
registrar la latencia con el entorno objetivo y conservar las excedencias
observadas. El informe de entrega incorpora tres comparaciones propias de
CUERVO y una prueba de sensibilidad de los pesos. [Cierre de CUERVO](CIERRE_CUERVO.md)

El [PDF de CUERVO](../informe/Informe_EquipoD.pdf) cubre las seis sesiones.
Los nombres del PDF y del ZIP suponen que la letra asignada al grupo es D.
El puesto competitivo oficial requiere el resultado del torneo del curso.

## Ablaciones en horizonte fijo

En escenario normal, los pares de las semillas 100 y 117 se compararon en el
tick 300. Las cifras siguientes corresponden a LA AGENCIA. Los intervalos son
los valores mínimo y máximo de la muestra de dos pares por variante.

| Variante | Δ Ratio medio | Rango de Δ Ratio | Δ hielo depositado medio | Δ gasto ACL medio |
|---|---:|---:|---:|---:|
| Sin filtros | −0,001639 | [−0,001848; −0,001430] | −38 u. | +833,5 |
| Sin CNP | +0,000479 | [+0,000308; +0,000650] | +2,5 u. | −1243 |
| Sin gobernanza | −0,000763 | [−0,001178; −0,000349] | −21,5 u. | −908 |

CNP merece refinarse antes de otra evaluación. Al retirarlo aumentó el Ratio en
ambas semillas a ese horizonte, con 0 y 11 rescates menos y una diferencia de
solapamiento de carroña de +5 y −1 pasos extra. La distancia de los rovers cambió
en sentidos opuestos. La muestra no acredita que CNP reduzca los viajes
redundantes ni que aumente la eficiencia a partida completa. Una prueba
posterior debe comparar CNP obligatorio con una versión que limite la
apertura a contención o valor suficientes y conserve los tres tipos de subasta.

Con tormentas adicionales, retirar la gobernanza aumentó el Ratio en ambas
semillas al tick 240, con un Δ medio de +0,000799 y un rango de +0,000250 a
+0,001348. Con mortalidad inducida, los efectos fueron opuestos, de −0,000876
a +0,000145, con media de −0,000365. Junto con la caída del Ratio en ambos
pares normales, estos resultados justifican evaluar los pesos y umbrales que
usa LA AGENCIA en estrés. La evidencia corresponde a dos semillas por escenario,
una esquina y un horizonte fijo.

## Siguiente iteración verificable

1. Calibrar la reserva energética antes de que los rovers queden detenidos con
   25 % de batería. Priorizar con percepción local el acceso a las últimas
   vetas y asignar los rescates por viabilidad de ida y vuelta, carga
   transportada y riesgo de tormenta. Medir por rotación hielo pendiente,
   muertes, rescates y gasto desglosado. Medir por separado las partidas con
   cero rovers, que ya carecen de una unidad capaz de extraer.
2. Reproducir el consumo interrumpido por el callback de la letra D. Probar en
   las cuatro estrategias un inicio de consumo conservador cuando hay rivales
   cerca y una salida segura mediante movimiento permitido si un consumo
   queda interrumpido. Repetir la prueba bajo las cuatro letras. El comportamiento
   idéntico del motor y las verificaciones de integridad siguen siendo parte del
   experimento.
3. Comparar una política CNP más selectiva con la versión actual en semillas de
   calibración. Conservar CFP, pujas, adjudicación y rechazo para vetas, restos
   y rescates. Usar como métricas el gasto de mensajes, los pasos concurrentes,
   el hielo entregado y los rescates efectivos.
4. Congelar estrategias y parámetros, correr cuatro rotaciones completas por
   semilla en semillas reservadas y verificar agotamiento, cinco tormentas
   en fase final y fin nativo. Repetir el máximo de latencia por facción y turno
   en el entorno objetivo. Publicar el primer lugar local por Ratio y los
   resultados de todas las corridas. Si se quiere un único líder agregado local,
   fijar el criterio y su desempate antes de revisar resultados. El puesto
   oficial se obtiene de la competición del curso.
