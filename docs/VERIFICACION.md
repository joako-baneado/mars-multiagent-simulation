# Verificación base (P01)

Esta suite comprueba integración y herramientas de evaluación. **Que pase no
significa que las seis sesiones estén aprobadas.** Incluye regresiones de
[contratos](P02_CONTRATOS.md) y [rescates fiables](RESCATES_FIABLES.md).
También cubre [reservas distribuidas](RESERVAS_TAREAS.md) y la matriz
[A/B/C/D × hielo/restos/rescate](SUBASTAS_FACCIONES.md). La verificación de
[memoria fresca y cobertura por rol](MEMORIA_COBERTURA.md) añade mensajes
reordenados, agotamiento, tormentas y medición externa. La matriz de
[roles y estados](ROLES_ESTADOS.md) verifica actividad, seguridad y rotación de
letras, y reproduce el sesgo residual de consumo del motor. Los escenarios de
[utilidad y energía](UTILIDAD_ENERGIA.md) contrastan costos, rutas y transferencias
con el motor original. Los demás requisitos
siguen pendientes en los planes posteriores.

## Comandos

Desde la raíz del repositorio, con Python 3.10 o superior:

```bash
python -m pip install -r requirements.txt
python -m verification.integrity
python -m unittest discover -s tests -t . -v
python -m verification.audit_scenarios
```

Las pruebas usan `unittest` de Python: no requieren pytest ni servicios externos.
Pygame es necesario para importar el motor original; no se abre una ventana.
La CI ejecuta integridad y pruebas en Python 3.10 y 3.11 sobre Linux. Los
diagnósticos de fallos pendientes no forman parte del criterio de éxito de la CI.

Para cotejar además las plantillas originales que entregó el docente:

```bash
python -m verification.integrity --reference-dir "ruta/a/las/plantillas"
```

El informe JSON registra hashes brutos y normalizados. El comando devuelve 1
si falta una plantilla o no coincide con la referencia fijada; devuelve 0 si
coincide. No modifica fuentes ni regenera el manifiesto.

## Referencia de integridad

`verification/official_templates.json` fija los SHA-256 obtenidos de las dos
plantillas locales proporcionadas por el usuario, cotejadas con el commit
`888f21c68654e8b044e36e41c43f198fb6ac901d`. Incluye procedencia, blobs Git
equivalentes y hash bruto del enunciado de referencia como información contextual.
El verificador comprueba las dos fuentes Python; no valida el PDF del enunciado.

Se normaliza **solo CRLF a LF en las fuentes Python**. Así un checkout de Windows
no se confunde con una modificación del motor. No se eliminan comentarios,
espacios, líneas ni otros cambios de contenido. Una alteración previa al comienzo
de las pruebas falla, aunque sus hashes no cambien durante la ejecución.

La procedencia permite contrastar los digests con los originales conservados por
el usuario; un manifiesto dentro de Git no es una certificación externa. No se
deben actualizar sus hashes para hacer pasar cambios del motor.

## Qué verifica la suite

- Integridad contra la referencia fijada, archivos faltantes, alteración previa y
  referencia externa alterada. CRLF/LF se acepta conservando ambos hashes.
- Mensajes con la `CommsAPI` real: resultados bool/None/ID/conteo, entrega,
  selección de destinatarios, radio, máximo de destinos y consumo de batería.
- Casos límite: emisor o receptor muerto, destinatario ausente, muerte al enviar o
  recibir y mensajes a sí mismo. En el motor, True puede coexistir con ausencia
  de entrega si el receptor muere al descontar batería; la instrumentación distingue
  retorno de API, energía gastada y mensajes efectivamente depositados.
- Cada facción en un subproceso Python `-I -B` nuevo, con un directorio temporal
  que contiene únicamente `equipoX.py`, `equipo_base.py` y `simulador.py`.
  Comprueba herencia, clase, nombre, carga real sin fallback, 12 ticks con los tres
  roles, forma de acciones y ausencia de cambios en los archivos temporales.
- Importaciones declaradas de las estrategias limitadas a biblioteca estándar y
  `equipo_base`. El motor conserva su dependencia de Pygame. La comprobación AST
  de imports declarados no pretende demostrar ausencia de cualquier import dinámico.
- Una dependencia deliberada de A hacia B en una copia temporal debe ser detectada,
  incluso si el cargador del motor intenta sustituirla silenciosamente por EquipoBase.

En la prueba aislada las otras tres facciones faltan deliberadamente: el motor
usa sus equipos base para ellas. Esa prueba valida la integración individual,
no un torneo entre las cuatro estrategias ni las 400 unidades exigidas.

## Fixtures e instrumentación

`tests/fixtures.py` crea vistas y percepciones independientes. Su mundo mínimo
inicializa exclusivamente los campos necesarios para llamar a los métodos
originales de mensajería, gasto energético y conversión en restos. No duplica
su lógica ni simula un motor completo. `InstrumentedAPI` delega los cuatro métodos
públicos y registra efectos antes/después, sin modificar las decisiones del equipo.

Los agentes no deben importar fixtures ni consultar su estado de evaluación.
Las pruebas completas de simulación usan el constructor y ticks reales del motor.

## Diagnósticos pendientes, no pruebas aprobadas

```bash
python -m verification.audit_scenarios --output diagnostico.json
```

El código de salida 0 significa que el diagnóstico se ejecutó con plantillas
válidas, **no que los defectos estén corregidos**. Cada resultado incluye
`historical_symptom_observed`: true indica que reapareció el síntoma histórico;
false por sí solo tampoco acredita la corrección completa. El comando no fija
el defecto como comportamiento deseable ni usa expectedFailure para ocultarlo.

| Escenario | Reproducción preservada | Plan de corrección |
|---|---|---|
| Adjudicación remota de A | Veta (20,20), 5 unidades, ahora mediante subasta completa: se recuerda y ejecuta | P02 corregido y cubierto por regresiones |
| Auxilio sin recargador A/B/C/D | Decisiones en ticks 100, 140 y 200; ahora tres intentos y ninguna espera falsa | Corregido y cubierto por regresiones de rescate |
| Empate en veta pequeña de A | Dos rovers en (4,4): un solo titular para la veta de 1 unidad en (6,4) | Corregido y cubierto por regresiones de reservas |

La reproducción lenta de gobernanza y latencia de la auditoría se conserva como
opción explícita, fuera de CI y de las pruebas base:

```bash
python -m verification.audit_scenarios --stress400 --output diagnostico-400.json
```

Usa sin modificar el fixture de 400 unidades ya existente en el benchmark,
semilla 100 y límite de 1200 ticks. Registra muerte del moderador, elecciones,
políticas de las unidades vivas en ticks 100/300/500 y profiling observado.
Reporta si terminó reglamentariamente o llegó al corte. No tiene aserciones de
tiempo ni acredita P09/P10/P11/P12; los máximos dependen del equipo de ejecución.

Al implementar cada corrección se añadirá una regresión que exija su conducta
correcta y se actualizará el registro; no basta con que el diagnóstico deje de
observar exactamente el mismo síntoma.

## Límites de P01

P01 no cambia estrategias, plantillas, informes ni resultados de torneos. No
certifica exclusividad distribuida, elección social, rendimiento competitivo,
partidas reglamentarias completas ni máximo de latencia a 400 unidades. Esas
verificaciones pertenecen a los planes siguientes.

## Gobernanza recuperable (P09)

`python -m unittest tests.test_governance -v` valida boletas pagadas y sucesión en
cuatro estrategias: muerte antes/después de elegir, representantes ausentes,
quorum insuficiente, partición y recuperación, ciclos, plazos, versiones, mensajes
alterados, fase final y cambios reales de B. El fixture conserva posiciones fijas;
la integración separada de 240 ticks aplica movimientos reales. Son 153 pruebas
en la batería completa, con plantillas e importación individual verificadas.

La observación opcional de 400 unidades ahora distingue elecciones completadas,
rondas fallidas y autoridades conocidas por supervivientes; el estado del primario
es solo evaluación. No debe confundirse con detección de muerte desde la estrategia.
Véase [GOBIERNO_RECUPERABLE.md](GOBIERNO_RECUPERABLE.md) para parámetros,
resultados observados y límites de quorum, particiones y difusión pendiente P10.

## Difusión de políticas (P10)

`tests.test_policy_dissemination` exige entrega pagada a 50 unidades, reparación
tras partición/muerte, última réplica a límite de saltos, cola completa, plazos,
versiones/autoridad nueva, adjuntos sin perder observaciones, modo seguro y efectos
reales de B fuera del consejo. `tests.test_policy_observer` verifica denominadores
con unidades sin memoria o muertas y energía de llamadas reales. Son 165 pruebas
en la batería completa. La prueba P09 de falta de quorum comprueba conservación
hasta tick 90; desde tick 96 P10 activa el fallback local si no existe certificado.

`python -m verification.policy_scenarios --output difusion.json` reproduce ocho
escenarios con posiciones fijas y una primera versión congelada. El observador del
benchmark registra por separado adopción con movimiento real, sin excluir a las
unidades que aún conservan versiones anteriores. Parámetros, plazos condicionales
y resultados: [DIFUSION_POLITICAS.md](DIFUSION_POLITICAS.md).

## Evaluación reglamentaria de población (P11)

`python -m unittest tests.test_population_evaluation -v` añade doce pruebas de
población exacta 60/30/10 por facción, conteos de muertas, integridad de métodos
heredados, agotamiento y fase final completos en fixtures controlados, cortes sin
ranking final, exposición a las cuatro esquinas por semilla y observación del hook
nativo de la letra D. La batería completa suma 177 pruebas.

`benchmark_torneo.py --full` usa 400 unidades y ejecuta las cuatro rotaciones de cada
semilla, en serie. Solo los bloques enteramente finalizados tienen clasificaciones
finales locales; un límite de seguridad devuelve código 2 y conserva los rankings
provisionales. Las 200 unidades requieren `--compat200`. El test de CLI comprueba
cuatro archivos de partida y un bloque incompleto sin victorias fabricadas.

La opción `--check-latency` exige máximos internos y externos <40 ms para A/B/C/D; los tests de
población y cierre no certifican latencia. El benchmark externo oficial sigue
pendiente. Véase [EVALUACION_400.md](EVALUACION_400.md).


## Presupuesto estricto de latencia (P12)

`python -m unittest tests.test_latency -v` añade 23 pruebas: máximo estricto,
agregación por equipo/tick, calentamiento incluido, excepciones, geometría exacta
con cachés privadas, rutas y viajes inviables, amortización local y extracción
inmediata, vecinos y desempates, GC de solo lectura, restauración de wrappers,
liberación del mundo sin esperar al GC y checkpoints incompletos sin aprobación.
La batería completa suma 200 pruebas.

`python -m verification.latency_scenarios` mide ventanas con 400 unidades en serie,
con y sin observadores de evaluación; informa media, p95, p99, máximo, excedencias,
roles, carga, calentamiento y contexto de GC. No acredita el umbral con p99 ni
elimina pausas. Los perfiles por etapa son diagnósticos y no pueden aprobar.
El fixture final exige cierre nativo y se identifica como sintético, sin ranking
de torneo. Véase [LATENCIA_ESTRICTA.md](LATENCIA_ESTRICTA.md) para resultados y
criterios pendientes; pasar las pruebas funcionales no certifica rendimiento.


El workflow `Strict latency observation` ejecuta la medición en un runner Linux
separado de los jobs funcionales: cuatro semillas/rotaciones, 600 ticks, ambos
modos de observadores en serie y dos fixtures finales. Preserva JSON, `lscpu`,
kernel y revisión incluso al incumplir; su último paso exige éxito de ambos grupos.
No reemplaza ni borra las mediciones fallidas de Windows. No hay aprobación por
p99 ni pruebas funcionales concurrentes en ese runner.


## Cierre de P12

203 pruebas completas aprobadas en el runtime mínimo y compatibilidad Python
3.10/3.11. La prueba adicional de cobertura contrasta cada celda, fechas, primeras
atribuciones y visitas con un recorrido independiente, incluyendo desorden temporal.
El runner aislado verifica ticks fríos y cortes incompletos sin aprobación; las
muestras compactas conservan valores exactos.

Los ocho casos normales y dos finales de
[CI 47101802338](https://github.com/joako-baneado/mars-multiagent-simulation/actions/runs/47101802338)
cumplen máximos internos/externos <40 ms, máximo externo 24,554 ms. Fuentes, CPU,
versiones, GC y antecedentes negativos se conservan en
[latencia_runtime_validado.json](../verification/results/latencia_runtime_validado.json).
La acreditación se limita al runtime reproducible documentado; no declara aprobadas
las ejecuciones fallidas de Windows ni otras versiones de Python.

## Experimentos reproducibles (P13)

`python -m unittest tests.test_experiments -v` comprueba la equivalencia de la
telemetría con la ejecución académica, el débito ACL real con una recepción
letal, y el etiquetado de pares provisionales y cortes de distinta longitud.

`python -m verification.experiments` genera experimentos controlados de 400
unidades y reconstruye tablas y figuras a partir de los datos guardados.
El veredicto competitivo y el procedimiento de reproducción están en
[la evaluación de P13](EXPERIMENTOS_P13.md).
