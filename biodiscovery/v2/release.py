"""Checks for recognizable private content at the V2 outbound boundary."""
import os
import re


_CREDENTIAL = re.compile(r"api[_-]?key|auth[_-]?token|access[_-]?token|authorization|password|secret", re.I)
_PRIVATE_TEXT = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"
    r"|\b[ACGT]{12,32}-\d+\b"
    r"|\b(?:unit|patient|donor|subject|sample|cell|participant|individual)[_-]?\d+\b",
    re.I,
)
_CREDENTIAL_VALUE = re.compile(
    r"\bBearer[ \t]+\S+|\bsk-(?:proj-)?[A-Za-z0-9_-]{16,}\b", re.I,
)
_IDENTIFIER = (
    r"(?:(?:patient|donor|subject|participant|individual|sample)[ _.\-](?:id|identifier)s?"
    r"|(?:cell[ _.\-]?)?barcodes?|observation_joinid)"
)
_IDENTIFIER_FIELD = re.compile(rf"{_IDENTIFIER}", re.I)
# Match record layouts. A quoted identifier name in a field list or as a
# design role value (e.g. $ unit_field : chr "donor_id") is schema information.
_IDENTIFIER_RECORD = re.compile(
    rf"""^[ \t]*(?:\$[ \t]*)?["']?{_IDENTIFIER}["']?[ \t]*[:=][ \t]*[^\s,;}}]"""
    rf"""|["']{_IDENTIFIER}["'][ \t]*:\s*[^\s,;}}]"""
    rf"""|^[ \t]*\$[ \t]*{_IDENTIFIER}[ \t]*\r?\n[ \t]*\[1\][ \t]+\S"""
    rf"""|^[ \t]*"{_IDENTIFIER}"[ \t]*\r?\n[ \t]*"[^"\r\n]+"[ \t]*\r?$"""
    rf"""|^[ \t]*(?!\d+[ \t])(?:[\w.\-]+[ \t]+)*["']?{_IDENTIFIER}["']?(?:[ \t]+[\w.\-]+)*[ \t]*\r?\n[ \t]*\d+[ \t]+\S""",
    re.I | re.M,
)
_DELIMITED_HEADER = re.compile(
    rf"""^[^\n]*?(?:^|[,;\t])[ \t]*["']?{_IDENTIFIER}["']?[ \t]*(?=[,;\t]|$)[^\n]*\n[^\n]*[,;\t]""",
    re.I | re.M,
)
_MATRIX_VALUES = re.compile(
    r"^[ \t]*\[\s*\d+\s*,\s*\][ \t]+\S"
    r"|^[ \t]*\[\s*,\s*\d+\s*\][^\n]*\n[ \t]*[^\s\[]+[ \t]+[+\-]?(?:\d|\.\d)",
    re.M,
)


class ReleaseBlocked(ValueError):
    def __init__(self, rule, message):
        super().__init__(message)
        self.rule = rule

    def diagnostic(self, phase):
        return dict(stop_phase=phase, error_type=type(self).__name__, safety_rule=self.rule)


class OutputRestricted(ValueError):
    """The output stays local and the model can request a summary."""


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
        self.credentials = tuple(v.casefold() for v in credentials)
        self.private = tuple(v.casefold() for v in strings(design.get("private_identifiers")))

        def patterns(values):
            return [re.compile(r"(?<!\w)" + re.escape(value) + r"(?!\w)", re.I)
                    for value in values if value.strip().casefold() not in approved]

        self.protected = patterns(protected)
        self.contrast_labels = patterns(strings([design.get("reference"), design.get("target")]))

    def check(self, value, *, raw=False):
        self._check_private(value, raw=raw)
        if raw and isinstance(value, str) and _MATRIX_VALUES.search(value):
            raise OutputRestricted(
                "Indexed matrix values exceed the outbound data scope. "
                "Return dimensions, assay/layer names, or group-level summaries instead."
            )

    def _check_private(self, value, *, raw):
        if isinstance(value, str):
            folded = value.casefold()
            if _CREDENTIAL_VALUE.search(value) or any(v in folded for v in self.credentials):
                raise ReleaseBlocked("credential", "Outbound check detected a credential.")
            if _PRIVATE_TEXT.search(value) or any(v in folded for v in self.private):
                raise ReleaseBlocked("private_identifier", "Outbound check detected a private identifier.")
            if (any(p.search(value) for p in self.protected)
                             or raw and any(p.search(value) for p in self.contrast_labels)):
                raise ReleaseBlocked("local_design_value", "Outbound check detected a local design value.")
            if raw and (_IDENTIFIER_RECORD.search(value) or _DELIMITED_HEADER.search(value)):
                raise ReleaseBlocked("identifier_records", "Outbound check detected individual identifier records.")
        elif isinstance(value, dict):
            for key, item in value.items():
                if raw and isinstance(key, str) and _IDENTIFIER_FIELD.fullmatch(key) and item not in (None, "", [], {}):
                    raise ReleaseBlocked("identifier_records", "Outbound check detected individual identifier records.")
                self._check_private(key, raw=raw)
                self._check_private(item, raw=raw)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self._check_private(item, raw=raw)
