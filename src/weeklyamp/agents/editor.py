"""Editor-in-Chief agent — plans issues, assigns sections, reviews drafts."""

from __future__ import annotations

import json
from typing import Optional

from weeklyamp.agents.base import AgentBase
from weeklyamp.content.generator import generate_draft_with_usage, resolve_review_model
from weeklyamp.content.rotation import select_rotating_sections
from weeklyamp.content.sections import get_draftable_section_slugs


class EditorInChiefAgent(AgentBase):
    agent_type = "editor_in_chief"
    default_name = "Editor-in-Chief"
    default_persona = "Experienced magazine editor with a keen eye for compelling content and audience engagement."
    default_system_prompt = (
        "You are the Editor-in-Chief of TrueFans DISPATCH. "
        "You plan issues, assign sections to writers, review drafts for quality, "
        "and ensure each issue tells a cohesive story for independent artists."
    )

    def _run(self, task_id: int) -> Optional[dict]:
        task = self.repo.get_task(task_id)
        if not task:
            return {"error": "Task not found"}

        task_type = task["task_type"]
        input_data = json.loads(task.get("input_json", "{}"))

        if task_type == "plan_issue":
            return self.plan_issue(task_id, task.get("issue_id"))
        elif task_type == "assign_sections":
            return self.assign_sections(task_id, task.get("issue_id"))
        elif task_type == "review_drafts":
            return self.review_drafts(task_id, task.get("issue_id"))
        elif task_type == "approve_issue":
            return self.approve_issue(task_id, task.get("issue_id"))
        else:
            return {"error": f"Unknown task type: {task_type}"}

    def plan_issue(self, task_id: int, issue_id: Optional[int] = None) -> dict:
        """Decide which sections to include and create editorial calendar entry."""
        if not issue_id:
            return {"error": "No issue_id provided"}

        issue = self.repo.get_issue(issue_id)
        if not issue:
            return {"error": f"Issue {issue_id} not found"}

        # Select rotating sections
        rotating_slugs = select_rotating_sections(self.repo)
        core_sections = self.repo.get_sections_by_type("core")
        core_slugs = [s["slug"] for s in core_sections]

        all_slugs = core_slugs + rotating_slugs

        # Create calendar entry
        self.repo.create_calendar_entry(
            issue_id=issue_id,
            theme=issue.get("title", ""),
            section_assignments=json.dumps(all_slugs),
            status="planned",
        )

        self.log_output(task_id, "plan", json.dumps({
            "core_sections": core_slugs,
            "rotating_sections": rotating_slugs,
        }))

        return {"sections": all_slugs, "issue_id": issue_id}

    def assign_sections(self, task_id: int, issue_id: Optional[int] = None) -> dict:
        """Create writer tasks for each section, routing to specialist writers."""
        if not issue_id:
            return {"error": "No issue_id provided"}

        # Fallback writer if no specialist found
        fallback_writer = self.repo.get_agent_by_type("writer")
        if not fallback_writer:
            return {"error": "No writer agent found"}

        # Respect the per-issue section cap. Assigning the whole library
        # here would hand every writer a task and bypass the cap that the
        # CLI and autopilot paths already honour — one write call plus one
        # review call per section, so the cost lands twice.
        # Scope to the issue's edition — an unscoped run drafts whatever
        # the library offers, which fills a fan issue with industry copy.
        issue = self.repo.get_issue(issue_id) or {}
        slugs = get_draftable_section_slugs(
            self.repo, self.config, edition_slug=issue.get("edition_slug", "") or ""
        )
        created_tasks = []

        for slug in slugs:
            # Route to specialist writer for this section
            writer = self.repo.get_writer_for_section(slug) or fallback_writer
            t_id = self.repo.create_agent_task(
                agent_id=writer["id"],
                task_type="write_section",
                issue_id=issue_id,
                section_slug=slug,
                priority=3,
            )
            created_tasks.append({"task_id": t_id, "section": slug, "writer": writer["name"]})

        self.log_output(task_id, "assignments", json.dumps(created_tasks))
        return {"assigned": len(created_tasks), "tasks": created_tasks}

    def review_drafts(self, task_id: int, issue_id: Optional[int] = None) -> dict:
        """AI-review each draft for the issue."""
        if not issue_id:
            return {"error": "No issue_id provided"}

        drafts = self.repo.get_drafts_for_issue(issue_id)
        reviews = []
        total_tokens = 0

        for draft in drafts:
            if draft["status"] not in ("pending", "revised"):
                continue

            prompt = (
                f"Review this newsletter section draft. Rate it 1-10 for quality, "
                f"relevance, and tone. Suggest specific improvements if needed.\n\n"
                f"Section: {draft['section_slug']}\n"
                f"Content:\n{draft['content'][:2000]}"
            )

            try:
                # One call per draft — the highest call count in the
                # pipeline. Rating 1-10 and listing fixes doesn't need the
                # writing model, so this runs on the cheaper review tier.
                review_text, model, tokens_used = generate_draft_with_usage(
                    prompt, self.config, max_tokens_override=500,
                    model_override=resolve_review_model(self.config),
                )
                total_tokens += tokens_used
                reviews.append({
                    "draft_id": draft["id"],
                    "section": draft["section_slug"],
                    "review": review_text,
                })
            except Exception as e:
                reviews.append({
                    "draft_id": draft["id"],
                    "section": draft["section_slug"],
                    "error": str(e),
                })

        self.log_output(task_id, "reviews", json.dumps(reviews), tokens_used=total_tokens)
        return {"reviewed": len(reviews), "reviews": reviews}

    def approve_issue(self, task_id: int, issue_id: Optional[int] = None) -> dict:
        """Mark all approved drafts and advance issue status."""
        if not issue_id:
            return {"error": "No issue_id provided"}

        from weeklyamp.content import factcheck as _fc

        drafts = self.repo.get_drafts_for_issue(issue_id)
        approved = 0
        held: dict[str, list[str]] = {}
        for draft in drafts:
            if draft["status"] == "pending":
                # The agent never approves past the fact-check: held sections
                # wait for a person on the Review page.
                reasons = _fc.draft_gate(self.repo, draft) if _fc.enforcing(self.config) else []
                if reasons:
                    held[draft["section_slug"]] = reasons
                    continue
                self.repo.update_draft_status(draft["id"], "approved")
                approved += 1

        self.repo.update_issue_status(issue_id, "reviewing")
        self.log_output(task_id, "approval", json.dumps({"approved": approved, "held": held}))
        return {"approved": approved, "held_for_factcheck": held, "issue_id": issue_id}
