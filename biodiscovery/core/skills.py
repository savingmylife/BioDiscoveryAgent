"""Index local Skill frontmatter, materializing a body only upon request."""
from pathlib import Path
import re
import os
import stat
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from io import TextIOWrapper

import yaml


class Skills:
    def __init__(self, root=None):
        self.paths = {}
        self.index = {}
        root = (root or Path(__file__).resolve().parents[2] / "skills").resolve()
        self.root = root
        paths = [*root.glob("*/SKILL.md"), *root.glob("*/*/SKILL.md")]
        for path in sorted(paths):
            parts = path.relative_to(root).parts
            if (path.is_symlink() or path.parent.is_symlink()
                    or any(part.startswith(".") for part in parts[:-1])
                    or len(parts) == 3 and (path.parent.parent.is_symlink()
                                            or (path.parent.parent / "SKILL.md").is_file())):
                continue
            with path.open() as stream:
                if stream.readline().strip() != "---":
                    continue
                lines = []
                for line in stream:
                    if line.strip() == "---":
                        break
                    lines.append(line)
                else:
                    raise ValueError(f"Unterminated frontmatter in {path}")
            meta = yaml.safe_load("".join(lines))
            name = path.parent.name
            if (not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64
                    or not isinstance(meta, dict) or meta.get("name") != name
                    or not isinstance(meta.get("description"), str) or not meta["description"].strip()):
                raise ValueError(f"Invalid skill frontmatter in {path}")
            if name in self.paths:
                raise ValueError(f"Duplicate skill name {name}: {self.paths[name]} and {path}")
            self.paths[name] = path
            self.index[name] = meta["description"]

    def operation_index(self, declarations):
        """Advertise a few documented entry points per Skill, keyed by callable operation ID."""
        index = {}
        for name, description in self.index.items():
            signatures = declarations.get(name, {})
            core = sorted(signatures, key=lambda op: op.split("::", 1)[1].startswith(
                ("plot_", "inspect_", "read_", "save_", "list_")))
            if name == "dataset-profiling":
                description += (' First call: {"obj":{"$ref":"obj"}}. Omit mapping to list metadata columns. '
                                'Mapping keys: donor, sample, group, cell_type, batch, time.')
            index[name] = dict(description=description, operations={
                op: signatures[op] for op in core[:3]})
        return index

    def resources(self, name):
        root = self.paths[name].parent
        files = []
        for directory, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (Path(directory)/d).is_symlink())
            for filename in sorted(names):
                file = Path(directory) / filename
                if (not filename.startswith(".") and ":" not in filename and not file.is_symlink()
                        and file.is_file() and file != self.paths[name]):
                    files.append(file.relative_to(root).as_posix())
        return files

    def snapshot_scripts(self, destination, *, include_guides=False):
        """Archive R scripts and optionally the matching guides and resources."""
        checksums = {}
        for name in self.index:
            resources = self.resources(name)
            if include_guides:
                resources.insert(0, "SKILL.md")
            for relative in resources:
                if not include_guides and not self.is_r_script(relative):
                    continue
                archive_path = f"{name}/{relative}"
                with self._open_resource(name, relative) as stream:
                    content = stream.read()
                target = destination / archive_path
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(content)
                checksums[archive_path] = sha256(content).hexdigest()
        return checksums

    @staticmethod
    def is_r_script(relative):
        return relative.startswith("scripts/") and Path(relative).suffix.lower() == ".r"

    @contextmanager
    def _open_resource(self, name, relative):
        parts = relative.split("/")
        if any(not p or p.startswith(".") or ":" in p or chr(0) in p for p in parts):
            raise ValueError("Invalid skill resource path")
        path = self.paths[name]
        flags = os.O_RDONLY | os.O_NOFOLLOW
        with ExitStack() as stack:
            fd = os.open(self.root, flags | os.O_DIRECTORY)
            stack.callback(os.close, fd)
            for part in (*path.parent.relative_to(self.root).parts, *parts[:-1]):
                fd = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
                stack.callback(os.close, fd)
            fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(fd, "rb") as stream:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    raise ValueError("Expected a regular resource")
                yield stream

    def resource(self, name, relative, offset=0, limit=6000):
        if offset < 0 or limit < 1:
            raise ValueError("Invalid skill resource character range")
        with self._open_resource(name, relative) as raw, TextIOWrapper(raw, encoding="utf-8", newline="") as stream:
            remaining = min(offset, os.fstat(raw.fileno()).st_size)
            while remaining and (skipped := stream.read(min(remaining, 65536))):
                remaining -= len(skipped)
            chunk = stream.read(limit + 1)
            if chr(0) in chunk:
                raise ValueError("Expected a text resource")
        return dict(name=name, path=relative, offset=offset, offset_unit="characters", text=chunk[:limit],
                    truncated=len(chunk) > limit, next_offset=offset + limit if len(chunk) > limit else None)
