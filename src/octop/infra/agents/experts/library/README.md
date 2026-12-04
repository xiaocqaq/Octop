# Expert template library

The install tree includes the blank `default` scaffold, terminal and cloud
operations templates, and seven comprehensive `role-*` templates shown under the
market's comprehensive experts tab. Other templates are installed from the
remote expert market.

The comprehensive templates cover development, product, design, QA, marketing, data
analysis, and office workflows. They install the skills, scripts, references and licenses
from their source market packs at creation time; creating a new role needs market access.
Source personas are retained under `expert_sources/` without replacing the role prompt.
`MERGED_SOURCES.json` records the installed skill mapping. Existing agents are untouched.
Published snapshots preserve their saved contents and never download source packs.
Their source references and licenses are retained when exporting a merged expert.

Fine-grained packs are hidden from the market list but retain their detail/install URLs.
The market keeps eight independent entries alongside the seven comprehensive roles. They use the existing expert installation flow and can be selected
as team members. See `ROLE_EXPERTS_LICENSE.md` for the upstream role catalog
and license.
