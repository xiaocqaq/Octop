"""Comprehensive experts retain real source assets, with no partial installation."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from octop.infra.agents.experts import merged
from octop.infra.agents.experts.catalog import seed_expert_directory
from octop.infra.market.errors import PortalMarketError
from octop.infra.market.install import PortalExpertInstall


async def test_merged_sources_survive_publishing_and_reinstallation(
    tmp_path: Path, source_packs: list[str]
) -> None:
    from deepagents.backends import FilesystemBackend
    from octop_harness.backends.workspace import BackendWorkspace

    from octop.infra.agents.experts.catalog import WORKSPACE_MANIFEST_PATH
    from octop.infra.agents.experts.publish import export_agent_workspace_to_dir

    root = tmp_path / "source"
    root.mkdir()
    workspace = BackendWorkspace(FilesystemBackend(root_dir=str(root), virtual_mode=True), root)
    assets = merged.merged_expert_files("role-fixture")
    assets.append((WORKSPACE_MANIFEST_PATH, json.dumps({"id": "role-fixture"}).encode()))
    await workspace.aupload_many(assets)
    snapshot = tmp_path / "snapshot"
    await export_agent_workspace_to_dir(workspace=workspace, dest=snapshot)
    destination = AsyncMock()
    await seed_expert_directory(expert_dir=snapshot, workspace=destination)
    restored = dict(destination.aupload_many.call_args.args[0])
    assert all(restored[rel] == content for rel, content in assets)
    assert source_packs == ["first", "second"]


@pytest.fixture
def source_packs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.setitem(merged.MERGED_EXPERT_SOURCES, "role-fixture", ("first", "second"))

    def install(slug: str, root: Path) -> PortalExpertInstall:
        calls.append(slug)
        skill = root / slug / "skills" / slug
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(f"# {slug}", encoding="utf-8")
        (skill / "LICENSE.txt").write_text("License retained", encoding="utf-8")
        scripts = skill / "scripts"
        scripts.mkdir()
        (scripts / "example.bin").write_bytes(b"\x00\xff")
        (root / slug / "AGENTS.md").write_text("Source persona", encoding="utf-8")
        (root / slug / "LICENSE.txt").write_text("Source license", encoding="utf-8")
        (root / slug / "CONNECTORS.md").write_text("Source connectors", encoding="utf-8")
        return PortalExpertInstall(slug, slug, None)

    monkeypatch.setattr(merged, "install_portal_expert", install)
    return calls


async def test_seed_merges_skills_licenses_and_binary_assets_without_replacing_persona(
    tmp_path: Path, source_packs: list[str]
) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"id": "role-fixture"}))
    (tmp_path / "AGENTS.md").write_text("Comprehensive persona")
    workspace = AsyncMock()
    count = await seed_expert_directory(
        expert_dir=tmp_path, workspace=workspace, merge_sources=True
    )
    files = dict(workspace.aupload_many.call_args.args[0])
    assert source_packs == ["first", "second"]
    assert count == len(files)
    assert files["AGENTS.md"] == b"Comprehensive persona"
    assert files["CONNECTORS.md"] == b"Source connectors"
    for slug in source_packs:
        assert files[f"skills/{slug}/SKILL.md"] == f"# {slug}".encode()
        assert files[f"skills/{slug}/LICENSE.txt"] == b"License retained"
        assert files[f"skills/{slug}/scripts/example.bin"] == b"\x00\xff"
        assert files[f"expert_sources/{slug}/AGENTS.md"] == b"Source persona"
    assert [item["slug"] for item in json.loads(files["MERGED_SOURCES.json"])] == source_packs


async def test_missing_source_does_not_upload_a_partial_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"id": "role-dev"}))
    monkeypatch.setattr(merged, "install_portal_expert", lambda *_args: None)
    workspace = AsyncMock()
    with pytest.raises(PortalMarketError, match="source unavailable"):
        await seed_expert_directory(expert_dir=tmp_path, workspace=workspace, merge_sources=True)
    workspace.aupload_many.assert_not_called()


def test_conflicting_skills_fail_instead_of_overwriting(
    monkeypatch: pytest.MonkeyPatch, source_packs: list[str]
) -> None:
    install = merged.install_portal_expert

    def conflicting(slug: str, root: Path) -> PortalExpertInstall | None:
        result = install(slug, root)
        (root / slug / "skills" / slug).rename(root / slug / "skills" / "shared")
        return result

    monkeypatch.setattr(merged, "install_portal_expert", conflicting)
    with pytest.raises(PortalMarketError, match="skill conflict: skills/shared/SKILL.md"):
        merged.merged_expert_files("role-fixture")


@pytest.mark.parametrize("expert_id", ["role-dev", "general-assistant"])
@pytest.mark.parametrize("with_skills", [False, True])
async def test_snapshot_does_not_download_even_when_its_id_matches_a_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_skills: bool, expert_id: str
) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"id": expert_id}))
    if with_skills:
        skill = tmp_path / "skills" / "saved" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("Saved version")
    monkeypatch.setattr(
        merged, "install_portal_expert", lambda *_args: pytest.fail("snapshot must stay offline")
    )
    workspace = AsyncMock()
    await seed_expert_directory(expert_dir=tmp_path, workspace=workspace)
    files = dict(workspace.aupload_many.call_args.args[0])
    if with_skills:
        assert files["skills/saved/SKILL.md"] == b"Saved version"
    else:
        assert not any(rel.startswith("skills/") for rel in files)


async def test_general_assistant_adds_office_without_losing_existing_skills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source_packs: list[str]
) -> None:
    monkeypatch.setitem(merged.MERGED_EXPERT_SOURCES, "general-assistant", ("first", "second"))
    (tmp_path / "manifest.json").write_text(
        json.dumps({"id": "general-assistant", "prompt_files": ["SOUL.md"]})
    )
    (tmp_path / "SOUL.md").write_text("Original general persona")
    (tmp_path / "AGENTS.md").write_text("Original operating instructions")
    saved = tmp_path / "skills" / "saved" / "SKILL.md"
    saved.parent.mkdir(parents=True)
    saved.write_text("Original skill")
    workspace = AsyncMock()
    await seed_expert_directory(expert_dir=tmp_path, workspace=workspace, merge_sources=True)
    files = dict(workspace.aupload_many.call_args.args[0])
    assert files["SOUL.md"] == b"Original general persona"
    assert files["AGENTS.md"].startswith(b"Original operating instructions")
    assert b"Word, Excel, PowerPoint and PDF" in files["AGENTS.md"]
    assert files["skills/saved/SKILL.md"] == b"Original skill"
    assert files["skills/first/SKILL.md"] == b"# first"
    manifest = json.loads(files[".octop/manifest.json"])
    assert manifest["prompt_files"] == ["SOUL.md", "AGENTS.md"]
    assert "PDF" in manifest["description"]["zh"]
    assert source_packs == ["first", "second"]


async def test_source_skill_conflict_with_original_pack_does_not_upload(
    tmp_path: Path, source_packs: list[str]
) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"id": "role-fixture"}))
    saved = tmp_path / "skills" / "first" / "SKILL.md"
    saved.parent.mkdir(parents=True)
    saved.write_text("Different original skill")
    workspace = AsyncMock()
    with pytest.raises(PortalMarketError, match="skill conflict: skills/first/SKILL.md"):
        await seed_expert_directory(expert_dir=tmp_path, workspace=workspace, merge_sources=True)
    workspace.aupload_many.assert_not_called()


def test_unmerged_expert_does_not_download(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        merged, "install_portal_expert", lambda *_args: pytest.fail("unexpected download")
    )
    assert merged.merged_expert_files("default") == []
