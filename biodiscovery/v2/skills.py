"""Index local Skill frontmatter, materializing a body only upon request."""
from pathlib import Path
import re
import os
import stat
from contextlib import ExitStack

import yaml


class Skills:
    def __init__(self, root=None):
        self.paths = {}
        self.index = {}
        root = root or Path(__file__).resolve().parents[2] / "skills"
        for path in sorted(root.glob("*/SKILL.md")):
            if path.is_symlink() or path.parent.is_symlink():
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
            self.paths[name] = path
            self.index[name] = meta["description"]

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

    def resource(self, name, relative, offset=0, limit=6000):
        parts = relative.split("/")
        if (offset < 0 or limit < 1 or
                any(not p or p.startswith(".") or ":" in p or chr(0) in p for p in parts)):
            raise ValueError("Invalid skill resource or character range")
        path = self.paths[name]
        flags = os.O_RDONLY | os.O_NOFOLLOW
        with ExitStack() as stack:
            fd = os.open(path.parent, flags | os.O_DIRECTORY)
            stack.callback(os.close, fd)
            for part in parts[:-1]:
                fd = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
                stack.callback(os.close, fd)
            fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(fd, encoding="utf-8") as stream:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    raise ValueError("Expected a regular text resource")
                remaining = min(offset, st.st_size)
                while remaining and (skipped := stream.read(min(remaining, 65536))):
                    remaining -= len(skipped)
                chunk = stream.read(limit + 1)
                if chr(0) in chunk:
                    raise ValueError("Expected a text resource")
        return dict(path=relative, offset=offset, text=chunk[:limit],
                    next_offset=offset+limit if len(chunk)>limit else None)

    def load(self, name):
        return self.resource(name, "SKILL.md", limit=8000)["text"]
