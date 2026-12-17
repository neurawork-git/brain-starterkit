# Markt und Alternativen

Stand 17.12.2026, nach der Dokumentation der Anbieter und den Projektseiten; nichts davon ist
hier nachgemessen. Keine Benchmark-Zahlen: Fast alle Spitzenwerte in diesem Feld sind
Herstellerangaben aus eigenen Messaufbauten und tragen keinen Systemvergleich.

## Wann du kein eigenes Kit brauchst

- **Das eingebaute Gedächtnis genügt für persönliche Vorlieben.** Claude Code schreibt seit
  Februar 2026 selbst Erinnerungen (Auto-Memory, eine Datei je Erinnerung, ein Index beim
  Start; [Doku](https://code.claude.com/docs/en/memory)). Geht es nur darum, dass der
  Assistent deine Eigenheiten kennt, und muss niemand den Inhalt prüfen, teilen oder
  mitnehmen, ist das der kürzere Weg. Das Kit lohnt, wenn Aussagen belegt, verknüpft,
  befristet oder im Team geprüft sein sollen: Bausteine, die das eingebaute Gedächtnis laut
  Doku nicht liefert (Tabelle im [README](../README.md#was-claude-code-schon-selbst-kann-und-was-das-kit-ergänzt)).
- **Eine Vektorsuche ist besser, wenn der Bestand groß und unveränderlich ist** und du Fragen in
  anderen Worten stellst, als der Text sie nennt: Dokumentarchive, Handbücher, Berichte.
  Dieses Kit sucht lexikalisch, nur über Titel, Slug, Tags, Beschreibung und den Anfang des
  Textes, und trifft ein Synonym nicht. Karpathy selbst begrenzt das Muster einer
  Markdown-Wissensbasis mit Index auf etwa hundert Quellen und einige hundert Seiten
  ([Gist](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)); darüber
  braucht es meist Suche dazu, nicht stattdessen. Cursor berichtet, dass semantische Suche
  zusammen mit `grep` am besten wirkt ([Blog](https://cursor.com/blog/semsearch), Herstellerangabe).
  Für kuratierte, veränderliche Aussagen mit Gültigkeit und Begründung spricht dagegen die
  Datei mit Links.
- **Viele Nutzer, Latenz und Kosten zählen:** dann eher eine Gedächtnis-Schicht als Dienst
  als ein Ordner voller Markdown.

Nicht ins Kit gehören bewusst: ein MCP-Server, Embeddings und ein eigenes Modell zum
Einspielen. Wer sie braucht, ergänzt sie neben dem Kit, nicht darin.

## Verwandte offene Ansätze

Sechs der geprüften Ansätze halten das Gedächtnis ebenfalls als Markdown-Dateien oder
beschreiben genau dieses Muster. Je ein Satz, mit Link:

- **[Letta Code](https://github.com/letta-ai/letta-code)** hält das Agentengedächtnis als
  git-versionierte Markdown-Dateien, die Hintergrund-Subagenten reflektieren und neu ordnen
  ([Beschreibung](https://www.letta.com/blog/context-repositories)); Apache-2.0.
- **[Graphiti](https://github.com/getzep/graphiti)** (Zep) speichert Fakten mit
  Gültigkeitsfenster, setzt Widersprochenes ungültig statt es zu löschen und führt jede
  Aussage auf ihre Episode zurück; es braucht ein Graph-Backend und ein Modell mit
  strukturierter Ausgabe; Apache-2.0.
- **[Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format)**
  (Google Cloud) ist eine Spezifikation für Wissen als Markdown mit YAML-Kopf, mit Feldern für
  Herkunft (`sources`, `generated`, `verified`), Frische und Nachfolger (`superseded_by`);
  ein Format, kein Werkzeug, Version 0.3 vom 19.11.2026, Apache-2.0. Die Felder `sources`,
  `reviewed_*` und `superseded_by` dieses Kits sind daran angelehnt, nicht kompatibel
  zugesichert.
- **[OpenClaw](https://github.com/openclaw/openclaw)** (Memory-Konzept in der
  [Doku](https://docs.openclaw.ai/concepts/memory)) hält das Gedächtnis auf der Platte;
  „Dreaming" befördert Kandidaten nur über Tore nach `MEMORY.md` und protokolliert zur
  Sichtung; gebunden an die OpenClaw-Laufzeit; MIT.
- **[Basic Memory](https://github.com/basicmachines-co/basic-memory)** macht Markdown zur Quelle
  der Wahrheit und legt einen SQLite-Index daneben; AGPL-3.0, nur ein Schreiber je Vault.
- **[Karpathys LLM-Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)**
  beschreibt, wie ein Modell aus unveränderten Rohquellen ein Markdown-Wiki baut und pflegt
  (Ingest, Query, Lint); eine Anleitung, kein Code.

Was das Kit von diesen Ansätzen übernommen hat, ist klein: Gültigkeit je Aussage (Graphiti,
Open Knowledge Format), Herkunft und Prüfstand je Aussage (Open Knowledge Format), Verdichten
mit Prüftor (OpenClaw, Letta) und eine harte Grenze für das immer Geladene. Wo eines davon
besser zu deinem Fall passt, nimm es.
