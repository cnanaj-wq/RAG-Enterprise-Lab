"""Génération de réponse par Claude, APRÈS filtrage des sources autorisées.

Le prompt est construit uniquement à partir d'un ``GovernedAnswer`` de statut
ANSWERED : il ne peut donc contenir que des chunks autorisés et dans le
périmètre. Claude ne prend aucune décision ALLOW/DENY.
"""

from __future__ import annotations

import os
from typing import Any

from rag_enterprise_lab.multinational.retrieval import GovernedAnswer, Outcome

DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"

SYSTEM_PROMPT = (
    "Tu es l'assistant documentaire interne de Maison Nova. Réponds en français, en deux "
    "phrases maximum, uniquement à partir des extraits fournis. Cite le document_id entre "
    "crochets. Si les extraits ne permettent pas de répondre, réponds exactement : "
    "« Preuves insuffisantes ». N'invente aucune valeur."
)


def build_prompt(question: str, answer: GovernedAnswer) -> str:
    if answer.outcome is not Outcome.ANSWERED:
        raise ValueError("Claude n'est appelé que sur une réponse ANSWERED (sources autorisées)")
    blocks = []
    for hit in answer.hits:
        doc = hit.chunk.document
        blocks.append(
            f"<extrait document_id=\"{doc.document_id}\" version=\"{doc.version_label}\" "
            f"statut=\"{doc.status.value}\">\n{doc.title} — {hit.chunk.heading}\n"
            f"{hit.chunk.text}\n</extrait>"
        )
    return "\n\n".join(blocks) + f"\n\nQuestion : {question}"


def generate_with_claude(question: str, answer: GovernedAnswer, client: Any = None) -> str:
    """Appelle Claude avec les seuls extraits autorisés.

    ``client`` est injectable (tests) ; par défaut, client Anthropic standard
    (identifiants lus dans l'environnement, jamais dans le code).
    """
    prompt = build_prompt(question, answer)
    if client is None:
        import anthropic

        client = anthropic.Anthropic()
    response = client.beta.messages.create(
        model=os.environ.get("CLAUDE_MODEL", DEFAULT_CLAUDE_MODEL),
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": prompt}],
    )
    if response.stop_reason == "refusal":
        return "Réponse non générée (refus du modèle) : se reporter aux sources citées."
    return "".join(block.text for block in response.content if block.type == "text").strip()
