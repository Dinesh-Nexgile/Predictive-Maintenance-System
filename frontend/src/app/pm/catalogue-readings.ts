import { DecimalPipe, NgTemplateOutlet } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { GlyphComponent } from '../core/login-machine';
import { Types } from '../core/session';
import { SiteDatePipe } from '../shared/display';
import { words } from './assets';
import { equipmentDomain, fixtureDomain } from './equipment-domains';
import { EquipmentTableComponent } from './equipment-table';
import { datasetName, FeedService } from './feed';

type Channel = Types['CatalogueChannel'];
type Part = Types['CatalogueComponent'];
type Equipment = Types['CatalogueEquipment'];
type Column = {
  key: string;
  channel: Channel;
  peak: number;
  read: (item: Equipment, part?: Part) => Channel | undefined;
};
type Group = { name: string; profile?: string | null; revision?: number | null; columns: Column[] };

function peak(readings: (Channel | undefined)[]) {
  const values = readings.map(reading => reading?.value ?? 0);
  return values.some(value => value < 0) ? 0 : Math.max(0, ...values);
}

// Identical layouts can use the component names as grouped column headers.
function matches(example: Equipment, item: Equipment) {
  return item.name === example.name && item.components.length === example.components.length &&
    example.components.every((part, i) => {
      const other = item.components[i];
      return part.profile === other.profile && part.revision === other.revision && part.name === other.name &&
        part.signals.length === other.signals.length && part.signals.every((reading, j) =>
          reading.code === other.signals[j].code && reading.unit === other.signals[j].unit &&
          reading.name === other.signals[j].name);
    });
}

// Mixed fleets have different sensors and channel orders on each component.
// An absent sensor has no cell value. A sensor with no sample still has a channel.
function mixedGroups(items: Equipment[]): Group[] {
  const parts = items.flatMap<Part>(item => item.components);
  const channels = new Map<string, Channel>();
  const keyOf = (reading: Channel) => JSON.stringify([reading.code, reading.name, reading.unit]);
  for (const part of parts) {
    for (const reading of part.signals) channels.set(keyOf(reading), reading);
  }
  const measurements: Group = { name: 'Sensor readings', columns: [] };
  const indices: Group = { name: 'Condition indices', columns: [] };
  for (const [key, channel] of channels) {
    const readPart = (part: Part) => part.signals.find(reading =>
      reading.code === channel.code && reading.name === channel.name && reading.unit === channel.unit);
    const group = channel.unit === 'index' ? indices : measurements;
    group.columns.push({
      key, channel, peak: peak(parts.map(readPart)),
      read: (item, part) => {
        if (part) return readPart(part);
        // Sort whole assets by the highest recorded value for this signal.
        return item.components.reduce<Channel | undefined>((best, current) => {
          const reading = readPart(current);
          return (reading?.value ?? -Infinity) > (best?.value ?? -Infinity) ? reading : best;
        }, undefined);
      },
    });
  }
  return [measurements, indices].filter(group => group.columns.length);
}

@Component({
  selector: 'app-catalogue-readings',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DecimalPipe, EquipmentTableComponent, GlyphComponent, NgTemplateOutlet, RouterLink, SiteDatePipe],
  templateUrl: './catalogue-readings.html',
  styleUrl: './catalogue-readings.css',
})
export class CatalogueReadingsComponent {
  readonly dataset = input.required<Types['CatalogueFixture']>();
  readonly showReadings = signal(false);
  readonly sampleContext = computed(() => {
    const fixture = this.dataset().fixture;
    const assetClass = fixtureDomain(fixture) ?? '';
    const dataset = datasetName(fixture);
    return { assetClass, domain: equipmentDomain(assetClass)?.name ?? dataset, dataset };
  });
  readonly feed = inject(FeedService);
  readonly heading = computed(() => {
    const { fixture } = this.dataset();
    const name = equipmentDomain(fixture)?.name ?? datasetName(fixture);
    return fixture === 'land-extra' ? name : name + ' equipment';
  });
  readonly precise = signal(false);
  readonly words = words;
  readonly sort = signal<{ column: string | null; direction: 'ascending' | 'descending' }>({
    column: null, direction: 'ascending',
  });
  readonly comparison = computed(() => {
    const items: Equipment[] = this.dataset().items;
    const example = items[0];
    if (!example) return null;
    const mixed = !items.every(item => matches(example, item));
    const groups: Group[] = mixed ? mixedGroups(items) : example.components.map((part, i) => ({
      name: part.name, profile: part.profile, revision: part.revision,
      columns: part.signals.map((channel, j) => {
        const read = (item: Equipment) => item.components[i].signals[j];
        return { key: i + ':' + channel.code, channel, read, peak: peak(items.map(read)) };
      }),
    }));
    const columns = groups.flatMap(group => group.columns);
    const repeated = new Set(columns.filter(field => columns.some(other =>
      other.channel.name === field.channel.name && other.channel.unit !== field.channel.unit,
    )).map(field => field.channel.name));
    return { name: mixed ? 'Equipment' : example.name, mixed, groups, columns, repeated };
  });
  readonly rows = computed(() => {
    const { column, direction } = this.sort();
    const field = this.comparison()?.columns.find(entry => entry.key === column);
    const sign = direction === 'ascending' ? 1 : -1;
    return [...this.dataset().items].sort((a, b) => {
      if (!field) return sign * a.tag.localeCompare(b.tag, 'en', { numeric: true });
      const left = field.read(a)?.value ?? null;
      const right = field.read(b)?.value ?? null;
      if (left === null || right === null) return Number(left === null) - Number(right === null);
      return sign * (left - right);
    });
  });
  private readonly pageSize = 5;
  private readonly requestedPage = signal(1);
  readonly page = computed(() => Math.min(this.requestedPage(), this.pages().length || 1));
  readonly pages = computed(() => Array.from(
    { length: Math.ceil(this.rows().length / this.pageSize) }, (_, index) => index + 1,
  ));
  readonly offset = computed(() => (this.page() - 1) * this.pageSize);
  readonly visibleRows = computed(() => this.rows().slice(this.offset(), this.offset() + this.pageSize));

  goToPage(page: number, section: HTMLElement) {
    if (page < 1 || page > this.pages().length || page === this.page()) return;
    this.requestedPage.set(page);
    if (section.getBoundingClientRect().top < 72) section.scrollIntoView?.({ block: 'start' });
  }

  orderBy(column: string | null) {
    const current = this.sort();
    const ascending = current.column === column ? current.direction === 'descending' : column === null;
    this.sort.set({ column, direction: ascending ? 'ascending' : 'descending' });
    this.requestedPage.set(1);
  }


  digits(reading: Channel) {
    if (this.precise()) return '1.0-8';
    return reading.unit === 'mm/s' || reading.unit === 'index' ? '1.3-3' : '1.2-2';
  }

  readonly icons: Record<string, string> = {
    V: 'M2 12h3l3-9 5 18 3-9h6',
    T: 'M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0M12 9v9m6-13h3m-3 4h2',
    P: 'M4 19a10 10 0 1 1 16 0zM12 15l5-6M5 13h1m6-8v1m6 7h1',
    I: 'M13 2 4 14h7l-1 8 10-13h-8z',
    H: 'M5 21c6-6-5-9 1-17m6 17c6-6-5-9 1-17m6 17c6-6-5-9 1-17',
  };
}
