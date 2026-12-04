"""Role templates install through the existing expert catalog."""

from __future__ import annotations

from octop.infra.agents.experts.catalog import ExpertCatalog, default_library_root


def test_role_templates_are_discoverable_and_have_real_seed_files() -> None:
    catalog = ExpertCatalog(default_library_root())
    catalog.refresh()
    roles = [item for item in catalog.list_summaries() if item.id.startswith("role-")]
    assert {
        f"role-{group}" for group in ("dev", "pm", "design", "qa", "ops", "data", "office")
    } == {item.id for item in roles}
    # Role cards must not all fall back to the same generic portrait.
    avatars = {summary.icon_url for summary in roles}
    assert len(avatars) == len(roles)
    assert all(avatar and avatar != "/experts/avatars/scene-default.svg" for avatar in avatars)
    for summary in roles:
        expert = catalog.get(summary.id)
        assert expert is not None
        assert expert.prompt_files == ["AGENTS.md"]
        assert len(expert.quick_prompts) == 6
        files = catalog.read_file_contents(summary.id)
        assert any(
            item["name"] == "AGENTS.md" and summary.label_zh in item["content"] for item in files
        )
        assert summary.task_examples is not None
        assert len(summary.task_examples["zh"]) == 3
