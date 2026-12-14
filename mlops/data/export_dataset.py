"""Exports the training set of the MLOps pipeline: every instruction of the methodologies in the
MLGR library (backend/app/services/profile_library*.py) with the status MLGR gave it by hand.

    applied — MLGR does it itself      check  — MLGR checks the text and warns
    student — up to the student        manual — to be done by hand in Word
    info    — not a requirement

The model of the pipeline learns to give a new methodology sentence its status: what the
Groq model does now when a methodology is uploaded (services/methodology_import.py).

Run from backend/ (it imports the app):  python ../mlops/data/export_dataset.py
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from app.services.profile_library import LIBRARY  # noqa: E402

OUT = Path(__file__).resolve().parent / "instructions.csv"


def rows():
    for key in sorted(LIBRARY):
        source = LIBRARY[key]["data"].source
        for item in (source.instructions if source else []):
            yield {"methodology": key, "id": item.id, "text": " ".join(item.text.split()), "status": item.status}


if __name__ == "__main__":
    data = list(rows())
    with OUT.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["methodology", "id", "text", "status"])
        writer.writeheader()
        writer.writerows(data)
    print(f"{len(data)} instructions -> {OUT}")
