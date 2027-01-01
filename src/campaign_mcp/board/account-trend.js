import { h } from './dom.js';

const palette = ['#168477', '#ed6539', '#4972e5', '#aa59ad', '#bc8b14', '#548740'];
const dayLabel = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' });

function scaleTop(max, integral) {
  if (!max) return integral ? 4 : 1;
  const unit = 10 ** Math.floor(Math.log10(max / 4));
  const step = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find(n => n * unit >= max / 4) * unit;
  return 4 * (integral ? Math.ceil(step) : step);
}

function dailyValue(rows, metric) {
  if (!rows.length) return null;
  const sum = key => rows.every(row => Number.isFinite(row[key]))
    ? rows.reduce((total, row) => total + row[key], 0) : null;
  if (metric === 'ctr_pct') {
    const clicks = sum('clicks'), impressions = sum('impressions');
    return clicks != null && impressions > 0 ? 100 * clicks / impressions : null;
  }
  if (metric === 'cpc') {
    const spend = sum('spend'), clicks = sum('clicks');
    return spend != null && clicks > 0 ? spend / clicks : null;
  }
  if (metric === 'roas') {
    if (rows.length === 1) return rows[0].roas ?? null;
    const spend = sum('spend');
    if (!(spend > 0) || rows.some(row => !Number.isFinite(row.roas))) return null;
    return rows.reduce((total, row) => total + row.spend * row.roas, 0) / spend;
  }
  return sum(metric);
}

export function trendSeries(accounts, dates, metric, currency, { aggregate = accounts.length > 1, chosen = null } = {}) {
  const groups = accounts.map(account => {
    const byDate = new Map();
    for (const day of account.daily || []) {
      if (currency && day.currency !== currency) continue;
      if (!byDate.has(day.date)) byDate.set(day.date, []);
      byDate.get(day.date).push(day);
    }
    return dates.map(date => byDate.get(date) || []);
  });
  const series = accounts.flatMap((account, i) => {
    if (chosen && !chosen.has(account.providerId)) return [];
    const repeated = accounts.some(a => a !== account && a.platform === account.platform);
    const label = repeated ? account.platform + ' · ' + (account.name || account.id) : account.platform;
    const sources = groups[i].map(rows => rows[0]?.roas_source);
    // Only a single reconciled account total can represent a day's ROAS.
    const values = groups[i].map(rows => metric === 'roas' && rows.length !== 1 ? null : dailyValue(rows, metric));
    return { label, values, sources, color: palette[i % palette.length], visible: true };
  });
  if (aggregate) {
    const sources = [];
    const values = dates.map((date, i) => {
      const rows = groups.flatMap(group => group[i]);
      if (metric === 'roas') {
        if (groups.some(group => group[i].length !== 1)) return null;
        sources[i] = [...new Set(rows.map(row => row.roas_source).filter(Boolean))].join(', ');
      }
      return dailyValue(rows, metric);
    });
    series.push({ label: 'All providers', values, sources, color: 'currentColor', visible: true, aggregate: true });
  }
  return series.filter(s => s.values.some(v => v != null));
}

class AccountTrend extends HTMLElement {
  legend = h('div', { class: 'trend-legend' });

  connectedCallback() {
    this.observer = new ResizeObserver(() => this.paint());
    this.observer.observe(this);
    this.theme = matchMedia('(prefers-color-scheme: dark)');
    this.redraw = () => this.paint();
    this.theme.addEventListener('change', this.redraw);
  }

  disconnectedCallback() {
    this.finishEntrance();
    this.observer.disconnect();
    this.theme.removeEventListener('change', this.redraw);
  }

  finishEntrance() {
    cancelAnimationFrame(this.frame);
    this.entering = false;
  }

  render(accounts, first, last, metric, currency, selection) {
    this.finishEntrance();
    const dates = [];
    for (let t = Date.parse(first); t <= Date.parse(last); t += 86400000) {
      dates.push(new Date(t).toISOString().slice(0, 10));
    }
    this.days = dates.map(d => dayLabel.format(new Date(d)));
    this.metric = metric;
    this.currency = currency;
    this.index = null;
    this.series = trendSeries(accounts, dates, metric, currency, selection);
    this.legend.replaceChildren();
    if (!this.series.length) {
      this.canvas = null;
      this.replaceChildren(h('p', { class: 'ws-note' }, metric === 'roas'
        ? 'No daily ROAS available from billing or ad platforms for this selection.'
        : 'No daily values reported for this selection.'));
      return;
    }
    for (const series of this.series) {
      if (series.aggregate && this.series.length === 1) {
        this.legend.append(h('strong', { class: 'trend-only' }, series.label));
        continue;
      }
      const toggle = h('button', { type: 'button', 'aria-pressed': 'true', onclick: () => {
        series.visible = !series.visible;
        toggle.setAttribute('aria-pressed', String(series.visible));
        this.paint();
      } }, h('span', { style: { background: series.color } }), series.label);
      this.legend.append(toggle);
    }
    this.tip = h('div', { class: 'trend-tip', hidden: true, 'aria-live': 'polite' });
    this.canvas = h('canvas', { tabindex: 0, role: 'slider', 'aria-label': 'Daily account performance',
      'aria-valuemin': 1, 'aria-valuemax': dates.length, 'aria-valuenow': dates.length,
      onpointermove: e => this.inspect(e), onpointerdown: e => this.inspect(e),
      onpointerleave: () => this.focusDay(null), onblur: () => this.focusDay(null),
      onfocus: () => this.focusDay(dates.length - 1),
      onkeydown: e => {
        const current = this.index ?? dates.length - 1;
        const keys = { ArrowLeft: current - 1, ArrowRight: current + 1, Home: 0, End: dates.length - 1 };
        if (Object.hasOwn(keys, e.key)) {
          e.preventDefault();
          this.focusDay(keys[e.key]);
        }
      } });
    this.replaceChildren(this.canvas, this.tip);
    this.entering = !matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.started = null;
    this.paint();
  }

  inspect(event) {
    const fraction = (event.clientX - this.canvas.getBoundingClientRect().left - this.left) / this.width;
    this.focusDay(Math.round(fraction * (this.days.length - 1)));
  }

  focusDay(index) {
    if (index != null) this.finishEntrance();
    this.index = index == null ? null : Math.max(0, Math.min(index, this.days.length - 1));
    this.paint();
  }

  paint() {
    if (!this.canvas || !this.clientWidth) return;
    let progress = 1;
    if (this.entering) {
      // The initial render can run before the chart is attached and measurable.
      const now = performance.now();
      this.started ??= now;
      const t = Math.min(1, (now - this.started) / 720);
      progress = 1 - (1 - t) ** 3;
      cancelAnimationFrame(this.frame);
      if (t < 1) this.frame = requestAnimationFrame(() => this.paint());
      else this.entering = false;
    }
    const width = this.clientWidth, height = 264, bottom = height - 34;
    const ratio = window.devicePixelRatio || 1;
    if (this.canvas.width !== Math.round(width * ratio)) this.canvas.width = Math.round(width * ratio);
    if (this.canvas.height !== Math.round(height * ratio)) this.canvas.height = Math.round(height * ratio);
    const ctx = this.canvas.getContext('2d');
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.globalAlpha = 1;
    ctx.font = '12px Lato, system-ui, sans-serif';
    const visible = this.series.filter(s => s.visible);
    const max = Math.max(0, ...visible.flatMap(s => s.values));
    const ceiling = scaleTop(max, ['clicks', 'impressions'].includes(this.metric));
    const format = n => n == null ? '—' : n.toLocaleString(undefined, {
      minimumFractionDigits: this.currency || this.metric === 'roas' ? 2 : 0, maximumFractionDigits: 2,
    }) + (this.metric === 'ctr_pct' ? '%' : this.metric === 'roas' ? '×' : '');
    this.left = Math.ceil(ctx.measureText(format(ceiling)).width) + 14;
    this.width = Math.max(1, width - this.left - 25);
    const last = this.days.length - 1;
    const x = i => this.left + this.width * (last ? i / last : 0.5);
    const y = v => bottom - (bottom - 16) * v / ceiling;
    const ink = getComputedStyle(this).color;
    ctx.fillStyle = ctx.strokeStyle = ink;
    ctx.textAlign = 'right';
    for (let i = 0; i <= 4; i++) {
      const value = ceiling * i / 4;
      ctx.globalAlpha = 0.15;
      ctx.fillRect(this.left, y(value), this.width, 1);
      ctx.globalAlpha = 1;
      ctx.fillText(format(value), this.left - 10, y(value) + 4);
    }
    ctx.textAlign = 'center';
    const ticks = Math.min(last, Math.max(1, Math.floor(this.width / 70)));
    for (let i = 0; i <= ticks; i++) {
      const index = ticks ? Math.round(i * last / ticks) : 0;
      ctx.fillText(this.days[index], x(index), height - 9);
    }
    if (this.index != null) ctx.fillRect(x(this.index), 16, 1, bottom - 16);
    ctx.globalAlpha = Math.min(1, progress * 2);
    const pointY = value => y(value * progress);
    for (const s of visible) {
      ctx.strokeStyle = ctx.fillStyle = s.aggregate ? ink : s.color;
      ctx.lineWidth = s.aggregate ? 3 : 2.5;
      ctx.setLineDash(s.aggregate ? [7, 4] : []);
      ctx.lineJoin = 'round';
      ctx.beginPath();
      s.values.forEach((v, i) => {
        if (v == null) return;
        if (s.values[i - 1] == null) ctx.moveTo(x(i), pointY(v));
        else ctx.lineTo(x(i), pointY(v));
      });
      ctx.stroke();
      s.values.forEach((v, i) => {
        if (v == null) return;
        ctx.beginPath();
        ctx.arc(x(i), pointY(v), i === this.index ? 5 : 3, 0, Math.PI * 2);
        ctx.fill();
      });
    }
    this.tip.hidden = this.index == null;
    if (this.index == null) return;
    this.tip.replaceChildren(h('strong', {}, this.days[this.index]), ...visible.map(s =>
      h('div', {}, [s.label + ': ' + format(s.values[this.index]),
        this.metric === 'roas' && (s.sources[this.index] === s.label ? 'Provider reported' : s.sources[this.index])].filter(Boolean).join(' · '))));
    this.canvas.setAttribute('aria-valuenow', this.index + 1);
    this.canvas.setAttribute('aria-valuetext', this.tip.innerText);
    const pos = x(this.index);
    this.tip.style.left = Math.max(0, Math.min(width - this.tip.offsetWidth,
      pos < width / 2 ? pos + 12 : pos - this.tip.offsetWidth - 12)) + 'px';
  }
}

customElements.define('df-account-trend', AccountTrend);
