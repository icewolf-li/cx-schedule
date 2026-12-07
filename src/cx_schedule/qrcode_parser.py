from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse


@dataclass(frozen=True)
class ResolvedSource:
    source_type: str
    share_url: str
    api_url: str
    curriculum_uuid: str


def decode_qr_image(image_path: Path) -> str:
    if not image_path.exists():
        raise FileNotFoundError(f"QR code image not found: {image_path}")
    try:
        from PIL import Image
        import zxingcpp
    except ImportError as exc:
        raise RuntimeError(
            "QR code decoding requires optional 'qr' dependencies (pillow, zxing-cpp). "
            "Install locally with `uv sync --extra qr` or set 'source' / CX_SHARE_URL to the decoded URL."
        ) from exc
    with Image.open(image_path) as image:
        results = zxingcpp.read_barcodes(image)
    for barcode in results:
        if barcode.text and barcode.text.strip():
            return barcode.text.strip()
    raise ValueError(f"No readable QR code found in image: {image_path}")


def parse_share_url(share_url: str) -> tuple[str, str]:
    parsed = urlparse(share_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Invalid Chaoxing share URL: expected an http(s) URL.")

    query_params = parse_qs(parsed.query)
    uuid_values = query_params.get("curriculumUuid")
    if not uuid_values or not uuid_values[0].strip():
        raise ValueError("Missing curriculumUuid query parameter in Chaoxing share URL.")
    curriculum_uuid = uuid_values[0].strip()

    path = parsed.path or ""
    mctx = ""
    if "/res/" in path:
        mctx = path.split("/res/", 1)[0]
    elif "/curriculum/" in path:
        mctx = path.split("/curriculum/", 1)[0]

    api_url = f"{parsed.scheme}://{parsed.netloc}{mctx}/curriculum/getOtherLessons"
    return api_url, curriculum_uuid


def resolve_source(source: str, base_dir: Path) -> ResolvedSource:
    cleaned = source.strip()
    if not cleaned:
        raise ValueError("Config field 'source' is empty.")

    if cleaned.startswith(("http://", "https://")):
        api_url, curriculum_uuid = parse_share_url(cleaned)
        return ResolvedSource(
            source_type="url",
            share_url=cleaned,
            api_url=api_url,
            curriculum_uuid=curriculum_uuid,
        )

    candidate = Path(cleaned)
    if not candidate.is_absolute():
        base_candidate = base_dir / candidate
        image_path = base_candidate if base_candidate.exists() else candidate
    else:
        image_path = candidate

    share_url = decode_qr_image(image_path)
    api_url, curriculum_uuid = parse_share_url(share_url)
    return ResolvedSource(
        source_type="qrcode",
        share_url=share_url,
        api_url=api_url,
        curriculum_uuid=curriculum_uuid,
    )
