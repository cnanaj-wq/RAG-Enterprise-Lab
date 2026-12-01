"""Rendu PDF des documents synthétiques et ré-extraction du texte.

- Rendu : reportlab (PDF texte, une page par document en général).
- Extraction : pypdf, parsing léger local. En production, le parsing passe par
  Docling sur Cloud Run (Phase 3) ; ce module ne prétend pas le remplacer.

Les titres de section sont préfixés par « § » pour un découpage déterministe.
Les métadonnées de sécurité ne sont JAMAIS relues depuis le PDF : elles
viennent du registre (manifeste).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from rag_enterprise_lab.multinational.catalog import BU_LABELS, COUNTRY_BY_CODE, MAISON_NAME
from rag_enterprise_lab.multinational.generator import LabDataset, LabDocument

SECTION_MARKER = "§ "


def render_pdf(doc: LabDocument, path: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    scope = "Groupe" if doc.country_code is None else COUNTRY_BY_CODE[doc.country_code].name
    if doc.business_unit is not None:
        scope += f" / {BU_LABELS[doc.business_unit]}"

    story = [
        Paragraph(f"{MAISON_NAME} — document synthétique", styles["Normal"]),
        Paragraph(doc.title, styles["Title"]),
        Paragraph(
            f"Référence : {doc.document_id} · Version : {doc.version_label} · "
            f"Statut : {doc.status.value} · En vigueur au : {doc.valid_from.isoformat()}",
            styles["Normal"],
        ),
        Paragraph(f"Périmètre : {scope} · Classification : {doc.classification}",
                  styles["Normal"]),
        Spacer(1, 0.6 * cm),
    ]
    for section in doc.sections:
        story.append(Paragraph(f"{SECTION_MARKER}{section.heading}", styles["Heading2"]))
        story.append(Paragraph(section.body, styles["BodyText"]))
        story.append(Spacer(1, 0.3 * cm))

    def footer(canvas, _doc) -> None:  # type: ignore[no-untyped-def]
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        label = "CONFIDENTIEL — " if doc.classification == "CONFIDENTIAL" else ""
        canvas.drawString(2 * cm, 1.2 * cm,
                          f"{label}Données 100 % fictives — RAG Enterprise Lab")
        canvas.restoreState()

    path.parent.mkdir(parents=True, exist_ok=True)
    pdf = SimpleDocTemplate(str(path), pagesize=A4, title=doc.title, author=MAISON_NAME,
                            invariant=1)
    pdf.build(story, onFirstPage=footer, onLaterPages=footer)


def extract_sections(path: Path) -> list[tuple[str, str]]:
    from pypdf import PdfReader

    lines: list[str] = []
    for page in PdfReader(str(path)).pages:
        lines.extend((page.extract_text() or "").splitlines())

    sections: list[tuple[str, str]] = []
    heading: str | None = None
    body: list[str] = []
    for raw in lines:
        line = raw.strip()
        if line.startswith(SECTION_MARKER.strip()):
            if heading is not None:
                sections.append((heading, " ".join(body).strip()))
            heading = line.lstrip("§").strip()
            body = []
        elif heading is not None and line and "Données 100 % fictives" not in line:
            body.append(line)
    if heading is not None:
        sections.append((heading, " ".join(body).strip()))
    return sections


def build_corpus(dataset: LabDataset, out_dir: Path) -> dict[str, str]:
    """Génère tous les PDF et retourne {document_id: sha256}."""
    checksums: dict[str, str] = {}
    for doc in dataset.documents:
        path = out_dir / (doc.country_code or "GROUP") / doc.pdf_filename
        render_pdf(doc, path)
        checksums[doc.document_id] = hashlib.sha256(path.read_bytes()).hexdigest()
    return checksums


def extract_corpus(dataset: LabDataset, out_dir: Path) -> dict[str, list[tuple[str, str]]]:
    extracted: dict[str, list[tuple[str, str]]] = {}
    for doc in dataset.documents:
        path = out_dir / (doc.country_code or "GROUP") / doc.pdf_filename
        extracted[doc.document_id] = extract_sections(path)
    return extracted
