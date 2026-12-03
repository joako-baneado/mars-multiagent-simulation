# Cierre de la entrega de CUERVO

El informe técnico, su fuente y la evidencia se prepararon para
`equipoD.py` de la revisión `8bf04fd2650d3ef45da561b3cf6fa0f0d5aa91d6`.
Se conservaron los bytes del agente competitivo y las plantillas del
simulador. El evaluador externo añade la opción `--target EquipoD`
para configurar únicamente a CUERVO, incluso cuando ocupa otra letra.

- [Informe técnico de CUERVO](../informe/Informe_EquipoD.pdf).
- [Fuente LaTeX](../informe/Informe_EquipoD.tex).
- [Resultados de las 13 corridas de CUERVO](../verification/results/experimentos_cuervo.json).
- [Evaluación competitiva local de ocho partidas](EXPERIMENTOS_P13.md).
- [Acreditación de latencia de P12](LATENCIA_ESTRICTA.md).

## Resultados y alcance

Las 10 corridas pareadas de evaluación usaron la población académica de
400 unidades, semillas 100 y 117, rotación 0 y corte al tick 240. Se
preservó la firma inicial del mundo dentro de cada pareja. El escenario
de tormentas añade cuatro tormentas al escenario de referencia.
Las tres corridas de sensibilidad al peso de tormenta usaron la semilla
11, reservada para calibración, y un corte al tick 160.

| Prueba | Qué se cambió | Resultado observado |
|---|---|---|
| Mensajería | Se quitó la espera mínima por objetivo. Se conservaron umbrales, presión rival, deduplicación y protecciones energéticas. | El gasto ACL subió en ambas semillas. El efecto sobre Ratio cambió de signo. |
| Contract Net | Se desactivaron las subastas de CUERVO. | El Ratio aumentó en ambos pares. Los pasos extra observados hacia objetivos compartidos bajaron de 1 a 0 y de 3 a 1. |
| Gobernanza | Se omitieron elección y difusión usando el escenario de tormentas. | El Ratio bajó en la semilla 100 y subió en la 117. |
| Sensibilidad | Se multiplicó solo el peso de tormenta por 0,8 o por 1,2. | Reducirlo elevó el Ratio en la semilla de calibración. Subirlo dejó las métricas registradas iguales al control. Se conservó el agente original para la entrega. |

Cada corte conserva `status = incomplete` y una fotografía provisional.
En la evaluación competitiva, las ocho corridas con cuatro rotaciones por
semilla quedaron sin cierre nativo. CUERVO fue líder provisional dos veces.
La clasificación oficial sigue pendiente de la competencia del curso.
La acreditación de latencia de P12 corresponde a las condiciones del CI
documentado. Los picos superiores a 40 ms de la evaluación larga local
se incluyen en el informe.

## Reproducir el diagnóstico

Desde la raíz, instalar las dependencias de simulación con
`python -m pip install -r requirements-simulation.txt`. Usar
`PYTHONHASHSEED=0` y ejecutar los comandos siguientes de forma secuencial.
Cada comando guarda los archivos crudos por corrida, el manifiesto y las
comparaciones pareadas.

```bash
export PYTHONHASHSEED=0 PYGAME_HIDE_SUPPORT_PROMPT=1
python -m verification.experiments --target EquipoD --seeds 100 117 \
  --rotations 0 --ticks 240 --scenarios normal \
  --variants base sin_cooldown sin_cnp --no-figures --output resultados_normal
python -m verification.experiments --target EquipoD --seeds 100 117 \
  --rotations 0 --ticks 240 --scenarios tormentas \
  --variants base sin_gobernanza --no-figures --output resultados_tormentas
python -m verification.experiments --target EquipoD --calibration \
  --seeds 11 --rotations 0 --ticks 160 --scenarios normal \
  --no-figures --output resultados_calibracion
python -m unittest discover -s tests -t .
```

El JSON resumido conserva el estado, gasto, Ratio y firma inicial de
cada corrida, además de las huellas SHA-256 de las fuentes y resultados
crudos. Las 209 pruebas automatizadas pasaron en la copia de trabajo de
la entrega. La clasificación oficial y cualquier nueva validación en el
entorno de competición quedan fuera de ese resultado.

## Construir el PDF y el ZIP académico

```bash
cd informe
latexmk -pdf -interaction=nonstopmode -halt-on-error Informe_EquipoD.tex
cd ..
python -m zipfile -c Proyecto_EquipoD.zip equipoD.py informe/Informe_EquipoD.pdf
python -m zipfile -l Proyecto_EquipoD.zip
```

El PDF comparativo resultante tiene nueve páginas A4. El ZIP académico de la letra D
contiene únicamente `equipoD.py` e `Informe_EquipoD.pdf` en la raíz.
