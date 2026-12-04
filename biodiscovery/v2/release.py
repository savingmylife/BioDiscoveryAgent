"""Checks for recognizable private content at the V2 outbound boundary."""
import os
import re


_CREDENTIAL = re.compile(r"api[_-]?key|auth[_-]?token|access[_-]?token|authorization|password|secret", re.I)
_PRIVATE_TEXT = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"
    r"|\b[ACGT]{12,32}-\d+\b"
    r"|\b(?:unit|patient|donor|subject|sample|cell|participant|individual)[_-]?\d+\b"
    r"|\bBearer[ \t]+\S+",
    re.I,
)
_RAW_TEXT = re.compile(
    r"\b(?:patient|donor|subject|participant|individual|sample)[ _-](?:id|identifier)s?\b"
    r"(?=[ \"']*(?:[,;:=\t]|$))"
    r"|\b(?:cell[_ -]?)?barcodes?\b(?=[ \"']*(?:[,;:=\t]|$))"
    r"|^[ \t]*(?:\[\s*,\s*\d+\s*\]|\[\s*\d+\s*,\s*\]|\d+\s+x\s+\d+\s+[^\n]*matrix)",
    re.I | re.M,
)


class ReleaseBlocked(ValueError):
    pass


class ReleaseCheck:
    def __init__(self, design):
        labels = design.get("public_labels", [])
        if not isinstance(labels, list) or any(not isinstance(label, str) or not label.strip() for label in labels):
            raise ValueError("design.public_labels must be a list of nonblank strings")
        approved = {label.strip().casefold() for label in labels}

        def strings(value):
            if isinstance(value, str):
                if len(value.strip()) >= 4:
                    yield value
            elif isinstance(value, dict):
                for item in value.values():
                    yield from strings(item)
            elif isinstance(value, list):
                for item in value:
                    yield from strings(item)

        # Role mappings and contrast labels are excluded from the request by construction.
        # Only implicit design matches honor public labels. The other checks still apply.
        protected = set(strings({k: v for k, v in design.items() if k not in {
            "unit_field", "group_field", "batch_field", "reference", "target", "private_identifiers", "public_labels",
        }}))
        credentials = (v for k, v in os.environ.items() if _CREDENTIAL.search(k) and len(v) >= 6)
        self.literals = tuple(v.casefold() for v in {*strings(design.get("private_identifiers")), *credentials})

        def patterns(values):
            return [re.compile(r"(?<!\w)" + re.escape(value) + r"(?!\w)", re.I)
                    for value in values if value.strip().casefold() not in approved]

        self.protected = patterns(protected)
        self.contrast_labels = patterns(strings([design.get("reference"), design.get("target")]))

    def check(self, value, *, raw=False):
        if isinstance(value, str):
            folded = value.casefold()
            if ((raw and (_RAW_TEXT.search(value) or any(p.search(value) for p in self.contrast_labels)))
                    or _PRIVATE_TEXT.search(value)
                    or any(literal in folded for literal in self.literals)
                    or any(pattern.search(value) for pattern in self.protected)):
                raise ReleaseBlocked("Outbound content matched a private identifier, credential or raw matrix pattern")
        elif isinstance(value, dict):
            for key, item in value.items():
                self.check(key, raw=raw)
                self.check(item, raw=raw)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self.check(item, raw=raw)
