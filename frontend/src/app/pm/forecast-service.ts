import { inject, Injectable } from '@angular/core';
import { ApiClient } from '../core/api';
import { Types } from '../core/session';

export interface EvidencePeriod {
  from: string;
  to: string;
}
export type Forecast = Types['ForecastView'];
export type Usage = Types['UsageView'];
export type Anomaly = Types['AnomalyView'];
export function around(at: string): EvidencePeriod {
  const instant = Date.parse(at);
  return { from: new Date(instant - 3600000).toISOString(), to: new Date(instant + 3600000).toISOString() };
}
@Injectable({ providedIn: 'root' })
export class PmForecastService {
  private readonly api = inject(ApiClient);
  versions(id: string, signal: AbortSignal, background = false, cursor?: string) {
    return this.api.get('/api/v1/pm/components/{cid}/forecasts', {
      id,
      signal,
      background,
      query: { limit: '10', ...(cursor ? { cursor } : {}) },
    });
  }
  anomaly(id: string, signal: AbortSignal, background = false) {
    return this.api.get('/api/v1/pm/anomalies/{id}', { id, signal, background });
  }
  addPlan(id: string, body: Types['UsagePlan'], key: string) {
    return this.api.post('/api/v1/pm/assets/{aid}/usage-plans', body, { id, key });
  }
}
