"""Report images: bytes are stored in the database (ImageBlob), the uploads directory is
only a cache that is refilled on demand. On Render the container disk is wiped on every
restart / spin-down, so files kept only on disk disappeared after a while."""
import io
import os
import uuid

import structlog
from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlmodel import Session, func, select

from app.models.report import ImageBlob, Report, ReportImage

logger = structlog.get_logger().bind(service="images")

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
# Wider than this is never needed: the figure is 127 mm wide in the document
MAX_WIDTH_PX = 2000
# Decoded size, checked before decoding: a 375 KB PNG of 11000x11000 white pixels unpacks to
# ~1 GB of RAM and took the whole server down. 40 Mpx is above any screenshot or photo.
MAX_PIXELS = int(os.getenv("MAX_IMAGE_MEGAPIXELS", "40")) * 1_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
MAX_IMAGES_PER_REPORT = int(os.getenv("MAX_IMAGES_PER_REPORT", "150"))
# image bytes one user may keep in the database (all reports together)
MAX_IMAGE_BYTES_PER_USER = int(os.getenv("MAX_IMAGE_MB_PER_USER", "300")) * 1024 * 1024


def uploads_dir() -> str:
    path = os.getenv("UPLOADS_DIR", "/app/uploads")
    os.makedirs(path, exist_ok=True)
    return path


def local_path(image: ReportImage) -> str:
    return os.path.join(uploads_dir(), image.filename)


def prepare_image(raw: bytes) -> tuple[bytes, str]:
    """Checks the upload is a real image and shrinks it so the database stays small.
    Screenshots stay PNG (crisp text); photos stay JPEG."""
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Зображення завелике (максимум 15 МБ)")
    too_big = HTTPException(status_code=413, detail="Зображення має завеликі розміри в пікселях")
    try:
        img = Image.open(io.BytesIO(raw))  # reads only the header
        if img.width * img.height > MAX_PIXELS:
            raise too_big
        img.load()
    except Image.DecompressionBombError:  # Pillow's own check, at twice MAX_PIXELS
        raise too_big
    except (UnidentifiedImageError, OSError):
        raise HTTPException(status_code=400, detail="Файл не є зображенням")

    is_jpeg = img.format == "JPEG"
    img = ImageOps.exif_transpose(img)
    if img.width > MAX_WIDTH_PX:
        img = img.resize((MAX_WIDTH_PX, round(img.height * MAX_WIDTH_PX / img.width)), Image.LANCZOS)

    out = io.BytesIO()
    if is_jpeg:
        img.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
        return out.getvalue(), "jpg"
    if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
        img = img.convert("RGBA")
    img.save(out, "PNG", optimize=True)
    return out.getvalue(), "png"


def check_quota(session: Session, report_id: int, user_id: int):
    """Before an upload: images per report and image bytes per user."""
    count = session.exec(select(func.count()).select_from(ReportImage)
                         .where(ReportImage.report_id == report_id)).one()
    if count >= MAX_IMAGES_PER_REPORT:
        raise HTTPException(status_code=409, detail=f"У звіті вже {count} зображень — це максимум")
    used = session.exec(
        select(func.coalesce(func.sum(func.length(ImageBlob.data)), 0))
        .select_from(ImageBlob)
        .join(ReportImage, ReportImage.id == ImageBlob.image_id)
        .join(Report, Report.id == ReportImage.report_id)
        .where(Report.user_id == user_id)
    ).one()
    if used >= MAX_IMAGE_BYTES_PER_USER:
        raise HTTPException(status_code=409, detail="Закінчилося місце для зображень — видаліть непотрібні")


def save_image(session: Session, report_id: int, raw: bytes, section_path: str, caption: str,
               full_page: bool = False) -> ReportImage:
    data, ext = prepare_image(raw)
    position = session.exec(
        select(func.max(ReportImage.position))
        .where(ReportImage.report_id == report_id, ReportImage.section_path == section_path)
    ).first()
    image = ReportImage(
        report_id=report_id,
        filename=f"{uuid.uuid4()}.{ext}",
        caption=caption,
        section_path=section_path,
        position=(position + 1) if position is not None else 0,
        full_page=full_page,
    )
    session.add(image)
    session.flush()  # assigns image.id
    session.add(ImageBlob(image_id=image.id, data=data))
    session.commit()
    session.refresh(image)
    with open(local_path(image), "wb") as f:
        f.write(data)
    logger.info("image_saved", image_id=image.id, bytes_in=len(raw), bytes_stored=len(data))
    return image


def ensure_local(session: Session, image: ReportImage) -> bool:
    """Makes sure the file is in the uploads directory, restoring it from the database.
    An image saved before bytes went to the database is backfilled while its file still exists."""
    path = local_path(image)
    if os.path.exists(path):
        # Only whether the bytes are in the database, without pulling them over the network
        if not _has_blob(session, image.id):
            with open(path, "rb") as f:
                session.add(ImageBlob(image_id=image.id, data=f.read()))
            session.commit()
        return True
    blob = session.get(ImageBlob, image.id)
    if blob is None:
        return False
    with open(path, "wb") as f:
        f.write(blob.data)
    return True


def ensure_all_local(session: Session, images) -> list[ReportImage]:
    """Images whose bytes are available; the lost ones (old uploads wiped from disk) are skipped."""
    return [img for img in images if ensure_local(session, img)]


def _has_blob(session: Session, image_id: int) -> bool:
    return session.exec(select(ImageBlob.image_id).where(ImageBlob.image_id == image_id)).first() is not None


def is_available(session: Session, image: ReportImage) -> bool:
    return os.path.exists(local_path(image)) or _has_blob(session, image.id)


def delete_image(session: Session, image: ReportImage, commit: bool = True):
    path = local_path(image)
    blob = session.get(ImageBlob, image.id)
    if blob is not None:
        session.delete(blob)
        session.flush()
    session.delete(image)
    if commit:
        session.commit()
    if os.path.exists(path):
        os.remove(path)


def ordered(images):
    return sorted(images, key=lambda i: (i.position or 0, i.id or 0))


# ── a PDF document inserted as an appendix (ДСТУ 3008:2015, the методичка 14.9) ──────────────
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_DOCUMENT_PAGES = int(os.getenv("MAX_DOCUMENT_PAGES", "40"))
PAGE_WIDTH_PX = 1650          # an A4 page at 200 dpi: the text stays sharp in print


def pdf_pages(raw: bytes) -> list[bytes]:
    """The pages of a PDF as PNG images, in order. pdfium (the PDF engine of Chrome) draws them."""
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Документ завеликий (максимум 20 МБ)")
    try:
        import pypdfium2 as pdfium
    except ImportError:                              # pragma: no cover — installed with requirements.txt
        raise HTTPException(status_code=503, detail="Вставлення PDF на цьому сервері недоступне")
    try:
        document = pdfium.PdfDocument(raw)
    except pdfium.PdfiumError:
        raise HTTPException(status_code=400, detail="Файл не є PDF, пошкоджений або захищений паролем")
    try:
        if len(document) == 0:
            raise HTTPException(status_code=400, detail="У документі немає сторінок")
        if len(document) > MAX_DOCUMENT_PAGES:
            raise HTTPException(status_code=413, detail=f"У документі {len(document)} сторінок — можна до {MAX_DOCUMENT_PAGES}")
        pages = []
        for page in document:
            width, height = page.get_size()
            scale = PAGE_WIDTH_PX / max(width, 1)
            scale = min(scale, (MAX_PIXELS / 2 / max(width * height, 1)) ** 0.5)    # a very long page
            image = page.render(scale=scale).to_pil().convert("RGB")
            out = io.BytesIO()
            image.save(out, "PNG", optimize=True)
            pages.append(out.getvalue())
            page.close()
        return pages
    finally:
        document.close()
