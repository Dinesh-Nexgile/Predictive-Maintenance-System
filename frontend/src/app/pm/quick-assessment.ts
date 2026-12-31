import { DecimalPipe } from '@angular/common';
import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ALL_EQUIPMENT_FIXTURE } from './equipment-domains';
import { FeedService } from './feed';

@Component({
  selector: 'app-quick-assessment',
  imports: [DecimalPipe, RouterLink],
  templateUrl: './quick-assessment.html',
  styleUrl: './quick-assessment.css',
})
export class QuickAssessmentComponent {
  readonly feed = inject(FeedService);
  readonly fixture = ALL_EQUIPMENT_FIXTURE;
  readonly result = computed(() => this.feed.view()?.quick_assessment);
  readonly elapsed = computed(() => {
    const result = this.result();
    if (!result) return null;
    const end = result.finished_at ? Date.parse(result.finished_at) : this.feed.now();
    return Math.max(0, (end - Date.parse(result.started_at)) / 1000);
  });
  readonly status = computed(() => {
    const result = this.result();
    switch (result?.status) {
      case 'complete': return 'Assessment complete';
      case 'limit_reached': return 'Sensor limit reached';
      case 'insufficient_evidence': return 'Demo window ended';
      case 'paused': return 'Assessment paused';
      case 'running': return result.alert_id ? 'Estimating remaining life' : 'Checking for changes';
      default: return 'Ready to start';
    }
  });

  source(method: string | null | undefined) {
    return method === 'model' ? 'Trained model' : method === 'observed' ? 'Observed sensor limit' : 'Sensor analysis';
  }
}
