"""
equipoA.py
==========
Inteligencia autónoma de LA AGENCIA para la Simulación Multiagente Competitiva
en Marte (60x45), heredando estrictamente de `EquipoBase` (`equipo_base.py`).

Arquitectura modular en 6 capas alineada con las sesiones del curso:
  1. Percepción y Memoria Espacial Individual (`MemoriaAgente`):
     Creencias locales por unidad bajo niebla de guerra, invalidación activa,
     decaimiento exponencial de confianza, predicción lineal de tormentas y
     patrulla sectorial sin redundancia.
  2. Utilidad Multi-Atributo y FSM por Rol:
     Estados explícitos para Rover, Dron Explorador y Dron Recargador;
     utilidad U(s, a); encadenamiento de vetas; consumo/transferencia de
     carroña; navegación segura mediante A* acotado ponderado por tormentas.
  3. Comunicación Estructurada FIPA-ACL:
     Mensajes estandarizados (performative, sender, conversation_id, ontology,
     content) con filtros anti-saturación (cooldowns, deduplicación, umbrales
     mínimos y direccionamiento selectivo) para proteger el costo de -0.5%.
  4. Coordinación Contract Net Protocol (CNP):
     Subastas descentralizadas (CFP -> PROPOSE -> ACCEPT/REJECT_PROPOSAL) para
     asignación de vetas de hielo, carroña y despacho de drones recargadores.
  5. Gobernanza Colectiva (Deliberación ordinal por mensajes):
     Deliberación acotada en tiempo entre roles especializados (Propuesta ->
     Crítica -> Consenso / desempate Copeland) sobre 4 políticas del consejo que
     ajustan dinámicamente los pesos de U(s, a), umbrales ACL y patrullaje.
  6. Arquitectura No Bloqueante y Profiling (< 40 ms/turno):
     Estructuras O(1), evaluación perezosa de A*, cero llamadas bloqueantes e
     instrumentación interna con `time.perf_counter()`.

Regla de Integridad Arquitectónica:
  Cada agente mantiene únicamente su propia instancia `MemoriaAgente` indexada
  por `unidad.id`. Ningún hallazgo remoto se comparte por variables globales;
  toda transferencia remota pasa exclusivamente por `api` (CommsAPI).
"""

from __future__ import annotations

import heapq
import math
import time
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

from equipo_base import (
    CAPACIDAD_ROVER,
    GRID_H,
    GRID_W,
    UMBRAL_BATERIA_BAJA,
    EquipoBase,
    Percepcion,
    UnidadVista,
    clamp,
    distancia_chebyshev,
)

# -----------------------------------------------------------------------------
# Pesos historicos como inicializacion; la normalizacion energetica exige recalibracion
# -----------------------------------------------------------------------------
DEFAULT_PARAMS: Dict[str, float] = {
    "w1": 3.80,               # Peso ganancia de hielo
    "w2": 0.28,               # Peso costo de desplazamiento
    "w3": 1.65,               # Peso oportunidad energética de carroña
    "w4": 2.60,               # Peso riesgo de tormenta
    "chain_bonus": 1.50,      # Legado compatible; no participa en la utilidad energetica
    "chain_radius": 13.0,     # Legado compatible; seleccion actual acotada por candidatos
    "min_ice_ahorro": 3.0,    # Umbral mínimo de reporte en política ahorro
    "cooldown_hielo": 320.0,  # Cooldown de reporte FIPA-ACL por veta
    "cnp_min_cant": 4.0,      # Cantidad mínima de hielo para abrir subasta CNP
    "expl_paso_post": 6.0,    # Legado compatible; la patrulla ya no se retira
    "expl_tick_standby": 220.0,  # Legado compatible; no desactiva el explorador
    "rover_tick_expl": 180.0, # Legado compatible; la busqueda actual es continua
    "decay_lambda": 0.015,    # Tasa de decaimiento exponencial por tick
    "storm_penalty": 12.0,    # Legado compatible; A* actual usa costos de motor 1/5
}

POLITICAS_ORDEN: Tuple[str, ...] = (
    "EXPANSION_AGRESIVA",
    "AHORRO_ENERGETICO",
    "SUPERVIVENCIA_CARRONA",
    "REPLIEGUE_FINAL",
)

RADIO_VISION: Dict[str, int] = {
    "rover": 5,
    "dron_explorador": 9,
    "dron_recarga": 7,
}

TTL_HIELO = 120
TTL_RESTOS = 70
TTL_TORMENTA = 14
TTL_CONTACTO = 90
TTL_RESERVA_CNP = 32
MAX_EXPANSIONES_ASTAR = 28


# -----------------------------------------------------------------------------
# Sesión 2: Máquinas de Estados Finitos (FSM) explícitas por rol
# -----------------------------------------------------------------------------
class EstadoRover(str, Enum):
    OCIOSO = "OCIOSO"
    EXPLORANDO = "EXPLORANDO"
    YENDO_HIELO = "YENDO_HIELO"
    RECOLECTANDO = "RECOLECTANDO"
    YENDO_RESTOS = "YENDO_RESTOS"
    EVADIENDO = "EVADIENDO"
    RETORNANDO = "RETORNANDO"
    DEPOSITANDO = "DEPOSITANDO"
    CONSUMIENDO_CARRONA = "CONSUMIENDO_CARRONA"
    ESPERANDO_RECARGA = "ESPERANDO_RECARGA"
    ESPERA_FINAL = "ESPERA_FINAL"


class EstadoExplorador(str, Enum):
    PATRULLANDO = "PATRULLANDO"
    RETORNANDO_BASE = "RETORNANDO_BASE"
    RECARGANDO_BASE = "RECARGANDO_BASE"
    ESPERA_FINAL = "ESPERA_FINAL"


class EstadoRecargador(str, Enum):
    EN_ESPERA = "EN_ESPERA"
    EN_RESCATE = "EN_RESCATE"
    REUBICANDO_BASE = "REUBICANDO_BASE"
    RETORNANDO_BASE = "RETORNANDO_BASE"
    RECARGANDO_BASE = "RECARGANDO_BASE"
    ESPERA_FINAL = "ESPERA_FINAL"



class PoliticaGlobal(str, Enum):
    EXPANSION_AGRESIVA = "EXPANSION_AGRESIVA"
    AHORRO_ENERGETICO = "AHORRO_ENERGETICO"
    SUPERVIVENCIA_CARRONA = "SUPERVIVENCIA_CARRONA"
    REPLIEGUE_FINAL = "REPLIEGUE_FINAL"


# -----------------------------------------------------------------------------
# Sesión 1: Estructuras de Creencias Espaciales por Agente
# -----------------------------------------------------------------------------
@dataclass(slots=True)
class CreenciaHielo:
    pos: Tuple[int, int]
    cantidad: int
    tick_obs: int
    origen: str  # "local" | "acl"

    def confianza(self, tick_actual: int, lam: float = 0.015) -> float:
        dt = max(0, tick_actual - self.tick_obs)
        return math.exp(-lam * dt)


@dataclass(slots=True)
class CreenciaRestos:
    id: str
    pos: Tuple[int, int]
    combustible: int
    tick_obs: int
    equipo_origen: str

    def confianza(self, tick_actual: int, lam: float = 0.015) -> float:
        dt = max(0, tick_actual - self.tick_obs)
        return math.exp(-lam * dt)


@dataclass(slots=True)
class TrazaTormenta:
    fx: float
    fy: float
    vx: float
    vy: float
    radio: float
    tick_obs: int


@dataclass
class SubastaCNP:
    conversation_id: str
    tipo: str  # "hielo" | "restos" | "rescate"
    objetivo_key: Any
    datos: Dict[str, Any]
    tick_inicio: int
    tick_cierre: int
    candidatos_enviados: List[str] = field(default_factory=list)
    propuestas: List[Dict[str, Any]] = field(default_factory=list)
    cerrada: bool = False


@dataclass
class MemoriaAgente:
    """Memoria espacial y estado de protocolo estrictamente privado de un agente."""

    uid: str
    tipo: str
    estado_fsm: str

    gobierno: Dict[str, Any] = field(default_factory=dict)
    expansiones_energia_tick: int = 0
    tick_rutas_energia: int = -1
    rutas_energia: Dict[Any, Any] = field(default_factory=dict)
    ultima_evaluacion_energia: Dict[str, Any] = field(default_factory=dict)
    evasion_rol: bool = False
    retornando_rol: bool = False
    fase_final_rol: bool = False
    consumiendo_rol: bool = False
    umbral_retorno_rol: float = 25.0
    puntos_busqueda: List[Tuple[int, int]] = field(default_factory=list)
    indice_busqueda: int = 0
    tick_frescura: int = 0
    versiones_recurso: Dict[Any, Any] = field(default_factory=dict)
    fuentes_recurso: Dict[Any, Any] = field(default_factory=dict)
    alertas_recurso: Dict[Any, Any] = field(default_factory=dict)
    hielo_visto: Dict[Any, Any] = field(default_factory=dict)
    restos_vistos: Set[str] = field(default_factory=set)
    observaciones_tormentas: List[Any] = field(default_factory=list)
    historial_tormentas: List[Any] = field(default_factory=list)

    # Estado privado de auxilio y deduplicacion temporal.
    auxilio: Dict[str, Any] = field(default_factory=dict)
    tick_auxilio: int = 0
    # Reservas conocidas solo por percepcion local y mensajeria con costo.
    reservas_tareas: Dict[Any, Dict[str, Any]] = field(default_factory=dict)
    reservas_cerradas: Dict[Any, Any] = field(default_factory=dict)
    avisos_reserva: Dict[Any, int] = field(default_factory=dict)
    contactos_reserva: List[str] = field(default_factory=list)
    competidores_reserva: List[Any] = field(default_factory=list)
    ocupados_reserva: Any = None
    reserva_local: Optional[Dict[str, Any]] = None
    intencion_tarea: Any = None
    tick_reservas: int = 0
    conflictos_reserva: int = 0
    saldo_auxilio: float = 100.0
    rescates_cerrados: Dict[Any, int] = field(default_factory=dict)

    # Contratos privados: conversaciones propuestas, activas y terminales.
    tick_contrato: int = 0
    propuestas_contrato: Dict[Any, Dict[str, Any]] = field(default_factory=dict)
    contratos_cerrados: Dict[Any, Dict[str, Any]] = field(default_factory=dict)
    adjudicaciones_contrato: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    # Sesión 1: Creencias locales bajo niebla de guerra
    hielo: Dict[Tuple[int, int], CreenciaHielo] = field(default_factory=dict)
    restos: Dict[str, CreenciaRestos] = field(default_factory=dict)
    tormentas: List[TrazaTormenta] = field(default_factory=list)
    celdas_visitadas: Dict[Tuple[int, int], int] = field(default_factory=dict)

    # Agenda local de contactos percibidos (para direccionamiento selectivo CNP/ACL)
    contactos_rovers: Dict[str, Tuple[Tuple[int, int], float, str, int]] = field(
        default_factory=dict
    )  # uid -> (pos, bat, estado, tick)
    contactos_recargadores: Dict[str, Tuple[Tuple[int, int], float, str, int]] = field(
        default_factory=dict
    )

    # Patrulla y tareas locales
    waypoints: Optional[List[Tuple[int, int]]] = None
    patrulla_idx: int = 0
    ciclo_patrulla_completo: bool = False
    objetivo_hielo: Optional[Tuple[int, int]] = None
    objetivo_restos: Optional[Dict[str, Any]] = None
    rescate_actual: Optional[Dict[str, Any]] = None
    ticks_en_rescate: int = 0

    # Sesión 3: Filtros anti-saturación FIPA-ACL
    cooldowns: Dict[Any, int] = field(default_factory=dict)
    dedup_reportes: Dict[Any, int] = field(default_factory=dict)
    ultimo_ping_recarga: int = -999
    esperando_agree_rescate: bool = False
    rescate_confirmado_por: Optional[str] = None

    # Sesión 4: Subastas CNP iniciadas y reservas
    subastas_activas: Dict[str, SubastaCNP] = field(default_factory=dict)
    reservas_ajenas: Dict[Any, int] = field(default_factory=dict)  # target_key -> expire_tick
    contrato_actual: Optional[Dict[str, Any]] = None

    # Sesión 5: Política local conocida vía FIPA-ACL o percepción local
    politica_actual: PoliticaGlobal = PoliticaGlobal.EXPANSION_AGRESIVA
    politica_epoch: int = 0
    bajas_conocidas: Set[str] = field(default_factory=set)


class _GobiernoMixin:
    """Autoridad con lease y boletas reales; estado privado de cada participante."""

    _ontologia_gobierno = "collective-governance"

    _ontologia_difusion = "policy-dissemination"
    _ttl_politica = 384
    _max_saltos_politica = 3

    def _estado_difusion(self, mem):
        g = self._estado_gobierno(mem)
        if "difusion" not in g:
            # Addresses and protocol counters only; no other agent's memory.
            partes = mem.uid.split("_")
            ordinal = int(partes[-1]) * 3 + (0 if partes[-2] == "rover" else 1 if partes[-2] == "expl" else 2)
            g["difusion"] = {"certificado": None, "saltos": 0, "adoptado_tick": None,
                "respuestas": [], "reenviados": [], "consulta": 0,
                "proxima_consulta": 24 + ordinal % 24, "tick_envio": -1,
                "piggy_tick": -1, "piggy_cantidad": 0, "piggy_destinos": {},
                "intentos": 0, "enviados": 0, "adjuntos": 0, "rechazados": 0,
                "adopciones": 0, "duplicados": 0}
        return g["difusion"]

    def _aliado_politica(self, uid):
        if not isinstance(uid, str):
            return False
        partes = uid.split("_")
        return (len(partes) == 3 and partes[0] == self.letra
                and partes[1] in ("rover", "expl", "rec")
                and partes[2].isdigit() and len(partes[2]) <= 3)

    def _validar_certificado_politica(self, datos, tick):
        if not isinstance(datos, dict):
            return None
        emitido, ronda, fase = datos.get("emitido_tick"), datos.get("ronda"), datos.get("fase")
        votos = datos.get("boletas")
        if (type(emitido) is not int or not 0 <= tick - emitido <= self._ttl_politica
                or type(ronda) is not int or not 0 <= ronda <= emitido
                or type(fase) is not int or fase not in (1, 2)
                or not isinstance(votos, list) or not 2 <= len(votos) <= 4):
            return None
        # Historical ballots are checked at original certification time, never re-dated.
        autoridad = self._leer_autoridad(datos.get("autoridad"), emitido)
        if not autoridad:
            return None
        lider, validos = autoridad["term"][1], {}
        for voto in votos:
            if not isinstance(voto, dict):
                return None
            valido = self._validar_boleta(voto, voto.get("votante"), ronda, fase, lider, emitido)
            if not valido or valido["votante"] in validos:
                return None
            validos[valido["votante"]] = valido
        elegidos = self._seleccionar_boletas(validos, lider)
        if len(elegidos) != len(validos) or lider not in validos:
            return None
        resultado = self._resolver_gobierno(elegidos)
        if resultado["ganadora"] != datos.get("ganadora"):
            return None
        return {"autoridad": autoridad, "emitido_tick": emitido, "ronda": ronda,
                "fase": fase, "boletas": list(elegidos.values()), "ganadora": resultado["ganadora"]}

    def _guardar_certificado_politica(self, mem, certificado, saltos, tick):
        d = self._estado_difusion(mem)
        d["certificado"], d["saltos"] = certificado, saltos
        d["adoptado_tick"], d["reenviados"] = tick, []
        d["adopciones"] += 1

    def _marco_politica(self, mem, tick, solicitada=False):
        d = self._estado_difusion(mem)
        certificado = d["certificado"]
        if (not certificado or tick - certificado["emitido_tick"] > self._ttl_politica
                or (d["saltos"] >= self._max_saltos_politica and not solicitada)):
            return None
        # The hop cap stops spontaneous gossip, not explicitly requested repair.
        return {"evento": "POLITICA", "emitido_tick": tick,
                "saltos": min(self._max_saltos_politica, d["saltos"] + 1),
                "solicitada": solicitada, "certificado": certificado}

    def _adjuntar_politica(self, mem, contenido, ontologia, destino):
        if ontologia in (self._ontologia_gobierno, self._ontologia_difusion):
            return contenido
        d, tick = self._estado_difusion(mem), mem.tick_reservas
        if d["piggy_tick"] != tick:
            d["piggy_tick"], d["piggy_cantidad"] = tick, 0
        version = mem.gobierno["version"]
        anterior = d["piggy_destinos"].get(destino)
        if anterior and anterior[0] == version and tick - anterior[1] < 48:
            return contenido
        marco = self._marco_politica(mem, tick)
        if marco and d["piggy_cantidad"] < 2:
            d["piggy_destinos"][destino] = (version, tick)
            d["piggy_destinos"] = dict(sorted(d["piggy_destinos"].items(), key=lambda it: it[1][1])[-64:])
            d["piggy_cantidad"] += 1
            d["adjuntos"] += 1  # Packing attempt; not a claim of delivery or energy saving.
            return {**contenido, "_politica": marco}
        return contenido

    def _recibir_politica(self, unidad, percepcion, mem, emisor, datos):
        d, g, tick = self._estado_difusion(mem), mem.gobierno, percepcion.tick
        if not self._aliado_politica(emisor) or emisor == unidad.id or not isinstance(datos, dict):
            d["rechazados"] += 1
            return
        emitido = datos.get("emitido_tick")
        if type(emitido) is not int or not 0 <= tick - emitido <= 32:
            d["rechazados"] += 1
            return
        if datos.get("evento") == "CONSULTA":
            conocido = datos.get("version")
            if conocido is not None:
                if (not isinstance(conocido, (list, tuple)) or len(conocido) != 3
                        or type(conocido[0]) is not int or conocido[0] < 0
                        or conocido[1] not in self._consejo_gobierno()
                        or type(conocido[2]) is not int or conocido[2] < 0):
                    d["rechazados"] += 1
                    return
                conocido = tuple(conocido)
            if self._marco_politica(mem, tick, solicitada=True) and conocido != g["version"]:
                if emisor not in [uid for uid, _ in d["respuestas"]]:
                    d["respuestas"] = (d["respuestas"] + [(emisor, tick)])[-32:]
            return
        saltos = datos.get("saltos")
        if (datos.get("evento") != "POLITICA" or type(saltos) is not int
                or not 1 <= saltos <= self._max_saltos_politica):
            d["rechazados"] += 1
            return
        candidato = datos.get("certificado")
        conocido = d["certificado"]
        if (conocido and candidato == conocido
                and 0 <= tick - conocido["emitido_tick"] <= self._ttl_politica
                and (not g["autoridad"] or self._orden_autoridad(conocido["autoridad"]["term"])
                     >= self._orden_autoridad(g["autoridad"]["term"]))):
            # Exact previously validated proof: do not repeat pairwise social choice.
            d["duplicados"] += 1
            d["saltos"] = min(d["saltos"], saltos)
            return
        certificado = self._validar_certificado_politica(candidato, tick)
        if not certificado:
            d["rechazados"] += 1
            return
        autoridad = certificado["autoridad"]
        version = (*autoridad["term"], certificado["ronda"])
        # Reject old authority before touching current lease or the cached certificate.
        if g["autoridad"] and self._orden_autoridad(autoridad["term"]) < self._orden_autoridad(g["autoridad"]["term"]):
            d["rechazados"] += 1
            return
        if version == g["version"]:
            d["duplicados"] += 1
            if d["certificado"]:
                d["saltos"] = min(d["saltos"], saltos)
            return
        if g["version"] and (*self._orden_autoridad(version[:2]), version[2]) <= (*self._orden_autoridad(g["version"][:2]), g["version"][2]):
            d["rechazados"] += 1
            return
        self._adoptar_autoridad(g, autoridad)
        if self._aplicar_resultado_gobierno(mem, autoridad, certificado["ronda"], certificado, percepcion):
            self._guardar_certificado_politica(mem, certificado, saltos, tick)
            d["reenviados"] = [emisor]

    def _paso_difusion(self, unidad, percepcion, api, mem):
        d, g, tick = self._estado_difusion(mem), mem.gobierno, percepcion.tick
        for msg in percepcion.mensajes:
            paquete = msg.get("datos", {})
            if not isinstance(paquete, dict):
                continue
            contenido = paquete.get("content", {})
            if paquete.get("ontology") == self._ontologia_difusion:
                self._recibir_politica(unidad, percepcion, mem, msg.get("emisor_id"), contenido)
            elif isinstance(contenido, dict) and "_politica" in contenido:
                self._recibir_politica(unidad, percepcion, mem, msg.get("emisor_id"), contenido["_politica"])
        certificado = d["certificado"]
        vigente = certificado and 0 <= tick - certificado["emitido_tick"] <= self._ttl_politica
        if percepcion.fase_final:
            mem.politica_actual = self._tipo_politica_gobierno(POLITICAS_ORDEN[-1])
        elif tick >= 96 and not vigente:
            mem.politica_actual = self._tipo_politica_gobierno(POLITICAS_ORDEN[self._indices_gobierno[1]])
        if not self._puede_comunicar_rol(mem, self._ontologia_difusion, {}) or d["tick_envio"] == tick:
            return
        d["respuestas"] = [(uid, t) for uid, t in d["respuestas"] if tick - t <= 96]
        destino, datos = None, None
        # Pulls have priority over pushes/replies to prevent starvation under request load.
        if tick >= d["proxima_consulta"]:
            consejo = self._consejo_gobierno()
            indice = (int(unidad.id.split("_")[-1]) + d["consulta"]) % len(consejo)
            destino = consejo[indice]
            if destino == unidad.id:
                destino = consejo[(indice + 1) % len(consejo)]
            d["consulta"] += 1
            d["proxima_consulta"] = tick + (48 if vigente else 24)
            datos = {"evento": "CONSULTA", "emitido_tick": tick, "version": g["version"]}
        elif d["respuestas"]:
            destino, _ = d["respuestas"].pop(0)
            datos = self._marco_politica(mem, tick, solicitada=True)
        elif vigente and len(d["reenviados"]) < 2:
            for aliado in sorted(percepcion.aliados_visible, key=lambda a: a["id"]):
                uid = aliado.get("id")
                if uid != unidad.id and self._aliado_politica(uid) and uid not in d["reenviados"]:
                    destino = uid
                    d["reenviados"].append(uid)  # Failed attempts consume fan-out too.
                    datos = self._marco_politica(mem, tick)
                    break
        if destino and datos:
            d["tick_envio"] = tick
            d["intentos"] += 1
            if self._enviar_acl(api, mem, destino, "INFORM", self._ontologia_difusion,
                                f"policy_{unidad.id}_{tick}", datos):
                d["enviados"] += 1

    def _consejo_gobierno(self):
        return tuple(f"{self.letra}_{rol}_{idx}" for rol, idx in (
            ("rover", 0), ("expl", 0), ("rover", 1), ("rec", 0),
            ("expl", 1), ("rover", 2), ("rec", 1), ("rover", 3)))

    def _estado_gobierno(self, mem):
        if not mem.gobierno:
            mem.gobierno = {"autoridad": None, "generacion": -1, "eleccion": None,
                "pendientes": [], "votos_emitidos": {}, "version": None,
                "historial": [], "proxima_eleccion": 40, "ultimo_latido": -999,
                "rechazados": 0, "envios": 0}
        return mem.gobierno

    def _orden_autoridad(self, term):
        return term[0], -self._consejo_gobierno().index(term[1])

    def _leer_autoridad(self, datos, tick):
        try:
            term = datos["term"]
            emitido, hasta = datos["emitido_tick"], datos["hasta"]
            if (not isinstance(term, (list, tuple)) or len(term) != 2
                    or type(term[0]) is not int or term[0] < 0
                    or term[1] not in self._consejo_gobierno()
                    or type(emitido) is not int or type(hasta) is not int
                    or not emitido <= tick <= hasta <= emitido + 64):
                return None
            return {"term": tuple(term), "emitido_tick": emitido, "hasta": hasta}
        except (KeyError, TypeError):
            return None

    def _adoptar_autoridad(self, g, autoridad):
        anterior = g["autoridad"]
        if anterior:
            if self._orden_autoridad(autoridad["term"]) < self._orden_autoridad(anterior["term"]):
                return False
            if autoridad["term"] == anterior["term"]:
                if autoridad["emitido_tick"] < anterior["emitido_tick"]:
                    return True  # Procesar el cuerpo sin acortar un lease renovado.
                g["autoridad"] = autoridad
                return True
        g["autoridad"] = autoridad
        g["generacion"] = max(g["generacion"], autoridad["term"][0])
        g["eleccion"] = None
        g["pendientes"].clear()
        return True

    def _rol_gobierno(self, uid, lider):
        if uid == lider:
            return "moderacion"
        if "_expl_" in uid:
            return "exploracion"
        if "_rec_" in uid:
            return "seguridad"
        return "logistica"

    def _evidencia_gobierno(self, unidad, percepcion, mem):
        return {"tick_obs": percepcion.tick, "bateria": round(min(unidad.bateria, mem.saldo_auxilio), 3),
                "carga": unidad.carga, "hielo": min(32, len(mem.hielo)),
                "ricas": min(32, sum(c.cantidad >= 4 for c in mem.hielo.values())),
                "restos": min(32, len(mem.restos)), "tormentas": min(16, len(mem.tormentas))}

    def _boleta_gobierno(self, unidad, percepcion, mem, ronda, fase, criticas=None):
        evidencia = self._evidencia_gobierno(unidad, percepcion, mem)
        politicas = POLITICAS_ORDEN
        agresiva, ahorro, carrona, final = self._indices_gobierno
        valores = {p: 0. for p in politicas}
        valores[politicas[agresiva]] += 3.
        valores[politicas[ahorro]] += 2.
        valores[politicas[carrona]] += 1.
        rol = self._rol_gobierno(unidad.id, mem.gobierno["autoridad"]["term"][1])
        if rol == "exploracion":
            valores[politicas[agresiva]] += 2. + .5 * min(3, evidencia["ricas"])
        elif rol == "logistica":
            valores[politicas[ahorro]] += 1. + evidencia["carga"] / 5.
        elif rol == "seguridad":
            valores[politicas[carrona]] += 1.
        if evidencia["bateria"] < 60:
            valores[politicas[ahorro]] += 5.
        if evidencia["tormentas"] >= 2:
            valores[politicas[ahorro]] += 4.
        valores[politicas[carrona]] += min(3, evidencia["restos"])
        if self._metodo_gobierno == "ponderado" and percepcion.tick < 64:
            valores[politicas[0]] += 2.
        if percepcion.fase_final:
            valores[politicas[final]] += 100.
        if criticas:
            for politica in criticas.values():
                valores[politica] += .5
        ranking = sorted(politicas, key=lambda p: (-valores[p], politicas.index(p)))
        aprobadas = [p for p in ranking if valores[p] >= max(valores.values()) - .85]
        return {"votante": unidad.id, "ronda": ronda, "fase": fase, "ranking": ranking,
                "aprobadas": aprobadas, "evidencia": evidencia}

    def _validar_boleta(self, datos, emisor, ronda, fase, lider, tick):
        try:
            ranking, aprobadas, ev = datos["ranking"], datos["aprobadas"], datos["evidencia"]
            if (emisor not in self._consejo_gobierno() or datos["votante"] != emisor
                    or type(datos["ronda"]) is not int or datos["ronda"] != ronda
                    or type(datos["fase"]) is not int or datos["fase"] != fase
                    or not isinstance(ranking, list) or len(ranking) != 4
                    or set(ranking) != set(POLITICAS_ORDEN)
                    or not isinstance(aprobadas, list) or not 1 <= len(aprobadas) <= 4
                    or len(set(aprobadas)) != len(aprobadas) or not set(aprobadas) <= set(ranking)
                    or type(ev["tick_obs"]) is not int or not ronda <= ev["tick_obs"] <= tick
                    or tick - ev["tick_obs"] > 32
                    or type(ev["bateria"]) not in (float, int) or not math.isfinite(ev["bateria"])
                    or not 0 <= ev["bateria"] <= 100):
                return None
            for clave, maximo in (("carga", 5), ("hielo", 32), ("ricas", 32), ("restos", 32), ("tormentas", 16)):
                if type(ev[clave]) is not int or not 0 <= ev[clave] <= maximo:
                    return None
            return {"votante": emisor, "ronda": ronda, "fase": fase, "ranking": list(ranking),
                    "aprobadas": list(aprobadas), "evidencia": dict(ev),
                    "rol": self._rol_gobierno(emisor, lider)}
        except (KeyError, TypeError, ValueError):
            return None

    def _seleccionar_boletas(self, boletas, lider):
        roles = {}
        for uid in sorted(boletas):
            rol = self._rol_gobierno(uid, lider)
            if rol not in roles:
                roles[rol] = boletas[uid]
        return roles

    def _resolver_gobierno(self, boletas):
        politicas = POLITICAS_ORDEN
        pares = {p: {q: 0. for q in politicas} for p in politicas}
        aprobacion = {p: 0 for p in politicas}
        primarios = {p: 0 for p in politicas}
        pesos = {}
        for rol, voto in boletas.items():
            ev = voto["evidencia"]
            peso = 2. if (self._metodo_gobierno == "ponderado" and rol != "moderacion"
                         and (ev["bateria"] < 60 or ev["tormentas"] >= 2)) else 1.
            pesos[rol] = peso
            posiciones = {p: i for i, p in enumerate(voto["ranking"])}
            primarios[voto["ranking"][0]] += 1
            for p in voto["aprobadas"]:
                aprobacion[p] += 1
            for p in politicas:
                for q in politicas:
                    if posiciones[p] < posiciones[q]:
                        pares[p][q] += peso
        copeland = {p: sum(1. if pares[p][q] > pares[q][p] else .5 if pares[p][q] == pares[q][p]
                               else 0. for q in politicas if q != p) for p in politicas}
        condorcet = next((p for p in politicas if all(pares[p][q] > pares[q][p]
                                                    for q in politicas if q != p)), None)
        if self._metodo_gobierno == "aprobacion":
            candidatas = [p for p in politicas if aprobacion[p] == max(aprobacion.values())]
            ganador = max(candidatas, key=lambda p: (copeland[p], -politicas.index(p)))
            metodo = "Aprobacion y Copeland"
        elif self._metodo_gobierno == "deliberativo" and max(primarios.values()) >= (3 * len(boletas) + 3) // 4:
            ganador = max(politicas, key=lambda p: (primarios[p], -politicas.index(p)))
            metodo = "Consenso ordinal por mensajes"
        else:
            ganador = condorcet or max(politicas, key=lambda p: (copeland[p], -politicas.index(p)))
            metodo = "Condorcet" if condorcet else "Copeland con desempate fijo"
        return {"ganadora": ganador, "metodo": metodo, "pares": pares, "copeland": copeland,
                "aprobaciones": aprobacion, "pesos": pesos, "condorcet": condorcet}

    def _encolar_gobierno(self, g, destino, evento, tick, **datos):
        autoridad = dict(g["autoridad"])
        mensaje = {"evento": evento, "emitido_tick": tick, "autoridad": autoridad, **datos}
        clave = (destino, evento, datos.get("ronda"), datos.get("fase"))
        g["pendientes"] = [(d, m) for d, m in g["pendientes"]
                            if (d, m["evento"], m.get("ronda"), m.get("fase")) != clave]
        g["pendientes"].append((destino, mensaje))
        g["pendientes"] = g["pendientes"][-48:]

    def _invitar_gobierno(self, unidad, percepcion, mem, criticas=None):
        g, tick = mem.gobierno, percepcion.tick
        eleccion = g["eleccion"]
        for uid in self._consejo_gobierno():
            if uid != unidad.id:
                self._encolar_gobierno(g, uid, "CFP", tick, ronda=eleccion["ronda"],
                    fase=eleccion["fase"], cierre=eleccion["cierre"], criticas=criticas or {})
        propia = self._boleta_gobierno(unidad, percepcion, mem, eleccion["ronda"], eleccion["fase"], criticas)
        eleccion["boletas"][unidad.id] = self._validar_boleta(propia, unidad.id, eleccion["ronda"],
            eleccion["fase"], unidad.id, tick)

    def _aplicar_resultado_gobierno(self, mem, autoridad, ronda, resultado, percepcion):
        g = mem.gobierno
        version = (autoridad["term"][0], autoridad["term"][1], ronda)
        orden = (*self._orden_autoridad(version[:2]), version[2])
        anterior = g["version"]
        if anterior and orden <= (*self._orden_autoridad(anterior[:2]), anterior[2]):
            return False
        g["version"] = version
        if not percepcion.fase_final:
            mem.politica_actual = self._tipo_politica_gobierno(resultado["ganadora"])
            mem.politica_epoch = version[0] * 100000 + ronda
        return True

    def _recibir_gobierno(self, unidad, percepcion, mem, emisor, datos):
        g, tick = mem.gobierno, percepcion.tick
        if not isinstance(datos, dict):
            return
        autoridad = self._leer_autoridad(datos.get("autoridad"), tick)
        emitido = datos.get("emitido_tick")
        if not autoridad or type(emitido) is not int or not 0 <= tick - emitido <= 32:
            g["rechazados"] += 1
            return
        lider = autoridad["term"][1]
        evento = datos.get("evento")
        if evento != "BOLETA":
            if emisor != lider or not self._adoptar_autoridad(g, autoridad):
                g["rechazados"] += 1
                return
        elif not g["autoridad"] or autoridad["term"] != g["autoridad"]["term"]:
            g["rechazados"] += 1
            return
        if evento == "CFP" and unidad.id in self._consejo_gobierno() and unidad.id != lider:
            ronda, fase, cierre = datos.get("ronda"), datos.get("fase"), datos.get("cierre")
            if (type(ronda) is not int or not 0 <= ronda <= emitido or fase not in (1, 2)
                    or type(fase) is not int or type(cierre) is not int
                    or not tick <= cierre <= emitido + 20):
                return
            clave = (autoridad["term"], ronda, fase)
            if clave in g["votos_emitidos"]:
                return
            criticas = datos.get("criticas", {})
            if (not isinstance(criticas, dict) or len(criticas) > 4
                    or any(uid not in self._consejo_gobierno() or p not in POLITICAS_ORDEN
                           for uid, p in criticas.items())
                    or (fase == 2 and (autoridad["term"], ronda, 1) not in g["votos_emitidos"])):
                return
            voto = self._boleta_gobierno(unidad, percepcion, mem, ronda, fase, criticas)
            g["votos_emitidos"][clave] = tick
            self._encolar_gobierno(g, lider, "BOLETA", tick, ronda=ronda, fase=fase, voto=voto)
        elif evento == "BOLETA" and unidad.id == lider:
            eleccion = g["eleccion"]
            if (not eleccion or tick > eleccion["cierre"] or datos.get("ronda") != eleccion["ronda"]
                    or datos.get("fase") != eleccion["fase"] or emisor in eleccion["boletas"]):
                return
            voto = self._validar_boleta(datos.get("voto"), emisor, eleccion["ronda"],
                                       eleccion["fase"], lider, tick)
            if voto:
                eleccion["boletas"][emisor] = voto
        elif evento == "RESULTADO":
            ronda, fase, votos = datos.get("ronda"), datos.get("fase"), datos.get("boletas")
            if (type(ronda) is not int or not 0 <= ronda <= emitido
                    or type(fase) is not int or fase not in (1, 2) or not isinstance(votos, list) or not 2 <= len(votos) <= 4):
                return
            validos = {}
            for voto in votos:
                if not isinstance(voto, dict):
                    return
                valido = self._validar_boleta(voto, voto.get("votante"), ronda, fase, lider, tick)
                if not valido or valido["votante"] in validos:
                    return
                validos[valido["votante"]] = valido
            elegidos = self._seleccionar_boletas(validos, lider)
            if len(elegidos) != len(validos) or lider not in validos:
                return
            resultado = self._resolver_gobierno(elegidos)
            if resultado["ganadora"] == datos.get("ganadora"):
                aplicada = self._aplicar_resultado_gobierno(mem, autoridad, ronda, resultado, percepcion)
                certificado = self._validar_certificado_politica(datos, tick)
                if certificado and aplicada:
                    self._guardar_certificado_politica(mem, certificado, 0, tick)
                elif certificado and g["version"] == (*autoridad["term"], ronda):
                    self._estado_difusion(mem)["saltos"] = 0

    def _paso_gobierno(self, unidad, percepcion, api, mem):
        g, tick = self._estado_gobierno(mem), percepcion.tick
        if percepcion.fase_final:
            mem.politica_actual = self._tipo_politica_gobierno(POLITICAS_ORDEN[-1])
        for msg in percepcion.mensajes:
            paquete = msg.get("datos", {})
            if isinstance(paquete, dict) and paquete.get("ontology") == self._ontologia_gobierno:
                self._recibir_gobierno(unidad, percepcion, mem, msg.get("emisor_id"), paquete.get("content"))
        g["votos_emitidos"] = dict(sorted(((k, t) for k, t in g["votos_emitidos"].items()
                                                  if tick - t <= 128), key=lambda it: it[1])[-16:])
        if unidad.id not in self._consejo_gobierno() or not self._puede_comunicar_rol(mem, self._ontologia_gobierno, {}):
            return
        autoridad = g["autoridad"]
        indice = self._consejo_gobierno().index(unidad.id)
        limite = autoridad["hasta"] + 1 + 4 * indice if autoridad else 24 + 4 * indice
        if (not autoridad or autoridad["hasta"] < tick) and tick >= limite:
            term = (max(g["generacion"] + 1, tick // 64), unidad.id)
            autoridad = {"term": term, "emitido_tick": tick, "hasta": tick + 64}
            self._adoptar_autoridad(g, autoridad)
            g["ultimo_latido"] = -999
            g["proxima_eleccion"] = max(40, tick + 8)
        autoridad = g["autoridad"]
        if autoridad and autoridad["term"][1] == unidad.id and autoridad["hasta"] >= tick:
            if tick - g["ultimo_latido"] >= 24:
                g["autoridad"] = {"term": autoridad["term"], "emitido_tick": tick, "hasta": tick + 64}
                g["ultimo_latido"] = tick
                for uid in self._consejo_gobierno():
                    if uid != unidad.id:
                        self._encolar_gobierno(g, uid, "AUTORIDAD", tick)
            eleccion = g["eleccion"]
            if eleccion and tick > eleccion["cierre"]:
                frescas = {uid: voto for uid, voto in eleccion["boletas"].items()
                           if self._validar_boleta(voto, uid, eleccion["ronda"],
                                                   eleccion["fase"], unidad.id, tick)}
                elegidos = self._seleccionar_boletas(frescas, unidad.id)
                if unidad.id not in frescas:
                    elegidos = {}  # A delayed moderator cannot certify expired evidence.
                if len(elegidos) >= 2 and self._metodo_gobierno == "deliberativo" and eleccion["fase"] == 1:
                    criticas = {v["votante"]: v["ranking"][0] for v in elegidos.values()}
                    eleccion["primera_fase"] = list(elegidos.values())
                    eleccion["fase"], eleccion["cierre"], eleccion["boletas"] = 2, tick + 16, {}
                    self._invitar_gobierno(unidad, percepcion, mem, criticas)
                else:
                    traza = {"tick": tick, "lider": unidad.id, "term": g["autoridad"]["term"],
                             "ronda": eleccion["ronda"], "fase": eleccion["fase"],
                             "boletas": list(elegidos.values()), "primera_fase": eleccion.get("primera_fase", []),
                             "quorum": len(elegidos), "estado": "sin_quorum"}
                    if len(elegidos) >= 2:
                        resultado = self._resolver_gobierno(elegidos)
                        traza.update(resultado, estado="elegida")
                        self._aplicar_resultado_gobierno(mem, g["autoridad"], eleccion["ronda"], resultado, percepcion)
                        certificado = {"autoridad": dict(g["autoridad"]), "emitido_tick": tick,
                            "ronda": eleccion["ronda"], "fase": eleccion["fase"],
                            "boletas": traza["boletas"], "ganadora": resultado["ganadora"]}
                        self._guardar_certificado_politica(mem, certificado, 0, tick)
                        for uid in self._consejo_gobierno():
                            if uid != unidad.id:
                                self._encolar_gobierno(g, uid, "RESULTADO", tick, ronda=eleccion["ronda"],
                                    fase=eleccion["fase"], boletas=traza["boletas"], ganadora=resultado["ganadora"])
                    g["historial"] = (g["historial"] + [traza])[-16:]
                    self._historial_gobierno_eval.append(traza)
                    self._historial_gobierno_eval[:] = self._historial_gobierno_eval[-256:]
                    g["eleccion"] = None
                    g["proxima_eleccion"] = tick + 32
            if not g["eleccion"] and tick >= g["proxima_eleccion"]:
                g["eleccion"] = {"ronda": tick, "fase": 1, "cierre": tick + 20, "boletas": {}}
                self._invitar_gobierno(unidad, percepcion, mem)
        for _ in range(2):
            if not g["pendientes"]:
                break
            destino, datos = g["pendientes"].pop(0)
            if (tick - datos["emitido_tick"] > 24 or datos["autoridad"]["hasta"] < tick
                    or datos["autoridad"]["term"] != g["autoridad"]["term"]):
                continue
            perf = "PROPOSE" if datos["evento"] == "BOLETA" else "CFP" if datos["evento"] == "CFP" else "INFORM"
            if self._enviar_acl(api, mem, destino, perf, self._ontologia_gobierno,
                                f"gob_{datos['autoridad']['term']}_{datos.get('ronda', 0)}_{datos['evento']}", datos):
                g["envios"] += 1


class _TormentasEnergia(list):
    """Union privada de celdas de tormentas conocidas; geometria, no percepcion global."""

    def __init__(self, trazas, grid_size):
        super().__init__(trazas)
        self.grid_size = grid_size
        width, height = grid_size
        celdas = bytearray(width * height)
        for t in trazas:
            radius = t.radio
            for x in range(max(0, math.floor(t.fx - radius) - 1),
                           min(width, math.ceil(t.fx + radius) + 2)):
                dx = x - t.fx
                if abs(dx) > radius:
                    continue
                span = math.sqrt(max(0., radius * radius - dx * dx))
                low = max(0, math.ceil(t.fy - span) - 1)
                high = min(height - 1, math.floor(t.fy + span) + 1)
                # Match hypot's boundary convention, including floating-point edges.
                while low <= high and math.hypot(dx, low - t.fy) > radius:
                    low += 1
                while high >= low and math.hypot(dx, high - t.fy) > radius:
                    high -= 1
                if low <= high:
                    celdas[x * height + low:x * height + high + 1] = b"\x01" * (high - low + 1)
        self.celdas = bytes(celdas)  # Private bitmap: no per-cell GC references.


class _EnergiaMixin:
    """Gasto nominal en puntos de bateria; pulso/empuje separados como riesgo."""

    def _adyacente_energia(self, origen, destino):
        return tuple(int(clamp(origen[i], max(0, destino[i] - 1),
                               min(self.grid_size[i] - 1, destino[i] + 1))) for i in (0, 1))

    def _consumo_confirmado_energia(self, unidad, percepcion, contrato):
        if unidad.bateria > contrato["bateria_anterior"]:
            return True
        modo = contrato.get("modo_consumo", "propia")
        if isinstance(modo, tuple):
            aliado = next((a for a in percepcion.aliados_visible if a["id"] == modo[1]), None)
            return aliado is not None and aliado["bateria"] > contrato.get("receptor_bateria", 100)
        return False

    def _tablero_energia(self):
        if getattr(self, "_tamano_tablero_publico", None) != self.grid_size:
            self._tamano_tablero_publico = self.grid_size
            self._tablero_publico = tuple(tuple((x, y) for y in range(self.grid_size[1]))
                                         for x in range(self.grid_size[0]))
        return self._tablero_publico  # Immutable coordinates only; contains no observations.

    def _tormentas_energia(self, mem, tick):
        vigentes = [t for t in mem.tormentas if 0 <= tick - t.tick_obs <= TTL_TORMENTA][:16]
        firma = tuple((t.fx, t.fy, t.radio, t.tick_obs) for t in vigentes)
        if getattr(mem, "_firma_geometria_energia", None) != firma:
            mem._firma_geometria_energia = firma
            mem._geometria_energia = _TormentasEnergia(vigentes, self.grid_size)
        return mem._geometria_energia

    def _dentro_tormenta(self, pos, tormentas):
        celdas = getattr(tormentas, "celdas", None)
        if (celdas is not None and type(pos[0]) is int and type(pos[1]) is int
                and 0 <= pos[0] < self.grid_size[0] and 0 <= pos[1] < self.grid_size[1]):
            return bool(celdas[pos[0] * self.grid_size[1] + pos[1]])
        return any(math.hypot(pos[0] - t.fx, pos[1] - t.fy) <= t.radio for t in tormentas)

    def _costo_paso_energia(self, origen, destino, tormentas):
        if origen == destino:
            return 0.0
        # El motor cobra 5 si CUALQUIER extremo esta dentro; no se suman tormentas.
        return 5.0 if (self._dentro_tormenta(origen, tormentas)
                       or self._dentro_tormenta(destino, tormentas)) else 1.0

    def _cola_directa_energia(self, origen, destino):
        ruta = []
        x, y = origen
        tablero = self._tablero_energia()
        publico = (0 <= x < self.grid_size[0] and 0 <= y < self.grid_size[1]
                   and 0 <= destino[0] < self.grid_size[0] and 0 <= destino[1] < self.grid_size[1])
        while (x, y) != destino:
            x += (destino[0] > x) - (destino[0] < x)
            y += (destino[1] > y) - (destino[1] < y)
            ruta.append(tablero[x][y] if publico else (x, y))
        return ruta

    def _ruta_energia(self, origen, destino, mem, tick):
        tablero = self._tablero_energia()
        clave = (origen, destino)
        if mem.tick_rutas_energia != tick:
            mem.rutas_energia.clear()
            mem.expansiones_energia_tick = 0
            mem.tick_rutas_energia = tick
        if clave in mem.rutas_energia:
            return mem.rutas_energia[clave]
        tormentas = self._tormentas_energia(mem, tick)
        ocupadas = tormentas.celdas
        alto = self.grid_size[1]
        directa = self._cola_directa_energia(origen, destino)
        cerca = [t for t in tormentas if
                 min(origen[0], destino[0]) - t.radio - 2 <= t.fx <= max(origen[0], destino[0]) + t.radio + 2
                 and min(origen[1], destino[1]) - t.radio - 2 <= t.fy <= max(origen[1], destino[1]) + t.radio + 2]
        ruta = directa
        expansiones = 0
        if cerca and not ocupadas[origen[0] * alto + origen[1]] and not any(ocupadas[pos[0] * alto + pos[1]] for pos in directa):
            cerca = []
        if cerca and origen != destino:
            abierto = [(distancia_chebyshev(origen, destino), 0., origen)]
            costos = {origen: 0.}
            padres = {}
            cerrados = set()
            elegido = origen
            presupuesto = max(0, 24 - mem.expansiones_energia_tick)
            while abierto and expansiones < presupuesto:
                _, costo, actual = heapq.heappop(abierto)
                if actual in cerrados:
                    continue
                cerrados.add(actual)
                expansiones += 1
                elegido = actual
                if actual == destino:
                    break
                actual_expuesto = ocupadas[actual[0] * alto + actual[1]]
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        sx, sy = actual[0] + dx, actual[1] + dy
                        if (dx == dy == 0 or not 0 <= sx < self.grid_size[0]
                                or not 0 <= sy < self.grid_size[1]):
                            continue
                        siguiente = tablero[sx][sy]
                        if siguiente in cerrados:
                            continue
                        siguiente_expuesto = ocupadas[siguiente[0] * alto + siguiente[1]]
                        paso = 5. if actual_expuesto or siguiente_expuesto else 1.
                        # Proxy de pulso y posible desvio, no un cobro observado.
                        riesgo = 8. * (2 if mem.tipo == "rover" else 1) / (0.85 / 0.12) if siguiente_expuesto else 0.
                        nuevo = costo + paso + riesgo
                        if nuevo < costos.get(siguiente, float("inf")):
                            costos[siguiente] = nuevo
                            padres[siguiente] = actual
                            heapq.heappush(abierto, (nuevo + distancia_chebyshev(siguiente, destino), nuevo, siguiente))
            if elegido != destino:
                frontera = [(f, g, p) for f, g, p in abierto if p not in cerrados]
                if frontera:
                    elegido = min(frontera)[2]
            cabeza = []
            cursor = elegido
            while cursor != origen and cursor in padres:
                cabeza.append(cursor)
                cursor = padres[cursor]
            ruta = list(reversed(cabeza)) + self._cola_directa_energia(elegido, destino)
            mem.expansiones_energia_tick += expansiones
            if not presupuesto:
                origen_expuesto = ocupadas[origen[0] * alto + origen[1]]
                opciones = [tablero[origen[0] + dx][origen[1] + dy]
                    for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                    if (dx or dy) and 0 <= origen[0] + dx < self.grid_size[0]
                    and 0 <= origen[1] + dy < self.grid_size[1]]
                primero = min(opciones, key=lambda pos: (
                    (5. if origen_expuesto or ocupadas[pos[0] * alto + pos[1]] else 1.)
                    + distancia_chebyshev(pos, destino)
                    + (8 * (2 if mem.tipo == "rover" else 1) / (0.85 / .12)
                       if ocupadas[pos[0] * alto + pos[1]] else 0.), pos))
                ruta = [primero] + self._cola_directa_energia(primero, destino)
        if not cerca:
            resultado = {"ruta": tuple(ruta), "movimiento": float(len(ruta)),
                         "pasos_expuestos": 0, "expansiones": 0}
            if len(mem.rutas_energia) < 64:
                mem.rutas_energia[clave] = resultado
            return resultado
        movimiento = 0.
        expuestos = 0
        anterior = origen
        anterior_expuesto = ocupadas[origen[0] * alto + origen[1]]
        for pos in ruta:
            pos_expuesto = ocupadas[pos[0] * alto + pos[1]]
            movimiento += 0. if anterior == pos else 5. if anterior_expuesto or pos_expuesto else 1.
            expuestos += pos_expuesto
            anterior, anterior_expuesto = pos, pos_expuesto
        resultado = {"ruta": tuple(ruta), "movimiento": movimiento,
                     "pasos_expuestos": expuestos, "expansiones": expansiones}
        if len(mem.rutas_energia) < 64:
            mem.rutas_energia[clave] = resultado
        return resultado

    def _trayecto_energia(self, origen, destino, mem, tick, tipo, quieto=0):
        plan = self._ruta_energia(origen, destino, mem, tick)
        intervalo = 2 if tipo == "rover" else 1
        expuesto = plan["pasos_expuestos"] * intervalo
        if quieto and self._dentro_tormenta(destino, self._tormentas_energia(mem, tick)):
            expuesto += quieto
        pulsos = expuesto / (0.85 / 0.12)
        return {**plan, "exposicion_ticks": expuesto, "pulso_estimado": 3 * pulsos,
                "margen_empuje": 5 * pulsos,
                "total_estimado": plan["movimiento"] + 8 * pulsos}

    def _paso_energia(self, origen, destino, mem, tick):
        ruta = self._ruta_energia(origen, destino, mem, tick)["ruta"]
        return (ruta[0][0] - origen[0], ruta[0][1] - origen[1]) if ruta else (0, 0)

    def _retorno_energia(self, pos, percepcion, mem, tipo):
        base = self._punto_perimetro_base(pos, percepcion.base_pos)
        return self._trayecto_energia(pos, base, mem, percepcion.tick, tipo)

    def _pesos_energia(self, mem):
        if hasattr(self, "_pesos_dinamicos"):
            pesos = self._pesos_dinamicos(mem)
            if len(pesos) == 4:
                return pesos[0] / 3.8, 1.25 * pesos[2] / 1.65, pesos[1] / .28, pesos[3] / 2.6
            return pesos[0] / 4.3, 1.25 * pesos[2] / 1.8, pesos[1] / .30, pesos[3] / 2.7
        if hasattr(self, "_limites_politica"):
            return 1., 1.25, self._limites_politica(mem)[3] / .30, 1.1
        return 1.15, 1.25, 1., 1.

    def _evaluar_tarea_energia(self, unidad, percepcion, mem, tarea, confianza=1.):
        bateria = min(unidad.bateria, mem.saldo_auxilio)
        tipo = tarea["tipo"]
        invalida = {"viable": False, "utilidad": -float("inf"), "modo": "propia"}
        if (bateria <= UMBRAL_BATERIA_BAJA or percepcion.fase_final
                or unidad.estado in ("esperando_recarga", "consumiendo")):
            return invalida
        libre = max(0, unidad.capacidad - unidad.carga)
        if tipo == "hielo" and (unidad.tipo != "rover" or not libre):
            return invalida
        if tipo == "restos" and (unidad.tipo != "rover" or unidad.carga):
            return invalida
        if tipo == "rescate" and (unidad.tipo != "dron_recarga" or not unidad.carga_recarga):
            return invalida
        # Necessary nominal lower bounds: reject impossible trips before planning.
        # No fuel can help before arrival; only remains can fund the return.
        if tipo == "hielo":
            if not tarea["objetivos"]:
                return invalida
            objetivo = min(tarea["objetivos"], key=lambda it: (distancia_chebyshev(unidad.pos, it[0]), it[0]))[0]
        else:
            objetivo = self._adyacente_energia(unidad.pos, tarea["pos"])
        minima_ida = distancia_chebyshev(unidad.pos, objetivo)
        minima_vuelta = max(0, distancia_chebyshev(objetivo, percepcion.base_pos) - 2)
        combustible_maximo = tarea["combustible"] if tipo == "restos" else 0
        if (bateria - minima_ida - 2 <= 25
                or bateria - minima_ida + combustible_maximo - minima_vuelta - 2 <= 25):
            return invalida
        origen = unidad.pos
        movimiento = riesgo = ganancia_hielo = 0.
        ida = 0.
        if tipo == "hielo":
            pendientes = list(tarea["objetivos"])
            while pendientes and libre:
                pos, cantidad = min(pendientes, key=lambda it: (distancia_chebyshev(origen, it[0]), it[0]))
                pendientes.remove((pos, cantidad))
                extraible = min(cantidad, libre)
                tramo = self._trayecto_energia(origen, pos, mem, percepcion.tick, unidad.tipo, quieto=2 * extraible)
                movimiento += tramo["movimiento"]
                riesgo += tramo["pulso_estimado"] + tramo["margen_empuje"]
                ganancia_hielo += extraible * confianza
                libre -= extraible
                origen = pos
            ida = movimiento + riesgo
        else:
            origen = self._adyacente_energia(unidad.pos, tarea["pos"])
            tramo = self._trayecto_energia(unidad.pos, origen, mem, percepcion.tick,
                                           unidad.tipo, quieto=8 if tipo == "restos" else 1)
            movimiento = tramo["movimiento"]
            riesgo = tramo["pulso_estimado"] + tramo["margen_empuje"]
            ida = movimiento + riesgo
        vuelta = self._retorno_energia(origen, percepcion, mem, unidad.tipo)
        costo_vuelta = vuelta["total_estimado"]
        movimiento += vuelta["movimiento"]
        riesgo += vuelta["pulso_estimado"] + vuelta["margen_empuje"]
        directo = self._retorno_energia(unidad.pos, percepcion, mem, unidad.tipo)
        # Desvio marginal: se resta el retorno ya necesario, nunca su viabilidad.
        retorno_previo = unidad.carga > 0 or unidad.tipo == "dron_recarga"
        marginal = max(0., movimiento - (directo["movimiento"] if retorno_previo else 0.))
        riesgo_marginal = max(0., riesgo - (directo["pulso_estimado"] + directo["margen_empuje"]
                                           if retorno_previo else 0.))
        hielo_w, energia_w, costo_w, riesgo_w = self._pesos_energia(mem)
        modos = [("propia", 0., 0., 0.)]
        if tipo == "restos":
            combustible = tarea["combustible"]
            propio = min(combustible, max(0., 100 - (bateria - tramo["movimiento"])))
            modos = [("propia", propio, propio, 0.)]
            for aliado in percepcion.aliados_visible:
                if (aliado["id"] != unidad.id and aliado["bateria"] <= UMBRAL_BATERIA_BAJA
                        and distancia_chebyshev(tuple(aliado["pos"]), origen) <= 7):
                    ganancia = min(combustible, 100 - aliado["bateria"])
                    reactivado = aliado["estado"] == "esperando_recarga" and aliado["bateria"] + ganancia > 25
                    modos.append((("transferir", aliado["id"]), ganancia, 0., .15 if reactivado else 0.))
        elif tipo == "rescate":
            # Cota comun para solicitudes criticas: evita cambiar la puja por
            # los cobros de recepcion de otros postores dentro de la misma ronda.
            beneficio = 75.
            modos = [("propia", beneficio, 0., .15 + .05 * tarea.get("carga_rover", 0) / 5)]
        mejor = invalida
        for modo, energia, propia, urgencia in modos:
            if (bateria - ida - 2 <= 25 or bateria - ida + propia - costo_vuelta - 2 <= 25):
                continue
            utilidad = (hielo_w * ganancia_hielo / max(1, unidad.capacidad)
                        + energia_w * energia / 100 + urgencia
                        - costo_w * (marginal + 2) / 100 - riesgo_w * riesgo_marginal / 100)
            if hasattr(self, "_prob_captura_sin_disputa") and tipo == "hielo":
                captura = min(self._prob_captura_sin_disputa(p, q, unidad.pos, percepcion)
                              for p, q in tarea["objetivos"])
                utilidad -= hielo_w * ganancia_hielo * (1 - captura) / max(1, unidad.capacidad)
            if utilidad > mejor["utilidad"]:
                mejor = {"viable": True, "utilidad": utilidad, "modo": modo,
                         "ida_estimada": ida, "vuelta_estimada": costo_vuelta,
                         "movimiento": movimiento, "riesgo_estimado": riesgo,
                         "desvio_movimiento": marginal, "ganancia_hielo": ganancia_hielo,
                         "ganancia_energia": energia, "destino": origen}
        return mejor

    def _puja_energia(self, unidad, percepcion, mem, contenido, costo=False):
        tarea = self._tarea_contrato(contenido)
        if not tarea or (tarea["tipo"] == "rescate" and mem.rescate_actual):
            return None if costo else -999.
        if tarea["tipo"] == "rescate":
            carga = contenido.get("carga_rover", 0)
            tarea = {**tarea, "carga_rover": carga if type(carga) is int and 0 <= carga <= 5 else 0}
        fechas = [self._fecha_recurso(contenido, p) for p, _ in tarea.get("objetivos", ())]
        decay = getattr(self, "params", {}).get("decay_lambda", .015)
        confianza = math.exp(-decay * max((percepcion.tick - t for t in fechas if type(t) is int), default=0))
        valor = self._evaluar_tarea_energia(unidad, percepcion, mem, tarea, confianza)
        if not valor["viable"] or valor["utilidad"] <= 0:
            return None if costo else -999.
        return -valor["utilidad"] if costo else 100 * valor["utilidad"]

    def _rescate_viable(self, unidad, percepcion, mem, pos):
        tarea = {"tipo": "rescate", "pos": pos, "rover_id": ""}
        return self._evaluar_tarea_energia(unidad, percepcion, mem, tarea)["viable"]

    def _continuar_objetivo_energia(self, unidad, percepcion, mem):
        tarea, clave, pos = None, None, None
        hielo = mem.hielo.get(mem.objetivo_hielo)
        resto_id = mem.objetivo_restos.get("id") if mem.objetivo_restos else None
        resto = mem.restos.get(resto_id)
        if hielo and unidad.carga < unidad.capacidad:
            pos, clave = hielo.pos, ("hielo", hielo.pos)
            tarea = {"tipo": "hielo", "objetivos": ((hielo.pos, hielo.cantidad),)}
        elif resto and not unidad.carga:
            pos, clave = resto.pos, ("restos", resto.id)
            tarea = {"tipo": "restos", "pos": resto.pos, "id": resto.id, "combustible": resto.combustible}
        if tarea and self._puede_reservar(unidad, percepcion, mem, clave, pos):
            confianza = (math.exp(-getattr(self, "params", {}).get("decay_lambda", .015)
                                 * max(0, percepcion.tick - hielo.tick_obs))
                         if tarea["tipo"] == "hielo" else 1.)
            valor = self._evaluar_tarea_energia(unidad, percepcion, mem, tarea, confianza)
            if valor["viable"] and valor["utilidad"] > 0:
                mem.intencion_tarea = (clave, pos)
                mem.ultima_evaluacion_energia = valor
                if tarea["tipo"] == "hielo" and unidad.pos == pos:
                    return ("extraer",)
                if tarea["tipo"] == "restos" and distancia_chebyshev(unidad.pos, pos) <= 1:
                    return ("consumir_restos", resto.id, valor["modo"])
                return ("mover", *self._paso_energia(unidad.pos, valor["destino"], mem, percepcion.tick))
        mem.intencion_tarea = None
        if unidad.carga:
            if percepcion.base_aliada_cerca:
                return ("depositar",)
            return ("mover", *self._paso_energia(unidad.pos,
                self._punto_perimetro_base(unidad.pos, percepcion.base_pos), mem, percepcion.tick))
        return self._buscar_sin_objetivo(unidad, percepcion, mem)

    def _decision_rover_energia(self, unidad, percepcion, mem):
        # Local congestion only, never the evaluator's population or another memory.
        if (len(mem.competidores_reserva) >= 20
                and (percepcion.tick // 2) % 4 != int(unidad.id.split("_")[-1]) % 4):
            inmediato = unidad.pos in mem.hielo or any(
                distancia_chebyshev(unidad.pos, tuple(r["pos"])) <= 1 for r in percepcion.restos_visible)
            if not inmediato:
                return self._continuar_objetivo_energia(unidad, percepcion, mem)
        candidatos = []
        hielos = heapq.nsmallest(8, mem.hielo.values(), key=lambda cr: (
            distancia_chebyshev(unidad.pos, cr.pos), -cr.cantidad, cr.pos))
        for cr in hielos:
            if not self._puede_reservar(unidad, percepcion, mem, ("hielo", cr.pos), cr.pos):
                continue
            if hasattr(self, "_limites_politica") and distancia_chebyshev(cr.pos, percepcion.base_pos) > self._limites_politica(mem)[1]:
                continue
            decay = getattr(self, "params", {}).get("decay_lambda", .015)
            confianza = math.exp(-decay * max(0, percepcion.tick - cr.tick_obs))
            tarea = {"tipo": "hielo", "objetivos": ((cr.pos, cr.cantidad),)}
            valor = self._evaluar_tarea_energia(unidad, percepcion, mem, tarea, confianza)
            if valor["viable"] and valor["utilidad"] > 0:
                candidatos.append((valor["utilidad"], "hielo", cr.pos, tarea, valor))
        for cr in heapq.nsmallest(4, mem.restos.values(), key=lambda cr: (distancia_chebyshev(unidad.pos, cr.pos), cr.id)):
            if not self._puede_reservar(unidad, percepcion, mem, ("restos", cr.id), cr.pos):
                continue
            tarea = {"tipo": "restos", "pos": cr.pos, "id": cr.id, "combustible": cr.combustible}
            valor = self._evaluar_tarea_energia(unidad, percepcion, mem, tarea)
            if valor["viable"] and valor["utilidad"] > 0:
                candidatos.append((valor["utilidad"], "restos", cr.pos, tarea, valor))
        if candidatos:
            _, tipo, pos, tarea, valor = max(candidatos, key=lambda it: (it[0], it[1], it[2]))
            mem.ultima_evaluacion_energia = valor
            clave = (tipo, pos if tipo == "hielo" else tarea["id"])
            mem.intencion_tarea = (clave, pos)
            if tipo == "hielo":
                mem.objetivo_hielo = pos
                if unidad.pos == pos:
                    return ("extraer",)
            else:
                mem.objetivo_restos = {"id": tarea["id"], "pos": pos}
                if distancia_chebyshev(unidad.pos, pos) <= 1:
                    return ("consumir_restos", tarea["id"], valor["modo"])
            return ("mover", *self._paso_energia(unidad.pos, valor["destino"], mem, percepcion.tick))
        mem.intencion_tarea = None
        if unidad.carga:
            if percepcion.base_aliada_cerca:
                return ("depositar",)
            return ("mover", *self._paso_energia(unidad.pos,
                self._punto_perimetro_base(unidad.pos, percepcion.base_pos), mem, percepcion.tick))
        return self._buscar_sin_objetivo(unidad, percepcion, mem)


class _RolesMixin:
    """Prioridades de rol y estados correspondientes a la accion emitida."""

    def _preparar_roles(self, unidad, percepcion, mem):
        mem.evasion_rol = False
        mem.fase_final_rol = percepcion.fase_final
        mem.consumiendo_rol = unidad.estado == "consumiendo"
        mem.umbral_retorno_rol = UMBRAL_BATERIA_BAJA
        if unidad.tipo != "rover":
            retorno = self._retorno_energia(unidad.pos, percepcion, mem, unidad.tipo)
            mem.umbral_retorno_rol += retorno["total_estimado"] + 2
        if unidad.tipo != "rover":
            mem.retornando_rol = mem.retornando_rol or mem.estado_fsm in ("RETORNANDO_BASE", "RECARGANDO_BASE")
            if percepcion.base_aliada_cerca and unidad.bateria >= 100 and (
                    unidad.tipo != "dron_recarga" or unidad.carga_recarga > 0):
                mem.retornando_rol = False
            if (unidad.bateria <= mem.umbral_retorno_rol or percepcion.fase_final
                    or (unidad.tipo == "dron_recarga" and unidad.carga_recarga <= 0)):
                mem.retornando_rol = True

    def _puede_comunicar_rol(self, mem, ontologia, contenido):
        terminal = (contenido.get("tipo") == "resultado_contrato"
                    or (ontologia == "task-reservations" and contenido.get("evento") == "liberar"))
        if terminal:
            return mem.saldo_auxilio > 1.5
        if self._es_mensaje_auxilio(ontologia, contenido) and mem.tipo == "rover":
            return mem.saldo_auxilio > 1.5
        if mem.fase_final_rol or mem.consumiendo_rol or mem.retornando_rol:
            return False
        limite = (mem.umbral_retorno_rol if mem.tipo != "rover" else UMBRAL_BATERIA_BAJA)
        return mem.saldo_auxilio > limite + .5

    def _vista_saldo_rol(self, unidad, mem):
        saldo = min(unidad.bateria, mem.saldo_auxilio)
        if saldo == unidad.bateria:
            return unidad  # Already the required snapshot; never mutate it.
        return replace(unidad, bateria=saldo)

    def _prioridad_rol(self, unidad, percepcion, api, mem):
        if unidad.tipo == "rover":
            if unidad.bateria <= UMBRAL_BATERIA_BAJA or unidad.estado == "esperando_recarga":
                return None  # El protocolo obligatorio de auxilio tiene prioridad.
            if unidad.estado == "consumiendo":
                return ("esperar",)
            if percepcion.fase_final or unidad.carga >= unidad.capacidad:
                if unidad.carga >= unidad.capacidad and mem.contrato_actual:
                    if mem.contrato_actual["tarea"]["tipo"] == "hielo":
                        self._accion_contrato(unidad, percepcion, api, mem)
                    else:
                        self._cerrar_contrato(unidad, api, mem, "fallido", "retorno_carga")
                mem.intencion_tarea = None
                if unidad.carga:
                    if percepcion.base_aliada_cerca:
                        return ("depositar",)
                    return ("mover", *self._paso_seguro(unidad.pos,
                        self._punto_perimetro_base(unidad.pos, percepcion.base_pos), mem, percepcion.tick))
                evasion = self._evadir_tormenta_estatico(unidad.pos, mem, percepcion.tick)
                return ("mover", *evasion) if evasion else ("esperar",)
            return None
        if unidad.bateria <= mem.umbral_retorno_rol:
            mem.retornando_rol = True
        if not mem.retornando_rol:
            return None
        contrato = mem.contrato_actual
        if (contrato and contrato["tarea"]["tipo"] == "rescate"
                and contrato["ultima_accion"] and contrato["ultima_accion"][0] == "recargar_aliado"
                and unidad.carga_recarga == 0):
            self._cerrar_contrato(unidad, api, mem, "completado", "recarga_realizada")
        elif contrato:
            self._cerrar_contrato(unidad, api, mem, "fallido", "retorno_seguro")
        if mem.rescate_actual:
            self._terminar_mision_auxilio(unidad, api, mem, "retorno_seguro")
        if percepcion.base_aliada_cerca:
            if unidad.bateria < 100 or (unidad.tipo == "dron_recarga" and unidad.carga_recarga <= 0):
                return ("recargar_en_base",)
            return ("esperar",)
        return ("mover", *self._paso_seguro(unidad.pos,
            self._punto_perimetro_base(unidad.pos, percepcion.base_pos), mem, percepcion.tick))

    def _buscar_sin_objetivo(self, unidad, percepcion, mem):
        mem.objetivo_hielo = None
        mem.objetivo_restos = None
        mem.intencion_tarea = None
        if not mem.puntos_busqueda:
            w, h = self.grid_size
            puntos = [(int(w * (2 * x + 1) / 8), int(h * (2 * y + 1) / 8))
                      for y in range(4) for x in range(4)]
            offset = sum(ord(c) for c in unidad.id) % len(puntos)
            mem.puntos_busqueda = puntos[offset:] + puntos[:offset]
        for _ in range(len(mem.puntos_busqueda)):
            destino = mem.puntos_busqueda[mem.indice_busqueda]
            if distancia_chebyshev(unidad.pos, destino) > 1:
                paso = self._paso_seguro(unidad.pos, destino, mem, percepcion.tick)
                if paso != (0, 0):
                    return ("mover", *paso)
            mem.indice_busqueda = (mem.indice_busqueda + 1) % len(mem.puntos_busqueda)
        return ("esperar",)

    def _transicionar_fsm(self, mem, estado):
        valor = estado.value if isinstance(estado, Enum) else estado
        if mem.estado_fsm != valor:
            clave = f"{mem.tipo}:{mem.estado_fsm}->{valor}"
            self.transiciones_fsm[clave] = self.transiciones_fsm.get(clave, 0) + 1
            mem.estado_fsm = valor

    def _estado_de_accion(self, unidad, percepcion, mem, accion):
        tipo = accion[0]
        if unidad.tipo == "rover":
            if tipo == "solicitar_recarga" or unidad.estado == "esperando_recarga":
                return EstadoRover.ESPERANDO_RECARGA
            if tipo == "consumir_restos" or (unidad.estado == "consumiendo" and tipo == "esperar"):
                return EstadoRover.CONSUMIENDO_CARRONA
            if tipo == "depositar":
                return EstadoRover.DEPOSITANDO
            if tipo == "extraer":
                return EstadoRover.RECOLECTANDO
            if tipo == "mover":
                if mem.evasion_rol or (percepcion.fase_final and not unidad.carga):
                    return EstadoRover.EVADIENDO
                if percepcion.fase_final and unidad.carga:
                    return EstadoRover.RETORNANDO
                tarea = mem.contrato_actual["tarea"]["tipo"] if mem.contrato_actual else (
                    mem.intencion_tarea[0][0] if mem.intencion_tarea else None)
                if tarea == "restos":
                    return EstadoRover.YENDO_RESTOS
                if tarea == "hielo":
                    return EstadoRover.YENDO_HIELO
                return EstadoRover.RETORNANDO if unidad.carga else EstadoRover.EXPLORANDO
            return EstadoRover.ESPERA_FINAL if percepcion.fase_final else EstadoRover.OCIOSO
        estados = EstadoExplorador if unidad.tipo == "dron_explorador" else EstadoRecargador
        if tipo == "recargar_en_base":
            return estados.RECARGANDO_BASE
        if mem.retornando_rol:
            return estados.RETORNANDO_BASE if tipo == "mover" else estados.ESPERA_FINAL
        if unidad.tipo == "dron_recarga" and not mem.rescate_actual and not percepcion.base_aliada_cerca:
            return EstadoRecargador.REUBICANDO_BASE
        if unidad.tipo == "dron_recarga":
            return EstadoRecargador.EN_RESCATE if mem.rescate_actual else EstadoRecargador.EN_ESPERA
        return EstadoExplorador.PATRULLANDO

    def _accion_reservada(self, unidad, percepcion, api, mem, accion):
        # Reevaluar el saldo despues de coordinar; UnidadVista es una instantanea.
        efectiva = self._vista_saldo_rol(unidad, mem)
        if efectiva.tipo == "rover" and efectiva.bateria <= UMBRAL_BATERIA_BAJA:
            if mem.contrato_actual:
                self._cerrar_contrato(efectiva, api, mem, "fallido", "bateria_tras_comunicar")
            self._solicitar_auxilio(efectiva, percepcion, api, mem)
            accion = ("esperar",) if unidad.estado == "esperando_recarga" else ("solicitar_recarga",)
            mem.intencion_tarea = None
        if accion[0] == "consumir_restos" and hasattr(self, "_tactica_antes_consumir"):
            alternativa = self._tactica_antes_consumir(efectiva, percepcion, mem)
            if alternativa:
                if mem.contrato_actual:
                    self._cerrar_contrato(efectiva, api, mem, "fallido", "consumo_inseguro")
                accion = alternativa
        accion = self._reservar_accion(unidad, percepcion, api, mem, accion)
        if (unidad.tipo == "rover" and not percepcion.fase_final and unidad.estado == "activo"
                and mem.saldo_auxilio > UMBRAL_BATERIA_BAJA and not mem.contrato_actual
                and (accion == ("esperar",) or accion == ("mover", 0, 0))):
            accion = self._buscar_sin_objetivo(unidad, percepcion, mem)
        if unidad.tipo == "rover" and mem.saldo_auxilio <= UMBRAL_BATERIA_BAJA:
            accion = ("esperar",) if unidad.estado == "esperando_recarga" else ("solicitar_recarga",)
        self._transicionar_fsm(mem, self._estado_de_accion(unidad, percepcion, mem, accion))
        return accion


class _MemoriaFrescaMixin:
    """Versiones y observaciones privadas; ningun dato espacial compartido."""

    def _contenido_fresco(self, mem, contenido):
        datos = dict(contenido)
        tick = max(mem.tick_frescura, mem.tick_contrato)
        if isinstance(datos.get("lote"), list):
            datos["lote"] = [self._contenido_fresco(mem, it) for it in datos["lote"]]
        if "pos" in datos and ("cantidad" in datos or "combustible" in datos
                                or datos.get("status") == "depleted"):
            clave = (("restos", datos["id"]) if "id" in datos
                     else ("hielo", tuple(datos["pos"])))
            cr = (mem.restos.get(clave[1]) if clave[0] == "restos"
                  else mem.hielo.get(clave[1]))
            datos.setdefault("tick_obs", cr.tick_obs if cr else tick)
        if "tormentas" in datos:
            datos["tormentas"] = [list(t) for t in mem.observaciones_tormentas[:3]]
        return datos

    def _fecha_recurso(self, contenido, pos=None):
        if "lote" in contenido:
            return next((it.get("tick_obs") for it in contenido["lote"]
                         if tuple(it["pos"]) == pos), None)
        return contenido.get("tick_obs")

    def _invalidar_recurso(self, mem, clave):
        tipo, objetivo = clave
        if tipo == "hielo":
            mem.hielo.pop(objetivo, None)
            if mem.objetivo_hielo == objetivo:
                mem.objetivo_hielo = None
            if hasattr(mem, "ruta_lote"):
                mem.ruta_lote = [p for p in mem.ruta_lote if p != objetivo]
                mem.buffer_lote.pop(objetivo, None)
        else:
            mem.restos.pop(objetivo, None)
            if mem.objetivo_restos and mem.objetivo_restos.get("id") == objetivo:
                mem.objetivo_restos = None

    def _observar_frescura(self, unidad, percepcion, mem):
        tick = mem.tick_frescura = percepcion.tick
        tablero = self._tablero_energia()
        mem.hielo_visto = {tablero[x][y]: q for x, y, q in percepcion.hielo_visible if q > 0}
        mem.restos_vistos = {r["id"] for r in percepcion.restos_visible}
        radio = RADIO_VISION[unidad.tipo]
        for tipo, creencias, vistas in (("hielo", mem.hielo, mem.hielo_visto),
                                        ("restos", mem.restos, mem.restos_vistos)):
            for objetivo, cr in list(creencias.items()):
                if distancia_chebyshev(unidad.pos, cr.pos) <= radio and objetivo not in vistas:
                    clave = (tipo, objetivo)
                    mem.versiones_recurso[clave] = (tick, True, True)
                    mem.alertas_recurso[clave] = {"pos": cr.pos, "tick_obs": tick,
                        "status": "depleted", **({"id": objetivo} if tipo == "restos" else {})}
                    self._invalidar_recurso(mem, clave)
            for objetivo in vistas:
                mem.versiones_recurso[(tipo, objetivo)] = (tick, False, True)
        horizonte = max(TTL_HIELO, TTL_RESTOS) + 1
        for clave in [k for k, v in mem.versiones_recurso.items() if tick - v[0] > horizonte]:
            del mem.versiones_recurso[clave]
        for clave in [k for k, v in mem.alertas_recurso.items()
                      if tick - v["tick_obs"] > 12
                      or not mem.versiones_recurso.get(k, (0, False))[1]]:
            del mem.alertas_recurso[clave]

    def _dato_recurso_valido(self, unidad, percepcion, mem, dato):
        try:
            pos = dato["pos"]
            if (not isinstance(pos, (tuple, list)) or len(pos) != 2
                    or any(type(v) is not int for v in pos)
                    or not all(0 <= pos[i] < self.grid_size[i] for i in (0, 1))):
                return None
            pos = tuple(pos)
            restos = "id" in dato
            objetivo = dato["id"] if restos else pos
            if restos and (not isinstance(objetivo, str) or not 0 < len(objetivo) <= 96):
                return None
            clave = ("restos" if restos else "hielo", objetivo)
            fecha = dato.get("tick_obs")
            ttl = TTL_RESTOS if restos else TTL_HIELO
            if type(fecha) is not int or not 0 <= percepcion.tick - fecha <= ttl:
                return None
            agotado = dato.get("status") == "depleted"
            valor = dato.get("combustible" if restos else "cantidad")
            if not agotado and (type(valor) is not int or
                    (valor not in (10, 20) if restos else not 1 <= valor <= 5)):
                return None
            anterior = mem.versiones_recurso.get(clave)
            # A igual fecha prevalece ausencia confirmada; observacion local manda.
            if anterior and (fecha < anterior[0] or (fecha == anterior[0]
                    and (anterior[2] or anterior[1] or not agotado))):
                return None
            if distancia_chebyshev(unidad.pos, pos) <= RADIO_VISION[unidad.tipo]:
                visible = objetivo in (mem.restos_vistos if restos else mem.hielo_visto)
                mem.versiones_recurso[clave] = (percepcion.tick, not visible, True)
                return None  # La percepcion local ya se aplico, incluso si esta vacio.
            return clave, pos, fecha, agotado
        except (KeyError, TypeError, ValueError):
            return None

    def _recibir_recurso_fresco(self, unidad, percepcion, mem, emisor, contenido):
        if not isinstance(emisor, str) or not emisor.startswith(self.letra + "_"):
            return
        if not isinstance(contenido, dict):
            return
        datos = contenido.get("lote", [contenido])
        if not isinstance(datos, list):
            return
        for dato in datos[:4]:
            if not isinstance(dato, dict):
                continue
            resultado = self._dato_recurso_valido(unidad, percepcion, mem, dato)
            if not resultado:
                continue
            clave, pos, fecha, agotado = resultado
            mem.versiones_recurso[clave] = (fecha, agotado, False)
            mem.fuentes_recurso[clave] = (emisor, percepcion.tick)
            if agotado:
                self._invalidar_recurso(mem, clave)
                continue
            if clave[0] == "hielo":
                kwargs = dict(pos=pos, cantidad=dato["cantidad"], tick_obs=fecha, origen="acl")
                if hasattr(self, "_clasificar_anillo"):
                    kwargs["anillo"] = self._clasificar_anillo(pos)
                mem.hielo[pos] = CreenciaHielo(**kwargs)
                if unidad.tipo == "rover" and unidad.carga < unidad.capacidad and mem.objetivo_hielo is None:
                    mem.objetivo_hielo = pos
            else:
                mem.restos[clave[1]] = CreenciaRestos(id=clave[1], pos=pos,
                    combustible=dato["combustible"], tick_obs=fecha,
                    equipo_origen=dato.get("equipo", "?"))
                if unidad.tipo == "rover" and unidad.carga == 0 and unidad.bateria < 78 and mem.objetivo_restos is None:
                    mem.objetivo_restos = {"id": clave[1], "pos": pos}
        self._recibir_tormentas_frescas(mem, contenido.get("tormentas", []), percepcion.tick)

    def _tarea_con_observacion_vigente(self, unidad, percepcion, mem, contenido):
        tarea = self._tarea_contrato(contenido)
        if not tarea or tarea["tipo"] == "rescate":
            return tarea is not None
        for dato in contenido.get("lote", [contenido]):
            clave = (("restos", dato["id"]) if tarea["tipo"] == "restos"
                     else ("hielo", tuple(dato["pos"])))
            fecha = dato.get("tick_obs")
            ttl = TTL_RESTOS if tarea["tipo"] == "restos" else TTL_HIELO
            if type(fecha) is not int or not 0 <= percepcion.tick - fecha <= ttl:
                return False
            anterior = mem.versiones_recurso.get(clave)
            if anterior and anterior[1] and anterior[0] >= fecha:
                return False
        return True

    def _limitar_memoria(self, mem, nombre, maximo, campo_fecha, ttl, tick):
        d = getattr(mem, nombre, None)
        if not isinstance(d, dict) or not d:
            return
        corte = tick - ttl
        if campo_fecha is None:
            viejos = [k for k, fecha in d.items() if fecha < corte]
        else:
            viejos = [k for k, valor in d.items() if valor[campo_fecha] < corte]
        for k in viejos:
            del d[k]
        if len(d) > maximo:
            # Stable date ordering preserves the original eviction tie-break.
            fecha = d.get if campo_fecha is None else lambda k: d[k][campo_fecha]
            for k in sorted(d, key=fecha)[:len(d) - maximo]:
                del d[k]

    def _avisar_y_acotar_memoria(self, unidad, percepcion, api, mem):
        tick = percepcion.tick
        if mem.alertas_recurso and mem.saldo_auxilio > UMBRAL_BATERIA_BAJA + 2:
            clave, dato = next(iter(mem.alertas_recurso.items()))
            fuente = mem.fuentes_recurso.get(clave)
            destinos = ([fuente[0]] if fuente else []) + mem.contactos_reserva
            enviados = False
            for uid in list(dict.fromkeys(uid for uid in destinos if uid != unidad.id))[:2]:
                enviados = self._enviar_acl(api, mem, uid, "INFORM", self._ontologia_recurso,
                    f"agotado_{unidad.id}_{dato['tick_obs']}_{clave}", dato) or enviados
            if enviados:
                del mem.alertas_recurso[clave]
        self._limitar_memoria(mem, "cooldowns", 2048, None, 600, tick)
        self._limitar_memoria(mem, "dedup_reportes", 2048, None, 180, tick)
        self._limitar_memoria(mem, "fuentes_recurso", 4096, 1, 180, tick)
        self._limitar_memoria(mem, "versiones_recurso", 4096, 0, max(TTL_HIELO, TTL_RESTOS) + 1, tick)
        self._limitar_memoria(mem, "alertas_recurso", 16, "tick_obs", 12, tick)
        for nombre in ("contactos_rovers", "contactos_recargadores"):
            self._limitar_memoria(mem, nombre, 256, 3, 95, tick)
        self._limitar_memoria(mem, "contratos_cerrados", 2048, "tick", 240, tick)
        self._limitar_memoria(mem, "rescates_cerrados", 1024, None, 240, tick)
        self._limitar_memoria(mem, "reservas_cerradas", 4096, 1, 0, tick)
        if len(mem.restos) > 512:
            for rid in sorted(mem.restos, key=lambda rid: mem.restos[rid].tick_obs)[:-512]:
                self._invalidar_recurso(mem, ("restos", rid))

    def _actualizar_tormentas_frescas(self, percepcion, mem):
        tick = percepcion.tick
        anteriores = [t for t in mem.observaciones_tormentas if tick - t[5] <= TTL_TORMENTA]
        nuevas = []
        usadas = set()
        for x, y, radio in percepcion.tormentas_visible[:16]:
            opciones = [(math.hypot(x - (t[0] + t[2] * (tick - t[5])),
                                    y - (t[1] + t[3] * (tick - t[5]))), i)
                        for i, t in enumerate(anteriores) if i not in usadas]
            distancia, idx = min(opciones, default=(999, -1))
            vx = vy = 0.0
            if distancia <= 6.5:
                usadas.add(idx)
                t = anteriores[idx]
                dt = max(1, tick - t[5])
                vx, vy = clamp((x - t[0]) / dt, -1.5, 1.5), clamp((y - t[1]) / dt, -1.5, 1.5)
            nuevas.append((x, y, vx, vy, radio, tick))
        mem.historial_tormentas = ([t for t in mem.historial_tormentas
                                    if tick - t[5] <= TTL_TORMENTA] + nuevas)[-64:]
        nuevas += [t for i, t in enumerate(anteriores) if i not in usadas]
        mem.observaciones_tormentas = nuevas[:16]
        self._proyectar_tormentas(mem, tick)

    def _proyectar_tormentas(self, mem, tick):
        nuevas = [TrazaTormenta(
            fx=clamp(x + vx * min(6, tick - obs), 0, self.grid_size[0] - 1),
            fy=clamp(y + vy * min(6, tick - obs), 0, self.grid_size[1] - 1),
            vx=vx, vy=vy, radio=r, tick_obs=obs)
            for x, y, vx, vy, r, obs in mem.observaciones_tormentas if tick - obs <= TTL_TORMENTA]

        firma = lambda trazas: tuple((t.fx, t.fy, t.radio, t.tick_obs) for t in trazas)
        if firma(nuevas) != firma(mem.tormentas):
            mem.rutas_energia.clear()
        mem.tormentas = nuevas
        mem._tick_proyeccion_tormentas = tick

    def _recibir_tormentas_frescas(self, mem, trazas, tick):
        if not isinstance(trazas, list):
            return
        if not trazas and getattr(mem, "_tick_proyeccion_tormentas", None) == tick:
            return
        for t in trazas[:3]:
            if (not isinstance(t, (list, tuple)) or len(t) != 6
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in t)
                    or type(t[5]) is not int or not 0 <= tick - t[5] <= TTL_TORMENTA
                    or abs(t[2]) > 1.5 or abs(t[3]) > 1.5 or not 0 < t[4] <= 20):
                continue
            similares = [a for a in mem.observaciones_tormentas
                         if math.hypot(t[0] - (a[0] + a[2] * (t[5] - a[5])),
                                       t[1] - (a[1] + a[3] * (t[5] - a[5]))) <= 6.5]
            if any(a[5] >= t[5] for a in similares):
                continue
            mem.observaciones_tormentas = [a for a in mem.observaciones_tormentas if a not in similares]
            mem.observaciones_tormentas.append(tuple(t))
            mem.observaciones_tormentas = mem.observaciones_tormentas[-16:]
        self._proyectar_tormentas(mem, tick)


class _ReservasMixin:
    """Reservas privadas, versionadas y comunicadas; sin registro global oculto."""

    def _token_reserva(self, reserva):
        return (reserva["gestor"], reserva["conversacion"], reserva["titular"])

    def _orden_reserva(self, reserva):
        return (0 if reserva["clase"] == "contrato" else 1,
                *self._token_reserva(reserva))

    def _datos_reserva(self, datos, tick, liberacion=False):
        """Rechaza claves invalidas, relojes falsos y concesiones desmedidas."""
        try:
            r = dict(datos)
            for campo in ("gestor", "titular"):
                if not isinstance(r[campo], str) or not r[campo].startswith(self.letra + "_"):
                    return None
            if not isinstance(r["conversacion"], str) or not r["conversacion"]:
                return None
            if r["clase"] not in ("contrato", "local"):
                return None
            inicio, hasta = r["version"], r["hasta"]
            if (type(inicio) is not int or type(hasta) is not int
                    or not inicio <= hasta <= inicio + (120 if r["clase"] == "contrato" else 12)
                    or inicio > tick
                    or (not liberacion and hasta < tick)):
                return None
            if not isinstance(r["claves"], (list, tuple)) or not 1 <= len(r["claves"]) <= 4:
                return None
            claves = []
            for tipo, objetivo in r["claves"]:
                if tipo == "hielo":
                    if (not isinstance(objetivo, (list, tuple)) or len(objetivo) != 2
                            or any(type(v) is not int for v in objetivo)
                            or not all(0 <= objetivo[i] < self.grid_size[i] for i in (0, 1))):
                        return None
                    objetivo = tuple(objetivo)
                elif tipo not in ("restos", "rescate") or not isinstance(objetivo, str):
                    return None
                claves.append((tipo, objetivo))
            if len(set(claves)) != len(claves):
                return None
            r["claves"] = tuple(claves)
            return r
        except (KeyError, TypeError, ValueError):
            return None

    def _crear_reserva(self, mem, claves, titular, conversacion, clase="contrato"):
        return {"gestor": mem.uid, "titular": titular, "conversacion": conversacion,
                "clase": clase, "version": mem.tick_reservas,
                "hasta": mem.tick_reservas + (120 if clase == "contrato" else 12),
                "claves": tuple(claves)}

    def _instalar_reserva(self, mem, reserva):
        token = self._token_reserva(reserva)
        for clave in reserva["claves"]:
            cierre = mem.reservas_cerradas.get((clave, token))
            if cierre and cierre[0] >= reserva["version"]:
                return False
            actual = mem.reservas_tareas.get(clave)
            if actual and self._token_reserva(actual) != token:
                if self._orden_reserva(actual) < self._orden_reserva(reserva):
                    return False
            elif actual and actual["version"] > reserva["version"]:
                return False
        mem.ocupados_reserva = None
        for clave in reserva["claves"]:
            mem.reservas_tareas[clave] = dict(reserva)
            if hasattr(mem, "reservas_ajenas"):
                if reserva["titular"] != mem.uid:
                    mem.reservas_ajenas[clave] = reserva["hasta"]
                else:
                    mem.reservas_ajenas.pop(clave, None)
        return True

    def _enviar_reserva(self, api, mem, reserva, liberar=False, destinos=()):
        """A lo sumo dos destinatarios conocidos; costo registrado por API normal."""
        candidatos = list(dict.fromkeys(destinos)) if destinos else list(mem.contactos_reserva)
        candidatos = [uid for uid in candidatos if uid != mem.uid][:2]
        enviar = getattr(self, "_enviar_acl", None) or self._enviar_acl_directo
        contenido = {"evento": "liberar" if liberar else "reservar",
                     "evento_tick": mem.tick_reservas, "reserva": reserva}
        if any(tipo == "rescate" for tipo, _ in reserva["claves"]):
            contenido["tipo_tarea"] = "rescate"
        for uid in candidatos:
            if getattr(mem, "saldo_auxilio", 100) <= 1.5:
                break
            enviar(api, mem, uid, "INFORM", "task-reservations",
                   reserva["conversacion"], contenido)

    def _liberar_reserva(self, api, mem, reserva, destinos=()):
        mem.ocupados_reserva = None
        token = self._token_reserva(reserva)
        for clave in reserva["claves"]:
            actual = mem.reservas_tareas.get(clave)
            mem.reservas_cerradas[(clave, token)] = (mem.tick_reservas, mem.tick_reservas + 240)
            if actual and self._token_reserva(actual) == token:
                del mem.reservas_tareas[clave]
                if hasattr(mem, "reservas_ajenas"):
                    mem.reservas_ajenas.pop(clave, None)
        self._enviar_reserva(api, mem, reserva, True, destinos)

    def _recibir_reserva(self, unidad, api, mem, emisor, contenido):
        if not isinstance(contenido, dict):
            return
        evento, instante = contenido.get("evento"), contenido.get("evento_tick")
        if (evento not in ("reservar", "liberar") or type(instante) is not int
                or not instante <= mem.tick_reservas <= instante + 12):
            return
        reserva = self._datos_reserva(contenido.get("reserva"), mem.tick_reservas,
                                      evento == "liberar")
        if not reserva or not isinstance(emisor, str) or not emisor.startswith(self.letra + "_"):
            return
        if evento == "liberar" and emisor not in (reserva["gestor"], reserva["titular"]):
            return
        token = self._token_reserva(reserva)
        if evento == "liberar":
            mem.ocupados_reserva = None
            for clave in reserva["claves"]:
                actual = mem.reservas_tareas.get(clave)
                mem.reservas_cerradas[(clave, token)] = (instante, mem.tick_reservas + 240)
                if (actual and self._token_reserva(actual) == token
                        and actual["version"] <= instante):
                    del mem.reservas_tareas[clave]
                    if hasattr(mem, "reservas_ajenas"):
                        mem.reservas_ajenas.pop(clave, None)
            return
        # El titular confirma recepcion/adopcion; un ACCEPT enviado aun no es prueba.
        adjudicacion = getattr(mem, "adjudicaciones_contrato", {}).get(reserva["conversacion"])
        if reserva["gestor"] == mem.uid and reserva["titular"] != mem.uid:
            if (not adjudicacion or adjudicacion.get("reserva") != reserva
                    or (not adjudicacion.get("confirmada")
                        and mem.tick_reservas > adjudicacion["acuse_hasta"])):
                return
        if (adjudicacion and emisor == adjudicacion["postor"]
                and adjudicacion.get("reserva") == reserva):
            adjudicacion["confirmada"] = True
            adjudicacion["hasta"] = reserva["hasta"]
        anteriores = [mem.reservas_tareas[k] for k in reserva["claves"]
                      if k in mem.reservas_tareas
                      and self._token_reserva(mem.reservas_tareas[k]) != token]
        if self._instalar_reserva(mem, reserva):
            desplazadas = {self._token_reserva(r): r for r in anteriores}
            for otra in list(desplazadas.values())[:1]:
                self._avisar_conflicto(api, mem, reserva, otra)
        elif anteriores:
            ganadora = min(anteriores, key=self._orden_reserva)
            self._avisar_conflicto(api, mem, ganadora, reserva)

    def _avisar_conflicto(self, api, mem, ganadora, perdedora):
        par = (self._token_reserva(ganadora), self._token_reserva(perdedora))
        if mem.tick_reservas - mem.avisos_reserva.get(par, -999) < 8:
            return
        mem.avisos_reserva[par] = mem.tick_reservas
        # Un aliado puede reenviar conocimiento pagado, sin renovar su version/TTL.
        self._enviar_reserva(api, mem, ganadora, destinos=(perdedora["titular"],
                                                         perdedora["gestor"]))

    def _resumir_vecinos(self, unidad, percepcion, mem, actualizar_agendas=False, normalizar=True):
        """One local pass: viable contenders and the two actual fan-out contacts."""
        primero = segundo = None
        competidores = []
        ux, uy = unidad.pos
        tablero = self._tablero_energia()
        for aliado in percepcion.aliados_visible:
            uid, tipo = aliado["id"], aliado["tipo"]
            ax, ay = aliado["pos"]
            pos = tablero[ax][ay]
            if tipo == "rover" and aliado["estado"] == "activo" and aliado["bateria"] > UMBRAL_BATERIA_BAJA:
                competidores.append((uid, pos))
            if uid == unidad.id:
                continue
            if actualizar_agendas and tipo in ("rover", "dron_recarga"):
                agenda = mem.contactos_rovers if tipo == "rover" else mem.contactos_recargadores
                agenda[uid] = (pos, float(aliado["bateria"]) if normalizar else aliado["bateria"],
                               str(aliado["estado"]) if normalizar else aliado["estado"], percepcion.tick)
            if segundo is not None and segundo[0] == 0 and pos != unidad.pos:
                continue
            dx, dy = abs(pos[0] - ux), abs(pos[1] - uy)
            orden = (dx if dx > dy else dy, uid)
            if primero is None or orden < primero:
                segundo, primero = primero, orden
            elif segundo is None or orden < segundo:
                segundo = orden
        mem.competidores_reserva = competidores
        mem.contactos_reserva = [v[1] for v in (primero, segundo) if v is not None]
        # Consumed by the next preparation stage; no cross-tick perception reuse.
        mem._vecinos_para_reservas = (percepcion, unidad.pos) if actualizar_agendas else None

    def _preparar_reservas(self, unidad, percepcion, api, mem):
        tick = percepcion.tick
        mem.tick_reservas = tick
        mem.intencion_tarea = None
        mem.ocupados_reserva = None
        preparada = getattr(mem, "_vecinos_para_reservas", None)
        if not preparada or preparada[0] is not percepcion or preparada[1] != unidad.pos:
            self._resumir_vecinos(unidad, percepcion, mem)
        mem._vecinos_para_reservas = None
        mem.reservas_tareas = {k: r for k, r in mem.reservas_tareas.items() if r["hasta"] >= tick}
        mem.reservas_cerradas = {k: r for k, r in mem.reservas_cerradas.items() if r[1] >= tick}
        mem.avisos_reserva = {k: t for k, t in mem.avisos_reserva.items() if tick - t <= 16}
        for msg in percepcion.mensajes:
            datos = msg.get("datos", {})
            if datos.get("ontology") == "task-reservations":
                self._recibir_reserva(unidad, api, mem, msg.get("emisor_id"),
                                      datos.get("content"))
        for conv, adjudicacion in list(getattr(mem, "adjudicaciones_contrato", {}).items()):
            if not adjudicacion.get("confirmada") and tick > adjudicacion.get("acuse_hasta", tick):
                reserva = adjudicacion.get("reserva")
                if reserva:
                    self._liberar_reserva(api, mem, reserva,
                                         destinos=(adjudicacion["postor"],))
                del mem.adjudicaciones_contrato[conv]

    def _puede_reservar(self, unidad, percepcion, mem, clave, pos):
        reserva = mem.reservas_tareas.get(clave)
        if reserva:
            return reserva["titular"] == unidad.id
        if unidad.tipo != "rover":
            return True
        propio = (distancia_chebyshev(unidad.pos, pos), unidad.id)
        if mem.ocupados_reserva is None:
            mem.ocupados_reserva = {r["titular"] for r in mem.reservas_tareas.values()}
        for uid, posicion in mem.competidores_reserva:
            if uid not in mem.ocupados_reserva and (distancia_chebyshev(posicion, pos), uid) < propio:
                return False  # One better contender suffices; no winner list is needed.
        return True

    def _contrato_reservado(self, mem):
        contrato = getattr(mem, "contrato_actual", None)
        if not contrato:
            return True
        reserva = contrato.get("reserva")
        return reserva is not None and all(
            clave in mem.reservas_tareas
            and self._token_reserva(mem.reservas_tareas[clave]) == self._token_reserva(reserva)
            for clave in reserva["claves"]
        )

    def _reservar_accion(self, unidad, percepcion, api, mem, accion):
        """Revalidacion final: cubre extraccion/consumo que saltan la seleccion."""
        intencion = mem.intencion_tarea
        contrato = getattr(mem, "contrato_actual", None)
        if contrato:
            return accion  # Revalidado antes por _accion_contrato.
        if accion[0] == "extraer":
            intencion = (("hielo", unidad.pos), unidad.pos)
        elif accion[0] == "consumir_restos":
            resto = mem.restos.get(accion[1])
            if resto:
                intencion = (("restos", accion[1]), resto.pos)
        elif unidad.estado == "consumiendo" and mem.reserva_local:
            return accion  # El motor mantiene el proceso hasta terminar.
        if not intencion:
            if mem.reserva_local:
                self._liberar_reserva(api, mem, mem.reserva_local)
                mem.reserva_local = None
            return accion
        clave, pos = intencion
        if not self._puede_reservar(unidad, percepcion, mem, clave, pos):
            mem.conflictos_reserva += 1
            if mem.reserva_local:
                self._liberar_reserva(api, mem, mem.reserva_local)
                mem.reserva_local = None
            mem.objetivo_hielo = None
            mem.objetivo_restos = None
            return ("esperar",)
        anterior = mem.reserva_local
        if anterior and clave not in anterior["claves"]:
            self._liberar_reserva(api, mem, anterior)
            anterior = None
        if not anterior or mem.tick_reservas - anterior["version"] >= 8:
            conversacion = (anterior["conversacion"] if anterior
                            else f"local_{unidad.id}_{percepcion.tick}")
            reserva = self._crear_reserva(mem, (clave,), unidad.id, conversacion, "local")
            if not self._instalar_reserva(mem, reserva):
                return ("esperar",)
            mem.reserva_local = reserva
            self._enviar_reserva(api, mem, reserva)
            if mem.saldo_auxilio <= UMBRAL_BATERIA_BAJA and unidad.tipo == "rover":
                return ("solicitar_recarga",)
        return accion

    def _subasta_reservable(self, mem, claves):
        claves = set(claves)
        if any(k in mem.reservas_tareas for k in claves):
            return False
        for sub in mem.subastas_activas.values():
            datos = {self._campo_contrato: sub.tipo, **sub.datos}
            tarea = self._tarea_contrato(datos)
            if not sub.cerrada and tarea and claves.intersection(self._claves_tarea(tarea)):
                return False
        return not any(claves.intersection(self._claves_tarea(a["tarea"]))
                       for a in mem.adjudicaciones_contrato.values())

    def _adjudicar_reservado(self, unidad, percepcion, api, mem):
        stats = self.stats_cnp
        for conv, sub in list(mem.subastas_activas.items()):
            if (not sub.cerrada and percepcion.tick < sub.tick_cierre
                    and len(sub.propuestas) < len(sub.candidatos_enviados)):
                continue
            datos = {self._campo_contrato: sub.tipo, **sub.datos}
            tarea = self._tarea_contrato(datos)
            claves = self._claves_tarea(tarea) if tarea else []
            disponibles = not any(k in mem.reservas_tareas for k in claves)
            disponibles = disponibles and not any(
                set(claves).intersection(self._claves_tarea(a["tarea"]))
                for a in mem.adjudicaciones_contrato.values()
            )
            propuestas = sorted(sub.propuestas, key=lambda p: (
                p.get("cost", -p.get("bid", 0)), -p["bateria"], p["postor"],
            ))
            ganador = None
            if tarea and disponibles:
                for propuesta in propuestas:
                    uid = propuesta["postor"]
                    if self._enviar_acl(api, mem, uid, "ACCEPT_PROPOSAL",
                                        self._ontologia_contrato, conv, datos):
                        ganador = uid
                        stats["accept_enviados"] += 1
                        break
            reserva = mem.adjudicaciones_contrato.get(conv, {}).get("reserva")
            for propuesta in propuestas:
                if propuesta["postor"] == ganador:
                    continue
                rechazo = dict(datos)
                if reserva:
                    rechazo["_reserva"] = reserva
                if self._enviar_acl(api, mem, propuesta["postor"], "REJECT_PROPOSAL",
                                    self._ontologia_contrato, conv, rechazo):
                    stats["reject_enviados"] += 1
            del mem.subastas_activas[conv]


class _RescatesMixin:
    """Auxilio privado y acotado; toda transferencia usa la API con costo."""

    _cooldown_auxilio = 24
    _espera_agree = 16
    _plazo_auxilio = 120
    _max_envios_auxilio = 6

    def _es_mensaje_auxilio(self, ontologia, contenido):
        return (ontologia == self._ontologia_auxilio
                or contenido.get("tipo_tarea") == "rescate"
                or contenido.get("tipo_sub") == "rescate")

    def _permite_envio_auxilio(self, mem, ontologia, contenido):
        if not self._puede_comunicar_rol(mem, ontologia, contenido):
            return False
        if not self._es_mensaje_auxilio(ontologia, contenido):
            return True
        if mem.saldo_auxilio <= 1.5:
            return False
        return not (mem.tipo == "rover" and mem.auxilio
                    and mem.auxilio["envios"] >= self._max_envios_auxilio)

    def _contar_envio_auxilio(self, mem, ontologia, contenido):
        # Toda emision directa reduce el saldo local antes de otro mensaje de auxilio.
        mem.saldo_auxilio = max(0.0, mem.saldo_auxilio - 0.5)
        if (mem.tipo == "rover" and mem.auxilio
                and self._es_mensaje_auxilio(ontologia, contenido)):
            mem.auxilio["envios"] += 1

    def _enviar_auxilio(self, api, mem, destino, performativa, conv_id, contenido):
        enviar = getattr(self, "_enviar_acl", None) or self._enviar_acl_directo
        return enviar(api, mem, destino, performativa, self._ontologia_auxilio,
                      conv_id, contenido)

    def _sincronizar_espera_auxilio(self, mem):
        espera = mem.auxilio.get("estado") == "esperando_agree"
        if hasattr(mem, "esperando_agree_rescate"):
            mem.esperando_agree_rescate = espera
        else:
            mem.esperando_agree = espera
        if hasattr(mem, "rescate_confirmado_por"):
            mem.rescate_confirmado_por = (
                mem.auxilio.get("rescatador")
                if mem.auxilio.get("estado") == "confirmado" else None
            )

    def _reintentar_auxilio(self, mem, tick, motivo):
        auxilio = mem.auxilio
        if not auxilio:
            return
        if motivo in ("failure", "failure_cnp") and auxilio.get("rescatador"):
            auxilio["rechazados"][auxilio["rescatador"]] = tick + 48
        auxilio["estado"] = "pendiente"
        auxilio["motivo"] = motivo
        auxilio["reintentar_desde"] = max(
            tick, auxilio["ultimo_intento"] + self._cooldown_auxilio,
        )
        self._sincronizar_espera_auxilio(mem)

    def _preparar_auxilio(self, unidad, percepcion, api, mem):
        tick = percepcion.tick
        mem.tick_auxilio = tick
        mem.saldo_auxilio = unidad.bateria
        mem.rescates_cerrados = {
            k: v for k, v in mem.rescates_cerrados.items() if tick - v <= 240
        }
        if unidad.tipo == "rover":
            if unidad.bateria > UMBRAL_BATERIA_BAJA and unidad.estado != "esperando_recarga":
                mem.auxilio.clear()
            auxilio = mem.auxilio
            if auxilio:
                auxilio["rechazados"] = {
                    uid: fin for uid, fin in auxilio["rechazados"].items() if fin >= tick
                }
            if auxilio and auxilio["estado"] in ("esperando_agree", "confirmado"):
                muerto_visible = any(
                    r["id"].startswith("restos_" + str(auxilio.get("rescatador")) + "_")
                    for r in percepcion.restos_visible
                )
                if tick > auxilio["hasta"] or muerto_visible:
                    self._reintentar_auxilio(mem, tick, "sin_respuesta")
            self._sincronizar_espera_auxilio(mem)
        elif unidad.tipo == "dron_recarga" and mem.rescate_actual:
            mision = mem.rescate_actual
            if mision.get("ultima_accion") == "recargar_aliado" and unidad.carga_recarga == 0:
                self._terminar_mision_auxilio(unidad, api, mem, "completado")
            elif (unidad.bateria <= UMBRAL_BATERIA_BAJA or percepcion.fase_final
                  or tick > mision.get("hasta", tick + 1)):
                self._terminar_mision_auxilio(unidad, api, mem, "seguridad_o_plazo")

    def _solicitar_auxilio(self, unidad, percepcion, api, mem):
        tick = percepcion.tick
        if not mem.auxilio:
            mem.auxilio = {
                "incidente": f"aux_{unidad.id}_{tick}", "estado": "pendiente",
                "envios": 0, "intento": 0, "ultimo_intento": -999,
                "reintentar_desde": tick, "rescatador": None, "rechazados": {},
            }
        auxilio = mem.auxilio
        if (auxilio["estado"] in ("esperando_agree", "confirmado")
                or tick < auxilio["reintentar_desde"]):
            return
        if auxilio["envios"] >= self._max_envios_auxilio or mem.saldo_auxilio <= 1.5:
            auxilio["estado"] = "sin_presupuesto"
            self._sincronizar_espera_auxilio(mem)
            return
        auxilio["intento"] += 1
        auxilio["ultimo_intento"] = tick
        mem.ultimo_ping_recarga = tick
        conv_id = f"{auxilio['incidente']}_{auxilio['intento']}"
        contenido = {
            "incidente": auxilio["incidente"], "rover_id": unidad.id,
            "pos": unidad.pos, "carga_rover": unidad.carga,
            "solicitado_tick": tick, "vence_rescate": tick + self._plazo_auxilio,
        }
        auxilio["conversation_id"] = conv_id
        auxilio["rescatador"] = None
        enviado = False
        # Reservar presupuesto para las dos CFP y ACCEPT/REJECT de la subasta.
        if (self._max_envios_auxilio - auxilio["envios"] >= 4
                and not auxilio["rechazados"]):
            conv_subasta = self._subastar_auxilio(unidad, percepcion, api, mem, contenido)
            if conv_subasta:
                auxilio["conversation_id"] = conv_subasta
                enviado = True
        if not enviado and auxilio["rechazados"]:
            # Una negativa explicita permite elegir otro contacto local conocido.
            conocidos = {
                uid: (info[0], info[1])
                for uid, info in getattr(mem, "contactos_recargadores", {}).items()
            }
            conocidos.update({
                a["id"]: (tuple(a["pos"]), a["bateria"])
                for a in percepcion.aliados_visible if a["tipo"] == "dron_recarga"
            })
            elegibles = [
                uid for uid, (pos, bateria) in conocidos.items()
                if uid not in auxilio["rechazados"] and bateria > UMBRAL_BATERIA_BAJA
            ]
            if elegibles:
                destino = min(elegibles, key=lambda uid: (
                    distancia_chebyshev(unidad.pos, conocidos[uid][0]), uid,
                ))
                enviado = self._enviar_auxilio(api, mem, destino, "REQUEST", conv_id, contenido)
                if enviado:
                    auxilio["rescatador"] = destino
        elif not enviado:
            datos = {
                "performative": "REQUEST", "sender": unidad.id,
                "conversation_id": conv_id, "ontology": self._ontologia_auxilio,
                "content": contenido,
            }
            # El helper devuelve un ID o None; no activar espera al fallar.
            destino = api.enviar_a_recargador_cercano("solicitud_recarga", datos)
            if destino:
                auxilio["rescatador"] = destino
                self._contar_envio_auxilio(mem, self._ontologia_auxilio, contenido)
                if hasattr(self, "_registrar_envio"):
                    self._registrar_envio("REQUEST", self._ontologia_auxilio)
                elif hasattr(self, "stats_comms"):
                    stats = self.stats_comms
                    stats["enviados"] += 1
                    for tabla, clave in (("por_performativa", "REQUEST"),
                                         ("por_ontologia", self._ontologia_auxilio)):
                        stats[tabla][clave] = stats[tabla].get(clave, 0) + 1
                else:
                    self.mensajes_enviados += 1
                enviado = True
        if enviado:
            auxilio["estado"] = "esperando_agree"
            auxilio["hasta"] = tick + self._espera_agree
        else:
            auxilio["estado"] = "pendiente"
            auxilio["reintentar_desde"] = tick + self._cooldown_auxilio
        self._sincronizar_espera_auxilio(mem)

    def _rescate_viable(self, unidad, percepcion, mem, pos):
        if (unidad.tipo != "dron_recarga" or unidad.carga_recarga <= 0
                or unidad.bateria <= UMBRAL_BATERIA_BAJA or percepcion.fase_final):
            return False
        ida = distancia_chebyshev(unidad.pos, pos)
        vuelta = max(0, distancia_chebyshev(pos, percepcion.base_pos) - 2)
        riesgo = self._riesgo_tormenta_segmento(unidad.pos, pos, mem, percepcion.tick)
        return unidad.bateria > ida + vuelta + 6.0 * riesgo + UMBRAL_BATERIA_BAJA + 2

    def _contenido_mision_auxilio(self, mision):
        return {"incidente": mision["incidente"], "rover_id": mision["rover_id"],
                "vence_rescate": mision["hasta"]}

    def _terminar_mision_auxilio(self, unidad, api, mem, motivo):
        mision = dict(mem.rescate_actual) if mem.rescate_actual else None
        if not mision:
            return
        mem.rescates_cerrados[(mision["rover_id"], mision["conversation_id"])] = mem.tick_auxilio
        mem.rescate_actual = None
        contrato = getattr(mem, "contrato_actual", None)
        # El contrato CNP ya enviara su resultado al administrador correlacionado.
        contratado = contrato and contrato["tarea"]["tipo"] == "rescate"
        if not contratado and mision.get("reserva"):
            self._liberar_reserva(api, mem, mision["reserva"],
                                 destinos=(mision["rover_id"], *mem.contactos_reserva))
        if motivo != "completado" and not contratado and unidad.bateria > 1.5:
            self._enviar_auxilio(
                api, mem, mision["rover_id"], "FAILURE", mision["conversation_id"],
                {**self._contenido_mision_auxilio(mision), "motivo": motivo},
            )

    def _aceptar_mision_auxilio(self, unidad, percepcion, api, mem, conv_id, contenido):
        rover, pos = contenido["rover_id"], tuple(contenido["pos"])
        hasta = contenido.get("vence_rescate", percepcion.tick + self._plazo_auxilio)
        incidente = contenido.get("incidente", conv_id)
        mision = dict(mem.rescate_actual) if mem.rescate_actual else None
        if not self._rescate_viable(unidad, percepcion, mem, pos):
            return False
        ocupada = mem.reservas_tareas.get(("rescate", rover))
        if ocupada and ocupada["titular"] != unidad.id:
            return False
        if mision and (mision["rover_id"] != rover or mision["incidente"] != incidente):
            return False
        if mision and contenido.get("solicitado_tick", 0) < mision["solicitado_tick"]:
            return True  # Incidente valido, intento antiguo: no reescribir la mision.
        if not mision:
            mision = {"rover_id": rover, "pos": pos, "incidente": incidente,
                      "hasta": hasta, "agree_tick": -999, "ultima_accion": None}
        if (mision.get("conversation_id") == conv_id
                and percepcion.tick - mision["agree_tick"] < 8):
            return True
        mision["conversation_id"] = conv_id
        mision["solicitado_tick"] = contenido.get("solicitado_tick", percepcion.tick)
        mision["pos"] = pos
        mision["hasta"] = min(mision["hasta"], hasta)
        enviado = self._enviar_auxilio(
            api, mem, rover, "AGREE", conv_id,
            {**self._contenido_mision_auxilio(mision), "rescatista": unidad.id},
        )
        if not enviado:
            return False
        mision["agree_tick"] = percepcion.tick
        contrato = getattr(mem, "contrato_actual", None)
        if not mision.get("reserva"):
            reserva = contrato.get("reserva") if contrato else None
            if not reserva:
                reserva = self._crear_reserva(mem, (("rescate", rover),), unidad.id,
                                              "request_" + incidente)
                reserva["hasta"] = min(reserva["hasta"], mision["hasta"])
                if not self._instalar_reserva(mem, reserva):
                    return False
                self._enviar_reserva(api, mem, reserva,
                                     destinos=(rover, *mem.contactos_reserva))
            mision["reserva"] = reserva
        mem.rescate_actual = mision
        mem.ticks_en_rescate = 0
        return True

    def _recibir_auxilio(self, unidad, percepcion, api, mem, emisor, performativa,
                         conv_id, contenido):
        if (not isinstance(contenido, dict) or not isinstance(conv_id, str) or not conv_id
                or not isinstance(emisor, str) or not emisor.startswith(self.letra + "_")):
            return
        if performativa == "REQUEST" and unidad.tipo == "dron_recarga":
            inicio, fin = contenido.get("solicitado_tick"), contenido.get("vence_rescate")
            pos = contenido.get("pos")
            incidente = contenido.get("incidente")
            if (contenido.get("rover_id") != emisor or not emisor.startswith(self.letra + "_rover_")
                    or not isinstance(incidente, str) or not incidente
                    or type(inicio) is not int or type(fin) is not int
                    or not inicio <= percepcion.tick <= fin <= inicio + self._plazo_auxilio
                    or not isinstance(pos, (list, tuple)) or len(pos) != 2
                    or any(type(pos[i]) is not int or not 0 <= pos[i] < self.grid_size[i]
                           for i in (0, 1))
                    or (emisor, conv_id) in mem.rescates_cerrados):
                return
            if not self._aceptar_mision_auxilio(
                    unidad, percepcion, api, mem, conv_id, contenido):
                clave = (emisor, conv_id)
                if clave not in mem.rescates_cerrados and unidad.bateria > 1.5:
                    self._enviar_auxilio(
                        api, mem, emisor, "FAILURE", conv_id,
                        {"incidente": incidente, "rover_id": emisor,
                         "motivo": "ocupado_o_inviable"},
                    )
                    mem.rescates_cerrados[clave] = percepcion.tick
        elif unidad.tipo == "rover" and performativa in ("AGREE", "FAILURE"):
            auxilio = mem.auxilio
            if (not auxilio or conv_id != auxilio.get("conversation_id")
                    or contenido.get("incidente") != auxilio["incidente"]
                    or contenido.get("rover_id") != unidad.id
                    or emisor != auxilio.get("rescatador")
                    or auxilio["estado"] not in ("esperando_agree", "confirmado")):
                return
            if performativa == "FAILURE":
                self._reintentar_auxilio(mem, percepcion.tick, "failure")
            elif auxilio["estado"] == "esperando_agree":
                hasta = contenido.get("vence_rescate")
                if type(hasta) is not int or not percepcion.tick <= hasta <= percepcion.tick + 120:
                    return
                auxilio["estado"] = "confirmado"
                auxilio["hasta"] = hasta
                self._sincronizar_espera_auxilio(mem)

    def _accion_dron_auxilio(self, unidad, percepcion, api, mem):
        mision = mem.rescate_actual
        if not mision:
            return None
        reserva = mision.get("reserva")
        if reserva and any(
                k not in mem.reservas_tareas
                or self._token_reserva(mem.reservas_tareas[k]) != self._token_reserva(reserva)
                for k in reserva["claves"]):
            self._terminar_mision_auxilio(unidad, api, mem, "reserva_perdida")
            return None
        pos = mision["pos"]
        aliado = next((a for a in percepcion.aliados_visible
                       if a["id"] == mision["rover_id"]), None)
        if aliado:
            if aliado["bateria"] > UMBRAL_BATERIA_BAJA and aliado["estado"] != "esperando_recarga":
                self._terminar_mision_auxilio(unidad, api, mem, "completado")
                return None
            pos = tuple(aliado["pos"])
            mision["pos"] = pos
        elif distancia_chebyshev(unidad.pos, pos) <= 5:
            self._terminar_mision_auxilio(unidad, api, mem, "objetivo_ausente")
            return None
        if not self._rescate_viable(unidad, percepcion, mem, pos):
            self._terminar_mision_auxilio(unidad, api, mem, "energia_insuficiente")
            return None
        if distancia_chebyshev(unidad.pos, pos) <= 1:
            mision["ultima_accion"] = "recargar_aliado"
            return ("recargar_aliado", mision["rover_id"])
        mision["ultima_accion"] = "mover"
        return ("mover", *self._paso_seguro(unidad.pos, self._adyacente_energia(unidad.pos, pos), mem, percepcion.tick))


class _ContratosMixin:
    """Ciclo CNP privado por unidad, autocontenido para la entrega individual."""

    def _contenido_contrato(self, mem, destino, performativa, ontologia, datos):
        datos = self._contenido_fresco(mem, datos)
        if ontologia != self._ontologia_contrato:
            return datos
        datos = dict(datos)
        datos["destinatario"] = destino
        datos["emitido_tick"] = mem.tick_contrato
        datos["vence_tick"] = mem.tick_contrato + (
            120 if performativa == "ACCEPT_PROPOSAL" else 12
        )
        if performativa == "ACCEPT_PROPOSAL":
            tarea = self._tarea_contrato(datos)
            if tarea:
                datos["_reserva"] = self._crear_reserva(
                    mem, self._claves_tarea(tarea), destino, datos.get("_conv_reserva", "")
                )
        return datos

    def _tarea_contrato(self, content):
        """Normaliza solo datos de tarea; ignora metadatos ACL y gobernanza."""
        try:
            tipo = self._tipos_contrato[content[self._campo_contrato]]

            def posicion(value):
                if (not isinstance(value, (list, tuple)) or len(value) != 2
                        or any(type(v) is not int for v in value)):
                    raise ValueError("Coordenada invalida")
                if not all(0 <= value[i] < self.grid_size[i] for i in (0, 1)):
                    raise ValueError("Fuera del mapa")
                return tuple(value)

            if tipo == "hielo":
                lote = content.get("lote") if self._campo_contrato == "tipo_sub" else None
                lote = lote if lote is not None else [content]
                if not isinstance(lote, list) or not 1 <= len(lote) <= 4:
                    return None
                objetivos = []
                for item in lote:
                    cantidad = item["cantidad"]
                    if type(cantidad) is not int or not 1 <= cantidad <= 5:
                        return None
                    objetivos.append((posicion(item["pos"]), cantidad))
                if len({p for p, _ in objetivos}) != len(objetivos):
                    return None
                return {"tipo": tipo, "objetivos": tuple(objetivos)}
            pos = posicion(content["pos"])
            if tipo == "restos":
                rid, combustible = content["id"], content["combustible"]
                if not isinstance(rid, str) or not rid or combustible not in (10, 20):
                    return None
                return {"tipo": tipo, "pos": pos, "id": rid,
                        "combustible": combustible}
            rover = content["rover_id"]
            if not isinstance(rover, str) or not rover.startswith(self.letra + "_rover_"):
                return None
            return {"tipo": tipo, "pos": pos, "rover_id": rover}
        except (KeyError, TypeError, ValueError):
            return None

    def _sobre_contrato_valido(self, unidad, percepcion, emisor, conv_id, content):
        if (not isinstance(content, dict) or not isinstance(conv_id, str) or not conv_id
                or not isinstance(emisor, str) or emisor == unidad.id
                or not emisor.startswith(self.letra + "_")
                or content.get("destinatario") != unidad.id):
            return False
        inicio, fin = content.get("emitido_tick"), content.get("vence_tick")
        return (type(inicio) is int and type(fin) is int
                and inicio <= percepcion.tick <= fin <= inicio + 120)

    def _preparar_contratos(self, unidad, percepcion, api, mem):
        tick = percepcion.tick
        mem.tick_contrato = tick
        for clave, propuesta in list(mem.propuestas_contrato.items()):
            if propuesta["hasta"] < tick:
                mem.contratos_cerrados[clave] = {"estado": "expirado", "tick": tick}
                del mem.propuestas_contrato[clave]
        mem.contratos_cerrados = {
            k: v for k, v in mem.contratos_cerrados.items() if tick - v["tick"] <= 240
        }
        mem.adjudicaciones_contrato = {
            k: v for k, v in mem.adjudicaciones_contrato.items() if v["hasta"] >= tick
        }
        contrato = mem.contrato_actual
        if contrato and contrato["ultima_accion"]:
            tipo = contrato["tarea"]["tipo"]
            incremento = max(0, unidad.carga - contrato["carga_anterior"])
            terminado = (
                tipo == "hielo" and contrato["recogido"] + incremento >= contrato["cuota"]
                or tipo == "rescate" and contrato["ultima_accion"][0] == "recargar_aliado"
                    and unidad.carga_recarga == 0
                or tipo == "restos" and contrato["ultima_accion"][0] == "consumir_restos"
                    and unidad.estado != "consumiendo" and self._consumo_confirmado_energia(unidad, percepcion, contrato))
            if terminado:
                if tipo == "hielo":
                    contrato["recogido"] += incremento
                self._cerrar_contrato(unidad, api, mem, "completado", "efecto_confirmado")
        if mem.contrato_actual:
            if percepcion.fase_final or unidad.bateria <= UMBRAL_BATERIA_BAJA:
                self._cerrar_contrato(unidad, api, mem, "fallido", "seguridad")
            elif tick > mem.contrato_actual["hasta"]:
                self._cerrar_contrato(unidad, api, mem, "expirado", "plazo")

    def _registrar_adjudicacion(self, mem, conv_id, destino, content):
        tarea = self._tarea_contrato(content)
        if tarea:
            if (tarea["tipo"] == "rescate" and mem.auxilio
                    and mem.auxilio.get("conversation_id") == conv_id):
                mem.auxilio["rescatador"] = destino
            mem.adjudicaciones_contrato[conv_id] = {
                "postor": destino, "tarea": tarea, "hasta": mem.tick_contrato + 120,
                "reserva": content["_reserva"], "confirmada": False,
                "acuse_hasta": mem.tick_contrato + 6,
            }

    def _claves_tarea(self, tarea):
        if tarea["tipo"] == "hielo":
            return [("hielo", p) for p, _ in tarea["objetivos"]]
        if tarea["tipo"] == "restos":
            return [("restos", tarea["id"])]
        return [("rescate", tarea["rover_id"])]

    def _resultado_contrato(self, mem, emisor, conv_id, content, api=None):
        adjudicacion = mem.adjudicaciones_contrato.get(conv_id)
        if not adjudicacion or adjudicacion["postor"] != emisor:
            return
        if (adjudicacion["tarea"]["tipo"] == "rescate" and mem.auxilio
                and mem.auxilio.get("conversation_id") == conv_id
                and mem.auxilio.get("rescatador") == emisor
                and content["estado"] != "completado"):
            self._reintentar_auxilio(mem, mem.tick_contrato, "failure_cnp")
        reserva = adjudicacion.get("reserva")
        if api is not None and reserva and any(
                k in mem.reservas_tareas
                and self._token_reserva(mem.reservas_tareas[k]) == self._token_reserva(reserva)
                for k in reserva["claves"]):
            self._liberar_reserva(api, mem, reserva, destinos=(emisor,))
        del mem.adjudicaciones_contrato[conv_id]
        otras = {clave for a in mem.adjudicaciones_contrato.values()
                 for clave in self._claves_tarea(a["tarea"])}
        for clave in self._claves_tarea(adjudicacion["tarea"]):
            if clave not in otras:
                mem.reservas_ajenas.pop(clave, None)
        mem.contratos_cerrados[(emisor, conv_id)] = {
            "estado": content["estado"], "tick": mem.tick_contrato,
        }

    def _cerrar_contrato(self, unidad, api, mem, estado, motivo):
        contrato = mem.contrato_actual
        if contrato is None:
            return
        tarea = contrato["tarea"]
        if contrato.get("reserva"):
            self._liberar_reserva(api, mem, contrato["reserva"],
                                 destinos=(contrato["clave"][0], *mem.contactos_reserva))
        mem.contratos_cerrados[contrato["clave"]] = {
            "estado": estado, "motivo": motivo, "tick": mem.tick_contrato,
        }
        mem.propuestas_contrato.pop(contrato["clave"], None)
        mem.contrato_actual = None
        if tarea["tipo"] == "hielo":
            mem.objetivo_hielo = None
            if hasattr(mem, "ruta_lote"):
                mem.ruta_lote.clear()
        elif tarea["tipo"] == "restos":
            mem.objetivo_restos = None
        else:
            mem.rescate_actual = None
        # Una notificacion terminal, nunca un bucle de reintentos ni difusion.
        if unidad.bateria > 2.0:
            self._enviar_acl(
                api, mem, contrato["clave"][0],
                "INFORM" if estado == "completado" else "FAILURE",
                self._ontologia_contrato, contrato["clave"][1],
                {"tipo": "resultado_contrato", "estado": estado, "motivo": motivo,
                 "recogido": contrato["recogido"]},
            )

    def _aceptar_contrato(self, unidad, percepcion, api, mem, emisor, conv_id, content):
        clave = (emisor, conv_id)
        pendiente = mem.propuestas_contrato.get(clave)
        tarea = self._tarea_contrato(content)
        if (clave in mem.contratos_cerrados or not pendiente or not tarea
                or pendiente["hasta"] < percepcion.tick or tarea != pendiente["tarea"]):
            return
        if not self._tarea_con_observacion_vigente(unidad, percepcion, mem, content):
            return
        if mem.contrato_actual and mem.contrato_actual["clave"] == clave:
            return  # Duplicado: no renovar plazos, memoria ni consumo.
        ocupado = mem.contrato_actual is not None or (
            tarea["tipo"] == "rescate" and mem.rescate_actual is not None
        )
        inviabilidad = not self._evaluar_tarea_energia(unidad, percepcion, mem, tarea)["viable"]
        inseguro = (inviabilidad or mem.retornando_rol or percepcion.fase_final or unidad.bateria <= UMBRAL_BATERIA_BAJA
                    or unidad.estado in ("esperando_recarga", "consumiendo")
                    or (tarea["tipo"] == "hielo" and unidad.carga >= unidad.capacidad))
        if ocupado or inseguro:
            mem.propuestas_contrato.pop(clave, None)
            mem.contratos_cerrados[clave] = {"estado": "fallido", "tick": percepcion.tick}
            if unidad.bateria > 2.0:
                self._enviar_acl(
                    api, mem, emisor, "FAILURE", self._ontologia_contrato, conv_id,
                    {"tipo": "resultado_contrato", "estado": "fallido",
                     "motivo": "ocupado" if ocupado else "seguridad"},
                )
            return
        reserva = self._datos_reserva(content.get("_reserva"), percepcion.tick)
        if (not reserva or reserva["gestor"] != emisor or reserva["titular"] != unidad.id
                or reserva["conversacion"] != conv_id
                or set(reserva["claves"]) != set(self._claves_tarea(tarea))):
            return
        if not self._instalar_reserva(mem, reserva):
            mem.propuestas_contrato.pop(clave, None)
            mem.contratos_cerrados[clave] = {"estado": "fallido", "tick": percepcion.tick}
            self._enviar_acl(api, mem, emisor, "FAILURE", self._ontologia_contrato,
                             conv_id, {"tipo": "resultado_contrato", "estado": "fallido",
                                       "motivo": "reserva_en_conflicto"})
            return
        if mem.reserva_local:
            self._liberar_reserva(api, mem, mem.reserva_local)
            mem.reserva_local = None
        mem.propuestas_contrato.pop(clave, None)
        mem.contrato_actual = {
            "clave": clave, "tarea": tarea, "estado": "adjudicado",
            "reserva": reserva,
            "hasta": min(content["vence_tick"], percepcion.tick + 120),
            "carga_anterior": unidad.carga, "recogido": 0,
            "cuota": min(sum(q for _, q in tarea.get("objetivos", ())),
                         unidad.capacidad - unidad.carga),
            "ultima_accion": None, "bateria_anterior": unidad.bateria,
        }
        self._enviar_reserva(api, mem, reserva,
                             destinos=(emisor, *mem.contactos_reserva))
        if tarea["tipo"] == "hielo":
            for pos, cantidad in tarea["objetivos"]:
                visible = distancia_chebyshev(unidad.pos, pos) <= RADIO_VISION[unidad.tipo]
                if visible and not any((x, y) == pos and q > 0
                                       for x, y, q in percepcion.hielo_visible):
                    mem.hielo.pop(pos, None)
                    continue
                kwargs = dict(pos=pos, cantidad=cantidad,
                              tick_obs=self._fecha_recurso(content, pos), origen="cnp")
                if hasattr(self, "_clasificar_anillo"):
                    kwargs["anillo"] = self._clasificar_anillo(pos)
                # Nunca reemplazar una observacion local del mismo turno.
                if pos not in mem.hielo or mem.hielo[pos].tick_obs < kwargs["tick_obs"]:
                    mem.hielo[pos] = CreenciaHielo(**kwargs)
            for pos, _ in tarea["objetivos"]:
                if pos in mem.hielo:
                    previo = mem.versiones_recurso.get(("hielo", pos))
                    if not previo or mem.hielo[pos].tick_obs > previo[0]:
                        mem.versiones_recurso[("hielo", pos)] = (mem.hielo[pos].tick_obs, False, False)
            mem.objetivo_hielo = tarea["objetivos"][0][0]
            if hasattr(mem, "ruta_lote"):
                mem.ruta_lote = [p for p, _ in tarea["objetivos"]]
        elif tarea["tipo"] == "restos":
            anterior = mem.restos.get(tarea["id"])
            if anterior is None or anterior.tick_obs < self._fecha_recurso(content):
                mem.restos[tarea["id"]] = CreenciaRestos(
                    id=tarea["id"], pos=tarea["pos"], combustible=tarea["combustible"],
                    tick_obs=self._fecha_recurso(content), equipo_origen="?",
                )
            previo = mem.versiones_recurso.get(("restos", tarea["id"]))
            if not previo or mem.restos[tarea["id"]].tick_obs > previo[0]:
                mem.versiones_recurso[("restos", tarea["id"])] = (
                    mem.restos[tarea["id"]].tick_obs, False, False)
            mem.objetivo_restos = {"id": tarea["id"], "pos": tarea["pos"]}
        else:
            if not self._aceptar_mision_auxilio(
                    unidad, percepcion, api, mem, conv_id, content):
                self._cerrar_contrato(unidad, api, mem, "fallido", "rescate_inviable")

    def _accion_contrato(self, unidad, percepcion, api, mem):
        contrato = mem.contrato_actual
        if contrato is None:
            return None
        if not self._contrato_reservado(mem):
            self._cerrar_contrato(unidad, api, mem, "fallido", "reserva_perdida")
            return None
        tick, tarea = percepcion.tick, contrato["tarea"]
        if percepcion.fase_final or unidad.bateria <= UMBRAL_BATERIA_BAJA:
            self._cerrar_contrato(unidad, api, mem, "fallido", "seguridad")
            return None
        if tick > contrato["hasta"]:
            self._cerrar_contrato(unidad, api, mem, "expirado", "plazo")
            return None
        contrato["estado"] = "ejecutando"
        anterior = contrato["ultima_accion"]
        if tarea["tipo"] == "hielo":
            contrato["recogido"] += max(0, unidad.carga - contrato["carga_anterior"])
            contrato["carga_anterior"] = unidad.carga
            if contrato["recogido"] >= contrato["cuota"]:
                self._cerrar_contrato(unidad, api, mem, "completado", "carga_extraida")
                return None
            visibles = {(x, y): q for x, y, q in percepcion.hielo_visible}
            candidatos = [p for p, _ in tarea["objetivos"] if p in mem.hielo
                          and (distancia_chebyshev(unidad.pos, p)
                               > RADIO_VISION[unidad.tipo] or visibles.get(p, 0) > 0)]
            if not candidatos or unidad.carga >= unidad.capacidad:
                self._cerrar_contrato(unidad, api, mem, "fallido", "recurso_agotado")
                return None
            pos = min(candidatos, key=lambda p: (distancia_chebyshev(unidad.pos, p), p))
            mem.objetivo_hielo = pos
            self._proponer_estado(mem, EstadoRover.RECOLECTANDO)
            accion = ("extraer",) if unidad.pos == pos else None
        elif tarea["tipo"] == "restos":
            if unidad.estado == "consumiendo":
                return ("esperar",)
            if anterior and anterior[0] == "consumir_restos":
                exito = self._consumo_confirmado_energia(unidad, percepcion, contrato)
                self._cerrar_contrato(
                    unidad, api, mem, "completado" if exito else "fallido",
                    "consumo_terminado" if exito else "consumo_no_confirmado",
                )
                return None
            pos = tarea["pos"]
            cerca = distancia_chebyshev(unidad.pos, pos) <= RADIO_VISION[unidad.tipo]
            if tarea["id"] not in mem.restos or (cerca and not any(
                    r["id"] == tarea["id"] for r in percepcion.restos_visible)):
                self._cerrar_contrato(unidad, api, mem, "fallido", "restos_agotados")
                return None
            self._proponer_estado(mem, EstadoRover.CONSUMIENDO_CARRONA)
            evaluacion = self._evaluar_tarea_energia(unidad, percepcion, mem, tarea)
            modo = evaluacion.get("modo", "propia")
            contrato["modo_consumo"] = modo
            if isinstance(modo, tuple):
                contrato["receptor_bateria"] = next((a["bateria"] for a in percepcion.aliados_visible
                                                       if a["id"] == modo[1]), 100)
            accion = (("consumir_restos", tarea["id"], modo)
                      if distancia_chebyshev(unidad.pos, pos) <= 1 else None)
        else:
            if anterior and anterior[0] == "recargar_aliado":
                exito = unidad.carga_recarga == 0
                self._cerrar_contrato(
                    unidad, api, mem, "completado" if exito else "fallido",
                    "recarga_realizada" if exito else "recarga_no_confirmada",
                )
                return None
            if not mem.rescate_actual:
                self._cerrar_contrato(unidad, api, mem, "fallido", "rescate_cancelado")
                return None
            decidir = getattr(self, "_decidir_dron_recarga_p", None)
            accion = (decidir or self._decidir_recargador)(unidad, percepcion, api, mem)
            contrato["ultima_accion"] = accion
            return accion
        visita = ({"tipo": "hielo", "objetivos": ((pos, 1),)} if tarea["tipo"] == "hielo"
                  else tarea)
        evaluacion = self._evaluar_tarea_energia(unidad, percepcion, mem, visita)
        if not evaluacion["viable"]:
            self._cerrar_contrato(unidad, api, mem, "fallido", "energia_insuficiente")
            return None
        if accion is None:
            accion = ("mover", *self._paso_seguro(unidad.pos, evaluacion["destino"], mem, tick))
        contrato["ultima_accion"] = accion
        contrato["bateria_anterior"] = unidad.bateria
        return accion


class EquipoA(_GobiernoMixin, _EnergiaMixin, _RolesMixin, _MemoriaFrescaMixin, _ReservasMixin, _RescatesMixin, _ContratosMixin, EquipoBase):
    """
    Agente multi-estrategia para la competición en Marte (LA AGENCIA).
    Hereda estrictamente de `EquipoBase` sin modificar `simulador.py` ni
    `equipo_base.py`.
    """

    _tipo_politica_gobierno = PoliticaGlobal
    _metodo_gobierno = "deliberativo"
    _indices_gobierno = (0, 1, 2, 3)
    _ontologia_recurso = "resource-discovery"
    _ontologia_contrato = 'cnp-task'
    _ontologia_auxilio = 'rescue-ops'
    _campo_contrato = 'tipo_tarea'
    _tipos_contrato = {'hielo': 'hielo', 'restos': 'restos', 'rescate': 'rescate'}

    nombre: str = "LA AGENCIA"

    def _subastar_auxilio(self, unidad, percepcion, api, mem, contenido):
        if len(mem.contactos_recargadores) < 2:
            return None
        if self.disable_cnp:
            return None
        anteriores = set(mem.subastas_activas)
        lanzada = self._iniciar_subasta_cnp(
            unidad, percepcion, api, mem, "rescate", ("rescate", unidad.id), contenido
        )
        nuevas = set(mem.subastas_activas) - anteriores
        return next(iter(nuevas)) if lanzada and nuevas else None

    def __init__(
        self,
        params: Optional[Dict[str, float]] = None,
        unthrottled_comms: bool = False,
        disable_cnp: bool = False,
    ) -> None:
        super().__init__()
        self.params: Dict[str, float] = dict(DEFAULT_PARAMS)
        if params:
            self.params.update(params)
        self.unthrottled_comms: bool = unthrottled_comms
        self.disable_cnp: bool = disable_cnp

        # Almacenamiento indexado por uid (cada agente solo accede a self._agentes[unidad.id])
        self._agentes: Dict[str, MemoriaAgente] = {}
        # Registro estático de IDs propios descubiertos (sin info espacial/recursos)
        self._ids_por_rol: Dict[str, List[str]] = {
            "rover": [],
            "dron_explorador": [],
            "dron_recarga": [],
        }

        # Telemetría de auditoría / informe (solo lectura para análisis posterior)
        self.latencias_unidad_ms: List[float] = []
        self.latencias_turno_ms: Dict[int, float] = {}
        self.stats_comms: Dict[str, Any] = {
            "enviados": 0,
            "bloqueados_filtro": 0,
            "por_performativa": {},
            "por_ontologia": {},
        }
        self.stats_cnp: Dict[str, int] = {
            "cfp_enviados": 0,
            "propose_recibidos": 0,
            "accept_enviados": 0,
            "reject_enviados": 0,
            "duplicados_evitados": 0,
        }
        self.transiciones_fsm: Dict[str, int] = {}
        self.historial_consenso: List[Dict[str, Any]] = []
        self._historial_gobierno_eval = self.historial_consenso
        self._tick_fase_final: Optional[int] = None

    def inicializar(
        self,
        letra: str,
        base_pos: Tuple[int, int],
        grid_size: Tuple[int, int] = (GRID_W, GRID_H),
    ) -> None:
        super().inicializar(letra, base_pos, grid_size)
        self._tablero_energia()
        self._agentes.clear()
        self._ids_por_rol = {
            "rover": [],
            "dron_explorador": [],
            "dron_recarga": [],
        }
        self.latencias_unidad_ms.clear()
        self.latencias_turno_ms.clear()
        self.stats_comms = {
            "enviados": 0,
            "bloqueados_filtro": 0,
            "por_performativa": {},
            "por_ontologia": {},
        }
        self.stats_cnp = {
            "cfp_enviados": 0,
            "propose_recibidos": 0,
            "accept_enviados": 0,
            "reject_enviados": 0,
            "duplicados_evitados": 0,
        }
        self.transiciones_fsm.clear()
        self.historial_consenso.clear()
        self._tick_fase_final = None

    # -------------------------------------------------------------------------
    # Utilidades internas de ciclo de vida del agente
    # -------------------------------------------------------------------------
    def _obtener_memoria(self, unidad: UnidadVista) -> MemoriaAgente:
        if unidad.id not in self._agentes:
            if unidad.tipo == "rover":
                estado_ini = EstadoRover.OCIOSO.value
            elif unidad.tipo == "dron_explorador":
                estado_ini = EstadoExplorador.PATRULLANDO.value
            else:
                estado_ini = EstadoRecargador.EN_ESPERA.value

            self._agentes[unidad.id] = MemoriaAgente(
                uid=unidad.id,
                tipo=unidad.tipo,
                estado_fsm=estado_ini,
            )
            lista = self._ids_por_rol.get(unidad.tipo)
            if lista is not None and unidad.id not in lista:
                lista.append(unidad.id)
                lista.sort(key=self._extraer_indice_uid)
        return self._agentes[unidad.id]

    @staticmethod
    def _extraer_indice_uid(uid: str) -> int:
        try:
            return int(uid.split("_")[-1])
        except Exception:
            return abs(hash(uid)) % 100

    def _proponer_estado(self, mem, nuevo_estado):
        pass  # El estado se confirma una vez, con la accion final.


    # -------------------------------------------------------------------------
    # Sesión 1: Percepción, actualización de creencias, olvido y sectorización
    # -------------------------------------------------------------------------
    def _actualizar_percepcion_y_olvido(
        self, unidad: UnidadVista, percepcion: Percepcion, mem: MemoriaAgente
    ) -> None:
        self._observar_frescura(unidad, percepcion, mem)
        tick = percepcion.tick
        rv = RADIO_VISION.get(unidad.tipo, 5)
        ux, uy = unidad.pos

        # Marcar celdas dentro de visión local (para frontera/cobertura del propio agente)
        mem.celdas_visitadas[unidad.pos] = tick
        lam = self.params["decay_lambda"]

        # 1. Actualizar hielo visible y purgar vetas vaciadas dentro del radio de visión
        hielo_vis_set: Set[Tuple[int, int]] = set()
        for hx, hy, cant in percepcion.hielo_visible:
            if cant > 0:
                pos = self._tablero_publico[hx][hy]
                hielo_vis_set.add(pos)
                _creencia = mem.hielo.get(pos)
                if type(_creencia) is CreenciaHielo:
                    _creencia.pos, _creencia.cantidad, _creencia.tick_obs, _creencia.origen = pos, cant, tick, 'local'
                else:
                    mem.hielo[pos] = CreenciaHielo(
                        pos=pos,
                        cantidad=cant,
                        tick_obs=tick,
                        origen="local",
                    )

        a_borrar_hielo: List[Tuple[int, int]] = []
        for pos, cr in mem.hielo.items():
            # Si la celda está dentro de nuestra visión y ya no aparece, está vacía
            if tick - cr.tick_obs > TTL_HIELO or (cr.tick_obs < tick and cr.confianza(tick, lam) < 0.14):
                a_borrar_hielo.append(pos)
        for pos in a_borrar_hielo:
            mem.hielo.pop(pos, None)
            if mem.objetivo_hielo == pos:
                mem.objetivo_hielo = None

        # 2. Actualizar restos visibles y purgar consumidos/expirados
        restos_vis_ids: Set[str] = set()
        for r in percepcion.restos_visible:
            rid = r["id"]
            rpos = tuple(r["pos"])
            restos_vis_ids.add(rid)
            _creencia = mem.restos.get(rid)
            if type(_creencia) is CreenciaRestos:
                _creencia.id, _creencia.pos, _creencia.combustible, _creencia.tick_obs, _creencia.equipo_origen = rid, rpos, int(r.get('combustible', 10)), tick, r.get('equipo', '?')
            else:
                mem.restos[rid] = CreenciaRestos(
                    id=rid,
                    pos=rpos,
                    combustible=int(r.get("combustible", 10)),
                    tick_obs=tick,
                    equipo_origen=r.get("equipo", "?"),
                )
            if r.get("equipo") == self.letra:
                mem.bajas_conocidas.add(rid)

        a_borrar_restos: List[str] = []
        for rid, cr in mem.restos.items():
            if max(abs(cr.pos[0] - ux), abs(cr.pos[1] - uy)) <= rv and rid not in restos_vis_ids:
                a_borrar_restos.append(rid)
            elif tick - cr.tick_obs > TTL_RESTOS:
                a_borrar_restos.append(rid)
        for rid in a_borrar_restos:
            mem.restos.pop(rid, None)
            if mem.objetivo_restos and mem.objetivo_restos.get("id") == rid:
                mem.objetivo_restos = None

        self._actualizar_tormentas_frescas(percepcion, mem)


        # 4. Actualizar contactos locales visibles (para preselección CNP)
        self._resumir_vecinos(unidad, percepcion, mem, actualizar_agendas=True, normalizar=True)
        mem.contactos_rovers = {
            k: v for k, v in mem.contactos_rovers.items() if tick - v[3] <= TTL_CONTACTO
        }
        mem.contactos_recargadores = {
            k: v for k, v in mem.contactos_recargadores.items() if tick - v[3] <= TTL_CONTACTO
        }
        mem.reservas_ajenas = {
            k: exp for k, exp in mem.reservas_ajenas.items() if exp >= tick
        }

        # 5. Transición automática local en fase final (percepción directa del entorno)
        if percepcion.fase_final:
            if self._tick_fase_final is None:
                self._tick_fase_final = tick
            if mem.politica_actual != PoliticaGlobal.REPLIEGUE_FINAL:
                mem.politica_actual = PoliticaGlobal.REPLIEGUE_FINAL
                mem.politica_epoch = max(mem.politica_epoch, 999)

    def _generar_waypoints_explorador_p(self, unidad: UnidadVista) -> List[Tuple[int, int]]:
        """
        Particionamiento sectorial dinámico sin redundancia adaptado al tamaño real
        de la flota exploradora (soporta 15, 30 o cualquier número de exploradores).
        """
        w, h = self.grid_size
        idx = self._extraer_indice_uid(unidad.id)
        total_expl = max(15, len(self._ids_por_rol["dron_explorador"]))
        cols = 5 if total_expl <= 20 else 6
        rows = max(3, math.ceil(total_expl / cols))
        sector = idx % (cols * rows)

        # Invertir orden de sector según cuadrante de base para priorizar zona propia primero
        bx, by = self.base_pos
        sx_raw = sector % cols
        sy_raw = sector // cols
        sx = sx_raw if bx < w // 2 else (cols - 1 - sx_raw)
        sy = sy_raw if by < h // 2 else (rows - 1 - sy_raw)

        x0 = int(clamp((sx + 0.22) * (w / cols), 5, w - 6))
        x1 = int(clamp((sx + 0.78) * (w / cols), 5, w - 6))
        y0 = int(clamp((sy + 0.22) * (h / rows), 5, h - 6))
        y1 = int(clamp((sy + 0.78) * (h / rows), 5, h - 6))

        # Barrido compacto de 3 waypoints aprovechando radio de visión 9 (19x19)
        if sy % 2 == 0:
            wps = [(x0, y0), (x1, y1), (x0, y1)]
        else:
            wps = [(x1, y0), (x0, y1), (x1, y1)]

        # Empezar por el waypoint más cercano a la base para minimizar trayecto inicial
        wps.sort(key=lambda p: distancia_chebyshev(self.base_pos, p))
        return wps

    # -------------------------------------------------------------------------
    # Sesión 3: Comunicación Estructurada FIPA-ACL y Control Presupuestario
    # -------------------------------------------------------------------------
    def _enviar_acl(
        self,
        api: Any,
        mem: MemoriaAgente,
        dest_id: str,
        performative: str,
        ontology: str,
        conversation_id: str,
        content: Dict[str, Any],
        asunto_legado: Optional[str] = None,
    ) -> bool:
        """Envía un paquete FIPA-ACL estandarizado por `CommsAPI` y registra métricas."""
        if not self._permite_envio_auxilio(mem, ontology, content):
            return False
        if ontology == self._ontologia_contrato and performative == "ACCEPT_PROPOSAL":
            content = {**content, "_conv_reserva": conversation_id}
        content = self._contenido_contrato(
            mem, dest_id, performative, ontology, content
        )
        content = self._contenido_fresco(mem, content)
        content = self._adjuntar_politica(mem, content, ontology, dest_id)
        payload_content = dict(content)
        datos = {
            "performative": performative,
            "sender": mem.uid,
            "conversation_id": conversation_id,
            "ontology": ontology,
            "content": payload_content,
            # Campos de compatibilidad con inspectores legados
            **{k: v for k, v in content.items() if k in ("pos", "cantidad", "id", "rover_id")},
        }
        asunto = asunto_legado or f"{ontology}:{performative}"
        ok = api.enviar_mensaje(dest_id, asunto, datos)
        if ok:
            self._contar_envio_auxilio(mem, ontology, content)
            if ontology == self._ontologia_contrato and performative == "ACCEPT_PROPOSAL":
                self._registrar_adjudicacion(mem, conversation_id, dest_id, content)
            self.stats_comms["enviados"] += 1
            self.stats_comms["por_performativa"][performative] = (
                self.stats_comms["por_performativa"].get(performative, 0) + 1
            )
            self.stats_comms["por_ontologia"][ontology] = (
                self.stats_comms["por_ontologia"].get(ontology, 0) + 1
            )
        return ok

    def _enviar_acl_por_helper(
        self,
        api: Any,
        mem: MemoriaAgente,
        helper_name: str,
        performative: str,
        ontology: str,
        conversation_id: str,
        content: Dict[str, Any],
        asunto_legado: str,
        pos_ref: Optional[Tuple[int, int]] = None,
        radio: int = 8,
        max_dest: int = 1,
    ) -> int:
        if not self._permite_envio_auxilio(mem, ontology, content):
            return 0
        content = self._contenido_fresco(mem, content)
        payload_content = dict(content)
        datos = {
            "performative": performative,
            "sender": mem.uid,
            "conversation_id": conversation_id,
            "ontology": ontology,
            "content": payload_content,
            **{k: v for k, v in content.items() if k in ("pos", "cantidad", "id", "rover_id")},
        }
        enviados = 0
        if helper_name == "recargador":
            res = api.enviar_a_recargador_cercano(asunto_legado, datos)
            enviados = 1 if res else 0
        elif helper_name == "rover":
            res = api.enviar_a_rover_ocioso_cercano(asunto_legado, datos, pos_ref=pos_ref)
            enviados = 1 if res else 0
        elif helper_name == "cercanos":
            enviados = api.enviar_a_aliados_cercanos(
                radio, asunto_legado, datos, max_dest=max_dest
            )
        if enviados > 0:
            mem.saldo_auxilio = max(0.0, mem.saldo_auxilio - .5 * enviados)
            self.stats_comms["enviados"] += enviados
            self.stats_comms["por_performativa"][performative] = (
                self.stats_comms["por_performativa"].get(performative, 0) + enviados
            )
            self.stats_comms["por_ontologia"][ontology] = (
                self.stats_comms["por_ontologia"].get(ontology, 0) + enviados
            )
        return enviados

    def _pasa_filtro_antisaturacion(
        self, mem: MemoriaAgente, clave: Any, tick: int, cooldown: int
    ) -> bool:
        if self.unthrottled_comms:
            return True
        ultimo = mem.cooldowns.get(clave, -9999)
        if tick - ultimo < cooldown:
            self.stats_comms["bloqueados_filtro"] += 1
            return False
        mem.cooldowns[clave] = tick
        return True

    def _umbral_min_hielo_reporte(self, mem: MemoriaAgente) -> int:
        if self.unthrottled_comms:
            return 1
        if mem.politica_actual == PoliticaGlobal.AHORRO_ENERGETICO:
            return int(round(self.params["min_ice_ahorro"]))
        if mem.politica_actual == PoliticaGlobal.SUPERVIVENCIA_CARRONA:
            return 3
        if mem.politica_actual == PoliticaGlobal.REPLIEGUE_FINAL:
            return 99
        return 2

    def _procesar_mensajes_acl(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any, mem: MemoriaAgente
    ) -> None:
        tick = percepcion.tick

        for msg in percepcion.mensajes:
            emisor = msg.get("emisor_id", "")
            asunto = msg.get("asunto", "")
            datos = msg.get("datos", {})

            performative = datos.get("performative")
            ontology = datos.get("ontology", "")
            conv_id = datos.get("conversation_id", f"legacy_{tick}")
            content = datos.get("content", datos)

            # Sincronizar época de política global si viene adjunta en FIPA-ACL
            # Compatibilidad por si llega mensaje de formato simple
            if not performative:
                if asunto == "hielo":
                    performative, ontology = "INFORM", "resource-discovery"
                elif asunto == "restos":
                    performative, ontology = "INFORM", "resource-discovery"
                elif asunto == "solicitud_recarga":
                    performative, ontology = "REQUEST", "rescue-ops"
                else:
                    performative = "INFORM"

            # Manejo por ontología y performativa
            if ontology == "resource-discovery" and performative == "INFORM":
                self._recibir_recurso_fresco(unidad, percepcion, mem, emisor, content)

            elif ontology == self._ontologia_auxilio:
                self._recibir_auxilio(
                    unidad, percepcion, api, mem, emisor, performative, conv_id, content
                )

            elif ontology == "cnp-task":
                self._manejar_mensaje_cnp(
                    unidad, percepcion, api, mem, emisor, performative, conv_id, content
                )

    # -------------------------------------------------------------------------
    # Sesión 4: Contract Net Protocol (CNP) — Pujas, Adjudicación y Reservas
    # -------------------------------------------------------------------------
    def _calcular_puja_cnp(
        self, unidad: UnidadVista, percepcion: Percepcion, mem: MemoriaAgente, cnp_data: Dict[str, Any]
    ) -> float:
        return self._puja_energia(unidad, percepcion, mem, cnp_data)

    def _manejar_mensaje_cnp(
        self,
        unidad: UnidadVista,
        percepcion: Percepcion,
        api: Any,
        mem: MemoriaAgente,
        emisor: str,
        performative: str,
        conv_id: str,
        content: Dict[str, Any],
    ) -> None:
        tick = percepcion.tick
        if not self._sobre_contrato_valido(
            unidad, percepcion, emisor, conv_id, content
        ):
            return
        clave = (emisor, conv_id)
        if performative in ("INFORM", "FAILURE"):
            if (content.get("tipo") == "resultado_contrato"
                    and content.get("estado") in ("completado", "fallido", "expirado")):
                self._resultado_contrato(mem, emisor, conv_id, content, api=api)
            return
        if performative == "ACCEPT_PROPOSAL":
            self._aceptar_contrato(
                unidad, percepcion, api, mem, emisor, conv_id, content
            )
            return
        if performative == "CFP":
            tarea = self._tarea_contrato(content)
            if not self._tarea_con_observacion_vigente(unidad, percepcion, mem, content):
                return
            if (not tarea or clave in mem.contratos_cerrados
                    or clave in mem.propuestas_contrato or mem.contrato_actual
                    or len(mem.propuestas_contrato) >= 8
                    or percepcion.fase_final
                    or (tarea["tipo"] == "rescate") != (unidad.tipo == "dron_recarga")
                    or unidad.tipo == "dron_explorador"):
                return
        elif performative == "PROPOSE":
            subasta = mem.subastas_activas.get(conv_id)
            if (not subasta or tick > subasta.tick_cierre
                    or emisor not in subasta.candidatos_enviados
                    or any(p["postor"] == emisor for p in subasta.propuestas)):
                return
            valor = content.get("bid")
            if (not isinstance(valor, (int, float)) or not math.isfinite(valor) or valor <= 0
                    or not isinstance(content.get("bateria"), (int, float))
                    or not math.isfinite(content["bateria"])
                    or not 0 <= content["bateria"] <= 100):
                return
        elif performative == "REJECT_PROPOSAL":
            if (clave not in mem.propuestas_contrato
                    or (mem.contrato_actual and mem.contrato_actual["clave"] == clave)):
                return
            if self._tarea_contrato(content) != mem.propuestas_contrato[clave]["tarea"]:
                return
            del mem.propuestas_contrato[clave]
            mem.contratos_cerrados[clave] = {"estado": "rechazado", "tick": tick}
        if performative == "CFP":
            if self.disable_cnp or unidad.bateria <= 15.0:
                return
            puja = self._calcular_puja_cnp(unidad, percepcion, mem, content)
            if puja > 0.0:
                enviado = self._enviar_acl(
                    api,
                    mem,
                    emisor,
                    "PROPOSE",
                    "cnp-task",
                    conv_id,
                    {
                        "bid": round(puja, 4),
                        "bateria": round(unidad.bateria, 2),
                        "pos": unidad.pos,
                        "tipo_tarea": content.get("tipo_tarea"),
                    },
                    asunto_legado="cnp_propose",
                )
                if enviado:
                    mem.propuestas_contrato[clave] = {
                        "estado": "propuesto", "tarea": tarea,
                        "hasta": min(content["vence_tick"], tick + 12),
                    }

        elif performative == "PROPOSE":
            subasta = mem.subastas_activas.get(conv_id)
            if subasta is not None and not subasta.cerrada:
                self.stats_cnp["propose_recibidos"] += 1
                subasta.propuestas.append(
                    {
                        "postor": emisor,
                        "bid": float(content.get("bid", 0.0)),
                        "bateria": float(content.get("bateria", 0.0)),
                    }
                )

        elif performative == "REJECT_PROPOSAL":
            reserva = self._datos_reserva(content.get("_reserva"), tick)
            if reserva and reserva["gestor"] == emisor:
                self._instalar_reserva(mem, reserva)


    def _iniciar_subasta_cnp(
        self,
        unidad: UnidadVista,
        percepcion: Percepcion,
        api: Any,
        mem: MemoriaAgente,
        tipo_tarea: str,
        objetivo_key: Any,
        datos_tarea: Dict[str, Any],
    ) -> bool:
        """Inicia una subasta CNP preseleccionando hasta 2 candidatos cercanos."""
        if self.disable_cnp or unidad.bateria <= 18.0 or len(mem.subastas_activas) >= 2:
            return False

        tick = percepcion.tick
        if not self._subasta_reservable(mem, (objetivo_key,)):
            return False
        if objetivo_key in mem.reservas_ajenas and mem.reservas_ajenas[objetivo_key] >= tick:
            mem.conflictos_reserva += 1
            return False

        datos_tarea = self._contenido_fresco(mem, datos_tarea)
        pos_ref = tuple(datos_tarea["pos"])
        candidatos: List[str] = []

        if tipo_tarea in ("hielo", "restos"):
            elegibles = [
                (distancia_chebyshev(pos_ref, info[0]), uid)
                for uid, info in mem.contactos_rovers.items()
                if info[2] == "activo"
                and info[1] > UMBRAL_BATERIA_BAJA + 10.0
                and tick - info[3] <= 40
                and distancia_chebyshev(pos_ref, info[0]) <= 24
            ]
            elegibles = heapq.nsmallest(2, elegibles)
            candidatos = [uid for _, uid in elegibles[:2]]
        elif tipo_tarea == "rescate":
            elegibles = [
                (distancia_chebyshev(pos_ref, info[0]), uid)
                for uid, info in mem.contactos_recargadores.items()
                if info[1] > UMBRAL_BATERIA_BAJA + 10.0
                and info[2] == "activo" and tick - info[3] <= 40
            ]
            elegibles = heapq.nsmallest(2, elegibles)
            candidatos = [uid for _, uid in elegibles[:2]]

        conv_id = f"cnp_{tipo_tarea}_{unidad.id}_{objetivo_key}_{tick}"
        ventana = 4 if tipo_tarea in ("hielo", "restos") else 3

        if candidatos:
            enviados: List[str] = []
            for dest_id in candidatos:
                if self._enviar_acl(
                    api,
                    mem,
                    dest_id,
                    "CFP",
                    "cnp-task",
                    conv_id,
                    {"tipo_tarea": tipo_tarea, **datos_tarea},
                    asunto_legado="cnp_cfp",
                ):
                    enviados.append(dest_id)
                    self.stats_cnp["cfp_enviados"] += 1
            if enviados:
                mem.subastas_activas[conv_id] = SubastaCNP(
                    conversation_id=conv_id,
                    tipo=tipo_tarea,
                    objetivo_key=objetivo_key,
                    datos=datos_tarea,
                    tick_inicio=tick,
                    tick_cierre=tick + ventana,
                    candidatos_enviados=enviados,
                )
                return True

        # Fallback selectivo cuando aún no hay suficientes contactos en la agenda local
        if tipo_tarea in ("hielo", "restos"):
            n = self._enviar_acl_por_helper(
                api,
                mem,
                "rover",
                "INFORM",
                "resource-discovery",
                conv_id,
                datos_tarea,
                asunto_legado=tipo_tarea,
                pos_ref=pos_ref,
            )
            return n > 0

        return False

    def _adjudicar_subastas_cnp(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any, mem: MemoriaAgente
    ) -> None:
        self._adjudicar_reservado(unidad, percepcion, api, mem)




    def _pesos_dinamicos(self, mem: MemoriaAgente) -> Tuple[float, float, float, float]:
        """Retorna (w1, w2, w3, w4) modulados por la política global vigente."""
        w1 = self.params["w1"]
        w2 = self.params["w2"]
        w3 = self.params["w3"]
        w4 = self.params["w4"]

        pol = mem.politica_actual
        if pol == PoliticaGlobal.EXPANSION_AGRESIVA:
            return (w1 * 1.30, w2 * 0.85, w3 * 0.90, w4 * 0.90)
        if pol == PoliticaGlobal.AHORRO_ENERGETICO:
            return (w1 * 0.95, w2 * 1.45, w3 * 1.05, w4 * 1.40)
        if pol == PoliticaGlobal.SUPERVIVENCIA_CARRONA:
            return (w1 * 0.85, w2 * 1.15, w3 * 1.95, w4 * 1.65)
        # REPLIEGUE_FINAL
        return (w1 * 0.40, w2 * 2.00, w3 * 0.50, w4 * 2.20)

    # -------------------------------------------------------------------------
    # Sesión 2: Utilidad Multi-Atributo U(s, a) y Navegación A* Acotada
    # -------------------------------------------------------------------------
    def _riesgo_tormenta_celda(
        self, pos: Tuple[int, int], mem: MemoriaAgente, tick: int, pasos_futuros: int = 1
    ) -> float:
        riesgo = 0.0
        px, py = pos
        for t in mem.tormentas:
            if tick - t.tick_obs > TTL_TORMENTA:
                continue
            tx = t.fx + t.vx * min(3, pasos_futuros)
            ty = t.fy + t.vy * min(3, pasos_futuros)
            d = math.hypot(px - tx, py - ty)
            if d <= t.radio + 0.7:
                riesgo += 1.0 + (t.radio + 0.7 - d) * 0.35
        return riesgo

    def _riesgo_tormenta_segmento(
        self, origen: Tuple[int, int], destino: Tuple[int, int], mem: MemoriaAgente, tick: int
    ) -> float:
        if not mem.tormentas:
            return 0.0
        pasos = max(1, distancia_chebyshev(origen, destino))
        muestras = min(5, pasos)
        riesgo = 0.0
        for i in range(1, muestras + 1):
            alpha = i / muestras
            mx = int(round(origen[0] + (destino[0] - origen[0]) * alpha))
            my = int(round(origen[1] + (destino[1] - origen[1]) * alpha))
            riesgo += self._riesgo_tormenta_celda((mx, my), mem, tick, pasos_futuros=i)
        return riesgo

    def _utilidad_hielo(
        self,
        unidad: UnidadVista,
        percepcion: Percepcion,
        mem: MemoriaAgente,
        creencia: CreenciaHielo,
        es_encadenado: bool = False,
    ) -> float:
        tarea = {"tipo": "hielo", "objetivos": ((creencia.pos, creencia.cantidad),)}
        confianza = math.exp(-self.params["decay_lambda"] * max(0, percepcion.tick - creencia.tick_obs))
        return self._evaluar_tarea_energia(unidad, percepcion, mem, tarea, confianza)["utilidad"]

    def _utilidad_carrona(
        self,
        unidad: UnidadVista,
        percepcion: Percepcion,
        mem: MemoriaAgente,
        creencia: CreenciaRestos,
    ) -> float:
        tarea = {"tipo": "restos", "id": creencia.id, "pos": creencia.pos,
                 "combustible": creencia.combustible}
        return self._evaluar_tarea_energia(unidad, percepcion, mem, tarea)["utilidad"]

    def _punto_perimetro_base(self, pos: Tuple[int, int], base_pos: Tuple[int, int]) -> Tuple[int, int]:
        """Calcula el punto más cercano a `pos` con distancia Chebyshev == 2 de `base_pos`."""
        w, h = self.grid_size
        bx, by = base_pos
        tx = int(clamp(pos[0], bx - 2, bx + 2))
        ty = int(clamp(pos[1], by - 2, by + 2))
        tx = int(clamp(tx, 0, w - 1))
        ty = int(clamp(ty, 0, h - 1))
        return (tx, ty)

    def _paso_seguro(
        self,
        origen: Tuple[int, int],
        destino: Tuple[int, int],
        mem: MemoriaAgente,
        tick: int,
    ) -> Tuple[int, int]:
        return self._paso_energia(origen, destino, mem, tick)

    def _evadir_tormenta_estatico(
        self, pos: Tuple[int, int], mem: MemoriaAgente, tick: int, ancla: Optional[Tuple[int, int]] = None
    ) -> Optional[Tuple[int, int]]:
        """Si la unidad está en riesgo de pulso de tormenta, da 1 paso hacia afuera."""
        en_peligro = any(
            math.hypot(pos[0] - t.fx, pos[1] - t.fy) <= t.radio + 0.4
            for t in mem.tormentas
            if tick - t.tick_obs <= TTL_TORMENTA
        )
        if not en_peligro:
            return None

        w, h = self.grid_size
        mejor_paso = None
        mejor_score = -float("inf")
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                nx, ny = pos[0] + dx, pos[1] + dy
                if not (0 <= nx < w and 0 <= ny < h):
                    continue
                d_min = min(
                    math.hypot(nx - t.fx, ny - t.fy) - t.radio
                    for t in mem.tormentas
                    if tick - t.tick_obs <= TTL_TORMENTA
                )
                sc = d_min * 4.0
                if ancla is not None:
                    sc -= distancia_chebyshev((nx, ny), ancla) * 0.35
                if sc > mejor_score:
                    mejor_score = sc
                    mejor_paso = (dx, dy)
        return mejor_paso

    # -------------------------------------------------------------------------
    # Mecánicas obligatorias y lógica diferenciada por rol
    # -------------------------------------------------------------------------
    def _manejar_bateria_baja_p(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any, mem: MemoriaAgente
    ) -> Optional[Tuple[Any, ...]]:
        tick = percepcion.tick

        if unidad.tipo == "rover":
            if unidad.estado == "esperando_recarga" or unidad.bateria <= UMBRAL_BATERIA_BAJA:
                self._proponer_estado(mem, EstadoRover.ESPERANDO_RECARGA)
                self._solicitar_auxilio(unidad, percepcion, api, mem)
                if unidad.estado != "esperando_recarga":
                    return ("solicitar_recarga",)
                return ("esperar",)
            return None

        # Drones (explorador y recargador)
        if unidad.bateria <= UMBRAL_BATERIA_BAJA:
            if unidad.tipo == "dron_explorador":
                self._proponer_estado(mem, EstadoExplorador.RETORNANDO_BASE)
            else:
                self._proponer_estado(mem, EstadoRecargador.RETORNANDO_BASE)

            if percepcion.base_aliada_cerca:
                return ("recargar_en_base",)
            dest = self._punto_perimetro_base(unidad.pos, percepcion.base_pos)
            dx, dy = self._paso_seguro(unidad.pos, dest, mem, tick)
            return ("mover", dx, dy)

        return None

    def _evaluar_restos_y_reportar(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any, mem: MemoriaAgente
    ) -> Optional[Tuple[Any, ...]]:
        tick = percepcion.tick

        # 1. Dron reporta vetas ricas y restos nuevos respetando filtros anti-saturación
        if unidad.tipo in ("dron_explorador", "dron_recarga"):
            umbral_hielo = self._umbral_min_hielo_reporte(mem)
            if percepcion.hielo_visible and not percepcion.fase_final:
                candidatos = sorted(
                    [h for h in percepcion.hielo_visible if h[2] >= umbral_hielo],
                    key=lambda h: (-h[2], distancia_chebyshev(unidad.pos, (h[0], h[1]))),
                )
                for hx, hy, cant in candidatos:
                    pos = (hx, hy)
                    if (
                        not self.unthrottled_comms
                        and cant < 3
                        and distancia_chebyshev(pos, percepcion.base_pos) > 28
                    ):
                        continue
                    # Evitar saturar la banda de comunicación re-reportando la misma veta
                    cd_hielo = int(round(self.params["cooldown_hielo"]))
                    cnp_min = int(round(self.params["cnp_min_cant"]))
                    if self._pasa_filtro_antisaturacion(mem, ("hielo", pos), tick, cooldown=cd_hielo):
                        if not self.disable_cnp and cant >= cnp_min:
                            self._iniciar_subasta_cnp(
                                unidad,
                                percepcion,
                                api,
                                mem,
                                "hielo",
                                ("hielo", pos),
                                {"pos": pos, "cantidad": cant},
                            )
                        else:
                            self._enviar_acl_por_helper(
                                api,
                                mem,
                                "rover",
                                "INFORM",
                                "resource-discovery",
                                f"ice_{hx}_{hy}_{tick}",
                                {"pos": pos, "cantidad": cant},
                                asunto_legado="hielo",
                                pos_ref=pos,
                            )
                        break  # Máximo 1 reporte de hielo por tick

            if percepcion.restos_visible and not percepcion.fase_final:
                restos = max(percepcion.restos_visible, key=lambda r: r.get("combustible", 10))
                rid = restos["id"]
                rpos = tuple(restos["pos"])
                comb = int(restos.get("combustible", 10))
                valioso_restos = self.unthrottled_comms or (
                    comb >= 20 and distancia_chebyshev(rpos, percepcion.base_pos) <= 30
                )
                if (
                    valioso_restos
                    and self._pasa_filtro_antisaturacion(mem, ("restos", rid), tick, cooldown=300)
                ):
                    if not self.disable_cnp:
                        self._iniciar_subasta_cnp(
                            unidad,
                            percepcion,
                            api,
                            mem,
                            "restos",
                            ("restos", rid),
                            {
                                "id": rid,
                                "pos": rpos,
                                "combustible": restos.get("combustible", 10),
                                "equipo": restos.get("equipo", self.letra),
                            },
                        )
                    else:
                        self._enviar_acl_por_helper(
                            api,
                            mem,
                            "rover",
                            "INFORM",
                            "resource-discovery",
                            f"restos_{rid}_{tick}",
                            {
                                "id": rid,
                                "pos": rpos,
                                "combustible": restos.get("combustible", 10),
                                "equipo": restos.get("equipo", self.letra),
                            },
                            asunto_legado="restos",
                            pos_ref=rpos,
                        )
            return None

        return None

    def _decidir_dron_explorador_p(
        self, unidad: UnidadVista, percepcion: Percepcion, mem: MemoriaAgente
    ) -> Tuple[Any, ...]:
        tick = percepcion.tick

        # Fase final: evitar gasto innecesario de batería
        if percepcion.fase_final:
            ev = self._evadir_tormenta_estatico(unidad.pos, mem, tick)
            if ev is not None:
                return ("mover", ev[0], ev[1])
            self._proponer_estado(mem, EstadoExplorador.RETORNANDO_BASE)
            return ("esperar",)

        if mem.waypoints is None:
            mem.waypoints = self._generar_waypoints_explorador_p(unidad)

        # Una vez completado el barrido completo del sector, modular cadencia
        # de patrulla para reducir consumo energético de exploradores
        self._proponer_estado(mem, EstadoExplorador.PATRULLANDO)
        wps = mem.waypoints
        destino = wps[mem.patrulla_idx % len(wps)]
        if distancia_chebyshev(unidad.pos, destino) <= 2:
            mem.patrulla_idx = (mem.patrulla_idx + 1) % len(wps)
            if mem.patrulla_idx == 0:
                mem.ciclo_patrulla_completo = True
            destino = wps[mem.patrulla_idx]

        dx, dy = self._paso_seguro(unidad.pos, destino, mem, tick)
        return ("mover", dx, dy)

    def _decidir_dron_recarga_p(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any, mem: MemoriaAgente
    ) -> Tuple[Any, ...]:
        tick = percepcion.tick
        if mem.rescate_actual:
            self._proponer_estado(mem, EstadoRecargador.EN_RESCATE)
            accion_auxilio = self._accion_dron_auxilio(unidad, percepcion, api, mem)
            if accion_auxilio is not None:
                return accion_auxilio

        # Si gastó su recargador o está en fase final sin misión: volver a base / esperar
        if unidad.carga_recarga <= 0:
            mem.rescate_actual = None
            self._proponer_estado(mem, EstadoRecargador.RETORNANDO_BASE)
            if percepcion.base_aliada_cerca:
                return ("recargar_en_base",)
            dest = self._punto_perimetro_base(unidad.pos, percepcion.base_pos)
            dx, dy = self._paso_seguro(unidad.pos, dest, mem, tick)
            return ("mover", dx, dy)

        if percepcion.fase_final:
            ev = self._evadir_tormenta_estatico(unidad.pos, mem, tick)
            if ev is not None:
                return ("mover", ev[0], ev[1])
            self._proponer_estado(mem, EstadoRecargador.EN_ESPERA)
            return ("esperar",)

        # Sin misión activa: permanecer cerca de base recargado, evadiendo tormenta T1
        self._proponer_estado(mem, EstadoRecargador.EN_ESPERA)
        if not percepcion.base_aliada_cerca:
            dest = self._punto_perimetro_base(unidad.pos, percepcion.base_pos)
            dx, dy = self._paso_seguro(unidad.pos, dest, mem, tick)
            return ("mover", dx, dy)

        if unidad.bateria < 95.0 or unidad.carga_recarga <= 0:
            return ("recargar_en_base",)

        ev = self._evadir_tormenta_estatico(unidad.pos, mem, tick, ancla=percepcion.base_pos)
        if ev is not None:
            return ("mover", ev[0], ev[1])

        return ("esperar",)

    def _decidir_rover_p(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any, mem: MemoriaAgente
    ) -> Tuple[Any, ...]:
        return self._decision_rover_energia(unidad, percepcion, mem)

    # -------------------------------------------------------------------------
    # Punto de entrada principal e instrumentación de latencia (Sesión 6)
    # -------------------------------------------------------------------------
    def decidir_unidad(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any
    ) -> Tuple[Any, ...]:
        t0 = time.perf_counter()
        try:
            if unidad.estado == "muerto":
                return ("esperar",)

            mem = self._obtener_memoria(unidad)

            # Sesión 1: Percepción y actualización de creencias individuales
            self._actualizar_percepcion_y_olvido(unidad, percepcion, mem)

            # Sesión 3 y 4: Recepción de mensajes FIPA-ACL y CNP
            self._preparar_auxilio(unidad, percepcion, api, mem)
            self._preparar_roles(unidad, percepcion, mem)
            self._preparar_reservas(unidad, percepcion, api, mem)
            self._preparar_contratos(unidad, percepcion, api, mem)
            self._procesar_mensajes_acl(unidad, percepcion, api, mem)
            self._avisar_y_acotar_memoria(unidad, percepcion, api, mem)

            # Sesión 4: Cierre de subastas CNP activas en el iniciador
            if mem.subastas_activas:
                self._adjudicar_subastas_cnp(unidad, percepcion, api, mem)

            # Sesión 5: Boletas pagadas y autoridad con vigencia.
            self._paso_gobierno(unidad, percepcion, api, mem)
            self._paso_difusion(unidad, percepcion, api, mem)
            unidad = self._vista_saldo_rol(unidad, mem)
            prioridad = self._prioridad_rol(unidad, percepcion, api, mem)
            if prioridad is not None:
                return self._accion_reservada(unidad, percepcion, api, mem, prioridad)

            accion_bat = self._manejar_bateria_baja_p(unidad, percepcion, api, mem)
            if accion_bat is not None:
                return self._accion_reservada(
                    unidad, percepcion, api, mem, accion_bat
                )

            accion_contrato = self._accion_contrato(unidad, percepcion, api, mem)
            if accion_contrato is not None:
                return self._accion_reservada(
                    unidad, percepcion, api, mem, accion_contrato
                )

            # Si está consumiendo carroña, terminar consumo
            if unidad.estado == "consumiendo":
                self._proponer_estado(mem, EstadoRover.CONSUMIENDO_CARRONA)
                return self._accion_reservada(
                    unidad, percepcion, api, mem, ("esperar",)
                )

            # Evaluación de restos y reportes FIPA-ACL/CNP
            accion_restos = self._evaluar_restos_y_reportar(unidad, percepcion, api, mem)
            if accion_restos is not None:
                return self._accion_reservada(
                    unidad, percepcion, api, mem, accion_restos
                )

            # Despacho por rol
            if unidad.tipo == "dron_explorador":
                return self._accion_reservada(
                    unidad, percepcion, api, mem, self._decidir_dron_explorador_p(unidad, percepcion, mem)
                )
            if unidad.tipo == "dron_recarga":
                return self._accion_reservada(
                    unidad, percepcion, api, mem, self._decidir_dron_recarga_p(unidad, percepcion, api, mem)
                )
            return self._accion_reservada(
                unidad, percepcion, api, mem, self._decidir_rover_p(unidad, percepcion, api, mem)
            )
        finally:
            dt_ms = (time.perf_counter() - t0) * 1000.0
            self.latencias_unidad_ms.append(dt_ms)
            t_cur = percepcion.tick
            self.latencias_turno_ms[t_cur] = self.latencias_turno_ms.get(t_cur, 0.0) + dt_ms

    # -------------------------------------------------------------------------
    # Sesión 6: Reporte de Profiling y Métricas Internas
    # -------------------------------------------------------------------------
    def obtener_resumen_profiling(self) -> Dict[str, Any]:
        turnos = sorted(self.latencias_turno_ms.values())
        if not turnos:
            return {"mean_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "max_ms": 0.0, "ticks": 0}
        n = len(turnos)
        return {
            "mean_ms": sum(turnos) / n,
            "p95_ms": turnos[min(n - 1, int(0.95 * (n - 1)))],
            "p99_ms": turnos[min(n - 1, int(0.99 * (n - 1)))],
            "max_ms": turnos[-1],
            "ticks": n,
            "comms": dict(self.stats_comms),
            "cnp": dict(self.stats_cnp),
            "consensos": sum(t.get("estado") == "elegida" for t in self.historial_consenso),
            "transiciones_fsm": len(self.transiciones_fsm),
        }
