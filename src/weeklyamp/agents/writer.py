"""Writer agent — generates and rewrites section drafts."""

from __future__ import annotations

import json
from typing import Optional

from weeklyamp.content.past_use import draft_without_repeats
from weeklyamp.agents.base import AgentBase
from weeklyamp.content.generator import generate_draft_with_usage
from weeklyamp.content.images import ensure_images
from weeklyamp.content.factcheck import SourceDoc, fetch_reference, run_factcheck, save_source_pack
from weeklyamp.core.config import get_prompt_template
from weeklyamp.core.models import WORD_COUNT_MAX_TOKENS
from weeklyamp.research.locale_facts import (
    audit_draft,
    build_writer_context,
    format_findings,
)


class WriterAgent(AgentBase):
    agent_type = "writer"
    default_name = "Staff Writer"
    default_persona = "Versatile music journalist who can adapt tone and style to any section."
    default_system_prompt = (
        "You are a staff writer for TrueFans DISPATCH. "
        "You write compelling, accurate content for independent artists and songwriters. "
        "Match the tone and style specified for each section."
    )

    def _run(self, task_id: int) -> Optional[dict]:
        task = self.repo.get_task(task_id)
        if not task:
            return {"error": "Task not found"}

        task_type = task["task_type"]
        input_data = json.loads(task.get("input_json", "{}"))

        if task_type == "write_section":
            return self.write_section(
                task_id,
                task.get("issue_id"),
                task.get("section_slug", ""),
                locale_slug=input_data.get("locale_slug", ""),
            )
        elif task_type == "rewrite":
            return self.rewrite(
                task_id,
                input_data.get("draft_id"),
                input_data.get("feedback", ""),
            )
        elif task_type == "adapt_tone":
            return self.adapt_tone(
                task_id,
                input_data.get("draft_id"),
                input_data.get("tone_direction", ""),
            )
        else:
            return {"error": f"Unknown task type: {task_type}"}

    def write_section(
        self,
        task_id: int,
        issue_id: Optional[int] = None,
        section_slug: str = "",
        locale_slug: str = "",
    ) -> dict:
        """Write a section draft using prompt template and generate_draft.

        If `locale_slug` is set, the writer is constrained to a verified facts
        sheet (data/locales/<slug>.yaml) and the resulting draft is audited
        against that sheet. Every draft, local or not, is then fact-checked
        (content/factcheck.py); failures block approval, not saving.
        """
        if not issue_id or not section_slug:
            return {"error": "issue_id and section_slug required"}

        section = self.repo.get_section(section_slug)
        if not section:
            return {"error": f"Section {section_slug} not found"}

        # Load prompt template
        template = get_prompt_template(section_slug)
        if not template:
            template = f"Write the {section['display_name']} section for the newsletter."

        # Get editorial inputs
        inputs = self.repo.get_editorial_inputs(issue_id, section_slug)
        topic = inputs[0]["topic"] if inputs else ""
        notes = inputs[0]["notes"] if inputs else ""
        refs = inputs[0].get("reference_urls", "") if inputs else ""

        # Get relevant research content
        content_items = self.repo.get_unused_content(section_slug, limit=3)
        # The source pack: everything the writer may draw on, saved with the
        # draft so the fact-check (content/factcheck.py) checks against the
        # same material. The writer used to see 200-character snippets, which
        # left it filling gaps from memory; it now gets the text itself.
        source_pack = [
            SourceDoc(c.get("title") or c.get("url", ""), c.get("url", "") or "",
                      (c.get("full_text") or c.get("summary") or "")[:6000], "research")
            for c in content_items
        ]
        for url in [u.strip() for u in (refs or "").split("\n") if u.strip()]:
            fetched = fetch_reference(url)
            if fetched is not None:
                source_pack.append(fetched)
        if notes.strip():
            source_pack.append(SourceDoc("Editor's notes for this section", "", notes, "notes"))
        reference_content = "\n\n".join(
            f"[{i}] {s.title} {s.url}\n{s.text[:3000]}" for i, s in enumerate(source_pack, 1)
        )
        source_rule = (
            "\n\nACCURACY RULE: use only facts that appear in the reference material above. "
            "Every name, date, weekday, time, price, number and quote must come from it, and "
            "quotes must be word for word. If something you'd like to say isn't there, leave "
            "it out. Every section is fact-checked against this material before it can be "
            "published, and anything not in it will be removed."
        )

        # Build prompt
        prompt = template.replace("{{newsletter_name}}", self.config.newsletter.name)
        prompt = prompt.replace("{{topic}}", topic)
        prompt = prompt.replace("{{notes}}", notes)
        prompt = prompt.replace("{{reference_content}}", reference_content or refs)
        prompt += source_rule

        # Determine max tokens from word count label
        wc_label = section.get("word_count_label", "medium")
        max_tokens = WORD_COUNT_MAX_TOKENS.get(wc_label, 1500)

        # Get this agent's system prompt for persona injection
        agent_row = self._ensure_agent()
        agent_system_prompt = agent_row.get("system_prompt", "") if agent_row else ""

        # Hyperlocal editions: prepend the verified facts sheet for the locale
        # so the writer can ONLY reference real, sourced entities. Without this
        # constraint the model invents venues, studios, and people from
        # training-era memory — see data/locales/README.md for context.
        locale_load_error = ""
        if locale_slug:
            try:
                locale_context = build_writer_context(locale_slug)
                source_pack.append(SourceDoc(f"Verified fact sheet: {locale_slug}", "",
                                             locale_context, "factsheet"))
                agent_system_prompt = (
                    f"{locale_context}\n\n{agent_system_prompt}".strip()
                )
            except FileNotFoundError as exc:
                locale_load_error = str(exc)

        # Generate with persona — capture actual token usage (not max)
        # so per-edition cost telemetry reflects real spend, not the
        # upper bound we'd pay if every generation hit the cap.
        # Recommendation sections are told what they've already featured and
        # rewritten once if they repeat it (content/past_use.py).
        spent = [0]

        def _gen(p: str) -> tuple:
            out = generate_draft_with_usage(
                p, self.config, max_tokens_override=max_tokens, system_prompt=agent_system_prompt,
            )
            spent[0] += out[2] or 0
            return out

        (content, model, _t), prompt = draft_without_repeats(self.repo, section_slug, issue_id, prompt, _gen)
        tokens_used = spent[0]

        # The generator returns empty content on provider failure rather
        # than raising, so without this check a rejected request saves an
        # empty draft and the task reports success. Fail loudly instead —
        # a run that generated nothing should not look like a clean run.
        if not (content or "").strip():
            raise RuntimeError(
                f"Generation returned no content for section '{section_slug}' "
                f"(model={model}). Check provider logs for a rejected request."
            )

        # Enforce the 2-image floor per Paul 2026-04-17: every edition
        # / genre / city / artist issue needs at least 2 images. The
        # helper tries content-matched CC0 images first, falls back to
        # generic music imagery placed near any poll/survey block.
        section_title = (section.get("display_name") or section_slug).strip()
        content = ensure_images(content, section_slug=section_slug, section_title=section_title, min_images=2)

        # Save draft
        draft_id = self.repo.create_draft(
            issue_id=issue_id,
            section_slug=section_slug,
            content=content,
            ai_model=model,
            prompt_used=prompt[:500],
        )

        # Save the source pack and fact-check the draft. The check never
        # stops the draft being saved; it stops it being approved.
        save_source_pack(self.repo, draft_id, source_pack)
        try:
            check = run_factcheck(self.repo, self.config, draft_id, trigger="draft")
            factcheck_summary = {"status": check.status, "blockers": len(check.blockers),
                                 "claims": len(check.claims)}
        except Exception as exc:
            factcheck_summary = {"status": "error", "error": str(exc)}

        # Mark content as used
        for c in content_items:
            self.repo.mark_content_used(c["id"])

        self.log_output(task_id, "draft", content, tokens_used=tokens_used)

        result: dict = {
            "draft_id": draft_id,
            "section": section_slug,
            "word_count": len(content.split()),
            "factcheck": factcheck_summary,
        }

        if locale_slug and not locale_load_error:
            findings = audit_draft(content, locale_slug)
            errors = [f for f in findings if f.severity == "error"]
            warns = [f for f in findings if f.severity == "warn"]
            self.log_output(
                task_id,
                "audit",
                format_findings(findings),
                metadata={
                    "locale_slug": locale_slug,
                    "error_count": len(errors),
                    "warn_count": len(warns),
                    "errors": [
                        {"kind": f.kind, "name": f.name, "detail": f.detail}
                        for f in errors
                    ],
                    "warnings": [
                        {"kind": f.kind, "name": f.name, "detail": f.detail}
                        for f in warns
                    ],
                },
            )
            result["audit"] = {
                "locale_slug": locale_slug,
                "error_count": len(errors),
                "warn_count": len(warns),
                "errors": [{"name": f.name, "detail": f.detail} for f in errors],
            }
        elif locale_load_error:
            result["audit_skipped"] = locale_load_error

        return result

    def rewrite(self, task_id: int, draft_id: Optional[int] = None, feedback: str = "") -> dict:
        """Incorporate feedback and regenerate a draft."""
        if not draft_id:
            return {"error": "draft_id required"}

        # Get existing draft
        conn = self.repo._conn()
        row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
        conn.close()
        if not row:
            return {"error": f"Draft {draft_id} not found"}

        draft = dict(row)
        prompt = (
            f"Rewrite the following newsletter section incorporating this feedback:\n\n"
            f"Feedback: {feedback}\n\n"
            f"Original content:\n{draft['content']}"
        )

        content, model, tokens_used = generate_draft_with_usage(prompt, self.config)
        self.repo.update_draft_content(draft_id, content)
        run_factcheck(self.repo, self.config, draft_id, trigger="rewrite")
        self.log_output(task_id, "rewrite", content, tokens_used=tokens_used)

        return {"draft_id": draft_id, "rewritten": True}

    def adapt_tone(self, task_id: int, draft_id: Optional[int] = None, tone_direction: str = "") -> dict:
        """Adjust tone without full rewrite."""
        if not draft_id:
            return {"error": "draft_id required"}

        conn = self.repo._conn()
        row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
        conn.close()
        if not row:
            return {"error": f"Draft {draft_id} not found"}

        draft = dict(row)
        prompt = (
            f"Adjust the tone of this newsletter section. Direction: {tone_direction}\n"
            f"Keep the core content the same but shift the voice/tone as directed.\n\n"
            f"Content:\n{draft['content']}"
        )

        content, model, tokens_used = generate_draft_with_usage(
            prompt, self.config, max_tokens_override=1500
        )
        self.repo.update_draft_content(draft_id, content)
        run_factcheck(self.repo, self.config, draft_id, trigger="rewrite")
        self.log_output(task_id, "tone_adapt", content, tokens_used=tokens_used)

        return {"draft_id": draft_id, "tone_adapted": True}
