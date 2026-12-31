
import { FeedFeedbackComponent } from './feed';
import { ReportActionComponent } from './reports';
import {
  Component,
  Directive,
  Injectable,
  computed,
  inject,
  input,
  output,
  signal,
} from "@angular/core";
import { FormsModule, ReactiveFormsModule } from "@angular/forms";
import { RouterLink } from "@angular/router";
import { GlyphComponent } from '../core/login-machine';
import { DatePipe, DecimalPipe } from "@angular/common";
import { ApiClient } from "../core/api";
import { Types } from "../core/session";
import {
  BasisLabelComponent,
  DataTableComponent,
  LoadStateComponent,
  SiteDatePipe,
} from "../shared/display";
import { WorkPage, live, ReadOptions } from "./work";

interface Source {
  oldest: string | null;
  newest: string | null;
}
interface System {
  code: string;
  status: string;
  check_id: string | null;
  recorded_status: string | null;
  age_hours: number | null;
  freshness: string;
  observed_at: string | null;
  received_at: string | null;
}
interface Asset {
  id: string;
  tag: string;
  timezone: string;
  availability: string;
  condition: string;
  availability_observed_at: string | null;
  assessed_at: string | null;
  subsystems: System[];
  early_date: string | null;
  has_work: boolean;
  observed_downtime_min: number;
  forecasts: {
    profile: string;
    date: string;
    method: string;
    booked: boolean;
  }[];
}
interface Day {
  date: string;
  minimum: number | null;
  available: number;
  outages: string[];
  unknown: string[];
  exposure: string[];
  margin: number | null;
  shortfall: number | null;
  exposed_shortfall: number | null;
  confirmed_work: string[];
  outstanding: string[];
  needed: string[];
  commitments: Record<string, number>;
  contributors: {
    asset_id: string;
    jobs: string[];
    days: number;
    forecast: boolean;
  }[];
}
interface Population {
  id: string | null;
  name: string;
  total: number;
  available: number;
  unavailable: number;
  unknown: number;
  condition: Record<string, number>;
  sources: Record<string, Source>;
  assets: Asset[];
  days: Day[];
  partial_scope: boolean;
  subsystems: {
    profile: string;
    total: number;
    available: number;
    unavailable: number;
    unknown: number;
  }[];
}
type Summary = Omit<Types["FleetView"], "items"> & { items: Population[] };

@Injectable({ providedIn: "root" })
export class PmReadinessService {
  private readonly api = inject(ApiClient);
  async load(query: Record<string, string>, options: ReadOptions) {
    const view = await this.api.get("/api/v1/pm/readiness/projection", {
      query,
      ...options,
    });
    return view as unknown as Summary;
  }
}

@Component({
  selector: "app-availability-summary",
  imports: [
    DataTableComponent,
    SiteDatePipe,
    RouterLink,
    DecimalPipe,
    BasisLabelComponent,
    GlyphComponent,
  ],
  styleUrl: './availability-summary.css',
  template: `
    <header class="summary-heading">
      <h3>{{ group().name }}</h3>
      @if (group().partial_scope) { <small>Authorized equipment only</small> }
      <ng-content />
    </header>
    @if (group().total) {
      <div class="availability-overview" [class.compact]="compact()">
        <section class="metric availability">
          <h4><app-glyph path="M4 19a10 10 0 1 1 16 0zM12 15l5-6M5 13h1m6-8v1m6 7h1" />Recorded availability</h4>
          <div class="availability-body">
            <div>
              <p class="availability-figure">{{ group().available }}/{{ group().total }} <small>available</small></p>
              <p class="availability-note">{{ group().unavailable }} unavailable <span aria-hidden="true">·</span> {{ group().unknown }} unknown</p>
            </div>
            <div class="availability-ring" aria-hidden="true"
              [style.--available]="100 * group().available / group().total + '%'"
              [style.--known]="100 * (group().available + group().unavailable) / group().total + '%'">
              <strong>{{ 100 * group().available / group().total | number:'1.0-0' }}%</strong>
            </div>
          </div>
        </section>
        <section class="metric condition">
          <h4><app-glyph path="M2 12h5l3-9 4 18 3-9h5" />Equipment condition</h4>
          <ul class="condition-counts">
            @for (item of conditions; track item.key) {
              <li [class]="item.key">
                <strong>{{ group().condition[item.key] ?? 0 }}</strong><span>{{ ' ' + item.label }}</span>
              </li>
            }
          </ul>
        </section>
        @if (group().days.length) {
          <section class="metric capacity">
            <h4><app-glyph path="M3 3v18h18M8 16V9m5 7V5m5 11v-4" />Projected capacity</h4>
            <div class="flags">
              @if (projection().shortfall) {
                <span class="tag shortfall">{{ projection().shortfall }} {{ projection().shortfall === 1 ? 'day' : 'days' }} below minimum</span>
              }
              @if (projection().exposed) {
                <span class="tag exposure">{{ projection().exposed }} {{ projection().exposed === 1 ? 'day' : 'days' }} at risk</span>
              }
              @if (projection().missing === group().days.length) {
                <span class="tag">Minimum unavailable</span>
              } @else if (projection().missing) {
                <span class="tag">Minimum missing on {{ projection().missing }} {{ projection().missing === 1 ? 'day' : 'days' }}</span>
              } @else if (!projection().shortfall && !projection().exposed) {
                <span class="tag covered"><app-glyph path="m5 12 4 4L19 6" />Projected minimum met</span>
              }
            </div>
            <p class="availability-note">{{ group().days.length }} {{ group().days.length === 1 ? 'day' : 'days' }} in range</p>
          </section>
        }
      </div>
    }
    @if (group().total) {
      @if (!compact()) {
      <details class="equipment-evidence">
        <summary>Equipment records and checks</summary>
        <div class="evidence-times">
          @for (source of sources; track source[0]) {
            @if (group().sources[source[0]]; as period) {
              @if (period.oldest && period.newest) {
                <span>{{ source[1] }} · <time [attr.datetime]="period.oldest">{{ period.oldest | siteDate }}</time> to <time [attr.datetime]="period.newest">{{ period.newest | siteDate }}</time></span>
              }
            }
          }
        </div>
        @for (s of group().subsystems; track s.profile) {
          <p>
            {{ s.profile }} subsystem · {{ s.available }}/{{ s.total }} applicable
            parents available · {{ s.unavailable }} unavailable · {{ s.unknown }} unknown
          </p>
        }
        <app-data-table label="Recorded parent status">
          <table>
            <thead>
              <tr>
                <th>Parent</th>
                <th>Availability</th>
                <th>Condition</th>
                <th>
                  <app-basis-label basis="recorded"
                    >Downtime in range</app-basis-label
                  >
                </th>
                <th>
                  <app-basis-label basis="estimated"
                    >Early forecasts</app-basis-label
                  >
                </th>
                <th>Subsystem evidence</th>
              </tr>
            </thead>
            <tbody>
              @for (a of group().assets; track a.id) {
                <tr>
                  <td>
                    <a [routerLink]="['/pm/assets', a.id]">{{
                      a.tag
                    }}</a><small>{{ a.timezone }}</small>
                  </td>
                  <td>
                    {{ a.availability.replace("known_", "")
                    }}<small><time [attr.datetime]="a.availability_observed_at">{{ a.availability_observed_at | siteDate }}</time></small>
                  </td>
                  <td>
                    {{ a.condition
                    }}<small><time [attr.datetime]="a.assessed_at">{{ a.assessed_at | siteDate }}</time></small>
                  </td>
                  <td>
                    <app-basis-label basis="recorded"
                      >{{ a.observed_downtime_min }} min
                      recorded</app-basis-label
                    >
                  </td>
                  <td>
                    @for (f of a.forecasts; track $index) {
                      <small
                        >{{ f.profile }} · {{ f.date }} · {{ f.method }} ·
                        {{
                          f.booked ? "Confirmed work" : "No confirmed work"
                        }}</small
                      >
                    } @empty {
                      No early date
                    }
                  </td>
                  <td>
                    @for (s of a.subsystems; track s.code) {
                      <strong>{{ s.code }} · {{ s.status }}</strong>
                      <p>
                        Last record · {{ s.recorded_status ?? "None" }} ·
                        {{ s.freshness }} · {{ s.check_id ? "Self-test recorded" : "No self-test recorded" }}
                      </p>
                      @if (s.age_hours !== null) {
                        <p>
                          {{ s.check_id ? "Check" : "Status" }}
                          {{ s.age_hours | number: "1.0-1" }} h old · expires
                          after 24 h
                        </p>
                      }
                      <small
                        >Observed <time [attr.datetime]="s.observed_at">{{ s.observed_at | siteDate }}</time> · received
                        <time [attr.datetime]="s.received_at">{{ s.received_at | siteDate }}</time></small
                      >
                    } @empty {
                      Not applicable
                    }
                  </td>
                </tr>
              }
            </tbody>
          </table></app-data-table
        >
      </details>
      }
    } @else {
      <p>No assets in this group</p>
    }`,
})
export class AvailabilitySummaryComponent {
  readonly group = input.required<Population>();
  readonly compact = input(false);
  readonly conditions = [
    { key: 'healthy', label: 'Healthy' },
    { key: 'watch', label: 'Watch' },
    { key: 'critical', label: 'Critical' },
    { key: 'unassessed', label: 'Unassessed' },
  ];
  readonly projection = computed(() => {
    const days = this.group().days;
    return {
      shortfall: days.filter((d) => (d.shortfall ?? 0) > 0).length,
      exposed: days.filter((d) => d.shortfall === 0 && (d.exposed_shortfall ?? 0) > 0).length,
      missing: days.filter((d) => d.minimum === null).length,
    };
  });
  readonly sources = [
    ["availability_observed_at", "Status times"],
    ["assessed_at", "Assessment times"],
  ];
}

@Directive()
class GroupData {
  readonly day = input("");
  readonly group = input.required<Population>();
  readonly names = computed(
    () => new Map(this.group().assets.map((a) => [a.id, a.tag])),
  );
  tags(ids: string[]) {
    return ids.map((id) => this.names().get(id) ?? "Equipment name unavailable").join(", ") || "None";
  }
}

@Component({
  selector: "app-capacity-projection-chart",
  imports: [DataTableComponent, DatePipe, GlyphComponent],
  styles: [
    `
      :host { display: block; min-width: 0; }
      .capacity-title, .capacity-pagination { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem .8rem; }
      .capacity-title { justify-content: space-between; margin-bottom: .8rem; }
      .capacity-heading { display: inline-flex; align-items: center; gap: .45rem; font-size: var(--subheading-size); }
      app-glyph { color: var(--teal); display: inline-flex; }
      .days {
        display: flex; gap: .22rem; padding: .35rem; overflow: auto;
        border: 1px solid var(--line); border-radius: .75rem; margin-bottom: .8rem;
        background: #f7fafc;
        scrollbar-width: thin;
      }
      .days .column {
        position: relative;
        display: grid; flex: 1 0 2.35rem; gap: .35rem; justify-items: center; border-radius: .4rem;
        border: 1px solid transparent; background: transparent; padding: .45rem .2rem .3rem;
        color: var(--slate); font-size: .78rem; line-height: 1.25; font-variant-numeric: tabular-nums;
      }
      .days .column:hover { background: var(--surface-muted); border-color: var(--line); }
      .days .column[aria-pressed=true] { background: var(--light); border-color: var(--teal); color: var(--teal); }
      .days .column:focus-visible { outline-offset: -2px; }
      .column b { font-size: .88rem; color: var(--ink); }
      .column time { display: grid; text-align: center; gap: .08rem; }
      .column time span { font-size: .7rem; font-weight: 450; }
      .column .stack {
        width: min(80%, 1.55rem); height: 4.75rem; position: relative; border-radius: .3rem;
        display: flex; flex-direction: column-reverse; background: #eaf0f6;
      }
      .stack i:first-child { border-radius: 0 0 .25rem .25rem; }
      .stack .solid:last-of-type, .stack .hatch { border-radius: .25rem .25rem 0 0; }
      .stack .solid:only-of-type { border-radius: .25rem; }
      .stack .threshold { height: 2px; background: var(--ink); position: absolute; inset-inline: -.2rem; box-shadow: 0 0 0 1px white; }
      .days .short .solid { background: #be4355; }
      .days .short b { color: var(--danger); }
      .bar {
        position: relative;
        height: 0.5rem;
        inline-size: min(100%, 13rem);
        display: flex;
        margin-block: 0.35rem 0.1rem;
        border-radius: 0.3rem;
        background: #e0e8ee;
      }
      .solid {
        background: #14837f;
      }
      .hatch {
        background: #ffe4aa;
        border-block: 1px dashed #834700;
      }
      .mark {
        position: absolute;
        top: -0.16rem;
        bottom: -0.16rem;
        border-left: 2px solid #1b3246;
        box-shadow:
          -1px 0 0 white,
          1px 0 0 white;
      }
      .capacity-key {
        display: flex;
        flex-wrap: wrap;
        gap: 0.2rem 0.85rem;
        align-items: center;
        margin: 0;
        color: var(--slate);
        font-size: var(--text-small-size);
      }
      .capacity-key span { display: inline-flex; align-items: center; gap: 0.3rem; }
      .capacity-key i { display: inline-block; inline-size: 0.65rem; block-size: 0.45rem; border-radius: 0.1rem; }
      .capacity-key .minimum { inline-size: .85rem; block-size: 2px; background: #1b3246; }
      .capacity-key .below { background: #be4355; }
      .capacity-content { min-inline-size: 0; }
      .capacity-count { font-variant-numeric: tabular-nums; }
      .shortfall-number { color: #8d1e35; font-weight: 700; }
      .exposure-number { color: #754300; font-weight: 700; }
      .capacity-content table :is(th, td) { padding: .55rem .75rem; font-size: .84rem; }
      .capacity-content thead th { color: var(--slate); }
      .capacity-content tbody tr:has([aria-pressed=true]) { background: var(--light); }
      .capacity-content .date-button {
        white-space: nowrap; padding: .3rem .5rem; min-height: 2rem; border-color: transparent; background: var(--surface-muted);
        font-size: .84rem; color: var(--teal);
      }
      .capacity-content .date-button[aria-pressed=true] { color: white; background: var(--teal); }
      .capacity-pagination { justify-content: end; margin-top: .7rem; color: var(--slate); font-size: .84rem; }
      .capacity-pagination button { min-height: 2.15rem; }
      .day-details {
        margin-bottom: .75rem;
        background: #f1f8fa;
        border-radius: .65rem;
        padding: .7rem .85rem;
        font-size: var(--text-control-size);
      }
      .day-details h4 { margin: 0; }
      .day-details dl {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 9rem), 1fr));
        gap: 0.55rem 0.9rem;
        margin-block: 0.45rem 0;
      }
      .day-details dt { color: var(--slate); font-size: var(--text-small-size); }
      .day-details dd { margin: 0; overflow-wrap: anywhere; }
    `,
  ],
  template: `
    <header class="capacity-title">
      <h3 class="capacity-heading"><app-glyph path="M3 3v18h18M8 16V9m5 7V5m5 11v-4" />Daily capacity</h3>
      <p class="capacity-key">
        <span><i class="solid" aria-hidden="true"></i>Projected availability</span>
        <span><i class="hatch" aria-hidden="true"></i>Forecast exposure</span>
        @if (hasShortfall()) { <span><i class="below" aria-hidden="true"></i>Below minimum</span> }
        <span><i class="minimum" aria-hidden="true"></i>Minimum</span>
      </p>
    </header>
    <div class="capacity-content">
      <div class="days" role="group" aria-label="Explore daily capacity">
        @for (d of group().days; track d.date; let index = $index) {
          <button type="button" class="column quiet" [class.short]="(d.shortfall ?? 0) > 0"
            [attr.aria-pressed]="day() === d.date"
            [title]="describe(d)" (click)="choose(d.date, index)">
            <b>{{ d.available }}</b><span class="sr-only"> available on </span>
            <span class="stack" aria-hidden="true">
              <i class="solid" [style.height.%]="width(d.available - d.exposure.length)"></i>
              @if (d.exposure.length) { <i class="hatch" [style.height.%]="width(d.exposure.length)"></i> }
              @if (d.minimum !== null) { <span class="threshold" [style.bottom.%]="width(d.minimum)"></span> }
            </span>
            <time [attr.datetime]="d.date">{{ d.date | date:'dd' }}<span>{{ d.date | date:'MMM' }}</span></time>
            <span class="sr-only">{{ d.date | date:'yyyy' }} · Minimum {{ d.minimum ?? 'unknown' }} · {{ d.exposure.length }} exposed</span>
          </button>
        }
      </div>
      @if (selectedDay(); as d) {
        <div class="day-details">
          <div class="line">
            <h4>{{ d.date }} details</h4>
            <button type="button" (click)="pick.emit('')">Clear date</button>
          </div>
          <dl>
            <div><dt>Capacity margin</dt><dd>{{ d.margin ?? 'Unknown' }}</dd></div>
            <div><dt>Outages</dt><dd>{{ tags(d.outages) }}</dd></div>
            <div><dt>Unknown availability</dt><dd>{{ tags(d.unknown) }}</dd></div>
            <div><dt>Forecast exposure</dt><dd>{{ tags(d.exposure) }}</dd></div>
            <div>
              <dt>Commitments</dt>
              <dd>
                @for (count of numbers(d.commitments); track $index) {
                  {{ count }} required{{ $last ? '' : ', ' }}
                } @empty { None }
              </dd>
            </div>
          </dl>
        </div>
      }
      <app-data-table label="Daily capacity by site-local date"
        ><table>
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th>Available / minimum</th>
              <th>Shortfall</th>
              <th>Shortfall with exposure</th>
            </tr>
          </thead>
          <tbody>
            @for (d of visibleDays(); track d.date) {
              <tr>
                <th scope="row">
                  <button
                    type="button"
                    class="date-button"
                    (click)="pick.emit(day() === d.date ? '' : d.date)"
                    [attr.aria-pressed]="day() === d.date"
                  >
                    {{ d.date }}
                  </button>
                </th>
                <td>
                  <strong class="capacity-count">{{ d.available }} / {{ d.minimum ?? 'Unknown' }}</strong>
                  <div class="bar" aria-hidden="true">
                    <span
                      class="solid"
                      [style.width.%]="width(d.available - d.exposure.length)"
                    ></span>
                    <span
                      class="hatch"
                      [style.width.%]="width(d.exposure.length)"
                    ></span>
                    @if (d.minimum !== null) {
                      <span class="mark" [style.left.%]="width(d.minimum)"></span>
                    }
                  </div>
                </td>
                <td [class.shortfall-number]="(d.shortfall ?? 0) > 0">
                  {{ d.shortfall ?? 'Unknown' }}
                </td>
                <td [class.exposure-number]="(d.exposed_shortfall ?? 0) > (d.shortfall ?? 0)">
                  {{ d.exposed_shortfall ?? 'Unknown' }}
                </td>
              </tr>
            }
          </tbody>
        </table>
      </app-data-table>
      @if (pageCount() > 1) {
        <div class="capacity-pagination" role="group" aria-label="Daily capacity pagination">
          <button type="button" (click)="changePage(-1)" [disabled]="page() === 1">Previous</button>
          <span aria-live="polite">Page {{ page() }} of {{ pageCount() }}</span>
          <button type="button" (click)="changePage(1)" [disabled]="page() === pageCount()">Next</button>
        </div>
      }

    </div>
  `,
})
export class CapacityProjectionChartComponent extends GroupData {
  readonly hasShortfall = computed(() => this.group().days.some(d => (d.shortfall ?? 0) > 0));
  readonly pick = output<string>();
  readonly numbers = Object.values;
  readonly selectedDay = computed(() => this.group().days.find((d) => d.date === this.day()));
  private readonly pageSize = 5;
  private readonly requestedPage = signal(1);
  readonly pageCount = computed(() => Math.max(1, Math.ceil(this.group().days.length / this.pageSize)));
  readonly page = computed(() => Math.min(this.requestedPage(), this.pageCount()));
  readonly visibleDays = computed(() => {
    const start = (this.page() - 1) * this.pageSize;
    return this.group().days.slice(start, start + this.pageSize);
  });

  changePage(direction: -1 | 1) {
    this.requestedPage.set(Math.max(1, Math.min(this.page() + direction, this.pageCount())));
    if (this.day() && !this.visibleDays().some(d => d.date === this.day())) this.pick.emit('');
  }

  describe(d: Day) {
    return d.date + ' · ' + d.available + ' available · Minimum ' + (d.minimum ?? 'unknown')
      + ' · ' + d.exposure.length + ' exposed';
  }

  choose(date: string, index: number) {
    this.requestedPage.set(Math.floor(index / this.pageSize) + 1);
    this.pick.emit(this.day() === date ? '' : date);
  }

  width(n: number) {
    return Math.max(0, Math.min(100, (100 * n) / Math.max(1, this.group().total)));
  }
}

@Component({
  selector: "app-shortfall-contributors",
  imports: [RouterLink, BasisLabelComponent],
  template: `@if (affected().length) {
  <details [open]="!!day()">
    <summary>Shortfall contributors</summary>
    @for (item of affected(); track item.date) {
      <details [open]="day() === item.date">
        <summary>
          {{ item.date }} · {{ item.contributors.length }} contributors
        </summary>
        <ul>
          @for (row of item.contributors; track row.asset_id) {
            <li>
              <a [routerLink]="['/pm/assets', row.asset_id]">{{
                tags([row.asset_id])
              }}</a>
              · {{ row.days }} shortfall days ·
              <app-basis-label basis="projected">{{
                row.forecast ? "Exposure" : "Unavailable or unknown"
              }}</app-basis-label>
              @for (job of row.jobs; track job) {
                <a [routerLink]="['/pm/jobs', job]">Job {{ job }}</a>
              }
            </li>
          }
        </ul>
      </details>
    }
  </details>
  }`,
})
export class ShortfallContributorsComponent extends GroupData {
  readonly affected = computed(() =>
    this.group().days.filter(
      (d) => d.contributors.length && (!this.day() || d.date === this.day()),
    ),
  );
}

@Component({
  selector: "app-action-needed",
  imports: [RouterLink, GlyphComponent],
  styles: `
    :host { display: block; font-size: var(--text-control-size); }
    h4 { margin: 0; color: var(--slate); font-size: .86rem; line-height: 1.45; }
    .maintenance-summary { margin: .8rem 0; color: var(--slate); }
    .projection {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: .45rem;
      margin: .7rem 0 .9rem;
    }
    .projection div {
      display: grid;
      align-content: start;
      gap: .18rem;
      padding: .5rem .6rem;
      border: 1px solid var(--line);
      border-radius: .55rem;
      background: var(--surface-muted);
      overflow-wrap: anywhere;
    }
    .projection div:last-child { grid-column: 1 / -1; grid-template-columns: auto auto; justify-content: space-between; align-items: center; }
    .projection dt { color: var(--slate); font-size: var(--text-small-size); }
    .projection dd { margin: 0; font-size: 1.13rem; font-weight: 700; }
    .positive { color: #096952; }
    .negative { color: var(--danger); }
    .plan-link { display: inline-flex; align-items: center; gap: .4rem; border-radius: .5rem; padding: .38rem .65rem; background: var(--light); }
    .plan-link:hover { background: var(--accent-hover); }
    app-glyph { display: inline-flex; }
    .maintenance-items {
      display: grid;
      gap: .5rem;
      margin: 0 0 .85rem;
      padding: .65rem .8rem;
      background: var(--surface-muted);
      border-radius: .55rem;
    }
    .maintenance-items dt { font-size: var(--text-small-size); font-weight: 650; }
    .maintenance-items dd { margin: 0; display: flex; flex-wrap: wrap; gap: .3rem; overflow-wrap: anywhere; }
    .maintenance-items a { color: var(--teal); background: var(--surface); border: 1px solid var(--line); }
    .awaiting { color: #754300; }
  `,
  template: `@if (last(); as work) {
      <h4>Maintenance through {{ work.date }}</h4>
      <dl class="projection">
        <div><dt>Projected available</dt><dd>{{ work.available }} / {{ group().total }}</dd></div>
        <div><dt>Minimum required</dt><dd>{{ work.minimum ?? 'Unknown' }}</dd></div>
        <div><dt>Capacity margin</dt><dd [class.positive]="work.margin != null && work.margin >= 0"
          [class.negative]="work.margin != null && work.margin < 0">{{ (work.margin ?? 0) > 0 ? '+' : '' }}{{ work.margin ?? 'Unknown' }}</dd></div>
      </dl>
      @if (work.needed.length) {
        <p class="maintenance-summary">{{ work.needed.length }} {{ work.needed.length === 1 ? 'asset needs' : 'assets need' }} maintenance.</p>
        <dl class="maintenance-items">
          @if (work.outstanding.length) {
            <div>
              <dt class="awaiting">Awaiting a plan</dt>
              <dd>
                @for (id of work.outstanding; track id) {
                  <a class="tag" [routerLink]="['/pm/assets', id]">{{ tags([id]) }}</a>
                }
              </dd>
            </div>
          }
          @if (work.confirmed_work.length) {
            <div>
              <dt>Confirmed work</dt>
              <dd>
                @for (id of work.confirmed_work; track id) {
                  <a class="tag" [routerLink]="['/pm/assets', id]">{{ tags([id]) }}</a>
                }
              </dd>
            </div>
          }
        </dl>
      } @else {
        <p class="maintenance-summary">No equipment needs maintenance in this period.</p>
      }
      <a class="plan-link" routerLink="/pm/schedule">Open service calendar <app-glyph path="M5 12h14m-6-6 6 6-6 6" /></a>
    }`,
})
export class ActionNeededComponent extends GroupData {
  readonly last = computed(
    () =>
      this.group().days.find((d) => d.date === this.day()) ??
      this.group().days.at(-1),
  );
}

@Component({
  selector: "app-readiness-page",
  providers: live,
  imports: [
    ReportActionComponent,
    GlyphComponent,
    FormsModule,
    ReactiveFormsModule,
    SiteDatePipe,
    FeedFeedbackComponent,
    LoadStateComponent,
    AvailabilitySummaryComponent,
    CapacityProjectionChartComponent,
    ShortfallContributorsComponent,
    ActionNeededComponent,
  ],
  templateUrl: './readiness.html',
  styleUrl: './readiness.css',
})
export class ReadinessPageComponent extends WorkPage<Summary> {
  private readonly api = inject(PmReadinessService);
  readonly selected = signal("");
  readonly day = signal("");
  readonly populations = computed(() => this.data()?.items.filter((group) => group.total > 0) ?? []);
  readonly focusedPopulation = computed(() => {
    const groups = this.populations();
    return groups.length === 1 ? groups[0] : groups.find((group) => this.populationKey(group) === this.selected());
  });
  readonly visiblePopulations = computed(() => {
    const group = this.focusedPopulation();
    return group ? [group] : this.populations();
  });
  readonly filters = this.formBuilder.group({
    by: "group",
    from: "2026-06-01",
    to: "2026-06-15",
  });
  applied = this.filters.getRawValue();
  constructor() {
    super();
    this.watch(
      [
        "asset",
        "booking",
        "planning",
        "job",
        "component",
        "availability",
        "condition",
        "feed",
        "subsystem",
        "forecast",
        "minimum",
        "downtime",
        "commitment",
      ],
      (opt) => this.api.load(this.applied, opt),
    );
    void this.refresh();
  }
  apply() {
    if (this.applied.by !== this.filters.controls.by.value)
      this.selectPopulation("");
    this.applied = this.filters.getRawValue();
    if (this.day() < this.applied.from || this.day() > this.applied.to)
      this.day.set("");
    this.reload();
  }
  reload() {
    this.state.clear();
    void this.refresh();
  }
  populationKey(group: Population) {
    return group.id ?? 'none';
  }
  selectPopulation(key: string) {
    this.selected.set(key);
    this.day.set("");
  }
}
