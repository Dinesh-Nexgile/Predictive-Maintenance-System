import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';
import { GlyphComponent } from '../core/login-machine';
import { Types } from '../core/session';
import { SiteDatePipe } from '../shared/display';
import { Asset, available, ConditionBadgeComponent, driver } from './assets';

export const equipmentIcons: Readonly<Record<string, string>> = {
  land: 'M2 5h12v12H8m-4 0H2V5m12 4h4l4 5v3h-2m-4 0h-2M8 18a2 2 0 1 0-4 0 2 2 0 1 0 4 0m12 0a2 2 0 1 0-4 0 2 2 0 1 0 4 0',
  factory: 'M3 21V3h4l1 10 6-4v4l7-4v12zM7 17h1m3 0h1m3 0h1',
  air: 'M21 3c-1-1-3 0-4 1l-4 4-9-2-2 2 8 4-4 5-3-1-1 1 4 2 2 4 1-1-1-3 5-4 4 8 2-2-2-9 4-4c1-1 2-4 0-5z',
  marine: 'M5 13V6h14v7M12 3v3M6 18l-4-5 10-3 10 3-4 5M12 10v6M2 20q2 2 5 0 2 2 5 0 2 2 5 0 2 2 5 0',
  equipment: 'm12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10',
};

type EquipmentRow = Asset | Types['CatalogueEquipment'];

@Component({
  selector: 'app-equipment-table',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DatePipe, RouterLink, GlyphComponent, SiteDatePipe, ConditionBadgeComponent],
  templateUrl: './equipment-table.html',
  styleUrl: './equipment-table.css',
})
export class EquipmentTableComponent {
  readonly rows = input.required<readonly EquipmentRow[]>();
  readonly label = input.required<string>();
  readonly sample = input<{ domain: string; dataset: string; assetClass: string }>();
  readonly changed = input<ReadonlySet<string>>();
  readonly domain = input<string>();
  readonly openAsset = output<void>();
  readonly icons = equipmentIcons;
  readonly driver = driver;
  readonly available = available;

  liveAsset(row: EquipmentRow): Asset | null {
    return 'id' in row ? row : null;
  }

  equipmentName(row: Asset) {
    const type = row.equipment_type.name;
    if (row.name === type || row.name === type + ' ' + row.tag || row.name === row.tag) return type;
    return row.name + ' · ' + type;
  }
}
