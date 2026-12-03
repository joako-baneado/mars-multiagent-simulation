# Evaluación académica de 400 unidades

P11, rama `test/evaluacion-cuatrocientas-unidades`, sobre PR #10 fusionado.
El benchmark local se distingue del torneo oficial externo, cuyo resultado no
puede producir este repositorio. Las plantillas oficiales permanecen intactas.

## Población y mecánicas

`verification/populations.py` consolida las subclases usadas por los dos benchmarks.
`Simulador400` es la configuración principal; `SimuladorEvaluacion200` sirve solo
para compatibilidad con la plantilla y el diagnóstico histórico de una facción.

| Configuración | Rovers por facción | Exploradores | Recargadores | Por facción | Total |
|---|---:|---:|---:|---:|---:|
| Académica | 60 | 30 | 10 | 100 | 400 |
| Compatibilidad | 30 | 15 | 5 | 50 | 200 |

Antes de cada partida se validan IDs canónicos únicos, índice de unidades,
correspondencia ID/facción/rol, composición por letra, posiciones válidas, batería
inicial de 100, capacidad y carga de recargador, y cadencia de movimientos. La carga
inicial cero se cubre además en la regresión. Rovers deciden cada dos ticks y los
drones cada tick, como en el motor. Reiniciar conserva la población exacta.

Solo se extienden generación de población y conteo de ranking. `actualizar`, ticks,
acciones, consumo, agotamiento, tormentas y fase final son métodos originales
heredados. El ranking conserva Ratio, recursos, gasto y orden de desempate nativos;
la capa de evaluación calcula muertas = total real - activas para todas las letras.
Así se corrige el `50 - activas` de la plantilla sin editarla. La interfaz gráfica
original conserva su población y sus etiquetas originales; esta evaluación es headless.

## Fin nativo y cortes

La partida solo termina cuando el motor detecta hielo agotado, añade las dos
tormentas finales, descuenta su fase final de 30 segundos y activa su flag de fin.
`LifecycleObserver` registra transiciones, ticks, tiempo restante y actualizaciones
finales, delegando cada paso a `actualizar(TICK_DT)`. Comprueba evidencia de agotamiento,
fase final y temporizador agotado antes de aceptar un resultado completo. El propio
motor descuenta el primer dt al activar la fase; por coma flotante puede requerir
un paso adicional. Se conserva esa semántica, sin acortar ni forzar el cierre.

`max_ticks` es solo un límite de seguridad. Si se alcanza, la ejecución se marca
`incomplete` y no se elimina hielo, se resucitan unidades ni se activa fase final
artificialmente. Los rovers supervivientes se reportan por letra para contextualizar
estancamientos, pero su muerte o inactividad no sustituye la condición final nativa.

| Campo | Completa | Incompleta |
|---|---|---|
| `ranking` | Ranking final local | null |
| `ranking_provisional` | null | Fotografía al corte, marcada provisional |
| `por_nombre.*.posicion` | Posición final local | null |
| `posicion_provisional` | Orden observado | Orden observado, sin convertirlo en victoria |
| `lifecycle.stop_reason` | native_final_phase_completed | safety_tick_limit |
| Código CLI de `--full` | 0 si todas completas | 2 si al menos una queda incompleta |

Un código 2 conserva los resultados y expresa falta de finalización, no un torneo
aprobado. `--quick` es un diagnóstico funcional de hasta 12 ticks y puede devolver
0 con partida incompleta porque no pretende ser un torneo. El flag opcional
`--check-latency` devuelve 1 si algún máximo interno o externo observado en A/B/C/D alcanza 40 ms.
El criterio usa el máximo de cada facción y turno. La aceptación representativa
de P12 se encuentra en [el veredicto de latencia](LATENCIA_ESTRICTA.md).

## Identidad, esquinas y sesgo nativo

Por cada semilla se ejecutan las cuatro rotaciones 0, 1, 2 y 3. Cada facción ocupa
una vez cada letra/esquina. Se guardan por separado clase de facción, nombre,
letra, coordenadas de base y rotación; `por_nombre` se conserva como índice de
compatibilidad. El bloque verifica misma población, semilla y firma del mundo
inicial, sin rotaciones duplicadas ni exposición repetida de una facción a una letra.

Solo un bloque con las cuatro partidas completas genera posiciones medias y
victorias finales locales. Si alguna queda incompleta, `final_local_standings` es
null: no se agregan victorias a partir de cortes ni de las rotaciones que sí terminaron.
El código anterior cambiaba semilla y esquina a la vez; sus ocho partidas no formaban
bloques completos por semilla y no acreditan esta comparación equilibrada.

El hook del motor está asociado a la **letra D**, no a la clase EquipoD/CUERVO.
Durante consumo con rivales visibles permite otro callback y puede continuar antes
de descontar el contador de consumo. El observador registra callbacks de consumo
y ticks efectivamente congelados por letra; no mueve ni corrige ese hook. El conteo
suma eventos unidad/tick: varias unidades pueden congelarse en un mismo tick global,
por lo que puede superar el número de ticks de la partida. Rotar
reparte su exposición entre facciones, pero no elimina el sesgo del motor ni el
orden fijo de unidades A/B/C/D. Igual semilla/firma inicial tampoco garantiza
trayectorias futuras idénticas: algunos sorteos dependen de eventos posteriores.

## Comandos y archivos

```bash
# Integración corta de población académica, sin resultado competitivo final
python benchmark_torneo.py --quick

# Bloque completo de cuatro rotaciones por cada semilla
python benchmark_torneo.py --full --seeds 100 117 --max-ticks 5000 --output evaluacion400.json

# Compatibilidad explícita; no se presenta como población académica
python benchmark_torneo.py --quick --compat200

# Exigir además los máximos interno y externo de las cuatro facciones
python benchmark_torneo.py --full --seeds 100 --max-ticks 1200 --check-latency --output latencia-observada.json

python -m unittest tests.test_population_evaluation -v
python -m verification.integrity --reference-dir ..
```

Las partidas del bloque se ejecutan secuencialmente, con un worker. Cada 250 ticks
se informa progreso. Se guarda cada partida como `*_seed<semilla>_rot<rotación>.json`
al terminar o alcanzar el corte, y el bloque conjunto al acabar las cuatro. Incluye
composición, firma inicial, hashes del código evaluado, cierre/corte, políticas,
cobertura y profiling observado. Los informes y tablas históricas no se regeneran.

`benchmark_equipoP.py` conserva su propósito de diagnóstico histórico de A contra
equipos base y sus parámetros de experimento. Usa las mismas poblaciones y conteos,
añade estado completo/incompleto y carácter provisional, y no asigna posición final
a un corte. Sus semillas históricas no son el diseño académico principal; las
ablaciones, conclusiones estadísticas y regeneración del informe quedan en P13/P14.

## Verificación y alcance

Doce regresiones nuevas cubren composición, energía/cadencia, índices corruptos,
reinicio, conteos de las cuatro letras, física heredada intacta, agotamiento real
de una última veta en fixture controlado, temporizador final, cierre espurio,
ranking provisional, publicación de cierre local, rotaciones, sesgo de D y CLI.
Los fixtures de cierre controlado no se presentan como partidas competitivas.
La batería completa suma 177 pruebas, incluidas importaciones individuales aisladas.
Los resultados del bloque largo y sus limitaciones se registran a continuación.

## Bloque observado de semilla 100

Comando ejecutado sobre las fuentes identificadas por sus hashes en la evidencia:

```bash
python benchmark_torneo.py --full --seeds 100 --max-ticks 1200 --output evaluacion400_bloque100.json
```

Cuatro partidas de 400 unidades, cuatro rotaciones completas de asignación, pero
**cero partidas finalizadas**. Todas alcanzaron el límite con hielo pendiente,
sin activar fase final. Por tanto, no basta prolongar un temporizador final: falta
agotar el recurso. El bloque se registra como incompleto y su clasificación final
es null. No se publica un ganador competitivo de este bloque.

| Rotación | Hielo al corte | Facción asignada a D | Congelamientos unidad/tick en D | Estado |
|---|---:|---|---:|---|
| 0 | 78 | CUERVO | 114 | Incompleta |
| 1 | 102 | LA AGENCIA | 7060 | Incompleta |
| 2 | 105 | RAVAGERS | 11987 | Incompleta |
| 3 | 149 | COLMENA | 5941 | Incompleta |

La firma del mundo inicial coincide en las cuatro partidas y cada facción ocupa
una vez cada esquina. Se verificó que los hashes de las fuentes evaluadas no
cambiaron durante el bloque. Todos los conteos vivos+muertos suman 100 por letra;
no se han filtrado partidas ni unidades desfavorables. Los congelamientos confirman
la exposición al hook asociado a D, pero no prueban por sí solos que explique toda
la diferencia de resultados entre rotaciones.

Los máximos internos observados por facción entre las cuatro rotaciones fueron
A=266,25 ms, B=280,16 ms, C=285,66 ms y D=277,97 ms, superiores a 40 ms. Windows,
Python 3.11.9 y Pygame 2.6.1; un worker para las partidas. Las regresiones corrieron
en paralelo durante parte de la rotación 0, por lo que la carga no fue exclusiva.
Estas cifras no certifican latencia ni sirven para atribuir mejoras frente a
mediciones con otra carga. P12 debe perfilar y optimizar con condiciones declaradas;
P13 debe evaluar múltiples semillas y desempeño competitivo sin presentar cortes
como finales. El torneo oficial externo sigue sin resultado disponible aquí.

[Evidencia compacta del mismo bloque](../verification/results/evaluacion400_seed100.json)
conserva configuración, identidades, hashes, cierre/corte, conteos, rankings
provisionales y métricas. Omite solo las curvas de cobertura y las filas individuales
de adopción de políticas para reducir tamaño; el comando genera el JSON completo
y cada partida. Los hashes de fuente son de bytes originales de la máquina Windows;
la integridad de plantillas se coteja además con la referencia fijada tolerando
únicamente CRLF/LF. La evidencia histórica del informe permanece sin cambios.
