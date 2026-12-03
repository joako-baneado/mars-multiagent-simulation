# Informes y evidencia experimental

## Entrega de CUERVO

- [PDF del informe de CUERVO](Informe_EquipoD.pdf).
- [Fuente del informe](Informe_EquipoD.tex).
- [Resultados, comandos de reproducción y ZIP académico](../docs/CIERRE_CUERVO.md).
- [Evaluación local con cuatro facciones](../docs/EXPERIMENTOS_P13.md).

## Material histórico

Esta carpeta conserva el informe técnico y los experimentos de una versión
anterior de las cuatro facciones. Los ocho casos de 200 unidades se cortaron
con hielo pendiente. El caso histórico de 400 unidades agotó el hielo y registró
una sola rotación. Para la versión actual, consulta la
[evaluación académica y el veredicto competitivo](../docs/EXPERIMENTOS_P13.md).

## Contenido

- [`Informe_EquipoA.pdf`](Informe_EquipoA.pdf) — Informe técnico compilado (8 páginas: arquitectura comparada de los 4 equipos, Suite 1 vs. `EquipoBase` y Suite 2 de evaluación local y estrés de 400 unidades).
- [`Informe_EquipoA.tex`](Informe_EquipoA.tex) — Código fuente LaTeX del informe (incluye diagramas TikZ de arquitectura, FSM y secuencia FIPA-ACL).
- [`resultados_experimentos.json`](resultados_experimentos.json) — Resultados completos de la Suite 1 (`benchmark_equipoP.py`): torneo de 10 semillas vs. `EquipoBase`, ablaciones (FIPA-ACL y CNP) y profiling de latencia (200 y 400 unidades).
- [`resultados_torneo_4way.json`](resultados_torneo_4way.json) — Resultados históricos de la Suite 2 (`benchmark_torneo.py`). Ocho cortes de 200 unidades, telemetría y una ejecución local de 400 unidades.
- [`rl_calibracion.json`](rl_calibracion.json) — Historial de convergencia de la calibración paralela RL-CEM.
- [`comparativa_entrenamiento.json`](comparativa_entrenamiento.json) — Comparativa en semillas de validación no vistas (`101, 202, 303, 404`).
- `figuras/` — Gráficos generados con `matplotlib`:
  - `torneo_ratio.png`: Distribución de Ratio en el torneo base de 10 partidas (LA AGENCIA vs. 3 `EquipoBase`).
  - `torneo_4way_ratio.png`: Distribución y evolución de Ratio en ocho cortes de 200 unidades.
  - `torneo_4way_eficiencia.png`: Eficiencia energética (Hielo vs. Batería y mensajes FIPA-ACL) y escalabilidad 200 vs. 400 unidades.
  - `profiling_4way_400u.png`: Latencia por facción bajo estrés 4-Way con 400 unidades concurrentes frente al límite de 40 ms.
  - `cobertura_mapa.png`: Cobertura acumulada del mapa `60×45` bajo niebla de guerra.
  - `comms_ablation.png`: Impacto de los filtros anti-saturación FIPA-ACL.
  - `cnp_ablation.png`: Ablación de subastas Contract Net Protocol (CNP).
  - `rl_calibracion.png`: Convergencia de RL-CEM.
  - `profiling_latencia.png`: Histograma de latencia aislada por tick a 200 y 400 unidades.

## Recompilar el informe LaTeX

```bash
pdflatex Informe_EquipoA.tex
pdflatex Informe_EquipoA.tex
```
