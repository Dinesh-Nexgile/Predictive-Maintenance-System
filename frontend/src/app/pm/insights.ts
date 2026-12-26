import { inject, signal } from "@angular/core";
import { ApiClient, ProblemHandler } from "../core/api";
import { WorkPage } from "./work";

// Keep a key through a lost response. Changing the payload starts a new command.
export class InsightPage<T> extends WorkPage<T> {
  readonly api = inject(ApiClient);
  readonly problems = inject(ProblemHandler);
  readonly busy = signal(false);
  readonly failure = signal("");
  private pending?: { payload: string; key: string };
  async submit(payload: unknown, action: (key: string) => Promise<void>) {
    if (!this.ready() || this.busy()) return;
    const body = JSON.stringify(payload);
    if (this.pending?.payload !== body)
      this.pending = { payload: body, key: crypto.randomUUID() };
    this.busy.set(true);
    this.failure.set("");
    this.notice.set("");
    try {
      await action(this.pending.key);
      this.pending = undefined;
      if (!this.owner.destroyed) await this.refresh();
    } catch (error) {
      const p = this.problems.parse(error);
      this.failure.set(
        [
          p.title,
          ...(p.errors ?? []).map((e) => e.field + " • " + e.message),
        ].join(" "),
      );
    } finally {
      this.busy.set(false);
    }
  }
}
