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
import { DecimalPipe } from "@angular/common";
import { ApiClient } from "../core/api";
import { Types } from "../core/session";
import {
  BasisLabelComponent,
  DataTableComponent,
  SiteDatePipe,
} from "../shared/display";
import { WorkPage, WorkStatusComponent, live, ReadOptions } from "./work";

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
  percentage: number | null;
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
  ],
  template: ` <h2>
      {{ group().name }} · {{ group().available }}/{{ group().total }} available
    </h2>
    @if (group().total) {
      <p>
        <strong>{{ group().percentage | number: "1.0-2" }}%</strong> available ·
        {{ group().unavailable }} unavailable · {{ group().unknown }} unknown
      </p>
      <p>
        Condition · {{ group().condition["healthy"] }} healthy ·
        {{ group().condition["watch"] }} watch ·
        {{ group().condition["critical"] }} critical ·
        {{ group().condition["unassessed"] }} unassessed
      </p>
      @for (source of sources; track source[0]) {
        <small
          >{{ source[1] }} ·
          {{ group().sources[source[0]].oldest | siteDate }} to
          {{ group().sources[source[0]].newest | siteDate }}</small
        >
      }
      @if (group().partial_scope) {
        <p class="notice">
          Only your authorized assets are shown. A wider minimum cannot be
          confirmed.
        </p>
      }
      @for (s of group().subsystems; track s.profile) {
        <p>
          {{ s.profile }} subsystem · {{ s.available }}/{{ s.total }} applicable
          parents available · {{ s.unavailable }} unavailable ·
          {{ s.unknown }} unknown
        </p>
      }
      <details>
        <summary>Parent records and subsystem checks</summary>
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
                    }}<small>{{ a.availability_observed_at | siteDate }}</small>
                  </td>
                  <td>
                    {{ a.condition
                    }}<small>{{ a.assessed_at | siteDate }}</small>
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
                        {{ s.freshness }} · check {{ s.check_id ?? "missing" }}
                      </p>
                      @if (s.age_hours !== null) {
                        <p>
                          {{ s.check_id ? "Check" : "Status" }}
                          {{ s.age_hours | number: "1.0-1" }} h old · expires
                          after 24 h
                        </p>
                      }
                      <small
                        >Observed {{ s.observed_at | siteDate }} · received
                        {{ s.received_at | siteDate }}</small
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
    } @else {
      <p>No assets in this group</p>
    }`,
})
export class AvailabilitySummaryComponent {
  readonly group = input.required<Population>();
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
    return ids.map((id) => this.names().get(id) ?? id).join(", ") || "None";
  }
}

@Component({
  selector: "app-capacity-projection-chart",
  imports: [DataTableComponent, BasisLabelComponent],
  styles: [
    `
      .bar {
        position: relative;
        height: 1rem;
        min-width: 9rem;
        display: flex;
        background: var(--border, #d9dfe3);
        border: 1px solid currentColor;
      }
      .solid {
        background: #166351;
      }
      .hatch {
        background: repeating-linear-gradient(
          45deg,
          #834700 0 3px,
          #ffe7b1 3px 6px
        );
      }
      .mark {
        position: absolute;
        top: -0.25rem;
        bottom: -0.25rem;
        border-left: 3px solid #121212;
        box-shadow:
          -1px 0 0 white,
          1px 0 0 white;
      }
    `,
  ],
  template: `<h3>Daily capacity</h3>
    <app-basis-label basis="projected"
      >Solid shows availability after exposure. Stripes show exposed assets. The
      vertical mark is the minimum.</app-basis-label
    >
    <p>Commitments are shown separately. They do not remove an asset twice.</p>
    <app-data-table label="Daily capacity by site-local date"
      ><table>
        <thead>
          <tr>
            <th>Local date</th>
            <th>Capacity</th>
            <th>Available / minimum</th>
            <th>Outages</th>
            <th>Unknown</th>
            <th>Commitments</th>
            <th>Exposed</th>
            <th>Shortfall</th>
            <th>With exposure</th>
          </tr>
        </thead>
        <tbody>
          @for (d of group().days; track d.date) {
            <tr>
              <th scope="row">
                <button
                  type="button"
                  (click)="pick.emit(day() === d.date ? '' : d.date)"
                  [attr.aria-pressed]="day() === d.date"
                >
                  {{ d.date }}
                </button>
              </th>
              <td>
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
              <td>
                {{ d.available }} / {{ d.minimum ?? "Unknown"
                }}<small>Margin {{ d.margin ?? "unknown" }}</small>
              </td>
              <td>{{ tags(d.outages) }}</td>
              <td>{{ tags(d.unknown) }}</td>
              <td>
                @for (count of numbers(d.commitments); track $index) {
                  <span>{{ count }} required </span>
                } @empty {
                  None
                }
              </td>
              <td>{{ tags(d.exposure) }}</td>
              <td>{{ d.shortfall ?? "Unknown" }}</td>
              <td>{{ d.exposed_shortfall ?? "Unknown" }}</td>
            </tr>
          }
        </tbody>
      </table></app-data-table
    >`,
})
export class CapacityProjectionChartComponent extends GroupData {
  readonly pick = output<string>();
  readonly numbers = Object.values;
  width(n: number) {
    return Math.min(100, (100 * n) / Math.max(1, this.group().total));
  }
}

@Component({
  selector: "app-shortfall-contributors",
  imports: [RouterLink, BasisLabelComponent],
  template: `<h3>Shortfall contributors</h3>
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
    } @empty {
      <p>No contributors recorded for this period.</p>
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
  imports: [RouterLink, BasisLabelComponent],
  template: `<h3>Intervention through {{ last().date }}</h3>
    <app-basis-label basis="projected"
      >{{ last().needed.length }} parents need intervention ·
      {{ last().confirmed_work.length }} with confirmed work ·
      {{ last().outstanding.length }} awaiting plans</app-basis-label
    >
    <p>Confirmed · {{ tags(last().confirmed_work) }}</p>
    <p>Awaiting plans · {{ tags(last().outstanding) }}</p>
    @for (a of group().assets; track a.id) {
      @if (a.early_date) {
        <p>
          <a [routerLink]="['/pm/assets', a.id]">{{ a.tag }}</a> · early
          crossing {{ a.early_date }}
        </p>
      }
    }
    <a routerLink="/pm/schedule">Open service calendar</a>`,
})
export class ActionNeededComponent extends GroupData {
  readonly last = computed(
    () =>
      this.group().days.find((d) => d.date === this.day()) ??
      this.group().days.at(-1)!,
  );
}

@Component({
  selector: "app-readiness-page",
  providers: live,
  imports: [
    FormsModule,
    ReactiveFormsModule,
    SiteDatePipe,
    WorkStatusComponent,
    AvailabilitySummaryComponent,
    CapacityProjectionChartComponent,
    ShortfallContributorsComponent,
    ActionNeededComponent,
  ],
  template: `<h1>Fleet readiness</h1>
    <button type="button" (click)="refresh()">Refresh</button>
    <form class="actions" [formGroup]="filters" (ngSubmit)="apply()">
      <label
        >Group by<select formControlName="by">
          <option value="group">Asset group</option>
          <option value="site">Site</option>
          <option value="fleet">Fleet</option>
          <option value="type">Equipment type</option>
        </select></label
      >
      <label>From<input type="date" formControlName="from" required /></label>
      <label>Through<input type="date" formControlName="to" required /></label>
      <button type="submit" [disabled]="filters.invalid">Apply range</button>
    </form>
    <app-work-status [page]="this" />
    @if (data(); as result) {
      <p>
        As of {{ result.as_of | siteDate }} · {{ applied.from }} through
        {{ applied.to }} · site-local dates
      </p>
      <label
        >Show population<select
          [ngModel]="selected()"
          (ngModelChange)="selected.set($event)"
        >
          <option value="">All authorized</option>
          @for (g of result.items; track g.id) {
            <option [value]="g.id ?? 'none'">{{ g.name }}</option>
          }
        </select></label
      >
      <p>
        Choose a date in the table for interventions and shortfall contributors.
      </p>
      @if (day()) {
        <button (click)="day.set('')">Clear selected date {{ day() }}</button>
      }
      <button
        type="button"
        disabled
        title="Report export is scheduled for the reporting phase"
      >
        Scoped report pending
      </button>
      @for (g of result.items; track g.id) {
        @if (!selected() || selected() === (g.id ?? "none")) {
          <section class="panel">
            <app-availability-summary [group]="g" />
            @if (g.total) {
              <app-capacity-projection-chart
                [group]="g"
                [day]="day()"
                (pick)="day.set($event)"
              /><app-action-needed
                [group]="g"
                [day]="day()"
              /><app-shortfall-contributors [group]="g" [day]="day()" />
            }
          </section>
        }
      } @empty {
        <p>No assets in this group</p>
      }
    }`,
})
export class ReadinessPageComponent extends WorkPage<Summary> {
  private readonly api = inject(PmReadinessService);
  readonly selected = signal("");
  readonly day = signal("");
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
      this.selected.set("");
    this.applied = this.filters.getRawValue();
    if (this.day() < this.applied.from || this.day() > this.applied.to)
      this.day.set("");
    this.state.clear();
    void this.refresh();
  }
}
