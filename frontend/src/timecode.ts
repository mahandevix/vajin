export function preciseClock(seconds: number | null): string {
  if (seconds == null) return "—"
  const ticks = Math.round(seconds * 100)
  const pad = (n: number) => String(n).padStart(2, "0")
  return pad(Math.floor(ticks / 6000)) + ":" + pad(Math.floor(ticks / 100) % 60) + "." + pad(ticks % 100)
}

export function parseClock(text: string, duration: number): number | undefined {
  const clean = text
    .trim()
    .replace(/[۰-۹٠-٩]/g, (c) => String(c.charCodeAt(0) & 15))
    .replace("٫", ".")
  const match = /^(\d+):([0-5]?\d)(?:\.(\d{1,2}))?$/.exec(clean)
  if (!match) return
  const ticks = Number(match[1]) * 6000 + Number(match[2]) * 100 + Number((match[3] ?? "").padEnd(2, "0"))
  if (ticks <= Math.round(duration * 100)) return Math.min(ticks / 100, duration)
}
