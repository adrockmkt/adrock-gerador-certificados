import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from app.certificates.names import certificate_filename


def build_zip_without_certificate(zip_path, remaining, event_title):
    """Build a replacement ZIP beside the private archive before changing the database."""
    archive_path = Path(zip_path)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".certificados-", suffix=".zip", dir=archive_path.parent)
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w+b") as output_file, zipfile.ZipFile(archive_path) as source:
            names = source.namelist()
            with zipfile.ZipFile(output_file, "w", compression=zipfile.ZIP_DEFLATED) as target:
                for _, participant in remaining:
                    suffix = f"-{participant.id}.pdf"
                    source_name = next((name for name in names if name.endswith(suffix)), None)
                    if source_name is None:
                        raise ValueError("O ZIP não contém todos os certificados do lote.")
                    target_name = certificate_filename(event_title, participant.first_name,
                                                       participant.last_name, participant.id)
                    with source.open(source_name) as original, target.open(target_name, "w") as destination:
                        shutil.copyfileobj(original, destination)
        return temporary_path
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
