"""
equipoB.py
==========
Inteligencia autónoma de RAVAGERS para la Simulación Multiagente Competitiva
en Marte (60x45), heredando estrictamente de `EquipoBase` (`equipo_base.py`).

Estrategia principal — Blitz Central Agresivo + Encadenamiento 5/5:
  - 65% de los drones exploradores barren velozmente hacia la zona central
    disputada (30, 22) +/- 10 para localizar vetas ricas (3-5 u.), mientras
    35% cubre el cuadrante propio. Tras completar su barrido de 3 waypoints,
    modulan su cadencia para disparar el Ratio.
  - 60% de los rovers (Grupo Blitz) avanzan al anillo central (radio 6..13)
    para capturar vetas ricas antes que los rivales; 40% (Grupo Cuadrante)
    limpia el cuadrante propio con viajes cortos.
  - Encadenamiento agresivo 5/5 (radio Chebyshev <= 12) antes de retornar al
    perímetro de depósito (distancia_chebyshev <= 2 de base_pos).
  - FIPA-ACL ultra-ligero: solo reporta vetas ricas (>= 3 u., cooldown 220) y
    restos de rover (+20 u. cercanos, cooldown 260) por `api`, manteniendo la
    memoria espacial 100% aislada por agente (`_MemoriaRavager`).
"""

from __future__ import annotations

import heapq
import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from equipo_base import (
    GRID_H,
    GRID_W,
    UMBRAL_BATERIA_BAJA,
    EquipoBase,
    Percepcion,
    UnidadVista,
    clamp,
    distancia_chebyshev,
)

RADIO_VISION: Dict[str, int] = {
    "rover": 5,
    "dron_explorador": 9,
    "dron_recarga": 7,
}

TTL_HIELO = 125
TTL_RESTOS = 70
TTL_TORMENTA = 14
DECAY_LAMBDA = 0.015
MAX_EXPANSIONES_ASTAR = 24
UMBRAL_REPOSO_BASE = 140
UMBRAL_REPOSO_ROVER = 10
ELITE_ROVERS_COUNT = 6
ELITE_RECARGADORES_COUNT = 2


@dataclass
class _CreenciaHielo:
    pos: Tuple[int, int]
    cantidad: int
    tick_obs: int

    def confianza(self, tick_actual: int) -> float:
        return math.exp(-DECAY_LAMBDA * max(0, tick_actual - self.tick_obs))


@dataclass
class _CreenciaRestos:
    id: str
    pos: Tuple[int, int]
    combustible: int
    tick_obs: int


@dataclass
class _TrazaTormenta:
    fx: float
    fy: float
    vx: float
    vy: float
    radio: float
    tick_obs: int


@dataclass
class _MemoriaRavager:
    """Memoria espacial y de estado estrictamente privada para un agente."""

    uid: str
    tipo: str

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
    hielo: Dict[Tuple[int, int], _CreenciaHielo] = field(default_factory=dict)
    restos: Dict[str, _CreenciaRestos] = field(default_factory=dict)
    tormentas: List[_TrazaTormenta] = field(default_factory=list)
    waypoints: Optional[List[Tuple[int, int]]] = None
    patrulla_idx: int = 0
    ciclo_patrulla_completo: bool = False
    objetivo_hielo: Optional[Tuple[int, int]] = None
    objetivo_restos: Optional[Dict[str, Any]] = None
    rescate_actual: Optional[Dict[str, Any]] = None
    ticks_en_rescate: int = 0
    cooldowns: Dict[Any, int] = field(default_factory=dict)
    ultimo_ping_recarga: int = -999
    esperando_agree: bool = False
    en_reposo: bool = False
    modo_ultra_safe: bool = False
    hielo_depositado: int = 0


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

    def _preparar_reservas(self, unidad, percepcion, api, mem):
        tick = percepcion.tick
        mem.tick_reservas = tick
        mem.intencion_tarea = None
        mem.ocupados_reserva = None
        mem.competidores_reserva = [
            (a["id"], tuple(a["pos"])) for a in percepcion.aliados_visible
            if a["tipo"] == "rover" and a["estado"] == "activo"
            and a["bateria"] > UMBRAL_BATERIA_BAJA
        ]
        mem.contactos_reserva = [a["id"] for a in sorted(
            (a for a in percepcion.aliados_visible if a["id"] != unidad.id),
            key=lambda a: (distancia_chebyshev(unidad.pos, tuple(a["pos"])), a["id"]),
        )]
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
        rivales = [(distancia_chebyshev(unidad.pos, pos), unidad.id)]
        if mem.ocupados_reserva is None:
            mem.ocupados_reserva = {r["titular"] for r in mem.reservas_tareas.values()}
        for uid, posicion in mem.competidores_reserva:
            if uid not in mem.ocupados_reserva:
                rivales.append((distancia_chebyshev(posicion, pos), uid))
        return min(rivales)[1] == unidad.id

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

    def _accion_reservada(self, unidad, percepcion, api, mem, accion):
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
        stats = getattr(self, "stats_vickrey", None) or self.stats_cnp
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
        return ("mover", *self._paso_seguro(unidad.pos, pos, mem, percepcion.tick))


class EquipoB(_ReservasMixin, _RescatesMixin, EquipoBase):
    """
    Facción RAVAGERS: recolección masiva de hielo con Blitz Central Agresivo,
    encadenamiento 5/5, FIPA-ACL ultra-ligero y Modo Reposo de conservación.
    """

    _ontologia_auxilio = "rescue-ops"

    nombre: str = "RAVAGERS"

    def _subastar_auxilio(self, unidad, percepcion, api, mem, contenido):
        return None

    def __init__(self) -> None:
        super().__init__()
        self._agentes: Dict[str, _MemoriaRavager] = {}
        self.latencias_turno_ms: Dict[int, float] = {}
        self.mensajes_enviados: int = 0
        self._hielo_en_base: int = 0

    def inicializar(
        self,
        letra: str,
        base_pos: Tuple[int, int],
        grid_size: Tuple[int, int] = (GRID_W, GRID_H),
    ) -> None:
        super().inicializar(letra, base_pos, grid_size)
        self._agentes.clear()
        self.latencias_turno_ms.clear()
        self.mensajes_enviados = 0
        self._hielo_en_base = 0

    @staticmethod
    def _idx_uid(uid: str) -> int:
        try:
            return int(uid.split("_")[-1])
        except Exception:
            return abs(hash(uid)) % 100

    def _mem_privada(self, unidad: UnidadVista) -> _MemoriaRavager:
        if unidad.id not in self._agentes:
            self._agentes[unidad.id] = _MemoriaRavager(uid=unidad.id, tipo=unidad.tipo)
        return self._agentes[unidad.id]

    # -------------------------------------------------------------------------
    # Percepción, actualización de creencias y olvido por agente
    # -------------------------------------------------------------------------
    def _actualizar_percepcion(
        self, unidad: UnidadVista, percepcion: Percepcion, mem: _MemoriaRavager
    ) -> None:
        tick = percepcion.tick
        rv = RADIO_VISION.get(unidad.tipo, 5)
        ux, uy = unidad.pos

        hielo_vis: Set[Tuple[int, int]] = set()
        for hx, hy, cant in percepcion.hielo_visible:
            if cant > 0:
                pos = (hx, hy)
                hielo_vis.add(pos)
                mem.hielo[pos] = _CreenciaHielo(pos=pos, cantidad=cant, tick_obs=tick)

        borrar_h = [
            pos
            for pos, cr in mem.hielo.items()
            if (max(abs(pos[0] - ux), abs(pos[1] - uy)) <= rv and pos not in hielo_vis)
            or (tick - cr.tick_obs > TTL_HIELO)
            or (cr.confianza(tick) < 0.14)
        ]
        for pos in borrar_h:
            mem.hielo.pop(pos, None)
            if mem.objetivo_hielo == pos:
                mem.objetivo_hielo = None

        restos_vis: Set[str] = set()
        for r in percepcion.restos_visible:
            rid = r["id"]
            rpos = tuple(r["pos"])
            restos_vis.add(rid)
            mem.restos[rid] = _CreenciaRestos(
                id=rid,
                pos=rpos,
                combustible=int(r.get("combustible", 10)),
                tick_obs=tick,
            )

        borrar_r = [
            rid
            for rid, cr in mem.restos.items()
            if (max(abs(cr.pos[0] - ux), abs(cr.pos[1] - uy)) <= rv and rid not in restos_vis)
            or (tick - cr.tick_obs > TTL_RESTOS)
        ]
        for rid in borrar_r:
            mem.restos.pop(rid, None)
            if mem.objetivo_restos and mem.objetivo_restos.get("id") == rid:
                mem.objetivo_restos = None

        # Actualizar trazas de tormentas con velocidad estimada
        prev_t = [t for t in mem.tormentas if tick - t.tick_obs <= TTL_TORMENTA]
        nuevas_t: List[_TrazaTormenta] = []
        usadas: Set[int] = set()
        for tx, ty, rad in percepcion.tormentas_visible:
            mejor_i, mejor_d = -1, 6.5
            for i, pt in enumerate(prev_t):
                if i in usadas:
                    continue
                d = math.hypot(tx - pt.fx, ty - pt.fy)
                if d < mejor_d:
                    mejor_d, mejor_i = d, i
            vx, vy = 0.0, 0.0
            if mejor_i >= 0:
                usadas.add(mejor_i)
                pt = prev_t[mejor_i]
                dt = max(1, tick - pt.tick_obs)
                vx = clamp((tx - pt.fx) / dt, -1.5, 1.5)
                vy = clamp((ty - pt.fy) / dt, -1.5, 1.5)
            nuevas_t.append(_TrazaTormenta(fx=tx, fy=ty, vx=vx, vy=vy, radio=rad, tick_obs=tick))

        for i, pt in enumerate(prev_t):
            if i not in usadas and tick - pt.tick_obs <= 6:
                nuevas_t.append(
                    _TrazaTormenta(
                        fx=clamp(pt.fx + pt.vx, 0.0, self.grid_size[0] - 1.0),
                        fy=clamp(pt.fy + pt.vy, 0.0, self.grid_size[1] - 1.0),
                        vx=pt.vx,
                        vy=pt.vy,
                        radio=pt.radio,
                        tick_obs=pt.tick_obs,
                    )
                )
        mem.tormentas = nuevas_t

    # -------------------------------------------------------------------------
    # Comunicación FIPA-ACL ultra-ligera
    # -------------------------------------------------------------------------
    def _puede_emitir(self, mem: _MemoriaRavager, clave: Any, tick: int, cooldown: int) -> bool:
        ultimo = mem.cooldowns.get(clave, -9999)
        if tick - ultimo < cooldown:
            return False
        mem.cooldowns[clave] = tick
        return True

    def _enviar_acl_directo(
        self,
        api: Any,
        mem: _MemoriaRavager,
        dest_id: str,
        performative: str,
        ontology: str,
        conv_id: str,
        content: Dict[str, Any],
    ) -> bool:
        if not self._permite_envio_auxilio(mem, ontology, content):
            return False
        datos = {
            "performative": performative,
            "sender": mem.uid,
            "conversation_id": conv_id,
            "ontology": ontology,
            "content": content,
            **{k: v for k, v in content.items() if k in ("pos", "cantidad", "id", "rover_id")},
        }
        ok = api.enviar_mensaje(dest_id, f"{ontology}:{performative}", datos)
        if ok:
            self._contar_envio_auxilio(mem, ontology, content)
            self.mensajes_enviados += 1
        return ok

    def _procesar_mensajes(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any, mem: _MemoriaRavager
    ) -> None:
        tick = percepcion.tick
        for msg in percepcion.mensajes:
            emisor = msg.get("emisor_id", "")
            datos = msg.get("datos", {})
            perf = datos.get("performative", "INFORM")
            ont = datos.get("ontology", "resource-discovery")
            conv_id = datos.get("conversation_id", f"msg_{tick}")
            content = datos.get("content", datos)

            if ont == "resource-discovery" and perf == "INFORM":
                if "cantidad" in content and "pos" in content:
                    pos = tuple(content["pos"])
                    cant = int(content["cantidad"])
                    mem.hielo[pos] = _CreenciaHielo(pos=pos, cantidad=cant, tick_obs=tick)
                    if (
                        unidad.tipo == "rover"
                        and mem.objetivo_hielo is None
                        and unidad.carga < unidad.capacidad
                    ):
                        mem.objetivo_hielo = pos
                elif "id" in content and "pos" in content:
                    rid = content["id"]
                    rpos = tuple(content["pos"])
                    mem.restos[rid] = _CreenciaRestos(
                        id=rid,
                        pos=rpos,
                        combustible=int(content.get("combustible", 10)),
                        tick_obs=tick,
                    )
                    if (
                        unidad.tipo == "rover"
                        and mem.objetivo_restos is None
                        and unidad.bateria < 78.0
                        and unidad.carga == 0
                    ):
                        mem.objetivo_restos = {"id": rid, "pos": rpos}

            elif ont == self._ontologia_auxilio:
                self._recibir_auxilio(
                    unidad, percepcion, api, mem, emisor, perf, conv_id, content
                )

    def _punto_perimetro_base(self, pos: Tuple[int, int], base_pos: Tuple[int, int]) -> Tuple[int, int]:
        w, h = self.grid_size
        bx, by = base_pos
        tx = int(clamp(pos[0], bx - 2, bx + 2))
        ty = int(clamp(pos[1], by - 2, by + 2))
        return (int(clamp(tx, 0, w - 1)), int(clamp(ty, 0, h - 1)))

    def _riesgo_tormenta_segmento(
        self, origen: Tuple[int, int], destino: Tuple[int, int], mem: _MemoriaRavager, tick: int
    ) -> float:
        if not mem.tormentas:
            return 0.0
        pasos = max(1, distancia_chebyshev(origen, destino))
        muestras = min(4, pasos)
        riesgo = 0.0
        for i in range(1, muestras + 1):
            alpha = i / muestras
            mx = origen[0] + (destino[0] - origen[0]) * alpha
            my = origen[1] + (destino[1] - origen[1]) * alpha
            for t in mem.tormentas:
                if tick - t.tick_obs <= TTL_TORMENTA:
                    tx = t.fx + t.vx * min(3, i)
                    ty = t.fy + t.vy * min(3, i)
                    d = math.hypot(mx - tx, my - ty)
                    if d <= t.radio + 0.7:
                        riesgo += 1.0 + (t.radio + 0.7 - d) * 0.35
        return riesgo

    def _paso_seguro(
        self, origen: Tuple[int, int], destino: Tuple[int, int], mem: _MemoriaRavager, tick: int
    ) -> Tuple[int, int]:
        if origen == destino:
            return (0, 0)

        w, h = self.grid_size
        dx_dir = 0 if destino[0] == origen[0] else (1 if destino[0] > origen[0] else -1)
        dy_dir = 0 if destino[1] == origen[1] else (1 if destino[1] > origen[1] else -1)
        paso_recto = (origen[0] + dx_dir, origen[1] + dy_dir)

        cerca_torm = any(
            (tick - t.tick_obs <= TTL_TORMENTA)
            and (
                math.hypot(origen[0] - t.fx, origen[1] - t.fy) <= t.radio + 3.5
                or math.hypot(paso_recto[0] - t.fx, paso_recto[1] - t.fy) <= t.radio + 2.5
            )
            for t in mem.tormentas
        )
        if not cerca_torm:
            return (dx_dir, dy_dir)

        abierto: List[Tuple[float, float, Tuple[int, int]]] = []
        heapq.heappush(abierto, (float(distancia_chebyshev(origen, destino)), 0.0, origen))
        g_cost: Dict[Tuple[int, int], float] = {origen: 0.0}
        vino_de: Dict[Tuple[int, int], Tuple[int, int]] = {}
        cerrados: Set[Tuple[int, int]] = set()
        mejor_nodo = origen
        mejor_h = float(distancia_chebyshev(origen, destino))

        expansiones = 0
        while abierto and expansiones < MAX_EXPANSIONES_ASTAR:
            _, g_act, actual = heapq.heappop(abierto)
            if actual in cerrados:
                continue
            cerrados.add(actual)
            expansiones += 1

            h_act = float(distancia_chebyshev(actual, destino))
            if h_act < mejor_h and actual != origen:
                mejor_h = h_act
                mejor_nodo = actual
            if actual == destino:
                mejor_nodo = actual
                break

            ax, ay = actual
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nx, ny = ax + dx, ay + dy
                    if not (0 <= nx < w and 0 <= ny < h):
                        continue
                    nxt = (nx, ny)
                    if nxt in cerrados:
                        continue
                    paso_c = 1.0
                    for t in mem.tormentas:
                        if tick - t.tick_obs <= TTL_TORMENTA:
                            d_t = math.hypot(nx - (t.fx + t.vx), ny - (t.fy + t.vy))
                            if d_t <= t.radio + 0.8:
                                paso_c += 12.0 + (t.radio + 1.0 - d_t) * 2.0
                    ng = g_act + paso_c
                    if ng < g_cost.get(nxt, float("inf")):
                        g_cost[nxt] = ng
                        vino_de[nxt] = actual
                        heapq.heappush(abierto, (ng + float(distancia_chebyshev(nxt, destino)), ng, nxt))

        if mejor_nodo != origen and mejor_nodo in vino_de:
            curr = mejor_nodo
            while vino_de.get(curr) != origen and curr in vino_de:
                curr = vino_de[curr]
            if vino_de.get(curr) == origen:
                return (curr[0] - origen[0], curr[1] - origen[1])

        return (dx_dir, dy_dir)

    def _evadir_tormenta_estatico(
        self, pos: Tuple[int, int], mem: _MemoriaRavager, tick: int, ancla: Optional[Tuple[int, int]] = None
    ) -> Optional[Tuple[int, int]]:
        en_peligro = any(
            math.hypot(pos[0] - t.fx, pos[1] - t.fy) <= t.radio + 0.5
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
                sc = d_min * 4.0 - (distancia_chebyshev((nx, ny), ancla) * 0.35 if ancla else 0.0)
                if sc > mejor_score:
                    mejor_score = sc
                    mejor_paso = (dx, dy)
        return mejor_paso

    # -------------------------------------------------------------------------
    # Mecánicas obligatorias y lógica por rol
    # -------------------------------------------------------------------------
    def _manejar_bateria_baja_r(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any, mem: _MemoriaRavager
    ) -> Optional[Tuple[Any, ...]]:
        tick = percepcion.tick
        if unidad.tipo == "rover":
            if unidad.estado == "esperando_recarga" or unidad.bateria <= UMBRAL_BATERIA_BAJA:
                self._solicitar_auxilio(unidad, percepcion, api, mem)
                if unidad.estado != "esperando_recarga":
                    return ("solicitar_recarga",)
                return ("esperar",)
            return None

        if unidad.bateria <= UMBRAL_BATERIA_BAJA:

            if percepcion.base_aliada_cerca:
                return ("recargar_en_base",)
            dest = self._punto_perimetro_base(unidad.pos, percepcion.base_pos)
            dx, dy = self._paso_seguro(unidad.pos, dest, mem, tick)
            return ("mover", dx, dy)
        return None

    def _reportar_y_evaluar_restos(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any, mem: _MemoriaRavager
    ) -> Optional[Tuple[Any, ...]]:
        tick = percepcion.tick

        # FIPA-ACL ultra-ligero en drones: solo vetas ricas (>= 3) o restos de rover cercanos
        if unidad.tipo in ("dron_explorador", "dron_recarga"):
            if percepcion.hielo_visible and not percepcion.fase_final:
                ricas = sorted(
                    [h for h in percepcion.hielo_visible if h[2] >= 3],
                    key=lambda h: (-h[2], distancia_chebyshev(unidad.pos, (h[0], h[1]))),
                )
                for hx, hy, cant in ricas:
                    pos = (hx, hy)
                    if self._puede_emitir(mem, ("hielo", pos), tick, cooldown=220):
                        datos = {
                            "performative": "INFORM",
                            "sender": unidad.id,
                            "conversation_id": f"ice_{hx}_{hy}_{tick}",
                            "ontology": "resource-discovery",
                            "content": {"pos": pos, "cantidad": cant},
                            "pos": pos,
                            "cantidad": cant,
                        }
                        if api.enviar_a_rover_ocioso_cercano("resource-discovery:INFORM", datos, pos_ref=pos):
                            self.mensajes_enviados += 1
                        break

            if percepcion.restos_visible and not percepcion.fase_final:
                restos = max(percepcion.restos_visible, key=lambda r: r.get("combustible", 10))
                rid = restos["id"]
                rpos = tuple(restos["pos"])
                comb = int(restos.get("combustible", 10))
                if (
                    comb >= 20
                    and distancia_chebyshev(rpos, percepcion.base_pos) <= 32
                    and self._puede_emitir(mem, ("restos", rid), tick, cooldown=260)
                ):
                    datos = {
                        "performative": "INFORM",
                        "sender": unidad.id,
                        "conversation_id": f"restos_{rid}_{tick}",
                        "ontology": "resource-discovery",
                        "content": {"id": rid, "pos": rpos, "combustible": comb},
                        "id": rid,
                        "pos": rpos,
                    }
                    if api.enviar_a_rover_ocioso_cercano("resource-discovery:INFORM", datos, pos_ref=rpos):
                        self.mensajes_enviados += 1
            return None

        # Rover: consumo/transferencia de restos cercanos sin enviar spam
        if not percepcion.restos_visible or percepcion.fase_final:
            return None

        restos = max(percepcion.restos_visible, key=lambda r: r.get("combustible", 10))
        rid = restos["id"]
        rpos = tuple(restos["pos"])

        aliado_critico = None
        for al in percepcion.aliados_visible:
            if (
                al["id"] != unidad.id
                and (al["estado"] == "esperando_recarga" or al["bateria"] < 60.0)
                and distancia_chebyshev(unidad.pos, tuple(al["pos"])) <= 7
            ):
                aliado_critico = al
                break

        if (unidad.bateria < 78.0 or aliado_critico is not None) and distancia_chebyshev(unidad.pos, rpos) <= 1:
            if unidad.bateria >= 80.0 and aliado_critico is not None:
                return ("consumir_restos", rid, ("transferir", aliado_critico["id"]))
            return ("consumir_restos", rid, "propia")

        return None

    def _generar_waypoints_blitz(self, unidad: UnidadVista) -> List[Tuple[int, int]]:
        """
        65% de los exploradores barren rápidamente el núcleo central disputado (30, 22);
        35% asegura el cuadrante propio con barrido compacto de 3 waypoints.
        """
        w, h = self.grid_size
        idx = self._idx_uid(unidad.id)
        cx, cy = w // 2, h // 2
        bx, by = self.base_pos

        if idx % 20 < 13:  # ~65% Grupo Blitz Central
            ang = ((idx % 10) / 10.0) * math.tau
            rx, ry = 8, 6
            p1 = (int(clamp(cx + math.cos(ang) * rx, 6, w - 7)), int(clamp(cy + math.sin(ang) * ry, 6, h - 7)))
            p2 = (int(clamp(cx - math.cos(ang) * rx, 6, w - 7)), int(clamp(cy - math.sin(ang) * ry, 6, h - 7)))
            p3 = (int(clamp((bx + cx) * 0.5 + (idx % 3 - 1) * 4, 6, w - 7)), int(clamp((by + cy) * 0.5, 6, h - 7)))
            wps = [p3, p1, p2]
        else:  # ~35% Grupo Cuadrante Propio
            x_min = 4 if bx < w // 2 else w // 2
            x_max = w // 2 if bx < w // 2 else w - 5
            y_min = 4 if by < h // 2 else h // 2
            y_max = h // 2 if by < h // 2 else h - 5
            slot = idx % 4
            mx = int(x_min + (x_max - x_min) * (0.28 + 0.45 * (slot % 2)))
            my = int(y_min + (y_max - y_min) * (0.28 + 0.45 * (slot // 2)))
            wps = [
                (mx, my),
                (int(clamp(mx + 8, x_min, x_max)), my),
                (mx, int(clamp(my + 7, y_min, y_max))),
            ]
        wps.sort(key=lambda p: distancia_chebyshev(self.base_pos, p))
        return wps

    def _decidir_explorador(
        self, unidad: UnidadVista, percepcion: Percepcion, mem: _MemoriaRavager
    ) -> Tuple[Any, ...]:
        tick = percepcion.tick
        if percepcion.fase_final:
            ev = self._evadir_tormenta_estatico(unidad.pos, mem, tick)
            if ev is not None:
                return ("mover", ev[0], ev[1])
            return ("esperar",)

        if mem.waypoints is None:
            mem.waypoints = self._generar_waypoints_blitz(unidad)

        if mem.ciclo_patrulla_completo:
            if tick >= 260 or tick % 5 != 0:
                ev = self._evadir_tormenta_estatico(unidad.pos, mem, tick)
                if ev is not None:
                    return ("mover", ev[0], ev[1])
                return ("esperar",)

        wps = mem.waypoints
        dest = wps[mem.patrulla_idx % len(wps)]
        if distancia_chebyshev(unidad.pos, dest) <= 2:
            mem.patrulla_idx = (mem.patrulla_idx + 1) % len(wps)
            if mem.patrulla_idx == 0:
                mem.ciclo_patrulla_completo = True
            dest = wps[mem.patrulla_idx]

        dx, dy = self._paso_seguro(unidad.pos, dest, mem, tick)
        return ("mover", dx, dy)

    def _decidir_recargador(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any, mem: _MemoriaRavager
    ) -> Tuple[Any, ...]:
        tick = percepcion.tick
        if mem.rescate_actual:
            accion_auxilio = self._accion_dron_auxilio(unidad, percepcion, api, mem)
            if accion_auxilio is not None:
                return accion_auxilio

        if unidad.carga_recarga <= 0:
            mem.rescate_actual = None
            if percepcion.base_aliada_cerca:
                return ("recargar_en_base",)
            dest = self._punto_perimetro_base(unidad.pos, percepcion.base_pos)
            dx, dy = self._paso_seguro(unidad.pos, dest, mem, tick)
            return ("mover", dx, dy)

        if percepcion.fase_final:
            ev = self._evadir_tormenta_estatico(unidad.pos, mem, tick)
            if ev is not None:
                return ("mover", ev[0], ev[1])
            return ("esperar",)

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

    def _depositar_y_contabilizar(
        self, unidad: UnidadVista, mem: _MemoriaRavager
    ) -> Tuple[str]:
        if unidad.carga > 0:
            mem.hielo_depositado += unidad.carga
            self._hielo_en_base += unidad.carga
        if mem.hielo_depositado >= UMBRAL_REPOSO_ROVER or self._hielo_en_base >= UMBRAL_REPOSO_BASE:
            if self._idx_uid(unidad.id) < ELITE_ROVERS_COUNT:
                mem.modo_ultra_safe = True
            else:
                mem.en_reposo = True
        return ("depositar",)

    def _decidir_rover(
        self, unidad: UnidadVista, percepcion: Percepcion, mem: _MemoriaRavager
    ) -> Tuple[Any, ...]:
        tick = percepcion.tick

        if percepcion.fase_final:
            if unidad.carga > 0:
                if percepcion.base_aliada_cerca:
                    return self._depositar_y_contabilizar(unidad, mem)
                dest = self._punto_perimetro_base(unidad.pos, percepcion.base_pos)
                dx, dy = self._paso_seguro(unidad.pos, dest, mem, tick)
                return ("mover", dx, dy)
            ev = self._evadir_tormenta_estatico(unidad.pos, mem, tick)
            if ev is not None:
                return ("mover", ev[0], ev[1])
            return ("esperar",)

        if unidad.carga >= unidad.capacidad:
            mem.objetivo_hielo = None
            if percepcion.base_aliada_cerca:
                return self._depositar_y_contabilizar(unidad, mem)
            dest = self._punto_perimetro_base(unidad.pos, percepcion.base_pos)
            dx, dy = self._paso_seguro(unidad.pos, dest, mem, tick)
            return ("mover", dx, dy)

        # Extracción instantánea gratuita (0% batería)
        for hx, hy, cant in percepcion.hielo_visible:
            if (hx, hy) == unidad.pos and cant > 0 and unidad.carga < unidad.capacidad:
                return ("extraer",)

        # Selección de mejor objetivo por utilidad enfocada en recolección masiva 5/5
        cap_libre = max(0, unidad.capacidad - unidad.carga)
        es_encadenado = unidad.carga > 0
        mejor_u = -float("inf")
        mejor_tipo: Optional[str] = None
        mejor_target: Any = None

        for pos, cr in mem.hielo.items():
            if not self._puede_reservar(unidad, percepcion, mem, ("hielo", pos), pos):
                if mem.objetivo_hielo == pos:
                    mem.objetivo_hielo = None
                continue
            # Anti-duplicación local en vetas pequeñas
            if cr.cantidad <= 2 and pos != mem.objetivo_hielo:
                mi_d = distancia_chebyshev(unidad.pos, pos)
                if any(
                    al["tipo"] == "rover"
                    and al["estado"] == "activo"
                    and distancia_chebyshev(tuple(al["pos"]), pos) + 1 < mi_d
                    for al in percepcion.aliados_visible
                ):
                    continue

            d_ida = distancia_chebyshev(unidad.pos, pos)
            if es_encadenado and d_ida > 12:
                continue
            d_vuelta = max(0, distancia_chebyshev(pos, percepcion.base_pos) - 2)
            r_torm = self._riesgo_tormenta_segmento(unidad.pos, pos, mem, tick)

            if mem.modo_ultra_safe:
                # Escuadrón élite ultra-safe: solo actúa si mejora estrictamente el Ratio y tiene batería holgada
                if unidad.carga == 0 and unidad.bateria < 50.0:
                    continue
                conf = cr.confianza(tick)
                if r_torm > 0.0 or conf < 0.60 or (d_ida + d_vuelta) > 28:
                    continue
                if unidad.bateria - (d_ida + d_vuelta) < UMBRAL_BATERIA_BAJA + 18.0:
                    continue
                extraible_est = min(cr.cantidad, cap_libre) * conf
                d_ret_actual = max(0, distancia_chebyshev(unidad.pos, percepcion.base_pos) - 2)
                costo_marginal = max(
                    1,
                    d_ida + (d_vuelta if unidad.carga == 0 else max(0, d_vuelta - d_ret_actual)),
                )
                if (extraible_est / costo_marginal) < 0.12:
                    continue
            else:
                if unidad.bateria - (d_ida + d_vuelta) < UMBRAL_BATERIA_BAJA + 4.0:
                    continue

            extraible = min(cr.cantidad, cap_libre)
            u_val = (
                4.8 * extraible * cr.confianza(tick) * (1.45 if es_encadenado else 1.0)
                - 0.30 * (d_ida + (0.20 if es_encadenado else 0.35) * d_vuelta)
                - 2.6 * r_torm
            )
            if u_val > mejor_u:
                mejor_u = u_val
                mejor_tipo = "hielo"
                mejor_target = pos

        if unidad.carga == 0 and unidad.bateria < 78.0 and not mem.modo_ultra_safe:
            for rid, cr in mem.restos.items():
                if not self._puede_reservar(unidad, percepcion, mem, ("restos", rid), cr.pos):
                    continue
                d_ida = distancia_chebyshev(unidad.pos, cr.pos)
                r_torm = self._riesgo_tormenta_segmento(unidad.pos, cr.pos, mem, tick)
                u_val = 2.0 * (cr.combustible / 10.0) - 0.32 * d_ida - 2.6 * r_torm
                if u_val > mejor_u:
                    mejor_u = u_val
                    mejor_tipo = "restos"
                    mejor_target = {"id": rid, "pos": cr.pos}

        if unidad.carga > 0:
            if mejor_tipo == "hielo" and mejor_u > 0.8:
                mem.objetivo_hielo = mejor_target
                mem.intencion_tarea = (("hielo", mejor_target), mejor_target)
                dx, dy = self._paso_seguro(unidad.pos, mejor_target, mem, tick)
                return ("mover", dx, dy)
            if percepcion.base_aliada_cerca:
                return self._depositar_y_contabilizar(unidad, mem)
            dest = self._punto_perimetro_base(unidad.pos, percepcion.base_pos)
            dx, dy = self._paso_seguro(unidad.pos, dest, mem, tick)
            return ("mover", dx, dy)

        if mejor_tipo == "restos" and mejor_target is not None and mejor_u > 0.0:
            mem.intencion_tarea = (("restos", mejor_target["id"]), tuple(mejor_target["pos"]))
            r_id = mejor_target["id"]
            r_pos = tuple(mejor_target["pos"])
            if distancia_chebyshev(unidad.pos, r_pos) <= 1:
                return ("consumir_restos", r_id, "propia")
            dx, dy = self._paso_seguro(unidad.pos, r_pos, mem, tick)
            return ("mover", dx, dy)

        if mejor_tipo == "hielo" and mejor_target is not None:
            mem.objetivo_hielo = mejor_target
            mem.intencion_tarea = (("hielo", mejor_target), mejor_target)
            dx, dy = self._paso_seguro(unidad.pos, mejor_target, mem, tick)
            return ("mover", dx, dy)

        # Despliegue Blitz Central Agresivo (60% centro disputado, 40% cuadrante propio)
        if tick < 200 and not mem.modo_ultra_safe:
            idx = self._idx_uid(unidad.id)
            w, h = percepcion.grid_size
            bx, by = percepcion.base_pos
            if idx % 10 < 6:  # 60% Grupo Blitz al anillo central
                ang = ((idx % 12) / 12.0) * math.tau
                rad = 6 + (idx % 4) * 2
                tx = int(clamp(w * 0.5 + math.cos(ang) * rad, 5, w - 6))
                ty = int(clamp(h * 0.5 + math.sin(ang) * (rad * 0.8), 5, h - 6))
            else:  # 40% Grupo Cuadrante
                dir_x = 1 if bx < w // 2 else -1
                dir_y = 1 if by < h // 2 else -1
                rad = 10 + (idx % 4) * 4
                ang = ((idx % 8) / 7.0) * (math.pi * 0.46)
                tx = int(clamp(bx + dir_x * math.cos(ang) * rad, 3, w - 4))
                ty = int(clamp(by + dir_y * math.sin(ang) * rad, 3, h - 4))
            if distancia_chebyshev(unidad.pos, (tx, ty)) > 2:
                dx, dy = self._paso_seguro(unidad.pos, (tx, ty), mem, tick)
                return ("mover", dx, dy)

        ev = self._evadir_tormenta_estatico(unidad.pos, mem, tick)
        if ev is not None:
            return ("mover", ev[0], ev[1])
        return ("esperar",)

    # -------------------------------------------------------------------------
    # Punto de entrada principal
    # -------------------------------------------------------------------------
    def decidir_unidad(
        self, unidad: UnidadVista, percepcion: Percepcion, api: Any
    ) -> Tuple[Any, ...]:
        t0 = time.perf_counter()
        try:
            if unidad.estado == "muerto":
                return ("esperar",)

            mem = self._mem_privada(unidad)
            self._actualizar_percepcion(unidad, percepcion, mem)
            self._preparar_auxilio(unidad, percepcion, api, mem)
            self._preparar_reservas(unidad, percepcion, api, mem)
            self._procesar_mensajes(unidad, percepcion, api, mem)

            accion_bat = self._manejar_bateria_baja_r(unidad, percepcion, api, mem)
            if accion_bat is not None:
                return self._accion_reservada(
                    unidad, percepcion, api, mem, accion_bat
                )

            if unidad.estado == "consumiendo":
                return self._accion_reservada(
                    unidad, percepcion, api, mem, ("esperar",)
                )

            # Activación de Modo Reposo tras alcanzar cuota (conservando escuadrón élite ultra-safe)
            idx_u = self._idx_uid(unidad.id)
            if percepcion.base_aliada_cerca and self._hielo_en_base >= UMBRAL_REPOSO_BASE:
                if unidad.tipo == "rover" and idx_u < ELITE_ROVERS_COUNT:
                    mem.modo_ultra_safe = True
                elif unidad.tipo == "dron_recarga" and idx_u < ELITE_RECARGADORES_COUNT:
                    mem.en_reposo = False
                else:
                    mem.en_reposo = True
            if unidad.tipo == "rover" and mem.hielo_depositado >= UMBRAL_REPOSO_ROVER and unidad.carga == 0:
                if idx_u < ELITE_ROVERS_COUNT:
                    mem.modo_ultra_safe = True
                else:
                    mem.en_reposo = True
            if unidad.tipo == "dron_explorador" and mem.ciclo_patrulla_completo and percepcion.tick >= 200:
                mem.en_reposo = True

            if mem.en_reposo:
                if unidad.tipo == "rover" and unidad.carga > 0:
                    if percepcion.base_aliada_cerca:
                        return self._accion_reservada(
                            unidad, percepcion, api, mem, self._depositar_y_contabilizar(unidad, mem)
                        )
                    dest = self._punto_perimetro_base(unidad.pos, percepcion.base_pos)
                    dx, dy = self._paso_seguro(unidad.pos, dest, mem, percepcion.tick)
                    return self._accion_reservada(
                        unidad, percepcion, api, mem, ("mover", dx, dy)
                    )
                # Evasión mínima solo si una tormenta entra exactamente encima
                en_torm = any(
                    math.hypot(unidad.pos[0] - t.fx, unidad.pos[1] - t.fy) <= t.radio + 0.3
                    for t in mem.tormentas
                    if percepcion.tick - t.tick_obs <= TTL_TORMENTA
                )
                if en_torm:
                    ev = self._evadir_tormenta_estatico(unidad.pos, mem, percepcion.tick)
                    if ev is not None:
                        return self._accion_reservada(
                            unidad, percepcion, api, mem, ("mover", ev[0], ev[1])
                        )
                return self._accion_reservada(
                    unidad, percepcion, api, mem, ("esperar",)
                )

            if not mem.modo_ultra_safe:
                accion_restos = self._reportar_y_evaluar_restos(unidad, percepcion, api, mem)
                if accion_restos is not None:
                    return self._accion_reservada(
                        unidad, percepcion, api, mem, accion_restos
                    )

            if unidad.tipo == "dron_explorador":
                return self._accion_reservada(
                    unidad, percepcion, api, mem, self._decidir_explorador(unidad, percepcion, mem)
                )
            if unidad.tipo == "dron_recarga":
                return self._accion_reservada(
                    unidad, percepcion, api, mem, self._decidir_recargador(unidad, percepcion, api, mem)
                )
            return self._accion_reservada(
                unidad, percepcion, api, mem, self._decidir_rover(unidad, percepcion, mem)
            )
        finally:
            dt_ms = (time.perf_counter() - t0) * 1000.0
            t_cur = percepcion.tick
            self.latencias_turno_ms[t_cur] = self.latencias_turno_ms.get(t_cur, 0.0) + dt_ms

    def obtener_resumen_profiling(self) -> Dict[str, Any]:
        turnos = sorted(self.latencias_turno_ms.values())
        if not turnos:
            return {"mean_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "max_ms": 0.0, "mensajes": self.mensajes_enviados}
        n = len(turnos)
        return {
            "mean_ms": sum(turnos) / n,
            "p95_ms": turnos[min(n - 1, int(0.95 * (n - 1)))],
            "p99_ms": turnos[min(n - 1, int(0.99 * (n - 1)))],
            "max_ms": turnos[-1],
            "mensajes": self.mensajes_enviados,
        }
