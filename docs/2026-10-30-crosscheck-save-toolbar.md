# Material Crosscheck Toolbar Geometry Fix (2026-10-30)

## Problem Summary
In headless browser geometry test 	ests/e2e/test_v2_material_crosscheck.py::test_crosscheck_real_api_quotes_download_and_geometry[324-700], the 324x700 mobile viewport assertion failed after introducing the new workbench save button (.save-to-case-btn).

Diagnostic probe .tmp/test_crosscheck_save_geometry_probe.py revealed:
- Tool container dimensions: clientWidth: 300px, scrollWidth: 363px.
- Culprit: .results-actions width was 363.14px due to default lex-wrap: nowrap, pushing the rightmost action buttons (such as download) off-screen and inducing unintended horizontal scroll.
- Temporary DOM injection el.style.flexWrap = 'wrap' restored geometry to scrollWidth: 300px <= clientWidth: 300px.

## Root Cause
In rontend/src/components/tools/MaterialCrosscheckTool.vue, .results-actions was styled with:
`css
.results-actions {
  display: flex;
  gap: 8px;
}
`
Without lex-wrap: wrap, adding the third action button resulted in the action row overflowing viewports <= 360px.

## Applied Fix
Added a single CSS rule lex-wrap: wrap; to .results-actions:

`diff
 .results-actions {
   display: flex;
   gap: 8px;
+  flex-wrap: wrap;
 }
`

- Target file: rontend/src/components/tools/MaterialCrosscheckTool.vue
- Change footprint: Exactly 1 line added.
- No overflow: hidden hacks, blanket element removals, or unrelated restyling.

## Verification
1. **Type Check**:
   
pm run typecheck (ue-tsc --noEmit) completed with exit code 0.
2. **Tool Saving Unit Tests**:
   
ode --test tests/tool-saving.test.mjs completed with 19/19 passing tests.
3. **Build & Git Constraints**:
   - rontend/dist was not rebuilt (preserving concurrent agent 440 workspace).
   - No backend, desktop, credentials, or DB changes made.
   - All dirty working tree state preserved; no git reset executed.
