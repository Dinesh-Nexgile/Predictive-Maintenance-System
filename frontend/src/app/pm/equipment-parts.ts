import type { EquipmentModel } from './equipment-models';

export type ModelPart = { name: string; signal?: string };
export type PartReading = {
  id: string;
  code: string;
  name: string;
  value: number | null;
  unit: string;
  low?: number | null;
  high?: number | null;
  stale?: boolean;
  alert?: 'critical' | 'service' | 'warning';
};

// The sensor is a link to an existing channel on the parent component.
// These associations never generate a fault diagnosis for an uninstrumented part.
export const sections: Record<EquipmentModel, [ModelPart, ModelPart, ModelPart?]> = {
  'spindle-bearing': [
    { name: 'Bearing housing', signal: 'T' },
    { name: 'Retaining plate' },
    { name: 'Spindle shaft', signal: 'V' },
  ],
  'drive-motor': [
    { name: 'Motor casing', signal: 'T' },
    { name: 'End shield' },
    { name: 'Drive shaft', signal: 'I' },
  ],
  'dial-reference': [{ name: 'Reference stand', signal: 'T' }, { name: 'Bezel' }],
  'inspection-camera': [
    { name: 'Camera body', signal: 'D' },
    { name: 'Ring light', signal: 'Q' },
  ],
  'supply-pump': [
    { name: 'Pump housing', signal: 'P' },
    { name: 'Inlet flange' },
    { name: 'Drive coupling', signal: 'V' },
  ],
  'coolant-pump': [
    { name: 'Coolant housing', signal: 'T' },
    { name: 'Mounting flange' },
    { name: 'Pulley and shaft', signal: 'V' },
  ],
  'radiator-fan': [{ name: 'Fan motor', signal: 'T' }, { name: 'Shroud' }, { name: 'Fan hub', signal: 'V' }],
  'diesel-engine': [
    { name: 'Engine block', signal: 'H' },
    { name: 'Cylinder heads', signal: 'H' },
    { name: 'Crank pulley', signal: 'D' },
  ],
  gearbox: [
    { name: 'Gear case', signal: 'H' },
    { name: 'Bearing caps' },
    { name: 'Drive gear', signal: 'D' },
  ],
  'wear-tube': [
    { name: 'Tube', signal: 'W' },
    { name: 'End collar', signal: 'D' },
  ],
  'heat-exchanger': [{ name: 'Cooling fins', signal: 'T' }, { name: 'Protective grille' }],
  compressor: [
    { name: 'Discharge casing', signal: 'T' },
    { name: 'Inlet', signal: 'P' },
    { name: 'Compressor shaft', signal: 'P' },
  ],
  turbofan: [{ name: 'Engine core', signal: 'H' }, { name: 'Intake cowl' }, { name: 'Fan hub', signal: 'D' }],
  avionics: [
    { name: 'Chassis', signal: 'H' },
    { name: 'Connector panel', signal: 'D' },
  ],
  'rotor-drive': [
    { name: 'Gear housing', signal: 'H' },
    { name: 'Top plate' },
    { name: 'Input shaft', signal: 'D' },
  ],
  'circulation-pump': [
    { name: 'Pump casing', signal: 'P' },
    { name: 'Pump motor', signal: 'V' },
  ],
  generator: [
    { name: 'Generator housing', signal: 'T' },
    { name: 'End flange' },
    { name: 'Rotor', signal: 'I' },
  ],
  propeller: [
    { name: 'Stern tube', signal: 'H' },
    { name: 'Hub cap' },
    { name: 'Propeller shaft', signal: 'D' },
  ],
  'gas-turbine': [
    { name: 'Combustion section', signal: 'H' },
    { name: 'Intake casing' },
    { name: 'Turbine shaft', signal: 'D' },
  ],
  'systems-rack': [
    { name: 'Rack enclosure', signal: 'H' },
    { name: 'Control panels', signal: 'D' },
  ],
  sensor: [{ name: 'Instrument body' }, { name: 'Sensor cover' }],
};

export function partCondition(part: ModelPart, readings: PartReading[]) {
  const row = readings.find((r) => r.code === part.signal);
  if (!row || row.stale || row.value == null)
    return { row, tone: 'neutral', label: row?.stale ? 'Stale reading' : 'No current reading' };
  if (row.alert)
    return {
      row,
      tone: row.alert,
      label:
        row.alert === 'critical'
          ? 'Critical alert'
          : row.alert === 'service'
            ? 'Maintenance required'
            : 'Alert open',
    };
  if (row.low == null && row.high == null) return { row, tone: 'neutral', label: 'Range unavailable' };
  if ((row.low != null && row.value < row.low) || (row.high != null && row.value > row.high))
    return { row, tone: 'warning', label: 'Outside range' };
  return { row, tone: 'healthy', label: 'Within range' };
}
