# Output reliability implementation plan

**Goal:** Repair reproduced omissions and unsupported assertions in consultation, document drafting and material analysis.
**Architecture:** Retain the existing playbook, grounding packet and provider validation. Extend only the affected rules and checks, with source-aware positive controls.
**Tech Stack:** Python, FastAPI, Pydantic, YAML, pytest, Qwen-compatible provider.
**Spec:** ../specs/2026-11-04-output-reliability-design.md

## Constraints

Preserve the dirty workspace; no commits, deployment, computer-use or paid model calls. Use existing test files. Snapshot touched files before edits. User approval to continue the previously discussed approach is present in this chat. Test API allowance must be confirmed before generation; no credential values in output.

## Tasks

- [x] 1. Training deduction: exercise actual pipeline/rendered output for quality dispute and disputed penalty; add missing verified basis and targeted communication without asserting a refund percentage. Files: app/playbooks/training_refund.yaml, app/agent/pipeline.py, app/agent/grounding.py, app/rendering/communication.py and existing tests/test_pipeline.py/tests/test_grounding.py as necessary. Assert 585 reaches the displayed citations, quality and penalty are both addressed, and the letter does not concede liability. Preserve unrelated topics and explicit denials.
- [x] 2. Source assertions: reproduce attributed claim becoming an accepted fact and cited paragraph borrowing assertions from another paragraph. Files: app/providers/document_drafting.py, material_analysis.py, prose_guards.py and existing tests/test_ai_documents.py/tests/test_material_prose_boundaries.py. Reject unsupported completed choices and assertions; accept faithfully attributed quotation, conditional inquiry and explicitly supported facts. Verify all affected provider consumers.
- [x] 3. Review and local acceptance: inspect actual diff against baseline; run targeted regressions with sockets disabled and loopback allowed. Run a bounded Qwen-only acceptance after user confirms test quota, through real pipeline and document/material providers, reading resulting prose and recording usage. If quota is unresolved, finish all offline work and state the exact remaining check.

## Execution record

- Context and design reviewed. Fixed training core refs and optional expanded retrieval are distinct. There is no need to remove existing guardrails.
- Isolation ruling: use existing requested working tree and file baselines, since current user work is extensive and a HEAD-only worktree would omit it; no Git changes.
- Plan interface check: Task 1 affects consultation/rendering; Task 2 affects tool validators. They share no edited implementation file. All results undergo root review before completion.

- 已完成修复及本地相关回归：1010后端、83前端；真实调用16次共60845 tokens，达到本轮上限。验收细节见 docs/2026-11-04-output-reliability-acceptance.md。最终独立差异审查发现明确同意的同义表达遗漏，已补充并通过267项受影响回归。
