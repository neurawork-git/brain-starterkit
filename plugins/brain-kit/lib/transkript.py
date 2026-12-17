"""Auszug aus einem Sitzungstranskript: letzte Turns, geschwärzt, im Zustandsordner.

Gemeinsam für `hooks/capture.py` (PreCompact, läuft synchron) und `engine/flush.py`
(SessionEnd, läuft losgelöst: der Hook selbst hat nur 1,5 Sekunden).

Je Sitzung wird in `<Zustand>/captured.json` gemerkt, wie viele Turns schon gesichert
sind. Ein zweiter Lauf derselben Sitzung (`/compact`, dann `/exit`; `claude --resume`
und gleich wieder beenden) sichert nur, was seither dazukam, statt dieselben letzten
30 Turns noch einmal anzuhängen.

Die Position rückt erst vor, wenn der Ertrag des Auszugs im Tageslog steht oder es nichts
zu sichern gab (`uebernimm_position`, aufgerufen von `engine/flush.py`). Bis dahin liegt
sie neben dem Auszug (`<auszug>.pos`): Scheitert das Sichern, geht der Teil nicht verloren.
Läuft ein zweiter Lauf, bevor der erste fertig ist, kann ein Stück doppelt im Tageslog
stehen; das ist gewollt, weil Doppeltes die Verdichtung zusammenführt und Verlorenes
niemand wiederfindet.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import kitconfig
from mask import lade_sperrliste, maskiere

MAX_TURNS = 30
MAX_ZEICHEN = 15_000
# Neue Turns, die mindestens vorliegen müssen. Beim Sitzungsende zählen nur Eingaben des
# Menschen: Ein Aufruf über `claude -p` hat genau eine, und nicht-interaktive Läufe sollen
# keinen Modellaufruf je Skriptdurchlauf auslösen.
MIN_TURNS = {"end": 2, "compact": 5}
STAND = "captured.json"


def ziehe_turns(transkript: Path) -> list[tuple[str, str]]:
    """Alle Turns eines JSONL-Transkripts als (Rolle, Text). Nur Text, keine Werkzeugblöcke."""
    turns: list[tuple[str, str]] = []
    with transkript.open(encoding="utf-8", errors="replace") as f:
        for zeile in f:
            zeile = zeile.strip()
            if not zeile:
                continue
            try:
                eintrag = json.loads(zeile)
            except json.JSONDecodeError:
                continue
            msg = eintrag.get("message")
            if isinstance(msg, dict):
                rolle, inhalt = msg.get("role", ""), msg.get("content", "")
            else:
                rolle, inhalt = eintrag.get("role", ""), eintrag.get("content", "")
            if rolle not in ("user", "assistant"):
                continue
            if isinstance(inhalt, list):
                teile = []
                for block in inhalt:
                    if isinstance(block, dict) and block.get("type") == "text":
                        teile.append(block.get("text", ""))
                    elif isinstance(block, str):
                        teile.append(block)
                inhalt = "\n".join(teile)
            if isinstance(inhalt, str) and inhalt.strip():
                turns.append((rolle, inhalt.strip()))
    return turns


def baue_kontext(turns: list[tuple[str, str]], sperrliste: list[str] | None = None) -> str:
    """Letzte Turns als Markdown. Jeder Turn wird VOR dem Kürzen geschwärzt: Schnitte durch
    einen Schlüsselblock oder ein Token nähmen der Schwärzung sonst den Anker."""
    letzte = turns[-MAX_TURNS:]
    teile = []
    for rolle, text in letzte:
        label = "User" if rolle == "user" else "Assistant"
        teile.append(maskiere(f"**{label}:** {text}\n", sperrliste))
    kontext = "\n".join(teile)
    if len(kontext) > MAX_ZEICHEN:
        kontext = kontext[-MAX_ZEICHEN:]
        grenze = kontext.find("\n**")
        if grenze > 0:
            kontext = kontext[grenze + 1:]
        kontext = maskiere(kontext, sperrliste)  # ein angeschnittenes Token am Rand
    return kontext


def ziehe_kontext(transkript: Path) -> tuple[str, int]:
    """(Kontext, Zahl der Turns darin), ohne Stand und ohne Sperrliste."""
    turns = ziehe_turns(transkript)
    return baue_kontext(turns), len(turns[-MAX_TURNS:])


def _lies_stand(root: Path) -> dict:
    try:
        daten = json.loads((kitconfig.zustandsordner(root) / STAND).read_text(encoding="utf-8"))
        return daten if isinstance(daten, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _schreibe_stand(root: Path, stand: dict) -> None:
    ziel = kitconfig.zustandsordner(root) / STAND
    tmp = ziel.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(stand), encoding="utf-8")
    os.replace(tmp, ziel)


def position_datei(auszug: Path) -> Path:
    return auszug.with_name(auszug.name + ".pos")


def uebernimm_position(root: Path, auszug: Path) -> None:
    """Schreibt die neben dem Auszug vermerkte Position in `captured.json` fort (nie zurück)."""
    try:
        daten = json.loads(position_datei(auszug).read_text(encoding="utf-8"))
        sitzung, turns = str(daten["sitzung"]), int(daten["turns"])
    except (OSError, ValueError, KeyError, TypeError):
        return
    stand = _lies_stand(root)
    alt = stand.get(sitzung, 0)
    if not isinstance(alt, int) or turns > alt:
        stand[sitzung] = turns
        _schreibe_stand(root, stand)


def erzeuge_auszug(root: Path, modus: str, sitzung: str, transkript: Path) -> Path | None:
    """Schreibt den geschwärzten Auszug des NEUEN Teils der Sitzung; None, wenn es nichts
    zu sichern gibt. Die Position vermerkt es neben dem Auszug, fortgeschrieben wird sie
    erst von `uebernimm_position`, wenn der Ertrag gesichert ist."""
    turns = ziehe_turns(transkript)
    gesehen = _lies_stand(root).get(sitzung, 0)
    if not isinstance(gesehen, int) or gesehen > len(turns):
        gesehen = 0  # Transkript kürzer als zuletzt: neu aufgesetzt, von vorn
    neu = turns[gesehen:]
    zaehler = sum(1 for r, _ in neu if r == "user") if modus == "end" else len(neu)
    if zaehler < MIN_TURNS[modus]:
        kitconfig.logge(root, modus, f"übersprungen: {zaehler} neue Turns (Sitzung {sitzung})")
        return None
    try:
        sperrliste = lade_sperrliste(root)
    except ValueError as e:
        kitconfig.logge(root, modus, f"übersprungen, Sperrliste unlesbar: {e}")
        return None
    kontext = baue_kontext(neu, sperrliste)
    if not kontext.strip():
        return None
    datei = kitconfig.zustandsordner(root) / (
        f"flush-{modus}-{sitzung}-{datetime.now():%Y%m%d-%H%M%S}.md")
    datei.write_text(kontext, encoding="utf-8")
    position_datei(datei).write_text(json.dumps({"sitzung": sitzung, "turns": len(turns)}),
                                     encoding="utf-8")
    kitconfig.logge(root, modus, f"Auszug: {len(neu)} neue Turns, {len(kontext)} Zeichen (Sitzung {sitzung})")
    return datei
