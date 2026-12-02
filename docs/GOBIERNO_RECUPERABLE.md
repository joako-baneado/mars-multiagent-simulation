# Gobierno colectivo recuperable

P09, rama `feature/gobierno-colectivo-resiliente`, sobre PR #8 fusionado.
Cada estrategia incluye el protocolo en su propio archivo para conservar la entrega
individual: no importa otras facciones, el motor ni fixtures de evaluación.

## Autoridad y recuperación

El consejo conoce solamente ocho direcciones: rover_0, expl_0, rover_1, rec_0,
expl_1, rover_2, rec_1 y rover_3 de su letra. No conoce sus posiciones ni si viven.
El primero intenta asumir en tick 24; los siguientes escalonan su candidatura
cuatro ticks por posición. Una autoridad tiene vigencia máxima de 64 ticks y
renueva cada 24 mediante mensajes `AUTORIDAD`, ontología `collective-governance`.
Tras expirar una vigencia, cada candidato espera otros 1 + 4*posición ticks.
La generación propuesta es max(generación conocida + 1, tick // 64).

Se prefiere mayor generación; a igualdad, la primera dirección del consejo.
El receptor directo comprueba que el emisor es la autoridad declarada. Un término
superior cancela la ronda y cola anteriores. Una renovación antigua no reduce una
vigencia más reciente. No se consulta el estado global para detectar muertos:
la ausencia se infiere de la expiración, no del retorno False de un envío.
La sucesión requiere supervivientes con energía y decisiones/entregas posteriores;
no garantiza disponibilidad con un único participante ni ausencia de pérdidas.

## Elecciones con evidencia local

La primera ronda comienza como pronto en tick 40 u ocho ticks después de asumir.
Cada cierre programa la siguiente para 32 ticks después. La primera fase recoge
boletas durante 20 ticks. El moderador emite su propia boleta; los demás responden
al CFP mediante PROPOSE/BOLETA usando la API y su batería real. No se calculan
preferencias ficticias de otros agentes dentro del moderador.

Los roles son moderación (autoridad), exploración (otro explorador), seguridad
(recargador) y logística (otro rover). Se selecciona como máximo una boleta por
rol, con desempate por ID entre las recibidas. Si falta el representante habitual,
puede votar otro miembro de ese rol. Se exige moderador con evidencia vigente y
al menos dos roles diferentes; sin quorum se conserva la política previa y se
registra el intento fallido. Es un consejo degradable, no mayoría del censo ni
consenso bizantino. Una partición puede producir elecciones incompatibles; al
restaurar entregas se impone el orden de términos. No se garantiza un único líder
durante una partición. Los certificados no tienen firmas criptográficas: se asumen
agentes honestos y la identidad de emisor proporcionada por la API.

Cada boleta contiene ranking completo de cuatro políticas, aprobaciones únicas,
rol derivado del ID y evidencia: tick, batería propia efectiva, carga, cantidades
acotadas de vetas/ricas/restos/tormentas de memoria local. Se valida forma, límites,
identidad, ronda y fase; evidencia de hasta 32 ticks, observada después del inicio
de ronda. Se revalida al cerrar y al recibir resultados. Duplicados no reemplazan
el primer voto recibido; votos fuera de plazo o de ronda diferente se descartan.

Preferencias: expansión parte de 3, ahorro de 2, carroña de 1 y final de 0;
exploración favorece expansión (+2 y hasta +1,5 por vetas ricas); logística favorece
ahorro (+1 y carga/5); seguridad favorece carroña (+1). Batería <60 suma 5 a ahorro,
dos tormentas suman 4, y hasta tres restos suman a carroña. C favorece anillo interno
(+2) antes del tick 64. La fase final local suma 100 a repliegue. Se aprueban
opciones a distancia máxima 0,85 del mejor puntaje. Son heurísticas iniciales,
no pesos calibrados estadísticamente.

| Facción | Regla ejecutada |
|---|---|
| A | Dos fases reales. Envía primeras preferencias como críticas; cada votante suma 0,5 por crítica a esa opción y vuelve a votar. Fase 2 dura 16 ticks y exige haber emitido en fase 1. Consenso ordinal si ceil(75% de boletas válidas) coinciden en primera opción; si no, Condorcet/Copeland. Sin LLM ni dependencia de AutoGen. |
| B | Ganador Condorcet estricto, si existe; en otro caso Copeland. |
| C | Condorcet/Copeland ponderado: peso 2 para roles distintos de moderación con batería <60 o al menos dos tormentas; peso 1 en otro caso. Conserva sus cuatro políticas de anillos. |
| D | Mayor número de aprobaciones; empate por Copeland y orden fijo. Conserva sus cuatro políticas tácticas. |

Copeland asigna 1 por duelo ganado y 0,5 por empate. El último desempate sigue
el orden de las cuatro políticas declaradas en cada archivo, también ante ciclos.
Las trazas contienen boletas, primera fase de A, matriz de duelos, pesos, conteos
de aprobación, Copeland, Condorcet, ganador, término, ronda, fase y quorum.

## Adopción y efectos

RESULTADO transporta de dos a cuatro boletas seleccionadas, incluida la del líder.
El receptor revalida y recalcula la ganadora antes de adoptar. La versión ordena
(generación, prioridad del líder, ronda); una versión anterior no revierte otra.
El epoch numérico es solo compatibilidad de visualización. Se eliminaron las rutas
antiguas de telemetría y piggyback `_gov` sin autoridad que permitían saltar el protocolo.
La fase final conocida por percepción aplica inmediatamente la última política y
no permite que un resultado vuelva a una política ordinaria.

B usa expansión agresiva, ahorro energético, supervivencia carroña y repliegue final.
Los multiplicadores sobre pesos (hielo, energía, costo, riesgo) son respectivamente
(1,15;1;1;1), (0,90;1;1,5;1,5), (0,80;1,8;1,1;1,4) y (0,40;1;2;2), antes de la
normalización energética existente. Ahorro duplica cooldowns de hallazgos y
supervivencia reduce el de restos a max(8, cooldown//2). Las prioridades de seguridad
se conservan. A/C/D conservan sus efectos locales de política sobre utilidad/comunicación.
Los resultados se envían al consejo. P10 añade difusión y reparación por mensajes:
ver [DIFUSION_POLITICAS.md](DIFUSION_POLITICAS.md). No existe sincronización global gratuita.

## Límites y verificación

Cada decisión intenta como máximo dos envíos de gobierno, además de los demás
protocolos, sujetos al saldo y prioridad de rol. La cola tiene 48 entradas y deduplica
destino/evento/ronda/fase; descarta pendientes de más de 24 ticks o término obsoleto.
Los marcos recibidos admiten hasta 32 ticks y requieren autoridad vigente.
Historial local: 16 rondas; votos emitidos: 16 claves/128 ticks. El historial agregado
es solo de evaluación, hasta 256 trazas; no se lee para decidir. Los contadores del
profiling cuentan únicamente elecciones completadas, no rondas sin quorum.

```bash
python -m unittest tests.test_governance -v
python -m unittest discover -s tests -t . -v
python -m verification.integrity --reference-dir ..
```

Las pruebas pagan comunicaciones mediante CommsAPI original; el fixture protocolar
mantiene posiciones fijas, sin ejecutar movimientos. Incluye muerte del moderador
antes y después de elegir, representantes ausentes, quorum insuficiente, partición
con pérdidas después del cobro, ciclos/empates, evidencia caducada, fuente incorrecta,
duplicados, resultados alterados, versiones/renovaciones, fase final y efectos de B.
La validación de P09 sumó 153 pruebas, incluyendo carga individual aislada.
Las cifras siguientes son la integración histórica de P09; P10 registra las suyas.

Integración adicional con movimiento real: seed 100, 200 unidades, corte 240 ticks,
Windows/Python 3.11.9/Pygame 2.6.1. Elecciones completadas: A=3, B=2, C=3, D=3;
máximos internos de decisión: A=28,64 ms, B=36,86 ms, C=31,51 ms, D=32,13 ms.
No es una partida completa, evidencia de mejora de Ratio, validación de adopción
total ni certificación de 40 ms con 400 unidades. Las plantillas oficiales permanecen
intactas; los datos históricos del informe no se regeneran con esta comprobación.
