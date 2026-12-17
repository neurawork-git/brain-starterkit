"""Mehrere Wurzeln: lesen aus BRAIN_ROOTS, schreiben nur in BRAIN_ROOT."""
from __future__ import annotations

from brain_graph import BrainGraph

from conftest import kontext_aus, schreibe_node, starte_hook
import kitconfig

PROMPT = "Wie läuft die kaniferrol Rotation ab"
TAGS = "kaniferrol, rotation, ablauf, test"


def team_wurzel(tmp_path, slug="team-wissen", **kw):
    wurzel = tmp_path / "team"
    schreibe_node(wurzel / "claims", slug, tags=TAGS, rumpf="Siehe [[team-nabe]].\n", **kw)
    schreibe_node(wurzel / "entities", "team-nabe", typ="entity", rumpf="Zurück zu [[team-wissen]].\n")
    return wurzel


def test_hook_liest_zusaetzliche_wurzel(vault, tmp_path):
    team = team_wurzel(tmp_path, extra="asserted_by: Maria\n")
    erg = starte_hook("inject.py", {"prompt": PROMPT}, {"BRAIN_ROOT": str(vault), "BRAIN_ROOTS": str(team)})
    kontext = kontext_aus(erg)
    assert "team-wissen" in kontext
    assert f"[Team: {team.parent.name}/{team.name} · Maria · ungeprüft]" in kontext


def test_ohne_brain_roots_kein_team_wissen(vault, tmp_path):
    team_wurzel(tmp_path)
    assert kontext_aus(starte_hook("inject.py", {"prompt": PROMPT}, {"BRAIN_ROOT": str(vault)})) == ""


def test_brain_roots_allein_genuegt_nicht(vault, tmp_path):
    team = team_wurzel(tmp_path)
    erg = starte_hook("inject.py", {"prompt": PROMPT}, {"BRAIN_ROOTS": str(team)})
    assert erg.stdout == b""


def test_mehrere_zusatzwurzeln_mit_semikolon(vault, tmp_path):
    a = team_wurzel(tmp_path)
    b = tmp_path / "zweite"
    schreibe_node(b / "claims", "zweites-wissen", tags=TAGS, rumpf="Siehe [[team-wissen]].\n")
    env = {"BRAIN_ROOT": str(vault), "BRAIN_ROOTS": f"{a};{b}"}
    kontext = kontext_aus(starte_hook("inject.py", {"prompt": PROMPT}, env))
    assert "team-wissen" in kontext and "zweites-wissen" in kontext


def test_eigene_wurzel_gewinnt_bei_gleichem_slug(vault, tmp_path):
    schreibe_node(vault / "claims", "doppelt", tags=TAGS, beschreibung="eigene Fassung kaniferrol",
                  rumpf="[[postgres]]\n")
    team = tmp_path / "team"
    schreibe_node(team / "claims", "doppelt", tags=TAGS, beschreibung="fremde Fassung kaniferrol",
                  rumpf="[[postgres]]\n")
    g = BrainGraph([vault, team])
    knoten = [n for n in g.nodes() if n.slug == "doppelt"]
    assert len(knoten) == 1 and knoten[0].eigene and "eigene" in knoten[0].description


def test_team_node_traegt_asserted_by(vault, tmp_path):
    team = team_wurzel(tmp_path, extra="asserted_by: Maria\n")
    knoten = BrainGraph([vault, team]).get("team-wissen")
    assert knoten.asserted_by == "Maria" and not knoten.eigene


def test_nachbar_aus_zusatzwurzel_wird_verlinkt(vault, tmp_path):
    team = team_wurzel(tmp_path)
    g = BrainGraph([vault, team])
    assert [n.slug for n in g.neighbors(g.get("team-wissen"))] == ["team-nabe"]


def test_kitconfig_wurzeln(vault, tmp_path, monkeypatch):
    team = team_wurzel(tmp_path)
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setenv("BRAIN_ROOTS", f"{team};{vault};{tmp_path / 'fehlt'};{team}")
    assert kitconfig.zusatz_wurzeln() == [team.resolve()]  # eigene, fehlende und doppelte entfallen
    assert kitconfig.alle_wurzeln() == [vault.resolve(), team.resolve()]


def test_schreiben_geht_nur_in_die_eigene_wurzel(vault, tmp_path, monkeypatch):
    """Capture und Compile kennen nur BRAIN_ROOT: Das Tageslog entsteht nie im Team-Bestand."""
    from conftest import PLUGIN, lade_modul
    flush = lade_modul("flush_wurzeln", PLUGIN / "engine" / "flush.py")
    team = team_wurzel(tmp_path)
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setenv("BRAIN_ROOTS", str(team))
    flush.haenge_ans_tageslog(kitconfig.brain_root(), "**Context:** x")
    assert list((vault / ".daily").glob("*.md")) and not (team / ".daily").exists()
