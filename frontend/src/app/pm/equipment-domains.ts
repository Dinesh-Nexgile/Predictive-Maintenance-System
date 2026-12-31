export const equipmentDomains = [
  {
    code: 'land',
    name: 'Land',
    description: 'Plan maintenance for logistics and field vehicles as wear develops.',
    illustration: 'Vehicle cooling pump',
    examples: ['Cooling pumps', 'Radiator fans', 'Transmissions'],
  },
  {
    code: 'factory',
    name: 'Factory',
    description: 'Track production machinery and plan service around shifts.',
    illustration: 'CNC spindle assembly',
    examples: ['Spindle bearings', 'Motors', 'Inspection heads'],
  },
  {
    code: 'air',
    name: 'Aviation',
    description: 'Review aircraft and ground-support systems before inspections.',
    illustration: 'Turbofan engine',
    examples: ['Engines', 'Auxiliary coolers', 'Avionics'],
  },
  {
    code: 'marine',
    name: 'Marine',
    description: 'Plan shipboard service during vessel outages.',
    illustration: 'Seawater pump',
    examples: ['Propulsion', 'Generators', 'Circulation pumps'],
  },
] as const;

export const ALL_EQUIPMENT_FIXTURE = 'all-equipment';

export function equipmentDomain(code: string | null) {
  return equipmentDomains.find((domain) => domain.code === code);
}

export function fixtureDomain(fixture: string | null | undefined) {
  return equipmentDomain(fixture === 'june' || fixture === 'land-extra' ? 'land' : fixture ?? null)?.code;
}

// A single-domain run can load only its own assets. Other authorized domains
// require the normal, confirmed workspace switch before they can be assessed.
export function playbackDatasets(fixture: string | null | undefined, allowed: readonly string[]) {
  const choices: { code: string; name: string; target?: string }[] = [];
  for (const { code, name } of equipmentDomains) {
    if (fixture === ALL_EQUIPMENT_FIXTURE || fixtureDomain(fixture) === code) {
      choices.push({ code, name });
    } else {
      const target = allowed.find(item => fixtureDomain(item) === code);
      if (target) choices.push({ code, name, target });
    }
  }
  if (fixture !== ALL_EQUIPMENT_FIXTURE && allowed.includes(ALL_EQUIPMENT_FIXTURE)) {
    choices.push({ code: ALL_EQUIPMENT_FIXTURE, name: 'All equipment', target: ALL_EQUIPMENT_FIXTURE });
  }
  return choices;
}
