#!/usr/bin/env python
"""A failed page's error message names the page, not the parser's internal document key.

The threaded parser used to build "Error decoding page 2 of 1: ...", where the
"1" is the internal document key. With a larger key it reads like a page
count, so the message now reads "Error decoding page 2: ...".
"""

import re

from tests.pdf_builder import parse_results
from tests.test_unit_damaged_pages import _cut_at_60_percent, _multi_page


def test_failed_page_message_does_not_show_the_document_key():
    results = parse_results(_cut_at_60_percent(_multi_page(3)))
    failed = [results[n] for n in sorted(results) if not bool(results[n])]

    assert [r.page_number for r in failed] == [2, 3]
    for result in failed:
        message = str(result.error)
        assert message.startswith(f"Error decoding page {result.page_number}: ")
        assert re.search(r"Error decoding page \d+ of \S+:", message) is None
        assert "truncated or damaged" in message
