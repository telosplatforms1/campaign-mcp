import assert from 'node:assert/strict';
import test from 'node:test';

globalThis.HTMLElement = class {};
globalThis.customElements = { define() {} };
const { trendSeries } = await import('../src/campaign_mcp/board/account-trend.js');

const date = '2026-12-01';
const first = { date, currency: 'USD', spend: 10, clicks: 10, impressions: 100, roas: 4 };
const second = { date, currency: 'USD', spend: 90, clicks: 15, impressions: 900, roas: 1 };
function series(metric, daily = [second]) {
  return trendSeries([{ platform: 'A', daily: [first] }, { platform: 'B', daily }],
    [date, '2026-12-02'], metric, 'USD');
}

test('daily totals and ratios use combined inputs and preserve missing dates', () => {
  for (const [metric, value] of Object.entries({
    spend: 100, clicks: 25, impressions: 1000, cpc: 4, ctr_pct: 2.5, roas: 1.3,
  })) {
    const total = series(metric, [second, { ...second, currency: 'EUR' }])[2];
    assert.equal(total.label, 'All providers');
    assert.deepEqual(total.values, [value, null]);
  }
});

test('partial totals omit account counts and unknown values are never counted as zero', () => {
  const total = series('spend', [])[1];
  assert.equal(total.values[0], 10);
  assert.equal(total.sources[0], undefined);
  for (const metric of ['clicks', 'cpc', 'ctr_pct']) {
    assert.equal(series(metric, [{ ...second, clicks: null }]).length, 1);
  }
  for (const rows of [[], [second, second], [{ ...second, roas: null }]]) {
    assert.equal(series('roas', rows).length, 1);
  }
  assert.equal(trendSeries([{ platform: 'A', daily: [first] }], [date], 'spend', 'USD').length, 1);
});

test('aggregate only shows exactly one series for the selected accounts', () => {
  const accounts = [{ platform: 'Google', daily: [first] }, { platform: 'Reddit', daily: [second] }];
  for (const [selection, spend] of [[accounts, 100], [accounts.slice(1), 90]]) {
    const result = trendSeries(selection, [date], 'spend', 'USD', { aggregate: true, chosen: new Set() });
    assert.equal(result.length, 1);
    assert.equal(result[0].label, 'All providers');
    assert.deepEqual(result[0].values, [spend]);
  }
});

test('All providers is independent of the individual lines', () => {
  const accounts = [{ providerId: 'google', platform: 'Google', daily: [first] },
    { providerId: 'reddit', platform: 'Reddit', daily: [second] }];
  const lines = (aggregate, chosen) => trendSeries(accounts, [date], 'spend', 'USD',
    { aggregate, chosen }).map(s => [s.label, s.values[0]]);
  const google = new Set(['google']);
  assert.deepEqual(lines(true, google), [['Google', 10], ['All providers', 100]]);
  assert.deepEqual(lines(false, google), [['Google', 10]]);
  assert.deepEqual(lines(true, null), [['Google', 10], ['Reddit', 90], ['All providers', 100]]);
});
