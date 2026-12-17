"""Lebensdauer: valid_from, review_after, sunset, superseded_by im Einspiel-Hook."""
from __future__ import annotations

from brain_graph import BrainGraph

from conftest import kontext_aus, schreibe_node, starte_hook

PROMPT = "Wie läuft die kaniferrol Rotation ab"
TAGS = "kaniferrol, rotation, ablauf, test"


def graph_mit(vault, **knoten) -> BrainGraph:
    for slug, extra in knoten.items():
        schreibe_node(vault / "claims", slug, tags=TAGS, extra=extra, rumpf="Siehe [[postgres]].\n")
    return BrainGraph(vault)


def rang(graph, slug, heute="2026-12-17") -> int:
    return [n.slug for n in graph.search(PROMPT, limit=10, heute=heute)].index(slug) + 1


def test_abgelaufener_node_rutscht_hinter_den_gueltigen(vault):
    g = graph_mit(vault, a_abgelaufen="sunset: 2026-06-30\n", b_gueltig="")
    # Ohne Herabstufung gewänne a_abgelaufen den Gleichstand (der Slug sortiert früher).
    assert rang(g, "b_gueltig") < rang(g, "a_abgelaufen")


def test_abgeloester_node_rutscht_hinter_den_nachfolger(vault):
    g = graph_mit(vault, a_alt="superseded_by: b_neu\n", b_neu="")
    assert rang(g, "b_neu") < rang(g, "a_alt")


def test_noch_nicht_gueltiger_node_rutscht_nach_hinten(vault):
    g = graph_mit(vault, a_spaeter="valid_from: 2027-01-01\n", b_jetzt="")
    assert rang(g, "b_jetzt") < rang(g, "a_spaeter")
    assert rang(g, "a_spaeter", heute="2027-01-01") < rang(g, "b_jetzt", heute="2027-01-01")


def test_sunset_gilt_ab_dem_stichtag(vault):
    g = graph_mit(vault, a_stichtag="sunset: 2026-12-17\n", b_gueltig="")
    assert rang(g, "a_stichtag", heute="2026-12-16") < rang(g, "b_gueltig", heute="2026-12-16")
    assert rang(g, "b_gueltig", heute="2026-12-17") < rang(g, "a_stichtag", heute="2026-12-17")


def test_faellige_pruefung_ist_nur_ein_hinweis(vault):
    g = graph_mit(vault, a_pruefen="review_after: 2026-01-01\n", b_ohne="")
    # Gleiche Güte, Slug entscheidet: a_pruefen bleibt vorn, trägt aber den Hinweis.
    assert rang(g, "a_pruefen") < rang(g, "b_ohne")
    zeile = g.get("a_pruefen").line("2026-12-17")
    assert "Prüfung fällig seit 2026-01-01" in zeile


def test_zeile_nennt_den_grund(vault):
    g = graph_mit(vault, alt="sunset: 2026-06-30\nsuperseded_by: neu\n", neu="")
    zeile = g.get("alt").line("2026-12-17")
    assert "abgelöst durch neu" in zeile and "abgelaufen seit 2026-06-30" in zeile
    assert "abgelaufen" not in g.get("neu").line("2026-12-17")


def test_ungueltige_daten_zaehlen_als_nicht_gesetzt(vault):
    g = graph_mit(vault, kaputt="sunset: bald\nreview_after: 31.12.2026\n")
    assert g.get("kaputt").sunset == "" and g.get("kaputt").review_after == ""
    assert g.get("kaputt").zustaende("2030-01-01") == ([], False)


def test_hook_spielt_ungueltiges_nicht_ein(vault):
    graph_mit(vault, a_abgelaufen="invalid_at: 2020-01-01\n", b_gueltig="")
    kontext = kontext_aus(starte_hook("inject.py", {"prompt": PROMPT}, {"BRAIN_ROOT": str(vault)}))
    assert "b_gueltig" in kontext and "a_abgelaufen" not in kontext
    assert (vault / "claims" / "a_abgelaufen.md").exists()  # nie gelöscht


def test_hook_ersetzt_abgeloesten_node_durch_den_nachfolger(vault):
    # Nur der alte Node trägt die Suchbegriffe in Tags; der Nachfolger nur im Fließtext.
    schreibe_node(vault / "claims", "a_alt", tags=TAGS, extra="superseded_by: b_neu\n", rumpf="[[postgres]]\n")
    schreibe_node(vault / "claims", "b_neu", tags="anderes, thema, ohne, bezug",
                  beschreibung="Ersetzt die alte kaniferrol Rotation", rumpf="[[postgres]]\n")
    kontext = kontext_aus(starte_hook("inject.py", {"prompt": PROMPT}, {"BRAIN_ROOT": str(vault)}))
    assert "b_neu" in kontext and "löst a_alt ab" in kontext
    assert "] a_alt" not in kontext


def test_gueltigkeit_schlaegt_auch_einen_staerkeren_treffer(vault):
    """Der abgelaufene Node trifft in den Tags, der gültige nur im Text: er darf trotzdem nicht vorn stehen."""
    schreibe_node(vault / "claims", "alt", tags=TAGS, extra="invalid_at: 2020-01-01\n", rumpf="[[postgres]]\n")
    schreibe_node(vault / "claims", "neu", tags="anderes, thema, ohne, bezug",
                  beschreibung="gilt jetzt: kaniferrol rotation ablauf", rumpf="[[postgres]]\n")
    g = BrainGraph(vault)
    assert [n.slug for n in g.search(PROMPT, limit=3, heute="2026-12-17")][0] == "neu"
    assert [n.slug for n in g.search(PROMPT, limit=3, heute="2026-12-17", nur_gueltig=True)] == ["neu"]


def test_nachbar_ohne_gueltigkeit_wird_nicht_eingespielt(vault):
    schreibe_node(vault / "claims", "kaniferrol-heute", tags=TAGS, rumpf="Siehe [[zulobrix-alt]] und [[postgres]].\n")
    schreibe_node(vault / "claims", "zulobrix-alt", tags="zulobrix, alt, rotation, test",
                  extra="invalid_at: 2020-01-01\n", rumpf="[[postgres]]\n")
    kontext = kontext_aus(starte_hook("inject.py", {"prompt": PROMPT}, {"BRAIN_ROOT": str(vault)}))
    assert "kaniferrol-heute" in kontext and "zulobrix-alt" not in kontext


def test_invalid_at_und_sunset_sind_dasselbe(vault):
    g = graph_mit(vault, neu="invalid_at: 2026-06-30\n", alt="sunset: 2026-06-30\n")
    assert g.get("neu").invalid_at == g.get("alt").invalid_at == g.get("alt").sunset == "2026-06-30"


def test_natives_format_mit_lebensdauer_unter_metadata(vault):
    (vault / "claims" / "nativ.md").write_text(
        "---\nname: nativ\ndescription: kaniferrol im nativen Format\nmetadata:\n  type: claim\n"
        "  timestamp: 2026-01-01\n  sunset: 2026-02-01\n  tags: [kaniferrol, rotation, nativ, test]\n---\n\n[[postgres]]\n",
        encoding="utf-8")
    n = BrainGraph(vault).get("nativ")
    assert n.invalid_at == "2026-02-01" and n.node_type == "claim" and n.timestamp == "2026-01-01"
