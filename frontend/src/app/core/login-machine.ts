import { Component, input, signal } from '@angular/core';

@Component({
  selector: 'app-glyph',
  template: `<svg
    aria-hidden="true"
    width="20"
    height="20"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
  >
    <path [attr.d]="path()" />
  </svg>`,
})
export class GlyphComponent {
  readonly path = input.required<string>();
}

// The illustration is self-contained. It never requests equipment records before login.
@Component({
  selector: 'app-turbine',
  imports: [GlyphComponent],
  template: `
    <div class="machine" [class.separated]="exploded()">
      <svg class="cutaway" viewBox="0 0 760 432" aria-hidden="true" overflow="visible">
        <defs>
          <linearGradient id="alloy" x1="0" y1="0" x2="0" y2="1">
            <stop stop-color="#92c1d9" />
            <stop offset=".03" stop-color="#2d576e" />
            <stop offset=".095" stop-color="#699bb1" />
            <stop offset=".19" stop-color="#d8f1ff" />
            <stop offset=".245" stop-color="#79a7bd" />
            <stop offset=".32" stop-color="#3b6983" />
            <stop offset=".54" stop-color="#203c55" />
            <stop offset=".67" stop-color="#0c2035" />
            <stop offset=".82" stop-color="#061426" />
            <stop offset=".95" stop-color="#2d586f" />
            <stop offset="1" stop-color="#75c4d9" />
          </linearGradient>
          <linearGradient id="chrome" x1="0" y1="0" x2=".35" y2="1">
            <stop stop-color="#3d7896" />
            <stop offset=".21" stop-color="#d6edf7" />
            <stop offset=".35" stop-color="#638da3" />
            <stop offset=".62" stop-color="#17394c" />
            <stop offset=".81" stop-color="#4b7188" />
            <stop offset="1" stop-color="#a6dce8" />
          </linearGradient>
          <linearGradient id="vane" x1="0" y1=".5" x2="1" y2=".35">
            <stop stop-color="#c5e8f3" />
            <stop offset=".13" stop-color="#6d9bb4" />
            <stop offset=".42" stop-color="#335574" />
            <stop offset=".83" stop-color="#122b46" />
            <stop offset="1" stop-color="#051426" />
          </linearGradient>
          <linearGradient id="collar" x1="0" y1="0" x2="0" y2="1">
            <stop stop-color="#357d96" />
            <stop offset=".16" stop-color="#92f6ff" />
            <stop offset=".34" stop-color="#168da4" />
            <stop offset=".67" stop-color="#075069" />
            <stop offset=".86" stop-color="#062438" />
            <stop offset="1" stop-color="#49dce3" />
          </linearGradient>
          <radialGradient id="cap" cx=".27" cy=".2" r=".84">
            <stop stop-color="#d7faff" />
            <stop offset=".27" stop-color="#74acc2" />
            <stop offset=".5" stop-color="#365975" />
            <stop offset=".9" stop-color="#0b253d" />
            <stop offset="1" stop-color="#38768a" />
          </radialGradient>
          <radialGradient id="haze">
            <stop stop-color="#20cace" stop-opacity=".34" />
            <stop offset="1" stop-color="#007fa6" stop-opacity="0" />
          </radialGradient>
          <radialGradient id="bore">
            <stop stop-color="#174d61" />
            <stop offset=".76" stop-color="#0e2337" />
            <stop offset="1" stop-color="#030e1c" />
          </radialGradient>
        </defs>
        <g transform="translate(380 210) rotate(-14)">
          <ellipse rx="422" ry="230" fill="url(#haze)" />
          <g fill="none" stroke="#64dee9" stroke-width=".9" opacity=".42">
            <path d="M-405 0H379M-345-4v8M345-4v8" stroke-dasharray="18 5 3 5" />
            <path d="M-253-144H40l260 65M-253 144H40l260-65" stroke-dasharray="5 7" opacity=".64" />
            <ellipse cx="275" rx="71" ry="102" stroke-dasharray="2 6" />
            <ellipse cx="275" rx="79" ry="113" stroke-dasharray="44 10 3 10" />
            <ellipse cx="75" rx="102" ry="148" stroke-dasharray="3 7" />
          </g>
          <g class="tail">
            <path d="M176 -60H287L318 -45V45L287 60H176Z" fill="url(#alloy)" stroke="#719eae" />
            @for (n of ridges; track n) {
              <path
                [attr.transform]="'translate(' + (249 + n * 5) + ' 0)'"
                d="M0-60a42 60 0 0 1 0 120"
                stroke="#071e37"
                fill="none"
                stroke-width="2.6"
              />
            }
            <path d="M142-91H235L269-76V76L235 91H142Z" fill="url(#alloy)" stroke="#85d1df" />
            <path d="M234-91a64 91 0 0 1 0 182" fill="none" stroke="#09192c" stroke-width="8" />
            <path d="M234-91a64 91 0 0 1 0 182" fill="none" stroke="#50ffec" stroke-width="2" />
            @for (n of ridges; track n) {
              <path
                [attr.transform]="'translate(' + (171 + n * 6) + ' 0)'"
                d="M0-91a64 91 0 0 1 0 182"
                stroke="#153347"
                fill="none"
                stroke-width="3"
              />
            }
            <path d="M178-96h15a67 96 0 0 1 0 192h-15" fill="url(#collar)" stroke="#6bf6fe" />
            <ellipse cx="174" rx="67" ry="96" fill="url(#chrome)" stroke="#a1e8f4" />
            <g transform="translate(174 0) scale(.7 1)">
              <circle r="87" fill="url(#bore)" stroke="#385771" stroke-width="3" />
              @for (n of vanes; track n) {
                <path
                  [attr.transform]="'rotate(' + n * 15 + ')'"
                  d="M-3-35Q15-66 1-86L18-84Q27-52 3-34Z"
                  fill="url(#vane)"
                  stroke="#56849b"
                  stroke-width=".6"
                />
              }
              <circle r="53" fill="none" stroke="#67eada" stroke-width="2" />
            </g>
          </g>

          <path d="M-190-28H213a20 28 0 0 1 0 56H-190Z" fill="url(#alloy)" stroke="#72afbf" />
          <g class="shaft-details" fill="none">
            @for (x of [-73, -56, -42, -23, 113, 127, 148, 162]; track x) {
              <path
                [attr.transform]="'translate(' + x + ' 0)'"
                d="M0-28a20 28 0 0 1 0 56"
                stroke="#0a2034"
                stroke-width="4"
              />
            }
          </g>

          <g class="core">
            @for (stage of stages; track stage) {
              <g
                [attr.transform]="
                  'translate(' + (99 - stage * 21) + ' 0) scale(' + (0.86 + stage * 0.034) + ')'
                "
              >
                <path d="M0-110H14a77 110 0 0 1 0 220H0Z" fill="url(#alloy)" stroke="#578496" />
                <ellipse rx="77" ry="110" fill="url(#chrome)" stroke="#bee1ef" />
                <g transform="scale(.7 1)">
                  <circle r="106" fill="url(#bore)" />
                  @for (n of vanes; track n) {
                    <path
                      [attr.transform]="'rotate(' + (n * 15 + stage * 3) + ')'"
                      d="M-7-52Q5-68-4-105L13-104Q28-70 6-51Z"
                      fill="url(#vane)"
                      stroke="#6d9bab"
                      stroke-width=".6"
                    />
                  }
                  <circle r="63" fill="url(#cap)" stroke="#86cbd6" stroke-width="3" />
                </g>
              </g>
            }
            <path d="M-17-77H1a54 77 0 0 1 0 154h-18" fill="url(#alloy)" stroke="#8fbaca" />
            <g transform="translate(-17 0) scale(.7 1)">
              <circle r="77" fill="url(#chrome)" />
              <circle r="72" fill="#071f35" />
              <circle r="68" fill="url(#cap)" stroke="#72fbf0" stroke-width="3" />
              <circle r="52" fill="#0b2435" stroke="#18415c" stroke-width="6" />
              <circle r="47" fill="url(#chrome)" />
              <circle r="38" fill="url(#bore)" />
              <circle r="60" fill="none" stroke="#0b1930" stroke-width="4" stroke-dasharray="4 13.1" />
            </g>
          </g>

          <g class="fan">
            <path d="M-101-131H-62a92 131 0 0 1 0 262h-39Z" fill="url(#alloy)" stroke="#6c9ebb" />
            @for (k of [-87, -79, -71]; track k) {
              <path
                [attr.transform]="'translate(' + k + ' 0)'"
                d="M0-131a92 131 0 0 1 0 262"
                fill="none"
                stroke="#0b2036"
                stroke-width="3"
              />
            }
            <path d="M-94-131a92 131 0 0 1 0 262" fill="none" stroke="#65fff8" stroke-width="3" />
            <ellipse cx="-102" rx="92" ry="131" fill="url(#chrome)" stroke="#b2d8ec" />
            <g transform="translate(-102 0) scale(.7 1)">
              <circle r="124" stroke="#52869c" stroke-width="3" fill="url(#bore)" />
              <g class="impeller">
                @for (n of vanes; track n) {
                  <g [attr.transform]="'rotate(' + n * 15 + ')'">
                    <path
                      d="M-4-34 C-3-64 23-74 17-120L45-112C42-78 8-52 4-33Z"
                      fill="url(#vane)"
                      stroke="#76a8c2"
                      stroke-width=".75"
                    />
                    <path
                      d="M-4-34C-3-64 23-74 17-120L45-112"
                      stroke="#c7eaf5"
                      stroke-width=".95"
                      fill="none"
                    />
                    <path d="M3-41Q40-95 37-114" stroke="#378ba1" fill="none" opacity=".7" />
                  </g>
                }
              </g>
              <circle r="42" fill="url(#chrome)" stroke="#7e9faa" />
              <circle r="38" fill="#0a2236" stroke="#22445b" />
              <circle r="34" fill="url(#cap)" stroke="#85fff2" stroke-width="1.9" />
            </g>
            <path
              d="M-103-29C-127-29-150-15-151 0S-127 29-103 29a20 29 0 0 0 0-58Z"
              fill="url(#alloy)"
              stroke="#6798a9"
            />
            <path d="M-122-26a18 26 0 0 1 0 52" fill="none" stroke="#95fff4" stroke-width="2" />
          </g>
          <g class="intake">
            <g transform="translate(-128 0) scale(.7 1)" fill="none">
              <circle r="160" stroke="#4da1bf" stroke-dasharray="2 7.9" stroke-width="4" />
              <circle
                r="169"
                stroke="#89e4f7"
                opacity=".6"
                stroke-dasharray="121 24 6 24"
                stroke-width="1.3"
              />
              <circle r="170" stroke="#67ffeb" stroke-dasharray="112 422" stroke-width="3.2" />
              <path
                d="M0-148H36A148 148 0 0 1 36 148H0A148 148 0 0 0 0-148"
                fill="url(#alloy)"
                stroke="#aecbd7"
              />
              <path d="M15-148a148 148 0 0 1 0 296" stroke="#09182f" stroke-width="10" />
              <path d="M15-148a148 148 0 0 1 0 296" stroke="#3fffe2" stroke-width="4" />
              <circle r="138" stroke="url(#chrome)" stroke-width="20" />
              <circle r="148" stroke="#abe3f0" stroke-width="1.4" />
              <circle r="129" stroke="#35687e" stroke-width="5" />
              <circle r="126" stroke="#6efffa" stroke-width="1.6" />
              <circle r="139" stroke="#092337" stroke-width="5" stroke-dasharray="4 23.3" />
            </g>
          </g>
        </g>
        <g class="callouts" stroke="#6beada" stroke-width="1.2" fill="none">
          <path d="M180 153 120 91H46 M409 145 452 59H570 M603 196 651 286H738" />
          @for (p of markers; track p.x) {
            <g [attr.transform]="'translate(' + p.x + ' ' + p.y + ')'">
              <circle r="14" fill="#28fbdb" fill-opacity=".12" stroke-opacity=".65" />
              <circle r="5" fill="#b1fff3" stroke="#fff" />
            </g>
          }
          <g
            fill="#b9e8ef"
            stroke="none"
            font-family="Inter Variable, Arial, sans-serif"
            font-weight="580"
            font-size="16"
          >
            <text x="46" y="80">Intake</text>
            <text x="453" y="49">Compressor</text>
            <text x="655" y="276">Turbine</text>
          </g>
        </g>
      </svg>
      <div class="views" role="group" aria-label="Turbine view">
        <button type="button" [attr.aria-pressed]="!exploded()" (click)="exploded.set(false)">
          <app-glyph path="m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10" /> Assembled
        </button>
        <button type="button" [attr.aria-pressed]="exploded()" (click)="exploded.set(true)">
          <app-glyph path="M12 2 2 7l10 5 10-5zM2 12l10 5 10-5M2 17l10 5 10-5" /> Exploded
        </button>
      </div>
    </div>
  `,
})
export class TurbineComponent {
  readonly exploded = signal(true);
  readonly markers = [
    { x: 180, y: 153 },
    { x: 409, y: 145 },
    { x: 603, y: 196 },
  ];
  readonly vanes = Array.from({ length: 24 }, (_, i) => i);
  readonly ridges = [0, 1, 2, 3, 4, 5, 6, 7];
  readonly stages = [0, 1, 2, 3, 4];
}
