"""Controller-owned snapshots and bounded, read-only views of arbitrary result files."""
import base64
import csv
import hashlib
import json
import os
from pathlib import Path
import stat
from uuid import uuid4


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _inspect_file(directory, name, max_bytes, dest=None):
    if not name or name in (".", "..") or Path(name).name != name:
        raise ValueError("Expected a filename in the kernel working directory")
    # O_NOFOLLOW and fstat apply to the same open descriptor. Never follow kernel-owned links.
    fd = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    h = hashlib.sha256()
    size = 0
    with os.fdopen(fd, "rb") as src:
        st = os.fstat(src.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            raise ValueError("Artifact exceeds the file budget or is not a regular file")
        while block := src.read(1 << 20):
            size += len(block)
            if size > max_bytes:
                raise ValueError("Artifact exceeded the file budget")
            h.update(block)
            if dest is not None:
                dest.write(block)
        after = os.fstat(src.fileno())
        if size != after.st_size or (st.st_size, st.st_mtime_ns, st.st_ctime_ns) != (
                after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError("Artifact changed while being read")
    return h.hexdigest(), size


def fingerprint_file(directory, name, max_bytes):
    try:
        return _inspect_file(directory, name, max_bytes)[0]
    except FileNotFoundError:
        return None


def archive_file(directory, name, root, max_bytes, *, before_sha256=None):
    artifact_id = uuid4().hex
    suffix = ".png" if Path(name).suffix.lower() == ".png" else ""
    path = root / "artifacts" / (artifact_id + suffix)
    dest = path.open("xb")
    try:
        with dest:
            sha256, size = _inspect_file(directory, name, max_bytes, dest)
            if sha256 == before_sha256:
                raise ValueError("File content is unchanged from before this cell")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return dict(artifact_id=artifact_id, name=name, path=str(path.relative_to(root)),
                sha256=sha256, bytes=size)


def view_file(root, item, offset, limit, columns, *, page_chars=24000, image_bytes=4 << 20):
    path = root / item["path"]
    ext = Path(item["name"]).suffix.lower()
    if ext == ".png":
        if item["bytes"] > image_bytes:
            raise ValueError(f"PNG exceeds the {image_bytes >> 20} MiB image budget; render a smaller image")
        with path.open("rb") as stream:
            blob = stream.read(image_bytes + 1)
        if len(blob) > image_bytes:
            raise ValueError(f"PNG exceeds the {image_bytes >> 20} MiB image budget; render a smaller image")
        if not blob.startswith(PNG_SIGNATURE):
            raise ValueError("Invalid PNG")
        return dict(name=item["name"], bytes=len(blob)), base64.b64encode(blob).decode()
    if ext in (".csv", ".tsv"):
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f, delimiter="\t" if ext == ".tsv" else ",")
            fields = reader.fieldnames or []
            selected = columns or fields
            if set(selected) - set(fields):
                raise ValueError("Unknown column")
            rows = []
            used_chars = 2
            more = False
            for index, row in enumerate(reader):
                if index < offset:
                    continue
                if len(rows) == limit:
                    more = True
                    break
                record = {k: row[k] for k in selected}
                record_chars = len(json.dumps(record, ensure_ascii=False)) + (2 if rows else 0)
                if used_chars + record_chars > page_chars:
                    if not rows:
                        raise ValueError("Select fewer or smaller columns")
                    more = True
                    break
                rows.append(record)
                used_chars += record_chars
        return dict(name=item["name"], columns=selected, offset=offset, rows=rows, more=more,
                    offset_unit="rows", next_offset=offset + len(rows) if more else None), None
    if ext in (".txt", ".json", ".md", ".log"):
        with path.open(encoding="utf-8") as f:
            # Offsets count characters so a page can end in the middle of a long line.
            remaining = min(offset, item["bytes"])
            while remaining and (skipped := f.read(min(remaining, 65536))):
                remaining -= len(skipped)
            chunks = []
            for _ in range(limit):
                line = f.readline(page_chars - sum(map(len, chunks)))
                if not line:
                    break
                chunks.append(line)
            content = "".join(chunks)
            more = bool(f.read(1))
            return dict(name=item["name"], offset=offset, text=content, more=more,
                        offset_unit="characters", next_offset=offset + len(content) if more else None), None
    return dict(name=item["name"], bytes=item["bytes"], sha256=item["sha256"],
                note="Binary artifact archived. Use R to extract a smaller representation."), None
