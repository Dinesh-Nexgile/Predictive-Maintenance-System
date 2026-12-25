import { inject, Injectable } from '@angular/core';
import { ApiClient } from '../core/api';
import { Types } from '../core/session';

export type Decision = Types['Decision'];
export type ModelVersion = Types['ModelVersion'];
export type ModelPage = Types['ModelPage'];

@Injectable({ providedIn: 'root' })
export class PmModelService {
  private readonly api = inject(ApiClient);
  versions(signal: AbortSignal, background = false, cursor?: string) {
    return this.api.get('/api/v1/pm/models', {
      query: { limit: '200', ...(cursor ? { cursor } : {}) },
      signal,
      background,
    });
  }
  detail(id: string, signal: AbortSignal, background = false) {
    return this.api.get('/api/v1/pm/models/{id}', { id, signal, background });
  }
  activate(version_ids: string[], reason: string, expected_digest: string, key: string) {
    return this.api.post(
      '/api/v1/pm/models/{id}/activate',
      { version_ids, reason, expected_digest },
      { id: version_ids[0], key },
    );
  }
  results(id: string, signal: AbortSignal, background = false, cursor?: string) {
    return this.api.get('/api/v1/pm/components/{cid}/model-results', {
      id,
      query: { limit: '10', ...(cursor ? { cursor } : {}) },
      background,
      signal,
    });
  }
}
