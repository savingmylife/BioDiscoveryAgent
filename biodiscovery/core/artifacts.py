"""Controller-owned snapshots and bounded, read-only views of arbitrary result files."""
import base64
import csv
import hashlib
import json
import os
from pathlib import Path
import stat
from contextlib import ExitStack
from dataclasses import dataclass
from uuid import uuid4


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"
DISCOVERABLE = {".png", ".csv", ".tsv", ".txt", ".json", ".md", ".log", ".pdf", ".jpg", ".jpeg"}
SCAN_ENTRIES = 256
SCAN_DEPTH = 3


@dataclass
class FileReadBudget:
    remaining: int


def _inspect_file(directory, name, max_bytes, dest=None, *, budget=None):
    parts = name.split("/")
    if len(parts) > SCAN_DEPTH + 1 or any(part in ("", ".", "..") or "\x00" in part for part in parts):
        raise ValueError("Expected a relative file path in the kernel working directory")
    with ExitStack() as stack:
        parent = directory
        for part in parts[:-1]:
            parent = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, parent)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    h = hashlib.sha256()
    size = 0
    with os.fdopen(fd, "rb") as src:
        st = os.fstat(src.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > max_bytes:
            raise ValueError("Artifact exceeds the file budget or is not a regular file")
        if budget is not None:
            if st.st_size > budget.remaining:
                raise ValueError("Per-cell artifact byte budget exceeded")
            budget.remaining -= st.st_size
        while block := src.read(min(1 << 20, st.st_size - size + 1)):
            size += len(block)
            if size > st.st_size:
                raise ValueError("Artifact grew while being read")
            h.update(block)
            if dest is not None:
                dest.write(block)
        after = os.fstat(src.fileno())
        if after.st_nlink != 1 or size != after.st_size or (st.st_size, st.st_mtime_ns, st.st_ctime_ns) != (
                after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError("Artifact changed while being read")
    return h.hexdigest(), size


def fingerprint_file(directory, name, max_bytes, *, budget=None):
    try:
        return _inspect_file(directory, name, max_bytes, budget=budget)[0]
    except FileNotFoundError:
        return None


def scan_files(directory):
    """Find bounded candidate paths without following symlinks. None means incomplete."""
    entries = 0
    names = {}

    def visit(fd, prefix, depth):
        nonlocal entries
        with os.scandir(fd) as listing:
            for entry in listing:
                entries += 1
                if entries > SCAN_ENTRIES:
                    return False
                name = prefix + entry.name
                if depth < SCAN_DEPTH and entry.is_dir(follow_symlinks=False):
                    child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    try:
                        if not visit(child, name + "/", depth + 1):
                            return False
                    finally:
                        os.close(child)
                elif Path(name).suffix.lower() in DISCOVERABLE and entry.is_file(follow_symlinks=False):
                    st = entry.stat(follow_symlinks=False)
                    names[name] = (st.st_size, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns)
        return True

    try:
        return names if visit(directory, "", 0) else None
    except OSError:
        return None


def archive_file(directory, name, root, max_bytes, *, before_sha256=None, budget=None):
    artifact_id = uuid4().hex
    extension = Path(name).suffix.lower()
    signature = {".png": PNG_SIGNATURE, ".jpg": JPEG_SIGNATURE, ".jpeg": JPEG_SIGNATURE}.get(extension)
    suffix = extension if signature else ""
    path = root / "artifacts" / (artifact_id + suffix)
    dest = path.open("xb")
    try:
        with dest:
            sha256, size = _inspect_file(directory, name, max_bytes, dest, budget=budget)
            if sha256 == before_sha256:
                raise ValueError("File content is unchanged from before this cell")
        if signature:
            with path.open("rb") as stream:
                if stream.read(len(signature)) != signature:
                    raise ValueError("Invalid image signature")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return dict(artifact_id=artifact_id, name=name, path=str(path.relative_to(root)),
                sha256=sha256, bytes=size)


def view_file(root, item, offset, limit, columns, *, page_chars=24000, image_bytes=4 << 20):
    path = root / item["path"]
    ext = Path(item["name"]).suffix.lower()
    signatures = {".png": ("image/png", PNG_SIGNATURE),
                  ".jpg": ("image/jpeg", JPEG_SIGNATURE), ".jpeg": ("image/jpeg", JPEG_SIGNATURE)}
    if ext in signatures:
        media_type, signature = signatures[ext]
        if item["bytes"] > image_bytes:
            raise ValueError("Image exceeds the configured image byte budget; render a smaller image")
        with path.open("rb") as stream:
            blob = stream.read(image_bytes + 1)
        if (len(blob) != item["bytes"] or not blob.startswith(signature)
                or hashlib.sha256(blob).hexdigest() != item["sha256"]):
            raise ValueError("Archived image changed or has an invalid signature")
        return dict(name=item["name"], bytes=len(blob), media_type=media_type), base64.b64encode(blob).decode()
    if ext in (".csv", ".tsv"):
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f, delimiter="\t" if ext == ".tsv" else ",")
            fields = reader.fieldnames or []
            if len(set(fields)) != len(fields):
                raise ValueError("Table has duplicate column names. Re-export the source table with unique column names.")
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
        with path.open(encoding="utf-8", newline="") as f:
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
