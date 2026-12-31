import { Pipe } from '@angular/core';

const reference = /\b(?:[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}|[a-f\d]{32,128})\b/gi;

export function recordLabel(text: string): string {
  return text.replace(reference, 'Record reference');
}

@Pipe({ name: 'recordLabel' })
export class RecordLabelPipe {
  transform(text: string | null | undefined): string {
    return recordLabel(text ?? '');
  }
}
