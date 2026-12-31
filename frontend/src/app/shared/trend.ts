import {
  afterNextRender,
  Component,
  DestroyRef,
  effect,
  ElementRef,
  inject,
  input,
  viewChild,
} from '@angular/core';
import { DataTableComponent, QuantityPipe, BasisLabelComponent, labels } from './display';

@Component({
  selector: 'app-trend',
  imports: [DataTableComponent, QuantityPipe, BasisLabelComponent],
  template: ` <app-basis-label [basis]="basis()">{{ title() }} ({{ unit() }})</app-basis-label>
    <div #plot class="plot" aria-hidden="true"></div>
    <app-data-table [label]="title()">
      <table>
        <caption>
          {{
            title()
          }}
          ·
          {{
            unit()
          }}
        </caption>
        <thead>
          <tr>
            <th>Time</th>
            <th>Value</th>
          </tr>
        </thead>
        <tbody>
          @for (row of rows(); track $index) {
            <tr>
              <td>{{ row.time }}</td>
              <td>{{ row.value | quantity: unit() }}</td>
            </tr>
          }
        </tbody>
      </table>
    </app-data-table>`,
})
export class TrendComponent {
  readonly rows = input.required<{ time: string; value: number | null }[]>();
  readonly unit = input.required<string>();
  readonly title = input.required<string>();
  readonly basis = input.required<keyof typeof labels>();
  readonly target = viewChild.required<ElementRef<HTMLElement>>('plot');
  private chart?: import('echarts/core').ECharts;
  constructor() {
    const owner = inject(DestroyRef);
    afterNextRender(async () => {
      const [core, { LineChart }, { GridComponent }, { CanvasRenderer }] = await Promise.all([
        import('echarts/core'),
        import('echarts/charts'),
        import('echarts/components'),
        import('echarts/renderers'),
      ]);
      if (owner.destroyed) return;
      core.use([LineChart, GridComponent, CanvasRenderer]);
      this.chart = core.init(this.target().nativeElement);
      const resize = new ResizeObserver(() => this.chart?.resize());
      resize.observe(this.target().nativeElement);
      owner.onDestroy(() => {
        resize.disconnect();
        this.chart?.dispose();
      });
      this.draw();
    });
    effect(() => {
      this.rows();
      this.unit();
      this.draw();
    });
  }
  private draw() {
    this.chart?.setOption({
      animation: false,
      textStyle: { fontFamily: getComputedStyle(this.target().nativeElement).fontFamily },
      xAxis: { type: 'category', data: this.rows().map((r) => r.time) },
      yAxis: { type: 'value', name: this.unit() },
      series: [{ type: 'line', connectNulls: false, data: this.rows().map((r) => r.value) }],
    });
  }
}
