# Presupuesto estricto de latencia

P12 se inició en `perf/presupuesto-latencia-estricto`, sobre PR #11 fusionado.
La continuación `perf/memoria-presupuesto-medible` parte del PR #12 fusionado;
su aceptación sigue pendiente y no inicia P13.
El criterio sigue siendo **máximo <40 ms por facción y tick**: se suman todas sus
llamadas a `decidir_unidad`, no se aprueba cada unidad por separado ni se sustituye
el máximo por media o p99. Una muestra exactamente de 40 ms también incumple.
La conclusión de aceptación depende de las mediciones registradas al final.

## Qué se mide

`verification.latency.LatencyObserver` empareja el incremento del temporizador
interno con un reloj externo alrededor de la llamada completa. El externo incluye
la propia decisión, el `finally` nativo y, en modo completo, los observadores que
la envuelven. La preparación de percepciones, física y renderizado del motor quedan
fuera del presupuesto de la estrategia; el tiempo total del experimento se informa
por separado e incluye instrumentación y armado de resultados.

Se registran media, p95, p99, máximo y cantidad de muestras >=40 ms, por facción/tick.
También se separan ticks pares (rovers+drones), impares (drones), fase final y los
primeros 20 ticks frente al resto. **Esos 20 ticks siguen en el veredicto estricto.**
El desglose por rol mide llamadas individuales y no reemplaza la suma por equipo.
Los ticks sin llamadas tienen costo cero; un caso entero sin llamadas no aprueba.
Las excepciones se propagan, se cuentan y hacen fallar el veredicto.

Se conservan los ticks y llamadas más lentos, carga de mensajes y tormentas visibles.
Un callback de GC de solo lectura asocia pausas a la llamada en curso. No desactiva
GC, cambia sus umbrales ni fuerza una recolección para aprobar. Los callbacks y
wrappers del evaluador se retiran al acabar, también ante excepciones, para evitar
retener mundos anteriores por ciclos de referencias entre métodos instrumentados.
La clase del proxy de API se define una sola vez fuera del wrapper: una clase local
con cierres sobre el mundo podía retenerlo hasta el GC aun después de retirar el
wrapper. Una regresión comprueba liberación por referencias sin forzar colección.

`--profile-stages` registra etapas inclusivas por letra/tick: sus tiempos anidados
no se suman y ese modo nunca acredita el umbral. `--thread-cpu` es un diagnóstico
opcional; no sustituye tiempo de pared y puede tener cuantización en Windows.

## Cambios en las estrategias

- Geometría de tormentas en un mapa de bytes **privado por agente**, construido
  solo desde sus trazas vigentes. Los bordes conservan la comparación `hypot` del
  motor. El mapa ocupa una celda por byte (2.700 bytes en la rejilla oficial),
  sin referencias por celda para el GC. Un nuevo dato invalida rutas; un mensaje
  sin cambios deja de vaciarlas.
- Tabla compartida de coordenadas públicas e inmutables, precalculada al inicializar.
  Solo contiene `(x,y)` de la rejilla: no posiciones de unidades, hielo ni tormentas.
  Las marcas de exposición y las creencias siguen siendo independientes por agente.
- Una ruta directa que ya es mínima y sin exposición evita abrir A*. Se mantienen
  las 24 expansiones totales por agente/tick, 64 planes y 8 vetas/4 restos candidatos.
  Cotas inferiores nominales descartan viajes necesariamente inviables antes de
  planificar, conservando el combustible que puede financiar el retorno desde restos.
- Un recorrido local resume contactos, competidores y los dos destinatarios de
  fan-out. Mantiene desempate por distancia/ID y los TTL originales. El resumen se
  consume en la siguiente etapa y no se reutiliza como percepción de un tick futuro.
- Selección parcial de candidatos CNP y recursos, y rechazo temprano al encontrar
  un competidor que ya supera al rover. Se conserva el mismo orden de desempate y
  los límites de destinatarios; no se desactiva CNP para ahorrar tiempo.
- Con >=20 competidores locales activos, la comparación completa de objetivos se
  reparte en cuatro decisiones de rover por ID: vuelve a ejecutarse como máximo
  cada 8 ticks. Entre ellas se revalida objetivo, energía y reserva, o se retorna o
  explora. Trabajo inmediato, seguridad, contratos, mensajes, rescates y votos no
  se suspenden. Es un presupuesto de planificación, no detección del benchmark.
- Creencias y trazas compactas con `slots`; refresco local en el objeto privado
  existente. El índice de restos visibles guarda los IDs necesarios para invalidar
  ausencias, sin retener copias completas de los datos de percepción.

La amortización puede cambiar el momento de reasignación y los resultados de la
partida. Las pruebas conservan las funciones obligatorias; no se afirma igualdad
competitiva con la versión anterior ni mejora de Ratio sin los experimentos de P13.

## Perfil y observadores

El perfil inicial de la base `666cf1b` cubrió 120 ticks, semilla 100, 400 unidades,
con cProfile y observadores completos. Registró unos 150 millones de llamadas en
207 s instrumentados; entre los costos dominantes estaban rutas, geometría y
cobertura del evaluador. Ese tiempo tiene sobrecarga de perfilado y **no es una
medición de aceptación ni una comparación directa de velocidad**.

[Perfil inicial compacto](../verification/results/perfil_latencia_base.json)
identifica funciones, llamadas y tiempos inclusivos. No deben sumarse funciones
anidadas para obtener un total. Los archivos `.prof` de desarrollo no se incorporan
al entregable individual de las estrategias.

La cobertura del evaluador conserva resultados y orden de atribución: usa geometría
inmutable, hasta 256 huellas y actualiza fechas sin recorrer redundancias de
instrumentación. El contador de políticas también evita crear objetos descartables
por cada mensaje. El modo mínimo desactiva solo esos dos observadores externos;
el código de agentes, mensajes, subastas, gobernanza y motor es el mismo.

## Reproducción

```bash
# Dos semillas/rotaciones de carga, con y sin observadores de evaluación
python -m verification.latency_scenarios --seeds 100 117 --rotations 0 1 --ticks 600 --metrics both --output latencia.json

# Fixture explícito de agotamiento inicial: fase final nativa con 400 unidades
python -m verification.latency_scenarios --seeds 100 --rotations 0 --ticks 300 --metrics both --final-fixture --output latencia-final.json

# Diagnóstico por etapa, deliberadamente sin veredicto de aprobación
python -m verification.latency_scenarios --seeds 100 --rotations 0 --ticks 80 --metrics minimal --profile-stages --output etapas.json

python -m unittest tests.test_latency -v
python -m unittest discover -s tests -t . -v
python -m verification.integrity --reference-dir ..
```

Los casos se ejecutan en serie, un worker. No se lanzan pruebas o experimentos en
paralelo durante la validación. No se modifica prioridad, afinidad ni energía del
sistema. Se declaran Python/Pygame, Windows, identificador de procesador, núcleos
lógicos, estado/umbrales de GC y reloj. La carga ajena del escritorio/OS no se controla;
ninguna ejecución finita garantiza tiempo real universal en otros equipos o cargas.

Los hashes de fuentes se verifican al importar, antes y después de cada caso; un
cambio obliga a reiniciar la medición. Los checkpoints no pueden declarar aprobado
un conjunto aún incompleto. Un fallo del límite devuelve código 1 y conserva datos.
El fixture final debe completar la fase nativa para aprobar y nunca se presenta
como partida competitiva. Las ventanas normales pueden terminar al corte sin que
eso se convierta en ranking final o victoria del torneo.

`benchmark_torneo.py --check-latency` usa ahora ambos máximos agregados, internos y
externos, para las cuatro facciones. La validez de sus partidas sigue rigiéndose
por agotamiento y fase final, como en P11.

## Regresiones

La batería incluye 23 pruebas específicas de presupuesto: máximo frente a p99,
suma de unidades, calentamiento incluido, excepciones, separación de facciones,
GC sin cambiar configuración, limpieza de wrappers, geometría comparada con el
motor en toda la rejilla, invalidez de caché ante observación nueva, rechazo de
viajes imposibles, autorreabastecimiento, desempates de vecinos, planificación
completa acotada en congestión y trabajo inmediato sin diferir. El conjunto tiene
200 pruebas, incluidas todas las regresiones anteriores y la entrega aislada.


## Estado previo al cierre y siguiente investigación

P12 no se declara terminado mientras existan excedencias en las ventanas
representativas. El PR se mantiene en borrador: las pruebas funcionales y el cierre
del fixture final no sustituyen la aceptación de latencia.

Las pausas de GC se registran dentro del presupuesto. Su coincidencia temporal
explica parte del tiempo observado, pero no demuestra por sí sola que todo el
costo sea CPU de recolección: el reloj de pared también incluye interrupciones
del sistema. No se atribuyen todas las excedencias al sistema operativo ni se
restan esas pausas del máximo. Hay además turnos con incumplimiento externo sin
pausa registrada y turnos con costo interno relevante.

Para cerrar P12 falta perfilar asignaciones y objetos retenidos por la memoria de
protocolos, reducir el trabajo restante de percepción/roles y repetir la medición
estricta de las cuatro facciones en varias cargas y rotaciones. Ese diagnóstico
debe ejecutarse separado de las ventanas de aceptación. No se permite desactivar
GC, trasladar decisiones a observadores, compartir percepciones privadas, retirar
funciones obligatorias o aprobar por p99. P13 y P14 siguen pendientes.


## Medición anterior registrada (base `a976ca8`)

[Evidencia compacta y hashes de fuentes](../verification/results/latencia400_validacion.json).

Python 3.11.9, Pygame 2.6.1, Windows 10.0.26300; Intel64 Family 6 Model 140
Stepping 1 GenuineIntel, 8 procesadores lógicos. GC habilitado, umbrales
`700/10/10`, reloj monotónico QPC con resolución declarada de 100 ns. Un worker;
carga del escritorio no controlada. No se alteró prioridad ni afinidad.

Máximos externos en ms; cada columna corresponde a una facción, no a su letra:

| Caso | Observadores | A | B | C | D | Veredicto |
|---|---|---:|---:|---:|---:|---|
| Semilla 100, rotación 0 | Completos | 40.508 | 31.769 | 40.743 | 43.855 | No cumple |
| Semilla 100, rotación 0 | Mínimos | 44.542 | 47.538 | 36.851 | 46.423 | No cumple |
| Semilla 117, rotación 1 | Completos | 31.750 | 44.866 | 40.136 | 43.375 | No cumple |
| Semilla 117, rotación 1 | Mínimos | 40.849 | 34.872 | 22.894 | 34.814 | No cumple |
| Final sintético | Completos | 13.630 | 15.350 | 15.888 | 81.867 | No cumple |
| Final sintético | Mínimos | 13.768 | 12.667 | 19.435 | 12.297 | Cumple |

**Resultado global: NO CUMPLE. P12 sigue pendiente.** Las cuatro ventanas normales
de 600 ticks y ambos casos finales están incluidos, sin retirar excedencias.
El cierre nativo se alcanzó en los dos fixtures finales; las ventanas normales
terminaron al corte y no producen ranking final competitivo.

En el fixture final con observadores, D sumó 81,867 ms en tick 224 sin callback
de GC registrado en sus llamadas de ese tick. En la ventana normal de semilla 100
con observadores, C tuvo una pausa gen2 de unos 34,95 ms en tick 433.
Estas muestras se conservan como fallos, sin atribuirles una causa no demostrada.

El estado final de recursos, baterías, activas/muertas e hielo restante coincidió
entre observadores completos y mínimos para cada semilla normal. Esto comprueba
transparencia de esos observadores en las ventanas registradas; no equivale a
igualdad competitiva con P11 ni a una partida completa.

El JSON conserva media/p95/p99/máximo, excedencias, calentamiento, roles y llamadas
más lentas, todos los ticks que incumplen y resúmenes de GC. Incluye el detalle
de pausas >=1 ms y de todas las pausas asociadas a ticks que incumplen; los conteos
y máximos se calculan antes de compactar. Identifica por SHA256 los resultados
crudos y las fuentes. También conserva los máximos fallidos de las dos versiones
de desarrollo anteriores, para no presentar una selección de corridas favorables.


Un diagnóstico separado con CPU de hilo y etapas observó 68,559 ms de pared frente
a 31,25 ms de CPU agregada en C, tick 250 del fixture final mínimo. Es compatible
con interrupciones del hilo y sobrecarga instrumental; la cuantización de CPU en
Windows y el propio perfil impiden usar esa diferencia como una corrección exacta.
El JSON lo identifica como diagnóstico que nunca certifica el límite. No reemplaza
ni borra el fixture de aceptación fallido.


## Continuación: costos de limpieza y copias

El perfil de 300 ticks, semilla 117, rotación 1, sin observadores de cobertura ni
políticas, identificó casi 800.000 llamadas al helper de limpieza y unas 157.000
copias `dataclasses.replace`. Es diagnóstico con cProfile: sus tiempos no acreditan
el límite. El resumen se conserva dentro de la evidencia de continuación.

La limpieza ahora consulta directamente el campo de fecha, evita crear funciones
por decisión y conserva los mismos TTL, capacidades y orden estable de expulsión.
La actualización de versiones y alertas elimina entradas vencidas en el diccionario
privado existente. Una vista de unidad con saldo sin cambios se reutiliza; si hubo
un pago se crea la copia ajustada, sin modificar la percepción original. La confianza
de una observación del tick actual ya es 1 y no necesita volver a calcular `exp`.
Las regresiones verifican los límites temporales exactos, los empates de expulsión
y la conservación de la instantánea tras pagos. La batería completa tiene 200 casos.

El workflow `Strict latency observation` mide por separado en un runner Linux de
GitHub: semillas 100/117/134/151, rotaciones 0/1/2/3, 600 ticks, con observadores
completos y mínimos, en serie; después mide dos fixtures finales de 300 ticks.
Registra hardware (`lscpu`), kernel, revisión y versiones. No hay otro experimento
ni suite funcional en esa VM, pero el runner virtualizado no garantiza ausencia
de carga del host físico. El job exige ambos grupos exitosos y conserva todos los
JSON aunque fallen. Sus artefactos se consultan en el workflow del PR de continuación; no se
considera acreditado un resultado aún en curso ni se ocultan los fallos de Windows.


Resultados de continuación en Windows (máximos externos, ms):

| Caso | Observadores | A | B | C | D | Veredicto |
|---|---|---:|---:|---:|---:|---|
| Semilla 100, rotación 0 | Completos | 35.423 | 35.701 | 44.299 | 51.185 | No cumple |
| Semilla 100, rotación 0 | Mínimos | 35.248 | 31.216 | 26.710 | 46.391 | No cumple |
| Semilla 117, rotación 1 | Completos | 35.564 | 42.404 | 36.460 | 34.623 | No cumple |
| Semilla 117, rotación 1 | Mínimos | 56.507 | 29.405 | 47.147 | 38.673 | No cumple |
| Final sintético | Completos | 30.394 | 51.587 | 24.450 | 30.667 | No cumple |
| Final sintético | Mínimos | 30.231 | 29.327 | 28.841 | 27.347 | Cumple |

La continuación **tampoco cumple** en Windows. Todas las excedencias permanecen
en `follow_up` del JSON; los grupos anteriores conservan sus fuentes originales.
Los recursos, baterías, activas/muertas e hielo restante de las cuatro ventanas
coincidieron con la versión previa; no se afirma igualdad de toda la traza.


## Cierre solicitado directamente en main: runtime e instrumentación

Las muestras individuales de rol se almacenan como `array('d')`, conservando cada
valor sin mantener un objeto Python por número. El runner puede usar
`--isolate-cases`: un proceso nuevo por caso, secuencial, con todos los ticks fríos,
sin modificar umbrales, forzar colecciones ni desactivar GC. Así, los JSON de casos
anteriores retenidos por el coordinador no incrementan el grafo que recorre el GC
del caso siguiente. Los procesos siguen usando el motor y agentes completos.

Además se separan dependencias: `requirements-simulation.txt` contiene Pygame
2.6.1; `requirements.txt` usa el runtime mínimo por defecto y
`requirements-analysis.txt` conserva análisis y figuras. En un venv nuevo de Python
3.12 no se instala setuptools automáticamente. Pygame usa su fallback estándar en
ausencia de `pkg_resources`; sin NumPy opcional tampoco lo importa. No se manipula
`sys.modules`, el recolector ni las percepciones. Esta es una condición de runtime
explícita, no una garantía para entornos con otras dependencias instaladas.

El benchmark histórico importa Matplotlib solo al generar figuras. Las 202 pruebas
se ejecutan completas en el runtime medido antes de iniciar casos independientes.
El observador registra las dependencias opcionales efectivamente cargadas. Los
resultados anteriores con el entorno completo siguen siendo fallos y se conservan.


La medición de Python 3.12 no acreditó el límite y se conserva como negativa.
El runtime final en comprobación usa Python 3.11, un venv nuevo con Pygame y sin
setuptools (herramienta de build no requerida por el motor). Esto evita cargar
`pkg_resources`, sus dependencias y NumPy opcional. La configuración queda visible
en el workflow y en los resultados, sin descargar módulos de `sys.modules` ni
cambiar el estado/umbrales del GC. La compatibilidad funcional con Python 3.12 se
verificó con las 202 pruebas; no equivale a acreditar allí los 40 ms.


## Veredicto vigente: P12 acreditado en el runtime documentado

[CI de aceptación](https://github.com/joako-baneado/mars-multiagent-simulation/actions/runs/47101802338)
y [evidencia persistente](../verification/results/latencia_runtime_validado.json).
Fuentes medidas: `bfe4a06`; se verifican sus hashes contra las fuentes entregadas.
Las secciones anteriores son el historial de fallos, no el veredicto de esta versión.

**10/10 casos cumplen; cero excedencias >=40 ms en A/B/C/D.** Ocho ventanas
normales de 600 ticks (semillas 100/117/134/151, rotaciones 0/1/2/3, observadores
completos/mínimos) y dos fixtures finales sintéticos con cierre nativo completo.
Los máximos agregados por facción/tick, incluyendo calentamiento y GC, fueron:

| Facción | Máximo externo (ms) |
|---|---:|
| A | 19,964 |
| B | 22,166 |
| C | 23,450 |
| D | 24,554 |

Máximo interno de las cuatro facciones: **23,356 ms**. Máximo externo: **24,554 ms**.
No se sustituyó el máximo por media/p99 ni se descartaron muestras. La evidencia
incluye distribuciones, grupos de calentamiento, roles, llamadas/ticks lentos,
pausas de GC, fuentes y digest del ZIP original; conserva también los intentos fallidos.

Entorno: Ubuntu 26.04.1, Linux 7.0.0-1020-azure, AMD EPYC 9V45 96-Core Processor
(modelo del host), **4 CPU lógicas asignadas**, CPython 3.11.18, Pygame 2.6.1.
Runtime virtual nuevo sin NumPy/pkg_resources/setuptools cargados, un caso por
proceso, un worker, ejecución secuencial. GC habilitado con 700/10/10, prioridad
y afinidad sin cambios. La VM no ejecutó tests simultáneos al medir; la carga del
host físico no se controla. Las 203 pruebas completas pasaron en este runtime,
además de los jobs de compatibilidad de Python 3.10/3.11.

La cobertura ahora agrupa actualizaciones monótonas y evita repetir huellas ya
vigentes. Una referencia independiente recorre todas las celdas y verifica fechas,
primeras atribuciones y visitas, incluidos ticks repetidos/fuera de orden.
No informa observaciones a los agentes ni modifica sus decisiones.

Este cierre acredita el entorno indicado. **No acredita Windows con la carga de
los experimentos locales ni todos los runtimes posibles**: esos fallos permanecen
en el JSON. Tampoco convierte las ventanas cortadas a 600 ticks en torneos completos
ni los fixtures finales en victorias. P13 debe estudiar resultados competitivos.
