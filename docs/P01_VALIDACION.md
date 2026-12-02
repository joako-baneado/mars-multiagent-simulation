# P01 — Resultado de validación local

Base revisada: `888f21c68654e8b044e36e41c43f198fb6ac901d`.
Rama: `codex/p01-base-verificacion`.
Entorno: Windows, Python 3.11.9, Pygame 2.6.1 (SDL 2.28.4).

| Comando / comprobación | Resultado |
|---|---|
| `python -m verification.integrity --reference-dir ..` | Las dos plantillas coinciden con originales locales y hashes fijados; diferencias brutas solo CRLF/LF |
| `python -m unittest discover -s tests -t . -v` | 21 pruebas aprobadas, sin omitidas ni expected failures |
| Integración aislada | A/B/C/D ejecutan 12 ticks con los tres roles y sin fallback para la facción evaluada |
| Dependencia deliberada A → B | Detectada en una copia temporal; fuente real intacta |
| Alteración previa de plantilla | Rechazada en una copia temporal, aunque no cambie durante la prueba |
| `python -m verification.audit_scenarios` | Se reproducen adjudicación remota incompleta, falta de reintentos A/C/D y empate hacia veta pequeña |
| Diff de estrategias y plantillas | Sin cambios |

La opción `--stress400` conserva además el diagnóstico lento de gobernanza y
profiling. Sus resultados son observaciones del equipo de ejecución, no un
criterio aprobado de latencia ni un torneo oficial.

Se añade CI Linux/Python 3.10 y 3.11. Su resultado remoto se revisará en el PR;
esta tabla no presenta esos entornos como ejecutados localmente.

P01 aporta una base de verificación. No corrige ni da por aprobados los defectos
funcionales de P02–P14. Las estrategias, el motor, la clase base y los resultados
experimentales previos conservan su contenido.
