# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared cues for the tablet's desktop trials."""
import math
import time


def boot_clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def cues_for(mode, duration, trial="baseline"):
    if mode == "brightness":
        if trial == "brightness-comparison":
            return [(duration * fraction, action) for fraction, action in
                    ((0.2, "cover"), (0.5, "slider-zero"), (0.7, "uncover"))]
        return [(duration / 4, "cover"), (duration / 2, "uncover")]
    if trial == "idle-comparison":
        return [(duration * 0.85, "touch")]
    if mode == "unlock":
        return [(5, "screen-off")]
    return []


def cue_text(mode, duration, elapsed, trial="baseline", *, locked=False):
    def countdown(end):
        return max(0, math.ceil(end - elapsed))

    if mode == "brightness":
        schedule = cues_for(mode, duration, trial)
        cover, uncover = schedule[0][0], schedule[-1][0]
        if trial == "brightness-comparison":
            zero = schedule[1][0]
            if cover + 2 <= elapsed < zero:
                return f"Tieni coperti entrambi i sensori. Porta la levetta a zero tra {countdown(zero)} s."
            if zero <= elapsed < uncover:
                return f"Porta la levetta a zero e richiudi il menu. Tieni coperti i sensori per {countdown(uncover)} s."
        if elapsed < cover:
            return f"Lascia fermo il cursore. Copri ENTRAMBI i sensori tra {countdown(cover)} s."
        if elapsed < uncover:
            action = "Copri ORA entrambi i sensori." if elapsed < cover + 2 else "Tieni coperti entrambi i sensori."
            return f"{action} Scoprili tra {countdown(uncover)} s."
        action = "Scopri ORA entrambi i sensori." if elapsed < uncover + 2 else "Lascia scoperti entrambi i sensori."
        return f"{action} Non toccare lo schermo. Fine tra {countdown(duration)} s."
    if mode == "unlock":
        [(off, _)] = cues_for(mode, duration)
        action = ("Scorri verso l’alto, aspetta cinque secondi alla richiesta della password e poi sblocca."
                  if trial == "auth-pause" else "Scorri verso l’alto e sblocca come al solito.")
        if locked:
            return action
        action = f"Poi riaccendi. {action}"
        if duration >= 60:
            action += " Ripeti per quattro cicli, poi lascia lo schermo acceso."
        if elapsed < off:
            return f"Spegni lo schermo tra {countdown(off)} s e lascialo spento cinque secondi. {action}"
        if elapsed < off + 2:
            return f"Spegni ora e conta fino a cinque. {action}"
        return None
    if trial == "idle-comparison":
        [(touch, _)] = cues_for(mode, duration, trial)
        if elapsed < 0:
            return f"Inizio tra {countdown(0)} s. Poi lascia lo schermo fermo fino al segnale."
        if elapsed < touch:
            return f"Non toccare lo schermo. Toccalo una volta tra {countdown(touch)} s."
        return "Tocca una volta un punto vuoto e guarda la risalita della luminosità."
    description = ("Attenuazione a riposo disattivata per la prova."
                   if mode == "idle-dim-preview" else "Controllo con le impostazioni abituali.")
    if elapsed < 0:
        return f"{description} Inizio tra {countdown(0)} s. Lascia fermo il cursore."
    return f"{description} Non toccare lo schermo."
