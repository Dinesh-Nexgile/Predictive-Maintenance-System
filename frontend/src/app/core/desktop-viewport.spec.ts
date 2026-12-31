import { describe, expect, it } from 'vitest';
import { browserZoom } from './desktop-viewport';

describe('Sign-in zoom', () => {
  it('separates browser zoom from Windows display scaling and the window border', () => {
    for (const display of [1, 1.25, 1.5, 1.75, 2]) {
      for (const zoom of [.25, .5, .55, .67, .8, .9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4, 5]) {
        for (const border of [0, 18]) {
          expect(browserZoom(Math.round((1440 - border) / zoom), 1440, display * zoom)).toBe(zoom);
        }
      }
    }
  });
  it('leaves normal desktop windows and ambiguous viewports alone', () => {
    expect(browserZoom(1422, 1440, 1.5)).toBe(1);
    expect(browserZoom(800, 1440, 1)).toBe(1);
    expect(browserZoom(0, 0, 0)).toBe(1);
    expect(browserZoom(1440, 1440, 2)).toBe(1);
  });
});
