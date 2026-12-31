import { DatePipe } from '@angular/common';
import { Component, computed, input } from '@angular/core';
import type { Forecast } from './forecast-service';
import { actBy, maintenanceWindow, type WindowSources } from './maintenance-window';
export { actBy } from './maintenance-window';

// Use site calendar days when all dates are available. A preparation deadline
// is never interpolated onto an operating-hour axis with an unknown duty cycle.
export function predictionScale(row: Forecast) {
  if (row.observed_limit || row.status !== 'available') return null;
  const issued = Date.parse(row.issued_at);
  const start = Math.floor((issued + 330 * 60000) / 86400000) * 86400000;
  const dates = [row.early_date, row.expected_date, row.late_date].map(d => Date.parse(d ?? ''));
  const calendar = dates.every((d, i) => d >= (dates[i - 1] ?? start)) && dates[2] > start;
  const [low, mid, high] = calendar ? dates.map(d => d - start)
    : [row.remaining_early, row.remaining_expected, row.remaining_late];
  if (low == null || mid == null || high == null || low < 0 || low > mid || mid > high || high <= 0) return null;
  const deadline = actBy(row);
  const cutoff = Date.parse(deadline ?? '') - start;
  return {
    calendar, start, low: 100 * low / high, mid: 100 * mid / high, end: calendar ? dates[2] : high,
    deadline, cutoff: calendar && !row.unconfirmed && cutoff >= 0 && cutoff <= high ? 100 * cutoff / high : null,
  };
}

@Component({
  selector: 'app-prediction-scale',
  imports: [DatePipe],
  template: `
    @if (scale(); as s) {
      <div class="key">
        @if (s.cutoff != null) {
          <span>Act by {{ s.deadline | date:'d MMM yyyy':'+0530' }}</span>
        }
        <span class="interval">Estimated limit range</span>
        <span class="central">Expected limit</span>
      </div>
      <div class="track" aria-hidden="true">
        @if (s.cutoff != null) { <i class="deadline" [style.left.%]="s.cutoff"></i> }
        <i class="band" [style.left.%]="s.low"></i>
        <i class="pin" [style.left.%]="s.mid"></i>
        @if (marker(); as m) {
          <i class="plan" [style.left.%]="m.left" [style.width.%]="m.width"></i>
        }
      </div>
      <div class="ends">
        @if (s.calendar) {
          <span>Issued {{ s.start | date:'d MMM yyyy':'UTC' }}</span>
          <span>{{ s.end | date:'d MMM yyyy':'UTC' }}</span>
        } @else {
          <span>0 operating hours</span><span>Latest estimate</span>
        }
      </div>
    }
    @if (windowResult().period; as period) {
      <div class="service">
        <b>{{ archived() ? 'At assessment · ' : '' }}{{ period.title }}</b>
        <strong><time [attr.datetime]="period.start">{{ period.start | date:'d MMM y, HH:mm':'+0530' }}</time> – <time [attr.datetime]="period.end">{{ period.end | date:'d MMM y, HH:mm':'+0530' }} IST</time></strong>
        <span>{{ period.detail }}</span>
      </div>
    } @else if(windowResult().message; as reason) {
      <p class="support">{{ reason }}</p>
    }
  `,
  styles: `
    .key,.ends { display:flex; gap:.4rem 1rem; flex-wrap:wrap; align-items:center; font-size:.83rem; }
    .key { margin:.75rem 0; color:var(--ink); }
    .key span { display:inline-flex; align-items:center; gap:.4rem; font-weight:550; }
    .key span::before { content:''; width:.85rem; height:.5rem; background:var(--teal); border-radius:.16rem; }
    .key .interval::before { background:#ffd6a1; }
    .key .central::before { background:var(--navy); height:.85rem; width:.25rem; }
    .ends { justify-content:space-between; color:var(--slate); margin:.5rem 0 .9rem; }
    .track { position:relative; height:.65rem; background:var(--line); border-radius:1rem; }
    .track i { position:absolute; inset-block:0; border-radius:1rem; }
    .track .deadline { border-left:2px dashed var(--teal); inset-block:-.23rem; border-radius:0; z-index:1; }
    .track .plan { background:var(--teal); min-width:.4rem; box-shadow:0 0 0 2px white; inset-block:-.12rem; }
    .service { display:grid; gap:.28rem; margin-bottom:.8rem; padding:.75rem 1rem;
      background:var(--light); border-left:4px solid var(--teal); border-radius:.45rem; }
    .service b { color:var(--teal); font-size:.86rem; }
    .service span,.support { color:var(--slate); font-size:.82rem; }
    .band { right:0; background:#ffd6a1; min-width:2px; }
    .track .pin { width:.28rem; background:var(--navy); inset-block:-.3rem; transform:translateX(-50%); }
  `,
})
export class PredictionScaleComponent {
  readonly row = input.required<Forecast>();
  readonly sources=input<WindowSources>();
  readonly clock=input<string|null>(null);
  readonly archived=input(false);
  readonly windowResult=computed(()=>maintenanceWindow(this.row(),this.sources(),this.clock(),this.archived()));
  readonly marker=computed(()=>{
    const period=this.windowResult().period,s=this.scale();
    if(!period || !s?.calendar) return null;
    const position=(at:number)=>100*(at + 330*60000-s.start)/(s.end-s.start);
    const left=Math.max(0,position(period.start)),right=Math.min(100,position(period.end));
    return left<right ? {left,width:right-left} : null;
  });
  readonly scale = computed(() => predictionScale(this.row()));
}
