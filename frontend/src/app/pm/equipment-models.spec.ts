import { describe, expect, it } from 'vitest';
import { Box3, Mesh } from 'three';
import { equipmentModel } from './equipment-models';
import { assembly, sectionOf } from './equipment-geometry';

describe('Component illustrations', () => {
  it('builds a distinct assembly with a removable cover and a condition indicator for each catalogue profile', () => {
    const codes = ['L', 'M', 'A', 'N'].flatMap((prefix) => [1, 2, 3, 4, 5].map((n) => prefix + '0' + n));
    const models = codes.map((profile) => equipmentModel({ profile, domain: null, name: '' }));
    expect(new Set(models).size).toBe(20);
    expect(models).not.toContain('sensor');
    const silhouettes = new Set<string>();
    for (const model of models) {
      const { body, cover, indicator, travel } = assembly(model);
      const bounds = new Box3().setFromObject(body, true);
      expect(bounds.isEmpty(), model).toBe(false);
      expect(cover.children.length, model).toBeGreaterThan(0);
      expect(travel.length(), model).toBeGreaterThan(0);
      let lit = false;
      const selectable = new Set<string>();
      body.traverse((child) => {
        if (child instanceof Mesh) selectable.add(sectionOf(child).name);
        if (child instanceof Mesh && child.material === indicator) lit = true;
      });
      expect(lit, model).toBe(true);
      expect(selectable.size, model).toBeGreaterThanOrEqual(3);
      const dimensions = bounds.max.sub(bounds.min).toArray();
      expect(
        dimensions.every((n) => n > 0 && Number.isFinite(n)),
        model,
      ).toBe(true);
      silhouettes.add(dimensions.map((n) => n.toFixed(2)).join(','));
    }
    expect(silhouettes.size).toBe(20);
  });
  it('distinguishes parts on the same asset and uses names for unbound imports', () => {
    const land = { domain: 'land', name: 'Cooling pump', profile: null };
    expect(equipmentModel(land)).toBe('coolant-pump');
    expect(equipmentModel({ ...land, name: 'Radiator fan' })).toBe('radiator-fan');
    expect(equipmentModel({ ...land, profile: ' n01 ' })).toBe('circulation-pump');
    expect(equipmentModel({ ...land, name: 'Unclassified' })).toBe('sensor');
  });
});
