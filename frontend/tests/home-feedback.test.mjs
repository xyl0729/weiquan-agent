import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

test('home shows operation failures via unified LiveFeedback instead of fake hidden DOM', async () => {
  const source = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Unified accessible LiveFeedback component handles error feedback with role="alert"
  assert.match(source, /<LiveFeedback[\s\S]*?:error="error"/);

  // No fake hidden cheat DOM on homepage
  const home = source.slice(source.indexOf('<!-- Starters / Scenario Grid'), source.indexOf('<!-- Consultation View State'));
  assert.doesNotMatch(home, /<p[^>]*class="live-error"/);

  // No display:none CSS hack
  assert.doesNotMatch(source, /\.live-home-wrap\s+\.live-error/);

  // No 30-day retention false promise
  assert.doesNotMatch(source, /记录保留30天/);
});
