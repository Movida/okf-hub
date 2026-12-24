"""Du code en ligne à triple backtick n'ouvre pas de bloc clôturé."""

from __future__ import annotations

from okf_hub.mdutil import extract_section


def test_code_en_ligne_en_debut_de_ligne_ne_masque_pas_les_headings():
    texte = "# Titre\n\n```git push``` envoie la branche.\n\n## Suite\n\ncontenu\n"

    trouve = extract_section(texte, "Suite")

    assert trouve is not None
    assert trouve.content == "## Suite\n\ncontenu"
