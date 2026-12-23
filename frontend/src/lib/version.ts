/**
 * A page that stays open keeps running the code it was opened with, also after a deploy. The server says in its first
 * message which build of the page it serves. When that changes, this page is out of date and reloads itself: not under
 * anybody's hands, but the next time nobody is looking, and never while there is unsent text on it.
 */
const EVERY_MS = 10 * 60_000; // two servers with different builds, as during a deploy, must not send a page back and forth
const KEY = "cricpulse:reloaded";

export class Version {
  private first: string | undefined;
  private outdated = false;
  private looking = true;
  private reload: () => void;

  constructor(reload = () => location.reload()) {
    this.reload = reload;
  }

  /** The build that the server serves now. An older server does not say. */
  serves(build: string | undefined) {
    if (!build) return;
    this.first ??= build;
    this.outdated = build !== this.first;
    this.perhaps();
  }

  audience(looking: boolean) {
    this.looking = looking;
    this.perhaps();
  }

  private perhaps() {
    if (!this.outdated || this.looking) return;
    const typing = [...document.querySelectorAll<HTMLInputElement>("input, textarea")].some((x) => x.value.trim());
    if (typing || Date.now() - Number(sessionStorage.getItem(KEY) ?? 0) < EVERY_MS) return;
    sessionStorage.setItem(KEY, String(Date.now()));
    this.reload();
  }
}
