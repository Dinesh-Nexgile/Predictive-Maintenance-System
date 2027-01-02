import type { ComponentView } from './assets';

// Keys are stable across dataset switches and profile revisions. For imported
// equipment without a catalogue binding, match the component name within its domain.
const catalogue = {
  L01: 'coolant-pump',
  L02: 'radiator-fan',
  L03: 'diesel-engine',
  L04: 'gearbox',
  L05: 'wear-tube',
  M01: 'spindle-bearing',
  M02: 'drive-motor',
  M03: 'dial-reference',
  M04: 'inspection-camera',
  M05: 'supply-pump',
  A01: 'heat-exchanger',
  A02: 'compressor',
  A03: 'turbofan',
  A04: 'avionics',
  A05: 'rotor-drive',
  N01: 'circulation-pump',
  N02: 'generator',
  N03: 'propeller',
  N04: 'gas-turbine',
  N05: 'systems-rack',
} as const;

export type EquipmentModel = (typeof catalogue)[keyof typeof catalogue] | 'sensor';

export function profileModel(profile: string | null | undefined): EquipmentModel | undefined {
  const code = profile?.trim().toUpperCase() ?? '';
  return Object.hasOwn(catalogue, code) ? catalogue[code as keyof typeof catalogue] : undefined;
}

export function equipmentModel(part: Pick<ComponentView, 'profile' | 'name' | 'domain'>): EquipmentModel {
  const known = profileModel(part.profile);
  if (known) return known;
  const name = part.name.toLowerCase();
  if (/pump/.test(name)) {
    if (/seawater|circulation/.test(name) || part.domain === 'marine') return 'circulation-pump';
    return part.domain === 'land' || /coolant|water pump/.test(name) ? 'coolant-pump' : 'supply-pump';
  }
  if (/spindle|bearing/.test(name)) return 'spindle-bearing';
  if (/generator|alternator/.test(name)) return 'generator';
  if (/motor/.test(name)) return 'drive-motor';
  if (/calibration|reference gauge/.test(name)) return 'dial-reference';
  if (/inspection head|camera/.test(name)) return 'inspection-camera';
  if (/propeller|propulsion/.test(name)) return 'propeller';
  if (/transmission|gearbox/.test(name)) return part.domain === 'air' ? 'rotor-drive' : 'gearbox';
  if (/avionic|mission.system/.test(name)) return 'avionics';
  if (/combat.system|equipment rack/.test(name)) return 'systems-rack';
  if (/barrel/.test(name)) return 'wear-tube';
  if (/turbofan|jet engine/.test(name)) return 'turbofan';
  if (/compressor/.test(name)) return 'compressor';
  if (/turbine/.test(name)) return 'gas-turbine';
  if (/engine/.test(name)) return part.domain === 'air' ? 'turbofan' : 'diesel-engine';
  if (/fan/.test(name)) return 'radiator-fan';
  if (/cooler|heat exchanger|radiator/.test(name)) return 'heat-exchanger';
  return 'sensor';
}
