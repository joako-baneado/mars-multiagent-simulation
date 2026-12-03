# Mars Multi-Agent Simulation — Ecosistema TB2 (4 Equipos Autónomos)

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Pygame](https://img.shields.io/badge/Pygame-2.5%2B-00A86B)](https://www.pygame.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Simulación multiagente competitiva en Marte (`60×45`) desarrollada en Python/Pygame, junto con el diseño, implementación y validación experimental de **cuatro facciones autónomas descentralizadas**: **LA AGENCIA** (`equipoA.py`), **RAVAGERS** (`equipoB.py`), **COLMENA** (`equipoC.py`) y **CUERVO** (`equipoD.py`).

Todas las facciones heredan estrictamente de `EquipoBase` sin modificar el motor (`simulador.py`) ni la interfaz base (`equipo_base.py`) —verificado mediante firmas **SHA-256**—, respetando la **regla de integridad arquitectónica**: cada unidad posee memoria espacial privada bajo niebla de guerra y toda comunicación remota fluye exclusivamente mediante mensajes estructurados **FIPA-ACL** con costo energético (`-0.5%` por envío y `-0.5%` por recepción).

---

## Los 4 Equipos Autónomos

| Facción | Archivo | Paradigma Core | Coordinación / Subastas | Elección Social / Gobernanza | Fortaleza Principal |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **LA AGENCIA** | `equipoA.py` | Arquitectura de 6 capas con pesos normalizados pendientes de recalibración | **CNP** descentralizado (`K=2`, contratos hasta 120 ticks) | Deliberación ordinal con boletas reales (2 fases + Copeland) y sucesión | Mayor volumen de hielo (`184.0 u.` en 4-Way; `10/10` vs. `EquipoBase`) |
| **RAVAGERS** | `equipoB.py` | **Blitz Central Agresivo** + Encadenamiento 5/5 + búsqueda continua | CNP selectivo de hielo, restos y rescates (`K=2`) | Condorcet/Copeland periódico; políticas de utilidad y comunicación | Mayor Ratio medio a 200 u. (`0.02437`, 4/8 victorias, solo `782` msgs) |
| **COLMENA** | `equipoC.py` | **Utilidad marginal normalizada** por anillos concéntricos ($R_1, R_2, R_3$) | **CNP por lotes basado en costo**, restos y rescates | **Condorcet / Copeland ponderado** por crisis y sucesión | **1.º lugar bajo estrés 400 u.** (`0.01877`, `193 u.`) y menor `p99` |
| **CUERVO** | `equipoD.py` | **Enjambre fantasma rival-aware** + mapa de calor $5\times 5$ + estela de tormenta | **CNP Doble Mercado** (`hielo_sigilo`, `soporte_carrona`, `rescate`) | **Votación por Aprobación + Copeland** y sucesión | Mayor supervivencia (`39.6/50`), pico absoluto (`0.02943`); selección táctica previa al consumo |

---

La gobernanza usa un consejo de ocho direcciones conocidas, mensajes pagados,
boletas locales, autoridades con vigencia y resultados versionados. Se requieren
al menos dos roles distintos; durante particiones pueden coexistir autoridades.
Las políticas se difunden con relés limitados, adjuntos y consultas rotativas al
consejo; las unidades sin certificado vigente adoptan un modo conservador.
Véase [difusión, métricas y límites](docs/DIFUSION_POLITICAS.md).
Véase [protocolo y límites](docs/GOBIERNO_RECUPERABLE.md).

## Evaluación académica y evidencia histórica

La evaluación principal usa **400 unidades: 60 rovers, 30 exploradores y 10
recargadores por facción**, con cuatro rotaciones por semilla. Las 200 unidades
son solo compatibilidad con la plantilla. Un corte de seguridad se registra como
incompleto y solo publica ranking provisional; el ranking final local exige
agotamiento y fase final nativa completa. Ningún benchmark local es el torneo
oficial externo. Véase [configuración, resultados y límites](docs/EVALUACION_400.md).

Las cifras competitivas de las tablas e imágenes históricas siguientes y de la
tabla inicial de facciones corresponden a versiones anteriores. No son resultados
del código actual ni acreditan finalización reglamentaria o latencia actual.

## Resultados históricos

### 1. Benchmark local histórico de 200 unidades (compatibilidad)

La ejecución histórica reportó los siguientes datos; su diseño no completa las cuatro rotaciones por cada semilla:

| Facción | Victorias (1.º) | Pos. Media | Ratio Medio | Min–Max Ratio | Hielo (u.) | Batería (%) | Activas (/50) | Mensajes | `p99` (ms) | Máx (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **RAVAGERS** | **4** | **2.00** | **0.02437** | `0.0200–0.0280` | 162.4 | **6669.9** | 26.3 | **782** | 7.251 | **13.373** |
| **LA AGENCIA** | 2 | 2.50 | 0.02318 | `0.0202–0.0271` | **184.0** | 7920.4 | 25.5 | 1455 | 10.357 | 17.414 |
| **CUERVO** | 1 | 2.50 | 0.02264 | `0.0150–0.0294` | 163.1 | 7253.8 | **39.6** | 1206 | 8.414 | 15.580 |
| **COLMENA** | 1 | 3.00 | 0.02165 | `0.0177–0.0241` | 142.9 | 6720.4 | 38.4 | 1055 | **7.055** | 13.577 |

![Resultados del Torneo 4-Way](informe/figuras/torneo_4way_ratio.png)

### 2. Prueba de Estrés 4-Way a 400 Unidades Concurrentes (`100`/equipo, `seed=100`, 1200 ticks)

El corte histórico de 1200 ticks reportó los siguientes datos. No demuestra una partida completa ni cumplimiento actual del máximo de 40 ms:

| Facción | Pos. | Ratio | Hielo (u.) | Batería (%) | Activas (/100) | Media (ms) | `p99` (ms) | Máx (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **COLMENA** | **1.º** | **0.01877** | **193** | **10282.0** | **81** | 1.804 | **8.336** | 25.741 |
| **CUERVO** | 2.º | 0.01524 | 168 | 11022.5 | 75 | 1.920 | 12.195 | 14.926 |
| **RAVAGERS** | 3.º | 0.01354 | 156 | 11524.5 | 66 | **1.118** | 9.648 | **14.796** |
| **LA AGENCIA** | 4.º | 0.00973 | 115 | 11816.0 | 70 | 1.698 | 15.699 | 21.314 |

![Eficiencia y Escalabilidad 200 vs 400u](informe/figuras/torneo_4way_eficiencia.png)

### 3. Benchmark Base (`benchmark_equipoP.py`, LA AGENCIA vs. 3 `EquipoBase`, 10 partidas)

- **1.º lugar en 10/10 partidas** (`100%` de victorias).
- **Ratio promedio:** `0.02545` frente a `0.01563` del mejor oponente base (**`+62.8%`**).
- **Pico de rendimiento:** `0.0341` con `206 u.` de hielo depositado (Partida 3, semilla `134`).
- **Ablaciones verificadas (`seed=100`):** Filtros FIPA-ACL bloquean `7611` envíos (`-32.8%` mensajes, `+6.1%` Ratio); CNP evita `68` desplazamientos duplicados; cobertura alcanza `84.0%` en 50 ticks.

---

## Arquitectura Modular de Referencia (6 Capas)

```mermaid
flowchart LR
    S1["1. Percepción y Memoria<br/>(Creencias privadas, decay)"] --> S3["3. Router FIPA-ACL<br/>(Filtros, cooldown, lotes)"]
    S3 --> S4["4. Subastas / Coord.<br/>(CNP / Lotes / Triaje)"]
    S1 --> S2["2. Utilidad U(s,a) y FSM<br/>(A* acotado, carroña)"]
    S3 --> S5["5. Elección Social<br/>(Deliberación / Condorcet / Aprob.)"]
    S4 --> S2
    S5 --> S2
    S2 --> S6["6. Profiling y Caché O(1)<br/>(time.perf_counter)"]
```

---

## Estructura del Repositorio

```text
.
├── simulador.py              # Motor gráfico y lógico de la simulación en Marte (Pygame)
├── equipo_base.py            # Clase base EquipoBase, constantes y contrato de percepción/comms
├── equipoA.py                # LA AGENCIA — 6 capas modulares + RL-CEM + CNP + deliberación/Copeland
├── equipoB.py                # RAVAGERS — Blitz Central Agresivo + CNP selectivo + búsqueda continua
├── equipoC.py                # COLMENA — Anillos concéntricos + Batch Digest + CNP por lotes + Condorcet
├── equipoD.py                # CUERVO — Rival-aware 5x5 + Race Check + Hook D + CNP dual + Aprobación
├── benchmark_torneo.py       # Evaluación local 400u, bloques de 4 rotaciones y cortes explícitos
├── benchmark_equipoP.py      # Suite base LA AGENCIA vs. 3 EquipoBase (10 semillas, ablaciones y profiling)
├── entrenar_la_agencia.py    # Calibración offline de hiperparámetros vía RL-CEM paralelo
├── Enunciado.pdf             # Enunciado oficial del proyecto
├── informe/                  # Informe técnico LaTeX/PDF, resultados JSON y figuras
│   ├── Informe_EquipoA.pdf
│   ├── Informe_EquipoA.tex
│   ├── resultados_torneo_4way.json
│   ├── resultados_experimentos.json
│   ├── figuras/
│   └── *.json
├── requirements.txt
└── LICENSE
```

---

## Instalación y Uso

### Verificación automatizada

```bash
python -m verification.integrity
python -m unittest discover -s tests -t . -v
python -m verification.audit_scenarios
```

La suite comprueba las plantillas contra hashes de referencia, el costo real de
mensajería y la integración aislada de A/B/C/D. Los diagnósticos conservan fallos
pendientes de la auditoría: **pasar la suite base no acredita toda la rúbrica**.
Consulta [el alcance y los comandos](docs/VERIFICACION.md) y los
[14 planes de corrección](docs/PLANES_IMPLEMENTACION.md).

[P02](docs/P02_CONTRATOS.md) corrige la ejecución y el ciclo de vida de contratos
en A/C/D. Los informes y resultados experimentales anteriores corresponden al
código previo; se regenerarán en P13/P14.

[Las solicitudes de rescate](docs/RESCATES_FIABLES.md) ahora tienen reintentos,
confirmaciones correlacionadas, deduplicación y presupuesto energético en A/B/C/D.

[Las reservas distribuidas](docs/RESERVAS_TAREAS.md) añaden desempate local,
adopción confirmada de contratos, resolución de conflictos y recuperación por
liberación o vencimiento, con mensajería de costo real.

[Las subastas de las cuatro facciones](docs/SUBASTAS_FACCIONES.md) cubren hielo,
restos y rescates mediante CFP, PROPOSE, ACCEPT y REJECT. C usa costos heurísticos
sin pagos ni garantía de veracidad. La matriz de pruebas comprueba ganador,
rechazo efectivo, acciones del motor y recuperación ante fallos.

[La memoria fresca y cobertura](docs/MEMORIA_COBERTURA.md) conservan las fechas
de observación, invalidan recursos agotados y miden cobertura, exclusividad de
exploradores, redundancia y frescura desde los benchmarks, fuera de las decisiones.

[Los roles y sus estados](docs/ROLES_ESTADOS.md) mantienen búsqueda y patrulla,
priorizan batería y retorno, y evalúan la táctica de D antes del consumo. El sesgo
residual de la letra D en el motor oficial está reproducido y documentado.

[La utilidad y navegación energética](docs/UTILIDAD_ENERGIA.md) usan costos de
paso 1/5, retorno completo, ganancia útil y riesgos separados de pulso/empuje.
Los pesos iniciales requieren nueva calibración y no acreditan una mejora de Ratio.

### 1. Requisitos e instalación

```bash
python -m venv .venv
# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Ejecutar la simulación interactiva

```bash
python simulador.py
```

**Controles en ventana:**
- `ESPACIO`: Pausar / Reanudar
- `+` / `-`: Cambiar velocidad de visualización (`1x`, `2x`, `4x`)
- `R`: Reiniciar partida
- `ESC`: Salir

### 3. Reproducir benchmarks

```bash
# Diagnóstico funcional corto con 400 unidades
python benchmark_torneo.py --quick

# Evaluación principal: cuatro rotaciones por cada semilla
python benchmark_torneo.py --full --seeds 100 117 --max-ticks 5000 --output evaluacion400.json

# Compatibilidad explícita con las 200 unidades de la plantilla
python benchmark_torneo.py --quick --compat200

# Diagnóstico histórico de LA AGENCIA vs. tres EquipoBase
python benchmark_equipoP.py --quick
```

La evaluación `--full` devuelve código 2 si alguna partida llega al corte sin
finalizar. Conserva el JSON y los archivos de cada rotación; no lo interpretes como
un torneo final aprobado. `--check-latency` exige máximos internos y externos
<40 ms por facción/tick para las cuatro estrategias y devuelve 1 si falla.
La medición estricta, sus condiciones y limitaciones están en
[Presupuesto de latencia](docs/LATENCIA_ESTRICTA.md).

```bash
python -m verification.latency_scenarios --seeds 100 117 --rotations 0 1 --ticks 600 --metrics both --output latencia.json
```

El calentamiento y las pausas de GC cuentan. El modo mínimo retira solo los
observadores de cobertura y políticas; conserva todas las funciones de los agentes.

### 4. Re-entrenar pesos con RL-CEM paralelo

```bash
python entrenar_la_agencia.py
```

---

## Informe Técnico y Evidencia Experimental

Todos los detalles matemáticos, diagramas TikZ, comparativa de los 4 equipos, pruebas de ablación y resultados crudos en JSON se encuentran en [`informe/`](informe/README.md), incluyendo el documento compilado [`informe/Informe_EquipoA.pdf`](informe/Informe_EquipoA.pdf).

---

## Licencia

Distribuido bajo licencia **MIT**. Consulta [`LICENSE`](LICENSE) para más información.


## Runtime reproducible para medir latencia

El motor solo requiere Pygame. Para medir P12, crea un entorno nuevo con Python
3.11 e instala `requirements-simulation.txt`; no reutilices el entorno de análisis.
Retira setuptools solo de ese entorno de ejecución: no lo requiere el motor.
Pygame conserva su API y usa su alternativa estándar cuando `pkg_resources`
no está instalado.

```powershell
py -3.11 -m venv .venv-simulacion
.venv-simulacion\Scripts\python -m pip install -r requirements-simulation.txt
.venv-simulacion\Scripts\python -m pip uninstall -y setuptools
.venv-simulacion\Scripts\python -m verification.latency_scenarios --seeds 100 117 134 151 --rotations 0 1 2 3 --ticks 600 --metrics both --isolate-cases --output latencia.json
```

En Linux, usa `python3.11 -m venv .venv-simulacion` y
`.venv-simulacion/bin/python` en los comandos siguientes. Para generar figuras,
instala `requirements-analysis.txt` en un entorno de análisis. No se eliminan las figuras:
Matplotlib se carga cuando se solicitan. Los resultados con el entorno completo
se conservan en [la evidencia de latencia](docs/LATENCIA_ESTRICTA.md).
