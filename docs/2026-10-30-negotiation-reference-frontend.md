# Frontend Negotiation References Bugfix Report (2026-10-30)

## Overview & Background
In the practical skills tool, real LLM responses (such as Qwen 3.8 Max) for the **Negotiation Preparation** (`negotiation`) skill can include detailed factual mappings requiring more than 4 source references per item. An actual production response fixture (`.tmp/screenshots-recheck-20261029/negotiation.json`) failed frontend validation because items contained 5 and 8 source references respectively.

The backend (`app/providers/practical_skills.py`) updated `NegotiationItem.references` to permit `1..12` references, while keeping all other practical skills bounded to `1..4`. However, the frontend (`frontend/src/api/practical-skills.ts`) hardcoded the upper bound to 4 in `validateReferences` (line ~374) and called it without override near line 1060.

This fix aligns the frontend validation with the backend contract strictly for negotiation items while preserving all existing guardrails and bounds for other skills.

---

## File Modifications

### 1. `frontend/src/api/practical-skills.ts`
- **Updated `validateReferences` parameter list**:
  - Added `maxReferences = 4` default parameter:
    ```typescript
    function validateReferences(
      rawRefs: unknown,
      itemIndex: number,
      expectedOpponentSourceId?: string,
      maxReferences = 4
    ): PracticalSkillReference[]
    ```
  - Replaced hardcoded upper bound check `rawRefs.length > 4` with `rawRefs.length > maxReferences`.
  - Replaced hardcoded error message and user message strings with template literals reflecting `maxReferences`:
    - `Item at index ${itemIndex} references must be an array of 1..${maxReferences} items`
    - `条目缺少定位引用或引用数超出范围（1–${maxReferences}项）。`
- **Updated `validatePracticalSkillResponse` negotiation item loop**:
  - Near line 1058:
    ```typescript
    const references = validateReferences(rawItem.references, i, undefined, 12);
    ```
- **Preserved Existing Guards**:
  - `timeline`, `issues`, `evidence-gaps`, and `reply-analysis` calls to `validateReferences` remain unchanged and default to `maxReferences = 4`.
  - Duplicate reference key check (`${source_id}#${paragraph}`) remains active for all skills including negotiation.
  - Structural shape validation (`source_id` non-empty string, `name` non-empty string, `paragraph` positive safe integer, `quote` non-empty string) remains active for all skills.

### 2. `frontend/tests/negotiation-references.test.mjs` (New Test Suite)
Created a dedicated Vite SSR Node test suite covering:
1. **Fixture Recheck**: Validates `.tmp/screenshots-recheck-20261029/negotiation.json` (Item 0 with 5 refs, Item 1 with 8 refs) passes `validatePracticalSkillResponse`.
2. **Boundary Validation - 10 References**: Negotiation item with 10 valid references is accepted.
3. **Boundary Validation - 12 References**: Negotiation item with 12 valid references is accepted.
4. **Boundary Validation - 13 References**: Negotiation item with 13 references is rejected with `references must be an array of 1..12 items` and `1–12项`.
5. **Other Skills Boundary - 5 References**: `timeline`, `issues`, `evidence-gaps`, and `reply-analysis` items with 5 references are rejected with `references must be an array of 1..4 items` and `1–4项`.
6. **Duplicate Guard**: Duplicate reference (`doc-1#1` repeated) is rejected with `contains duplicate reference`.
7. **Malformed Shape Guard**: Missing `source_id`, missing `name`, non-positive/non-integer `paragraph`, empty `quote`, and empty array (`< 1`) are rejected.

---

## TDD Execution & Verification Results

### Step 1: Meaningful Red Test First
Before modifying `frontend/src/api/practical-skills.ts`, `frontend/tests/negotiation-references.test.mjs` was executed:
- **Result**: Failed (4 tests failed as expected).
  - Fixture validation threw `Item at index 0 references must be an array of 1..4 items` (5 refs).
  - 10 refs test threw `1..4 items`.
  - 12 refs test threw `1..4 items`.
  - 13 refs test threw `1..4 items` (did not match expected `1..12 items`).
  - Other skills 5 refs, duplicate refs, and malformed shapes passed their rejection assertions.

### Step 2: Green State
After applying the fix to `frontend/src/api/practical-skills.ts`:
- `node --test tests/negotiation-references.test.mjs`
  - **Result**: 7/7 tests passed (duration: 750ms).
- `node --test tests/negotiation-skill.test.mjs tests/practical-skills.test.mjs tests/negotiation-references.test.mjs`
  - **Result**: 44/44 tests passed (duration: 3.5s).
- TypeScript Typecheck on modified file:
  - `npx tsc --noEmit --ignoreConfig --target ES2022 --module ESNext --moduleResolution bundler src/api/practical-skills.ts`
  - **Result**: 0 type errors.

---

## Scope Containment & Safety
- **Strictly Scoped**: Only `frontend/src/api/practical-skills.ts` and `frontend/tests/negotiation-references.test.mjs` were created/edited for code changes.
- **Task 437 Isolation**: No files touched that conflict with ongoing saving task 437 (`useToolWorkbenchSave.ts`, `DocumentComparisonTool.vue`, etc.).
- **No Backend / External Changes**: Backend code, port 8000, real network calls, user database, and credentials were not touched.
- **Git State**: No git commits or deployments performed; all uncommitted changes from other tasks remain intact.
