"""pypdf's `DocumentInformation` over the text entries of /Info."""

from __future__ import annotations

from datetime import datetime
from typing import Any

# The parts a PDF date may stop after, shortest first: pypdf's order, which
# decides how a date with an odd number of digits is read.
_DATE_FORMATS = (
    "D:%Y",
    "D:%Y%m",
    "D:%Y%m%d",
    "D:%Y%m%d%H",
    "D:%Y%m%d%H%M",
    "D:%Y%m%d%H%M%S",
    "D:%Y%m%d%H%M%S%z",
)


def _parse_date(text: str | None) -> datetime | None:
    """A PDF date (`D:YYYYMMDDhhmmss+hh'mm'`) as pypdf reads it: naive without
    an offset, None when missing or empty, ValueError when malformed."""
    if not text:
        return None
    date = f"D:{text}" if text[0].isdigit() else text
    if date[-1] in "Zz":
        date += "0000"
    date = date.replace("Z", "+").replace("z", "+").replace("'", "")
    sign = max(date.find("+"), date.find("-"))
    if sign > 0 and len(date) - sign != 5:
        date += "00"  # an offset in whole hours
    for date_format in _DATE_FORMATS:
        try:
            return datetime.strptime(date, date_format)
        except ValueError:
            continue
    raise ValueError(f"not a PDF date: {text!r}")


class DocumentInformation(dict[str, str]):
    """The text entries of /Info, keyed by PDF name ("/Title") as in pypdf,
    with the standard entries as attributes.

    It is a detached copy: a change to it does not edit the document. A name
    without its slash ("Title"), the key this property used before, still
    finds its entry.

    The `_raw` attributes are the entry's text. pypdf gives bytes there when
    it cannot decode the string.
    """

    def __missing__(self, key: Any) -> str:
        if not isinstance(key, str) or key.startswith("/"):
            raise KeyError(key)
        return self[f"/{key}"]

    def __contains__(self, key: object) -> bool:
        return super().__contains__(key) or super().__contains__(f"/{key}")

    def get(self, key: str, default: Any = None) -> Any:
        return self[key] if key in self else default

    @property
    def title(self) -> str | None:
        """/Title; None also when it is empty, unlike the other entries (as
        in pypdf)."""
        return self.get("/Title") or None

    @property
    def title_raw(self) -> str | None:
        return self.get("/Title")

    @property
    def author(self) -> str | None:
        return self.get("/Author")

    @property
    def author_raw(self) -> str | None:
        return self.get("/Author")

    @property
    def subject(self) -> str | None:
        return self.get("/Subject")

    @property
    def subject_raw(self) -> str | None:
        return self.get("/Subject")

    @property
    def keywords(self) -> str | None:
        return self.get("/Keywords")

    @property
    def keywords_raw(self) -> str | None:
        return self.get("/Keywords")

    @property
    def creator(self) -> str | None:
        """The application that made the original document."""
        return self.get("/Creator")

    @property
    def creator_raw(self) -> str | None:
        return self.get("/Creator")

    @property
    def producer(self) -> str | None:
        """The application that converted the document to PDF."""
        return self.get("/Producer")

    @property
    def producer_raw(self) -> str | None:
        return self.get("/Producer")

    @property
    def creation_date(self) -> datetime | None:
        """/CreationDate as a datetime; ValueError when it is malformed."""
        return _parse_date(self.get("/CreationDate"))

    @property
    def creation_date_raw(self) -> str | None:
        return self.get("/CreationDate")

    @property
    def modification_date(self) -> datetime | None:
        """/ModDate as a datetime; ValueError when it is malformed."""
        return _parse_date(self.get("/ModDate"))

    @property
    def modification_date_raw(self) -> str | None:
        return self.get("/ModDate")
