"""
benchmark_torneo.py
===================
Suite de verificación funcional, integridad arquitectónica, torneo 4-way
con rotación de esquinas (LA AGENCIA vs RAVAGERS vs COLMENA vs CUERVO) y
evaluación académica principal de 400 unidades; latencia observada, no certificada.

NO modifica `simulador.py` ni `equipo_base.py` (verifica SHA-256 al inicio y al final).
"""

from __future__ import annotations

from verification.coverage import CoverageObserver

import argparse
import json
import hashlib
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

TB2_DIR = Path(__file__).resolve().parent
if str(TB2_DIR) not in sys.path:
    sys.path.insert(0, str(TB2_DIR))

from equipo_base import CAPACIDAD_ROVER, GRID_H, GRID_W, EquipoBase, Percepcion, UnidadVista, clamp
from equipoA import EquipoA
from equipoB import EquipoB
from equipoC import EquipoC
from equipoD import EquipoD
from simulador import BASES_EQUIPO, TICK_DT, SimuladorMarte, UnidadSim, cargar_equipos_dinamicos


class _DummyAPI:
    """API mínima para pruebas unitarias aisladas sin red ni estado global."""

    def enviar_mensaje(self, dest_id: str, asunto: str, datos: Dict[str, Any]) -> bool:
        return True

    def enviar_a_recargador_cercano(self, asunto: str, datos: Dict[str, Any]) -> Optional[str]:
        return None

    def enviar_a_rover_ocioso_cercano(
        self, asunto: str, datos: Dict[str, Any], pos_ref: Optional[Tuple[int, int]] = None
    ) -> Optional[str]:
        return None

    def enviar_a_aliados_cercanos(
        self, radio: int, asunto: str, datos: Dict[str, Any], max_dest: int = 2
    ) -> int:
        return 0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verificar_integridad_archivos_base(
    hashes_iniciales: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    archivos = {
        "simulador.py": TB2_DIR / "simulador.py",
        "equipo_base.py": TB2_DIR / "equipo_base.py",
    }
    actuales = {nombre: sha256_file(ruta) for nombre, ruta in archivos.items()}
    if hashes_iniciales is not None:
        for nombre, h0 in hashes_iniciales.items():
            if actuales[nombre] != h0:
                raise RuntimeError(
                    f"VIOLACIÓN DE INTEGRIDAD: {nombre} fue modificado! "
                    f"Esperado={h0}, Actual={actuales[nombre]}"
                )
    return actuales


from verification.populations import Simulador400
from verification.tournament import (_instanciar_equipos_rotados,
    ejecutar_partida_4way, run_blocks)
from verification.integrity import verify_templates


def _probar_tactica_equipo_d() -> None:
    """La eleccion ocurre antes del consumo y no depende de la letra asignada."""
    for letra in "ABCD":
        eq = EquipoD()
        eq.inicializar(letra, BASES_EQUIPO[letra], (GRID_W, GRID_H))
        unidad = UnidadVista(id=f"{letra}_rover_5", equipo=letra, tipo="rover",
            pos=(30, 22), bateria=75, carga=0, capacidad=5, estado="activo", en_tormenta=False)
        perc = Percepcion(tick=100, base_pos=BASES_EQUIPO[letra], grid_size=(GRID_W, GRID_H),
            fase_final=False, tiempo_final_restante=30, base_aliada_cerca=False,
            hielo_visible=[(29, 22, 5)],
            restos_visible=[{"id": "r1", "pos": (30, 22), "equipo": "Z", "tipo": "rover", "combustible": 20}],
            aliados_visible=[], rivales_visible=[{"id": "Z_rover_5", "pos": (35, 22),
                "equipo": "Z", "tipo": "rover", "bateria": 100, "estado": "activo"}],
            tormentas_visible=[], mensajes=[])
        accion = eq.decidir_unidad(unidad, perc, _DummyAPI())
        assert accion[0] == "mover" and accion[1:] != (0, 0), (letra, accion)
        assert eq.stats_tactica["vetas_priorizadas"] == 1


def main():
    parser = argparse.ArgumentParser(description="Evaluacion local academica de 400 unidades; 200 solo compatibilidad")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--quick", action="store_true", help="Diagnostico funcional de 12 ticks, sin resultado final")
    mode.add_argument("--full", action="store_true", help="Cuatro rotaciones por cada semilla, hasta fin nativo o limite")
    parser.add_argument("--seeds", type=int, nargs="+", default=[100])
    parser.add_argument("--max-ticks", type=int, default=1200, help="Limite de seguridad; alcanzarlo no completa la partida")
    parser.add_argument("--compat200", action="store_true", help="Diagnostico con poblacion de plantilla, no evaluacion academica")
    parser.add_argument("--output", type=Path, help="JSON; cada partida tambien se guarda al completarse o alcanzar el corte")
    parser.add_argument("--check-latency", action="store_true", help="Exigir maximos interno y externo agregados <40ms en las cuatro facciones")
    args = parser.parse_args()
    if args.max_ticks < 1 or len(set(args.seeds)) != len(args.seeds):
        parser.error("Use un limite positivo y semillas distintas")
    if not verify_templates()["ok"]:
        raise RuntimeError("Las plantillas no coinciden con la referencia fijada")
    before = verificar_integridad_archivos_base()

    def progress(event):
        print(json.dumps({"progress": event}), flush=True)

    def on_match(match):
        if args.output:
            path = args.output.with_name(f"{args.output.stem}_seed{match['seed']}_rot{match['rotacion']}.json")
            path.write_text(json.dumps(match, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"match": {k: match[k] for k in
            ("seed", "rotacion", "population", "ticks", "status", "hielo_restante")}}), flush=True)

    try:
        if args.full:
            report = run_blocks(args.seeds, args.max_ticks, not args.compat200,
                                progress=progress, on_match=on_match)
            matches = [m for block in report["blocks"] for m in block["matches"]]
        else:
            _probar_tactica_equipo_d()
            match = ejecutar_partida_4way(args.seeds[0], max_ticks=min(12, args.max_ticks),
                                          usar_400=not args.compat200)
            report, matches = {"purpose": "functional_diagnostic_only", "match": match}, [match]
        if args.output:
            args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"summary": {"matches": len(matches),
            "complete": sum(m["status"] == "complete" for m in matches),
            "incomplete": sum(m["status"] != "complete" for m in matches),
            "academic_population": not args.compat200,
            "official_external_tournament": False,
            "all_observed_maxima_below_40ms": all(m["latency"]["all_four_observed_maxima_below_threshold"] for m in matches)}}))
        if args.check_latency and not all(m["latency"]["all_four_observed_maxima_below_threshold"] for m in matches):
            return 1
        return 2 if args.full and any(m["status"] != "complete" for m in matches) else 0
    finally:
        verificar_integridad_archivos_base(before)
        if not verify_templates()["ok"]:
            raise RuntimeError("Las plantillas cambiaron durante la evaluacion")


if __name__ == "__main__":
    raise SystemExit(main())
