import { Component, computed, input, output } from '@angular/core';
import { Types } from '../core/session';
import { BasisLabelComponent, SiteDatePipe } from '../shared/display';
import { words } from './assets';
import { Anomaly, around, EvidencePeriod } from './forecast-service';
import { display } from './model-metrics';

interface Marker {
  id: string;
  at: string;
  label: string;
  signals: string[];
  method: string | null;
  severity: string | null;
  deviation: number | null;
  epoch: number | null;
}
export function markers(issue: Anomaly) {
  const result: Marker[] = [
    {
      id: issue.id + '-onset',
      at: issue.change_began_at,
      label: 'Change began',
      signals: [],
      method: null,
      severity: null,
      deviation: null,
      epoch: null,
    },
    {
      id: issue.id + '-detection',
      at: issue.detected_at,
      label: 'First detection',
      signals: [],
      method: issue.method,
      severity: null,
      deviation: null,
      epoch: null,
    },
  ];
  const seen = new Set<string>();
  let epoch: number | undefined;
  for (const e of [...issue.history].sort((a, b) => Date.parse(a.occurred_at) - Date.parse(b.occurred_at))) {
    const key = JSON.stringify([e.id, e.occurred_at]);
    if (seen.has(key)) continue;
    seen.add(key);
    if (epoch !== undefined && epoch !== e.epoch) {
      result.push({
        id: key + '-boundary',
        at: e.occurred_at,
        label: 'Service boundary recorded',
        signals: [],
        method: null,
        severity: null,
        deviation: null,
        epoch: e.epoch,
      });
    }
    epoch = e.epoch;
    result.push({
      id: key,
      at: e.occurred_at,
      label: words(e.change),
      signals: e.signal_ids,
      method: e.method,
      severity: e.severity,
      deviation: e.deviation,
      epoch: e.epoch,
    });
  }
  return result.sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
}
@Component({
  selector: 'app-anomaly-timeline',
  imports: [BasisLabelComponent, SiteDatePipe],
  styles: [
    `
      ol {
        list-style: none;
        margin: 0.6rem 0 0.7rem 0.35rem;
        padding: 0 0 0 1.25rem;
        border-left: 2px solid var(--line);
      }
      li {
        position: relative;
        padding: 0.35rem 0;
        overflow-wrap: anywhere;
      }
      li::before {
        content: '';
        background: var(--teal);
        position: absolute;
        top: 1.3rem;
        left: -1.66rem;
        width: 0.7rem;
        height: 0.7rem;
        border-radius: 50%;
      }
      small {
        display: block;
        margin: 0.2rem 0;
      }
    `,
  ],
  template: `
    <div class="line">
      <h3>{{ words(issue().issue_group) }}</h3>
      <span class="tag">{{ words(issue().severity) }} · {{ words(issue().status) }}</span>
    </div>
    <p>
      <app-basis-label basis="recorded" /> Detection origin · {{ words(issue().method) }} · Current deviation
      · {{ display(issue().deviation) }}
    </p>
    <p>Affected signals · {{ names(issue().signal_ids) }}</p>
    <ol>
      @for (event of entries(); track event.id) {
        <li>
          <div class="line">
            <div>
              <strong>{{ event.label }}</strong>
              <small><time [attr.datetime]="event.at">{{ event.at | siteDate }}</time></small>
              @if (event.method) {
                <span>{{ words(event.method) }}</span>
              }
              @if (event.severity) {
                · {{ words(event.severity) }}
              }
              @if (event.deviation !== null) {
                · Deviation {{ display(event.deviation) }}
              }
              @if (event.epoch !== null) {
                · Service epoch {{ event.epoch }}
              }
              @if (event.signals.length) {
                <small>{{ names(event.signals) }}</small>
              }
            </div>
            <button
              type="button"
              (click)="inspect.emit(around(event.at))"
              [attr.aria-label]="'Open readings for ' + event.label + ' ' + (event.at | siteDate)"
            >
              Open readings
            </button>
          </div>
        </li>
      }
    </ol>
  `,
})
export class AnomalyTimelineComponent {
  readonly issue = input.required<Anomaly>();
  readonly channels = input.required<Types['SignalView'][]>();
  readonly revisions = input<{ id: string; version_no: number; created_at: string }[]>([]);
  readonly entries = computed(() => {
    const events = markers(this.issue());
    for (const item of this.revisions())
      events.push({
        id: item.id,
        at: item.created_at,
        label: 'Recommendation v' + item.version_no,
        signals: [],
        method: null,
        severity: null,
        deviation: null,
        epoch: null,
      });
    return events.sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  });
  readonly inspect = output<EvidencePeriod>();
  readonly around = around;
  readonly display = display;
  readonly words = words;
  names(ids: string[]) {
    return (
      ids
        .map((id) => {
          const signal = this.channels().find((channel) => channel.id === id);
          return signal ? signal.name + ' (' + signal.unit + ')' : 'Signal name unavailable';
        })
        .join(', ') || 'Not recorded'
    );
  }
}
