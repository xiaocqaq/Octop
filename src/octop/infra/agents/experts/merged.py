"""Compose role skills from portal packs without redistributing third-party assets."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from octop.infra.market.errors import PortalMarketError
from octop.infra.market.experts import MERGED_EXPERT_SOURCES
from octop.infra.market.install import install_portal_expert


def merged_expert_files(expert_id: str) -> list[tuple[str, bytes]]:
    """Download source packs and retain their skills, references and license files.

    Called in an executor before workspace upload; a missing pack or conflicting
    skill fails the composition instead of silently dropping a capability.
    """
    sources = MERGED_EXPERT_SOURCES.get(expert_id, ())
    if not sources:
        return []
    files: dict[str, bytes] = {}
    provenance: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="octop-role-") as tmp:
        root = Path(tmp)
        for slug in sources:
            installed = install_portal_expert(slug, root)
            if installed is None:
                raise PortalMarketError(f"merged expert source unavailable: {slug}")
            source = root / installed.expert_id
            provenance.append(
                {
                    "slug": slug,
                    "skills": sorted(path.parent.name for path in source.glob("skills/*/SKILL.md")),
                    "references": f"expert_sources/{slug}",
                }
            )
            for path in sorted(source.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(source).as_posix()
                # Skills keep their paths, scripts and relative references intact.
                # Source personas/manifests remain reference material, not active prompts.
                target = rel if rel.startswith("skills/") else f"expert_sources/{slug}/{rel}"
                content = path.read_bytes()
                # Upstream skills link to ../../CONNECTORS.md from their skill directory.
                targets = [target, rel] if rel == "CONNECTORS.md" else [target]
                for destination in targets:
                    if destination in files and files[destination] != content:
                        raise PortalMarketError(f"merged expert skill conflict: {destination}")
                    files[destination] = content
    files["MERGED_SOURCES.json"] = json.dumps(provenance, ensure_ascii=False, indent=2).encode()
    return list(files.items())
