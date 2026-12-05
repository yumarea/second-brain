# AGENTS.md — `second-brain` Framework Team & Operating Rules

`second-brain` is the **reusable, open-source engine** for a **pure Markdown + Git** personal second brain and cross-client AI skill system (Codex, Claude Code, DeepSeek Harness, Antigravity). Personal knowledge (`kb/`), private skills, and personal history live separately in the owner's data repository (`BRAIN_DATA_DIR`, e.g., `~/brain`).

---

## Specialized Team Roles & Routing

Route work to the matching specialized role (in `.agents/plugins/brain-team/agents/`):

| Role | Owned Scope | When to Route |
| --- | --- | --- |
| `kb-architect` | Data repo `private/` (`about-me/`, `personal/`), `kb/`, `skills/brain-curator/`, `skills/knowledge-capture/` | Organizing notes, clearing `_inbox/`, maintaining `Current status`, distilling knowledge cards, syncing `index.md`, separating private notes into `private/personal/` |
| `retrieval-engineer` | `tools/brain_paths.py`, `tools/jev_recall.py`, `tools/evaluate_kb_retrieval.py`, `tools/jev_eval.py`, `skills/kb-recall/`, `examples/`, `templates/brain.config.example.json` | Improving layered BM25 chunking, archive/news filtering, Jev screening/circuit-breaker fallback, `rules` lookup, or evaluation suites |
| `automation-ops` | `install.sh`, `tools/periodic_*.py`, `tools/run_periodic.py`, `tools/install_periodic_schedule.py`, `tools/*.sh`, `tools/distill.py`, `tools/verify_brain_restore.py` | Maintaining engine/data separation, idempotent multi-client linking, periodic schedules, restore verification, or controlled publishing |
| `brain-reviewer` *(read-only)* | Full repository (audit only, no writes) | **Required quality gate** after substantive changes: audits zero-leak privacy, evidence boundaries, `index.md` links, eval integrity, and P0/P1/P2 findings |

---

## Repository Red Lines

1. **Zero Personal Data in Public Engine**: Never commit personal notes, company/project names, API keys, tokens, or `profile/corpus.txt` into `second-brain`.
2. **No Unrequested Git Commits/Pushes**: Leave local modifications uncommitted for owner review. Auto-sync (`tools/sync.sh`) stays disabled by default (`BRAIN_AUTO_SYNC_PUSH=1` only).
3. **Strict Evidence Boundaries**: Never present local unit tests, dry-runs, drafts, or dated snapshots as production acceptance, live monitoring, or off-site backup proof.
4. **Working-Rule Approval Gate**: Periodic curation proposes candidate rules only in `kb/_meta/reviews/weekly-*.md` (`待确认`). Never promote candidates into `kb/career/working-rules/` without explicit owner approval.
5. **Default Private (Opt-in Publish)**: `tools/publish.sh` exports strictly notes with `publish: true`.
6. **Frozen Evaluation Integrity**: Never modify evaluation questions, allowed sources, or heading constraints to force a passing target.

---

## Standard Verification Commands

```bash
python3 -m unittest discover -s tools -p 'test_*.py' -v
python3 -B tools/evaluate_kb_retrieval.py --suite examples/eval-sample.json --enforce-target --output /tmp/sb-eval.json
```
