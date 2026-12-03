"""Index local Skill frontmatter, materializing a body only upon request."""
from pathlib import Path
import re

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

    def load(self, name):
        return self.paths[name].read_text()
