# Planes de implementación — Mars Multiagent Simulation

Estado: P01–P11 integrados. P12 acreditado en el entorno Linux documentado. P13 con evidencia reproducible local y aceptación competitiva pendiente. P14 preparado para CUERVO. El resultado oficial sigue pendiente.

Repositorio: https://github.com/joako-baneado/mars-multiagent-simulation

Copia de trabajo: `Evaluaciones/TF/revision_repo`.

Referencia inicial de la auditoría: `888f21c68654e8b044e36e41c43f198fb6ac901d`.

Fuentes de requisitos: `Evaluaciones/TF/Enunciado.pdf`, `equipo_base.py` y
`simulador.py` locales, junto con la auditoría y sus pruebas de reproducción.

## Acuerdo de ejecución

1. «Empieza a implementar» autoriza ejecutar exclusivamente el primer plan
   pendiente. No ejecutar los catorce planes de una vez.
2. Al comenzar, inspeccionar cambios locales e instrucciones aplicables. Consultar
   el estado remoto, hacer `git fetch origin`, cambiar a `main` y ejecutar
   `git pull --ff-only origin main`. Si hay trabajo ajeno o divergencia, preservarlo;
   no resetearlo ni sobrescribirlo para forzar la sincronización.
3. Verificar que el PR anterior esté efectivamente fusionado. Un PR cerrado sin
   merge no satisface esta condición. La confirmación del usuario y el estado
   remoto deben ser coherentes antes de avanzar.
4. Crear desde ese `main` actualizado la rama indicada para el plan. Implementar
   el alcance completo, añadir regresiones relevantes y ejecutar sus verificaciones.
5. Revisar el diff, verificar integridad de plantillas y excluir archivos temporales.
   Desde esta correccion, hacer un commit por archivo modificado; cada commit
   debe contener exactamente un archivo. Mantener un solo PR por plan.
   Hacer commit, push y crear un PR contra `main`. El PR debe describir problema,
   comportamiento resultante, pruebas, resultados y limitaciones observadas.
6. Informar enlace del PR, commit, verificaciones y siguiente plan. DETENERSE.
   No fusionar, no comenzar el siguiente plan ni preparar otra rama por anticipado.
7. Cuando el usuario indique «ya mergeé, continúa» o equivalente, repetir el ciclo
   desde `main` y ejecutar exclusivamente el siguiente plan pendiente.
8. Si falla una comprobación necesaria, continuar corrigiendo el plan actual. No
   presentar como listo para merge un PR con fallos conocidos de aceptación. Si
   existe un bloqueo externo, informar el bloqueo y conservar el trabajo.

El usuario ya ha autorizado los commits, pushes y PRs de este ciclo: no volver a
solicitar aprobación para esas acciones ordinarias. Mantener la pausa entre PRs.
Cada plan requiere la indicación de inicio o continuación del usuario según este ciclo.

## Reglas técnicas comunes

- Nuevas ramas: prefijo segun el cambio y exactamente tres palabras tras
  la barra, separadas por guiones; sin numeracion ni identificadores de plan.
  Ejemplo: `fix/solicitudes-rescate-fiables`. Conservar nombres historicos
  de ramas ya fusionadas para mantener trazabilidad.
- Aplicar las correcciones a A, B, C y D cuando corresponda. No considerar que
  una capacidad de otra facción satisface la rúbrica de una entrega distinta.
- Conservar las identidades estratégicas siempre que no contradigan requisitos.
- No modificar las plantillas oficiales `simulador.py` y `equipo_base.py`.
  Comparar contenido normalizando CRLF/LF y registrar también hashes brutos.
- Toda información remota que afecte decisiones debe circular mediante `api`,
  pagando sus costos. No introducir registros compartidos de recursos, reservas,
  rescates, votos o políticas para evitar mensajes.
- La telemetría compartida de evaluación puede observar; no puede alimentar las
  decisiones de los agentes. No consultar el estado real del motor desde el equipo.
- Cada `equipoX.py` debe funcionar por sí solo con las dos plantillas y Python
  estándar, sin importar otras facciones, benchmarks, fixtures ni archivos de
  parámetros externos obligatorios. Las herramientas de evaluación sí pueden
  tener módulos compartidos y dependencias declaradas.
- Resolver protocolos con máquinas de estado, ticks, plazos y presupuestos finitos;
  sin sleeps, red, servicios externos o entrenamiento durante las decisiones.
- Los tests relevantes acompañan a cada fix; no postergar toda la validación al final.
- No alterar resultados experimentales para fabricar mejoras ni confundir un
  contador de mensajes con una medida de trayectos evitados.
- No prometer 20/20: el punto de torneo oficial es externo. La latencia se acredita
  en hardware y condiciones declarados; una muestra no es una garantía universal.

## Secuencia y alcance

### P01 — Base de verificación e integración aislada

Rama: `codex/p01-base-verificacion`.

Objetivo: contar con una forma repetible de detectar incumplimientos sin tocar el
motor y fijar la trazabilidad de los catorce planes.

Trabajo:
- Crear una suite de pruebas automatizadas con fixtures de UnidadVista,
  Percepcion y API instrumentada que reproduzca las respuestas y costos del motor.
- Verificar carga dinámica y herencia de las cuatro facciones.
- Ejecutar cada equipo en un directorio temporal que solo contenga su archivo y
  las plantillas: detectar dependencias accidentales entre entregas.
- Incorporar comprobación de integridad contra referencias oficiales verificables,
  no solo comparación antes/después de una ejecución.
- Documentar comandos y registrar el estado de los planes dentro del repositorio.
  Conservar las reproducciones de auditoría como escenarios de los fixes siguientes.

Aceptación: comando de verificación básico exitoso para A/B/C/D, aislamiento de
imports demostrado y plantillas intactas. Los bugs pendientes se documentan sin
introducir falsos tests aprobados ni marcar como arreglado lo aún no implementado.

Rúbrica: cumplimiento base; soporte para todas las sesiones.

### P02 — Contratos adjudicados que se ejecutan

Rama: `fix/p02-ejecucion-contratos`.

Trabajo:
- Reparar A: incorporar a creencias los datos de hielo/restos adjudicados y usar
  el contrato vigente para dirigir la ejecución, subordinado a seguridad y reglas.
- Revisar la misma semántica en C/D y definir un ciclo común conceptual:
  propuesto, adjudicado, ejecutando, completado, fallido o expirado.
- Validar conversation_id, tipo, destinatario y vigencia; impedir que mensajes
  duplicados o atrasados revivan contratos terminados.
- Notificar finalización/fallo cuando sea necesario para liberar trabajo sin
  aumentar mensajes de manera indiscriminada.

Aceptación: el escenario auditado de A pasa de esperar a ejecutar un primer paso
válido hacia la veta remota; también funcionan restos remotos, tareas agotadas,
contratos vencidos y preempción por batería baja/fase final. Una adjudicación no
sobrescribe silenciosamente un contrato incompatible.

Rúbrica: S1, S3 y especialmente S4.

### P03 — Auxilio fiable y control del costo ACL

Rama: `fix/solicitudes-rescate-fiables`.

Trabajo:
- En A/C/D, no bloquear reintentos cuando el envío no tuvo destinatario o falló.
  Revisar B con los mismos escenarios.
- Separar solicitud pendiente, espera de AGREE y rescate confirmado.
- Añadir plazos para silencio, rescatador muerto/ocupado, FAILURE y solicitudes
  obsoletas; reintentar con cooldown y presupuesto energético explícitos.
- Correlacionar AGREE/FAILURE con el incidente vigente y deduplicar mensajes.
- Evitar aceptación de rescates incompatibles o físicamente inviables por batería.
- Completar y verificar el sobre ACL y el conteo de envíos/recepciones exitosos;
  enviar una negativa o fallo cuando corresponda y sea viable energéticamente.

Aceptación: un helper que devuelve None puede volver a intentarse después del
cooldown y conseguir un rescate cuando aparece un dron. Cubrir pérdida de AGREE,
silencio tras AGREE, muerte del rescatador, solicitudes simultáneas y bajo presupuesto.
Los reintentos son acotados y cada comunicación real usa api.

Rúbrica: cumplimiento base, S3 y rescates de S4.

### P04 — Exclusividad y recuperación de tareas

Rama: `fix/reservas-tareas-distribuidas`.

Trabajo:
- Resolver el empate auditado de dos rovers hacia una veta de una unidad mediante
  prioridad determinista observable y reservas comunicadas con costo.
- Añadir exclusión de contratos incompatibles, arbitraje entre administradores,
  vencimiento y liberación por término/fallo o muerte inferida por timeout.
- Aplicar reservas a hielo, restos y rescate, con capacidad de veta explícita si se
  permite cooperación. Compartir información solo por percepción local o api.
- Revalidar disponibilidad al aceptar y antes de ejecutar; tratar propuestas tardías
  y aceptaciones fallidas sin dar por reservada una tarea que nadie ejecutará.

Aceptación: escenarios de empates locales, dos subastadores, propuestas simultáneas,
fallos de envío y expiraciones convergen a asignaciones compatibles en un plazo
declarado. El test auditado deja de mandar ambos rovers a la veta pequeña.

Límite que debe documentarse: bajo niebla de guerra y comunicación asíncrona no se
puede garantizar conocimiento global instantáneo. Acreditar seguridad del protocolo,
resolución acotada de conflictos y reducción observada; no prometer cero coincidencias
transitorias entre agentes sin contacto ni transferencia de conocimiento.

Rúbrica: S4.

### P05 — Completar CNP en las cuatro facciones

Rama: `feature/subastas-cuatro-facciones`.

Trabajo:
- Implementar en B CNP para hielo, restos y despacho de recargadores; conservar
  preselección agresiva y mensajes limitados, sin sustituir subastas por asignación directa.
- Añadir en C subastas de carroña y completar la cobertura funcional de rescates.
- Auditar los tres tipos de tareas de A/D después de P02–P04.
- Exigir CFP, PROPOSE, ACCEPT_PROPOSAL y REJECT_PROPOSAL funcionales cuando
  hay varios postores válidos; timeout y desempate explícitos.
- Pujas con distancia, batería, carga libre pertinente y tormentas; candidatos y
  rondas acotados. Comprobar que los rechazos se aplican, no solo se envían.
- Presentar C como CNP por lotes basado en costo. Retirar afirmaciones de Vickrey
  o veracidad no sustentadas: no añadir pagos ficticios para justificar el nombre.

Aceptación: matriz automatizada A/B/C/D × hielo/restos/rescate que verifica ciclo
completo, ganador que ejecuta, perdedor que respeta la reserva y recuperación ante
fallos. Los tests no aceptan INFORM de lotes como sustituto de una subasta real.

Rúbrica: S3 y S4.

### P06 — Memoria fresca y exploración medible

Rama: `fix/memoria-cobertura-frescas`.

Trabajo:
- Completar avisos selectivos de agotamiento/consumo e invalidación de objetivos;
  preservar el tick original de observación al retransmitir para no rejuvenecer rumores.
- Deduplicar reportes y rechazar actualizaciones más antiguas que una confirmación.
- Verificar combustible 20/10, expiración de restos, historial/predicción de tormentas
  y cotas de crecimiento de contactos, cooldowns y registros por incidente.
- Medir cobertura total, cobertura exclusiva de exploradores, contribución incremental,
  redundancia y frescura; telemetría de evaluación separada de decisiones.

Aceptación: pruebas de agotamiento remoto, mensajes reordenados, revisita, TTL y
restos consumidos sin resurrección de creencias. Curvas de cobertura distinguen
roles y permiten evaluar redundancia, con almacenamiento acotado/documentado.

Rúbrica: S1 y S3.

### P07 — Roles obligatorios y FSM completas

Rama: `fix/roles-estados-obligatorios`.

Trabajo:
- Eliminar el abandono permanente de patrulla de exploradores y la inactividad
  indefinida de rovers ociosos antes de la fase final. Sustituir cuotas de reposo
  por estrategias activas compatibles con la rúbrica.
- Implementar FSM explícitas por rol en B y revisar consistencia de estados/acciones
  en A/C/D. El nombre del estado debe corresponder al comportamiento real.
- Priorizar batería <=25%, recarga, retorno del recargador tras su servicio,
  espera en base sin misión y búsqueda activa del rover.
- Definir retorno de carga y comportamiento seguro de todos los roles en fase final.
- Retirar la dependencia estratégica de D de un hook exclusivo de la letra D;
  mantener su identidad mediante decisiones legales de percepción y selección previas
  al consumo. No trasladar ese privilegio editando el motor.

Aceptación: tabla de transiciones comprobada para los tres roles y cuatro equipos;
escenarios prolongados sin objetivo conservan búsqueda/patrulla; batería 25%, 24,5%,
recarga y fase final no se saltan por comunicaciones o contratos. D funciona bajo
cualquier letra sin necesitar la interrupción exclusiva para cumplir su estrategia.

Límite: los sesgos internos residuales del motor oficial deben identificarse y
controlarse experimentalmente, sin afirmar que se corrigieron dentro de la plantilla.

Rúbrica: cumplimiento base, S1 y S2.

### P08 — Utilidad y navegación con costos energéticos justificados

Rama: `fix/utilidad-costos-energeticos`.

Trabajo:
- Alinear las utilidades con ganancia extraíble, carga disponible, costo estimado de
  ida y retorno, pasos normales/en tormenta y exposición/push según el motor oficial.
- Distinguir costos calculables de riesgos estimados por incertidumbre; documentar
  unidades, normalización y límites de las predicciones.
- Integrar consumo propio frente a transferencia a aliados críticos y costo de desvío.
- Preservar búsqueda acotada, evasión local y presupuesto de cómputo; no introducir
  planificación global perfecta usando información oculta.
- Justificar pesos iniciales y diseñar escenarios de calibración separados de prueba.

Aceptación: escenarios controlados justifican selección de ruta segura, oportunidad
de carroña, retorno temprano y objetivo descartado por inviabilidad energética. La
utilidad y los diagramas describen decisiones que realmente ejecuta el código.

Rúbrica: S2.

### P09 — Gobernanza recuperable y elección social en B

Rama: `feature/gobierno-colectivo-resiliente`.

Trabajo:
- Añadir en B elección social periódica Condorcet/Copeland con al menos las políticas
  exigidas, preferencias justificadas y ajuste real de utilidad/comunicación.
- Eliminar el punto único de fallo de los moderadores A/C/D mediante sucesión
  determinista con mensajes, periodos de vigencia y detección acotada de ausencia.
- Resolver autoridades concurrentes y mensajes tardíos con términos/versiones.
- Asegurar evidencia local/telemetría vigente, boletas o roles acotados, desempates,
  ciclos y trazas suficientes para reconstruir la elección.

Aceptación: matar al moderador antes de la primera elección no impide elecciones
posteriores; muerte de representantes, empate y ciclo no bloquean la facción.
B demuestra elección auténtica, no cambio de modo por cuota. No usar el estado
global del simulador para descubrir quién murió.

Rúbrica: S5.

### P10 — Propagación verificable de políticas

Rama: `feature/difusion-politicas-colectivas`.

Trabajo:
- Difundir la política ganadora a las unidades mediante api con fan-out, TTL/hops,
  deduplicación y presupuesto explícitos; aprovechar piggyback cuando corresponda.
- Tratar incorporación tardía, emisores muertos, mensajes viejos, autoridad nueva y
  particiones de contacto sin permitir que cada elección dispare una tormenta de mensajes.
- Aplicar cambios a pesos y umbrales de comunicación de cada unidad; dar prioridad
  local inmediata a la fase final conocida por percepción.
- Medir adopción por versión, rol y unidad viva, tiempo de propagación y costo.

Aceptación: en escenarios con conectividad y entregas exitosas, todas las unidades
alcanzables adoptan en un plazo definido; mensajes antiguos no revierten la política.
Las unidades temporalmente inalcanzables siguen una política segura y sincronizan
al restablecer contacto. Publicar la fracción no alcanzada: no ocultarla con una
variable compartida ni afirmar convergencia instantánea sin comunicación.

Rúbrica: S3 y S5.

### P11 — Evaluación reglamentaria con 400 unidades

Rama: `test/evaluacion-cuatrocientas-unidades`.

Trabajo:
- Consolidar fixtures/subclases de evaluación externas al motor para 60 rovers,
  30 exploradores y 10 recargadores por facción; 400 en total.
- Usar esa configuración como escenario principal de evaluación académica.
  Mantener 200 solo como diagnóstico de compatibilidad con la plantilla entregada.
- Finalizar por agotamiento y fase final reglamentaria. Si se alcanza un límite de
  seguridad, marcar ejecución incompleta; nunca llamarla resultado final del torneo.
- Corregir en la capa de evaluación el conteo de activas/muertas para 100 por equipo,
  sin modificar el conteo fijo de la plantilla oficial.
- Separar identidad de facción y letra/esquina en métricas. Evaluar bloques completos
  de rotaciones por semilla y registrar los sesgos del hook nativo.

Aceptación: composición exacta, fases y condición final verificadas; ningún ranking
al corte se etiqueta final. La configuración de 400 no requiere cambiar las plantillas.
Los resultados distinguen benchmark local de torneo oficial externo.

Rúbrica: cumplimiento base, S2, S6 y evidencia competitiva.

### P12 — Optimización y validación estricta de latencia

Rama inicial: `perf/presupuesto-latencia-estricto`.

Continuación tras PR #12: `perf/memoria-presupuesto-medible` ([PR #13](https://github.com/joako-baneado/mars-multiagent-simulation/pull/13)).
El cierre de P12 está integrado en `main` (`8bf04fd`) y acredita estrictamente
`<40 ms` por facción y turno en el entorno documentado. En CI se midieron ocho
ventanas de 600 ticks y dos escenarios controlados de fase final, todos con
400 unidades. Hubo 0 excedencias, máximo externo de 24,554 ms e interno de
23,356 ms. La evidencia corresponde a Ubuntu/CPython 3.11.18/Pygame 2.6.1.
Los ensayos anteriores con excedencias quedan registrados en el historial.
[Validación de P12](https://github.com/joako-baneado/mars-multiagent-simulation/actions/runs/47101802338).

Trabajo:
- Perfilar el código final de P02–P11 y localizar picos por rol, módulo y tick.
- Optimizar recorridos, ordenamientos, A*, cobertura y mantenimiento de memoria;
  presupuestar mensajes/subastas/votaciones y trabajo amortizado por turno.
- Usar cachés privadas o precálculos legales; no compartir percepciones de tormentas
  de otras unidades gratuitamente bajo la apariencia de una optimización.
- Medir dentro y fuera de decidir_unidad y agregar el total por equipo/tick,
  separando ticks de distinta carga. Registrar media, p95, p99, máximo y excedencias.
- Verificar umbral sobre el máximo de A/B/C/D, no solo p99 de C/D. Declarar hardware,
  versiones, carga, calentamiento y política para ejecuciones paralelas.

Aceptación: múltiples ejecuciones representativas de 400 unidades sin exceder 40 ms
por equipo/turno en las condiciones declaradas; sin pérdida de funcionalidades para
aprobar el test. Si persisten picos, investigar y documentar antes de declarar cumplido.
No convertir una tolerancia nueva en sustituto silencioso del requisito oficial.

Rúbrica: S6.

### P13 — Experimentos reproducibles y conclusiones sustentadas

Rama prevista: `test/experimentos-resultados-reproducibles`.

Resultado local sobre `8bf04fd`: 0/8 partidas de 400 unidades con cierre nativo; 24–49 u. de hielo al corte. Se añadieron mediciones y ablaciones reproducibles. La aceptación permanece pendiente hasta validar partidas cerradas.

Trabajo:
- Hacer que comandos documentados generen JSON, tablas y figuras desde la misma
  ejecución, con esquema, parámetros, semillas, rotaciones, commit, entorno y estado final.
- Añadir trazas de tarea/contrato y mediciones reales de distancia, desplazamientos
  redundantes, intentos fallidos, extracción y gasto de comunicaciones.
- Ejecutar ablaciones pareadas multisemilla de filtros, CNP y gobernanza; añadir
  escenarios controlados de alta tormenta y mortalidad sin alterar el motor oficial.
- Usar conjuntos de calibración y evaluación separados. Congelar parámetros antes
  de evaluar y repetir la validación final si se recalibran tras observar resultados.
- Investigar costos negativos de CNP y optimizar preselección/frecuencia si procede;
  reportar resultados desfavorables o neutros en lugar de fabricar mejoras.
- Incluir evidencia de cobertura por rol, rescates, adopción de políticas, complejidad,
  latencias máximas y consistencia competitiva en partidas completas de 400 unidades.

Aceptación: un comando regenera cada tabla/figura y sus datos; las cifras del informe
son trazables. Las conclusiones distinguen observación y causalidad, incluyen dispersión
y tamaño de muestra, y no equiparan rechazos CNP con viajes evitados.

Rúbrica: evidencia experimental de S1–S6 y soporte al desempeño competitivo.

### P14 — Informe, empaquetado y cierre de la rúbrica

Rama: `docs/informe-entrega-verificados`.

Trabajo:
- Reescribir documentación de cada entrega con estructura explícita por seis sesiones.
  Como se corregirán cuatro facciones, generar un Informe_EquipoX.pdf por facción que
  se presente como entregable; cada uno debe ser autocontenido y tener <=12 páginas.
- Incluir representación/olvido y complejidad; FSM completas de los tres roles;
  utilidad y calibración; ontologías y secuencias de auxilio, hallazgos y CNP; pujas,
  empates/expiración; políticas, votos/duelos o consenso; arquitectura y profiling.
- Reemplazar afirmaciones no sustentadas sobre oficialidad, Vickrey, O(1), ausencia
  de redundancia, paralelismo y garantías universales de tiempo real.
- Incorporar resultados finales de P13 y limitaciones del motor. No inventar el punto
  de torneo oficial; dejar su resultado externo explícitamente pendiente si corresponde.
- Generar Proyecto_EquipoX.zip por entrega con equipoX.py e Informe_EquipoX.pdf y
  verificar instalación/carga aislada sobre las plantillas intactas.
- Renderizar y revisar visualmente todos los PDF; comprobar diagramas, legibilidad,
  tablas, referencias y ausencia de cortes. Revisar PEP 8, docstrings y dependencias.
- Ejecutar la matriz final de rúbrica, integridad, regresiones, partidas completas y
  profiling sobre el commit candidato; registrar SHA y manifiesto de entregables.

Aceptación: cada ZIP se puede extraer y usar con el motor/base originales sin archivos
auxiliares de estrategia. Cada PDF cumple límite y estructura; cada afirmación tiene
evidencia trazable. El cierre enumera criterios cumplidos, limitaciones residuales y
cualquier resultado externo pendiente, sin autocalificarse 20/20 por anticipado.

Rúbrica: entregables y cierre completo de S1–S6.

## Dependencias y registro

Orden acordado: P01 → P02 → P03 → P04 → P05 → P06 → P07 → P08 → P09 → P10
→ P11 → P12 → P13 → P14.

Cada PR puede introducir las pruebas necesarias para su alcance, pero no implementar
por adelantado un plan posterior. Si una corrección posterior revela una regresión,
arreglarla y explicarla en el plan activo; si exige un cambio sustancial de alcance,
actualizar el registro antes de continuar.

| Plan | Estado | Rama | PR / commit |
|---|---|---|---|
| P01 | Fusionado | codex/p01-base-verificacion | [PR #1](https://github.com/joako-baneado/mars-multiagent-simulation/pull/1) |
| P02 | Fusionado | fix/p02-ejecucion-contratos | [PR #2](https://github.com/joako-baneado/mars-multiagent-simulation/pull/2) |
| P03 | Fusionado | fix/solicitudes-rescate-fiables | [PR #3](https://github.com/joako-baneado/mars-multiagent-simulation/pull/3) |
| P04 | Fusionado | fix/reservas-tareas-distribuidas | [PR #4](https://github.com/joako-baneado/mars-multiagent-simulation/pull/4) |
| P05 | Fusionado | feature/subastas-cuatro-facciones | [PR #5](https://github.com/joako-baneado/mars-multiagent-simulation/pull/5) |
| P06 | Fusionado | fix/memoria-cobertura-frescas | [PR #6](https://github.com/joako-baneado/mars-multiagent-simulation/pull/6) |
| P07 | Fusionado | fix/roles-estados-obligatorios | [PR #7](https://github.com/joako-baneado/mars-multiagent-simulation/pull/7) |
| P08 | Fusionado | fix/utilidad-costos-energeticos | [PR #8](https://github.com/joako-baneado/mars-multiagent-simulation/pull/8) |
| P09 | Fusionado | feature/gobierno-colectivo-resiliente | [PR #9](https://github.com/joako-baneado/mars-multiagent-simulation/pull/9) |
| P10 | Fusionado | feature/difusion-politicas-colectivas | [PR #10](https://github.com/joako-baneado/mars-multiagent-simulation/pull/10) |
| P11 | Fusionado | test/evaluacion-cuatrocientas-unidades | [PR #11](https://github.com/joako-baneado/mars-multiagent-simulation/pull/11) |
| P12 | Acreditado en Linux documentado e integrado en `main` | `perf/memoria-presupuesto-medible` | [PR #13](https://github.com/joako-baneado/mars-multiagent-simulation/pull/13); `8bf04fd`; 203 pruebas; [10/10 casos, máximo externo 24,554 ms](https://github.com/joako-baneado/mars-multiagent-simulation/actions/runs/47101802338) |
| P13 | Experimentos locales ejecutados; aceptación competitiva pendiente | `test/experimentos-resultados-reproducibles` | 0/8 partidas cerradas; 16 diagnósticos anteriores y 13 corridas propias de CUERVO; [Informe de P13](EXPERIMENTOS_P13.md) |
| P14 | PDF y paquete académico de CUERVO preparados | docs/cierre-final-cuervo | [Cierre de CUERVO](CIERRE_CUERVO.md) |
