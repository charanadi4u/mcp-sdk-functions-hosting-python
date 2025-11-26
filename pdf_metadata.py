"""
MCP server that exposes tools for working with PDF files.

Tools:
    - extract_pdf_metadata: Extracts metadata from a PDF.
    - get_pdf_summary: Returns a concise summary of the PDF.
    - extract_and_save_pdf_metadata: Extracts metadata and saves it to a JSON file.

This module is designed to be used with the Azure-Samples
`mcp-sdk-functions-hosting-python` repository as a replacement
for the weather sample server.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from mcp.server.fastmcp import FastMCP

try:
    from pypdf import PdfReader
except ImportError as exc:  # pragma: no cover - import-time guard
    raise ImportError(
        "The 'pypdf' package is required for this server. "
        "Install it with: pip install pypdf"
    ) from exc


# Initialize FastMCP server
mcp = FastMCP("pdf-metadata", stateless_http=True)


def _normalize_metadata(raw_metadata: Optional[Dict[Any, Any]]) -> Dict[str, str]:
    """
    Convert a PDF metadata dictionary into a clean {str: str} mapping.

    This helper ensures keys and values are JSON-serializable and readable.
    """
    if not raw_metadata:
        return {}

    normalized: Dict[str, str] = {}
    for key, value in raw_metadata.items():
        key_str = str(key).lstrip("/")  # many PDFs prefix keys with '/'
        if value is None:
            value_str = ""
        else:
            value_str = str(value)
        normalized[key_str] = value_str

    return normalized


def _validate_pdf_path(file_path: str) -> Path:
    """
    Validate that the given path points to an existing PDF file.

    Raises:
        ValueError: If the file does not exist, is not a file, or is not a PDF.
    """
    path = Path(file_path)

    if not path.exists():
        raise ValueError(f"File not found: {file_path}")

    if not path.is_file():
        raise ValueError(f"Path is not a file: {file_path}")

    if path.suffix.lower() != ".pdf":
        raise ValueError(f"File is not a PDF: {file_path}")

    return path


def _read_pdf_metadata(path: Path) -> Dict[str, str]:
    """
    Read and normalize PDF metadata for the specified path.

    Raises:
        ValueError: If the file cannot be read as a PDF.
    """
    try:
        reader = PdfReader(str(path))
    except Exception as exc:  # pragma: no cover - low-level PDF errors
        raise ValueError(f"Failed to read PDF file '{path}': {exc}") from exc

    metadata = _normalize_metadata(reader.metadata)
    if not metadata:
        metadata["info"] = "No document metadata found in this PDF."
    return metadata


def _get_pdf_page_count(path: Path) -> int:
    """
    Get the number of pages in the given PDF file.

    Raises:
        ValueError: If the file cannot be read as a PDF.
    """
    try:
        reader = PdfReader(str(path))
    except Exception as exc:  # pragma: no cover
        raise ValueError(f"Failed to read PDF file '{path}': {exc}") from exc

    return len(reader.pages)


def _save_metadata_to_json(metadata: Dict[str, str], json_path: Path) -> Path:
    """
    Save the given metadata dictionary to a JSON file.

    The file is written using UTF-8 encoding and an indented JSON format.

    Args:
        metadata: The metadata dictionary to persist.
        json_path: Target path for the JSON file.

    Returns:
        The resolved JSON file path.
    """
    json_path.parent.mkdir(parents=True, exist_ok=True)

    with json_path.open("w", encoding="utf-8") as json_file:
        json.dump(metadata, json_file, ensure_ascii=False, indent=2)

    return json_path.resolve()


@mcp.tool()
async def extract_pdf_metadata(file_path: str) -> Dict[str, str]:
    """
    Extract document metadata from a PDF file.

    Args:
        file_path: Absolute or relative path to the PDF file that is
                   accessible from the MCP server environment.

    Returns:
        A dictionary containing normalized PDF metadata fields. Common keys
        include: Title, Author, Subject, Creator, Producer, CreationDate,
        ModDate, etc.

    Raises:
        ValueError: If the file does not exist, is not a PDF, or cannot
                    be parsed.
    """
    path = _validate_pdf_path(file_path)
    return _read_pdf_metadata(path)


@mcp.tool()
async def get_pdf_summary(file_path: str) -> Dict[str, Any]:
    """
    Get a concise summary of a PDF file, including page count and key metadata.

    Args:
        file_path: Absolute or relative path to the PDF file that is
                   accessible from the MCP server environment.

    Returns:
        A dictionary with:
            - file_name: Name of the file.
            - absolute_path: Resolved path to the file.
            - size_bytes: File size in bytes.
            - page_count: Number of pages in the PDF.
            - title: Document title (if available).
            - author: Document author (if available).
            - subject: Document subject (if available).
    """
    path = _validate_pdf_path(file_path)

    metadata = _read_pdf_metadata(path)
    size_bytes = path.stat().st_size
    page_count = _get_pdf_page_count(path)

    summary: Dict[str, Any] = {
        "file_name": path.name,
        "absolute_path": str(path.resolve()),
        "size_bytes": size_bytes,
        "page_count": page_count,
        "title": metadata.get("Title", ""),
        "author": metadata.get("Author", ""),
        "subject": metadata.get("Subject", ""),
    }

    return summary


@mcp.tool()
async def extract_and_save_pdf_metadata(
    file_path: str,
    output_json_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Extract metadata from a PDF file and save it to a JSON file.

    Args:
        file_path:
            Absolute or relative path to the PDF file that is accessible
            from the MCP server environment.
        output_json_path:
            Optional path for the metadata JSON file.
            - If omitted or empty: a file with the same base name as the PDF
              and suffix '.metadata.json' is created in the same directory.
            - If a directory path is provided: the file name
              '<original_stem>_metadata.json' is created inside that directory.
            - If a file path is provided: metadata is written to that file.

    Returns:
        A dictionary with:
            - metadata: The extracted metadata dictionary.
            - json_file_path: Absolute path to the JSON file where metadata
              was written.
    """
    pdf_path = _validate_pdf_path(file_path)
    metadata = _read_pdf_metadata(pdf_path)

    if not output_json_path or not output_json_path.strip():
        # Default: same directory as PDF, with ".metadata.json" suffix
        json_path = pdf_path.with_suffix(".metadata.json")
    else:
        candidate_path = Path(output_json_path)
        if candidate_path.exists() and candidate_path.is_dir():
            # Provided path is a directory; place a file inside it
            json_path = candidate_path / f"{pdf_path.stem}_metadata.json"
        elif (
            not candidate_path.exists()
            and output_json_path.endswith(("/", "\\"))
        ):
            # Non-existent path but looks like a directory (trailing slash)
            json_path = candidate_path / f"{pdf_path.stem}_metadata.json"
        else:
            # Treat as file path
            json_path = candidate_path

    resolved_json_path = _save_metadata_to_json(metadata, json_path)

    return {
        "metadata": metadata,
        "json_file_path": str(resolved_json_path),
    }


if __name__ == "__main__":
    try:
        print("Starting PDF metadata MCP server...")
        mcp.run(transport="streamable-http")
    except Exception as exc:  # pragma: no cover - startup failures
        print(f"Error while running MCP server: {exc}", file=sys.stderr)
        sys.exit(1)
