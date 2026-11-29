"""Make an unapproved QP-04 Rev B sample from the supplied Rev A."""

from docx import Document

from audit import DEMO_PATH
from ingest import SOURCE_DIR


def make_demo_candidate() -> None:
    source = SOURCE_DIR / "QP-04_Nonconformity_and_Corrective_Action_RevA.docx"
    document = Document(source)
    properties = document.core_properties
    properties.title = "QP-04 Nonconformity and Corrective Action Rev B Demo Draft"
    properties.author = "Procedure Compass hackathon demo"
    properties.last_modified_by = properties.author

    title = next(p for p in document.paragraphs if p.text.startswith("QP-04 Nonconformity"))
    title.text = "QP-04 Nonconformity and Corrective Action — Rev B"
    title.insert_paragraph_before("HACKATHON DEMO DRAFT — NOT APPROVED")

    front_matter = {
        "Revision": "B (demo draft)",
        "Effective date": "Pending approval",
        "Prepared by": "Procedure Compass demo",
        "Approved by": "Pending review",
        "Controlled copy": "Demo candidate for review",
    }
    for row in document.tables[0].rows:
        label = row.cells[0].text.strip()
        if label in front_matter:
            row.cells[1].text = front_matter[label]

    for paragraph in document.paragraphs:
        original = paragraph.text
        if original.startswith("Check for other suspect parts:"):
            paragraph.text = (
                "Before ending the shift, check the same job and material lot for other suspect parts, "
                "including finished and shipped stock. Record the affected lot, quantity, and hold location "
                "in the NCR. Follow QP-06 Rev B for material found at receiving."
            )
        elif original.startswith("Verification of effectiveness:"):
            paragraph.text = (
                "Before closing the CAR, Quality checks the next three affected lots and records the "
                "inspection results on the CAR. For a completed job, attach the final inspection record "
                "required by QP-12 Rev A. Escalate repeat findings using QP-99 Rev A."
            )

    history = document.tables[-1].add_row()
    values = ("B (demo draft)", "Pending", "Record holds by lot and retain evidence of effectiveness",
              "Demo candidate", "Pending review")
    for cell, value in zip(history.cells, values):
        cell.text = value

    DEMO_PATH.parent.mkdir(parents=True, exist_ok=True)
    document.save(DEMO_PATH)
    print(DEMO_PATH)


if __name__ == "__main__":
    make_demo_candidate()
