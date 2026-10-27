"""Failure-isolated full-text article extraction."""

import logging
import asyncio

import trafilatura
import httpx

from app.ingest.http import download_document


logger = logging.getLogger(__name__)

MIN_EXTRACTED_TEXT_CHARS = 200


def download_article(url):
    async def download():
        async with httpx.AsyncClient(timeout=httpx.Timeout(10, connect=5),
                                     headers={'User-Agent': 'NewsBriefing/1.0 RSS reader'}) as client:
            return await download_document(client, url)
    return asyncio.run(download())


def extract_full_text(url: str) -> tuple[str | None, bool]:
    """Download and extract useful article text from ``url``.

    A false result tells the pipeline to use the stored RSS excerpt instead.
    Network, parsing, and extraction failures are contained at this boundary.
    """
    try:
        downloaded = download_article(url)
        if not downloaded:
            logger.warning("Could not download article text from %s", url)
            return None, False

        extracted = trafilatura.extract(
            downloaded,
            include_comments=False,
            favor_recall=True,
        )
        if not extracted:
            logger.warning("Could not extract article text from %s", url)
            return None, False

        text = extracted.strip()
        if len(text) < MIN_EXTRACTED_TEXT_CHARS:
            logger.warning(
                "Extracted article text from %s was too short (%d characters)",
                url,
                len(text),
            )
            return None, False

        return text, True
    except Exception:
        logger.exception("Article extraction failed for %s", url)
        return None, False
