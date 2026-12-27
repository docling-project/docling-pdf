#!/usr/bin/env python
"""A failed page's error message names the page, not the parser's internal document key.

The threaded parser used to build "Error decoding page 2 of 1: ...", where the
"1" is the internal document key. With a larger key it reads like a page
count, so the message now reads "Error decoding page 2: ...".
"""

import re

from tests.pdf_builder import build_pdf, content_stream, parse_results


def test_failed_page_message_does_not_show_the_document_key():
    # Keep the cross-reference table and trailer: qpdf < 12 (RHEL 10 ships
    # 11.8) cannot recover a document cut before its trailer. Pages 2 and 3
    # refer to content objects that are absent from this otherwise complete file.
    page = "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents {} 0 R >>"
    pdf = build_pdf(
        [
            "<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >>",
            page.format(6),
            page.format(7),
            page.format(8),
            content_stream("0 0 20 20 re f"),
        ]
    )
    results = parse_results(pdf)
    assert bool(results[1])
    failed = [results[n] for n in sorted(results) if not bool(results[n])]

    assert [r.page_number for r in failed] == [2, 3]
    for result in failed:
        message = str(result.error)
        assert message.startswith(f"Error decoding page {result.page_number}: ")
        assert re.search(r"Error decoding page \d+ of \S+:", message) is None
        assert "truncated or damaged" in message
