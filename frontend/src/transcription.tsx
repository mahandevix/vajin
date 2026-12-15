import { preciseClock, parseClock } from "./timecode"
import { useEffect, useRef, useState } from "react"
import { api } from "./api"
import { Button, Select } from "./ui"
import {
  CheckIcon,
  DownloadIcon,
  MusicIcon,
  AddIcon,
  EditorIcon,
  DownIcon,
  PlayIcon,
  HistoryIcon,
} from "./solar-icons"

type T = (fa: string, en: string) => string
type Props = { t: T }
type Card = {
  id: string
  name: string
  ready: boolean
  path: string
  managed: boolean
  recommended: boolean
  license: string
  size: number
}
type Task = {
  busy: boolean
  id: string
  key: string
  step?: number
  steps?: number
  component?: string
  phase: string
  project?: string
  error?: string
  progress?: number
  saved?: number
  total?: number
  file?: string
}
type State = {
  models: Card[]
  job: Task
  selected: string
  reason: string
  free: number
  ram: number
  cpu: string | null
}
type Word = { text: string; start: number | null; end: number | null; source: string; confidence?: number }
type Edit = {
  kind: string
  reference_index: number | null
  heard_index: number | null
  reference: string
  heard: string
}
type Item = {
  mode?: string
  version?: number
  repaired?: boolean
  v2?: boolean
  id: string
  name: string
  duration: number
  created: number
  language: string
  model: string
  reference: string
  text: string
  status: string
}
type ReviewItem = {
  index: number | null
  start: number
  end: number
  level: "error" | "check"
  reason: string
  text: string
  preferred?: number | null
}
type Project = Item & {
  repair_stats?: { checked: number; changed: number[] }
  alignment_stats?: { version?: number; sections: number; retried_sections: number; recovered_words: number }
  mode: string
  device: string
  threads: number
  beam: number
  waveform: number[]
  silences: number[][]
  words: Word[]
  asr: Word[]
  revision: string
  provider: string
  quality: {
    review?: ReviewItem[]
    adjusted_wer?: number | null
    wer: number | null
    edits: Edit[]
    reference_words: number
    extracted_words: number
    suspicious: number[]
    overlaps: number[]
    invalid: number[]
    tokens_match: boolean
    active_audio_coverage: number | null
    uncovered_activity: number[][]
  }
}
const base = "v1/transcription/"
const path = (id: string) => base + "projects/" + id
const media = (id: string) => "/api/" + path(id) + "/audio"
const clock = (s: number) => Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0")

function TimeField({
  value,
  duration,
  onEdit,
  t,
}: Props & {
  value: number | null
  duration: number
  onEdit: (v: number | null) => void
}) {
  const [typing, setTyping] = useState<string>()
  const [error, setError] = useState(false)
  const displayed = value == null ? "" : preciseClock(value)
  const commit = () => {
    if (typing == null) return
    const parsed = parseClock(typing, duration)
    setTyping(undefined)
    if (typing === displayed) return
    if (parsed == null) {
      setError(true)
      return
    }
    setError(false)
    if (preciseClock(parsed) !== displayed) onEdit(parsed)
  }
  return (
    <>
      <input
        dir="ltr"
        type="text"
        spellCheck={false}
        autoComplete="off"
        placeholder="mm:ss.cc"
        title={t("دقیقه، ثانیه و صدم ثانیه", "Minutes, seconds and hundredths")}
        value={typing ?? displayed}
        onFocus={(e) => {
          setError(false)
          e.target.select()
        }}
        onBlur={commit}
        onChange={(e) => setTyping(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur()
          if (e.key === "Escape") {
            setTyping(undefined)
            setError(false)
          }
          if ((e.key === "ArrowUp" || e.key === "ArrowDown") && value != null) {
            e.preventDefault()
            const current = typing == null ? value : parseClock(typing, duration)
            if (current == null) return
            setTyping(undefined)
            const next = Math.max(
              0,
              Math.min(duration, (Math.round(current * 100) + (e.key === "ArrowUp" ? 1 : -1)) / 100),
            )
            if (next !== value) onEdit(next)
          }
        }}
      />
      {error && (
        <small role="alert" className="error">
          {t("زمان تغییر نکرد. نمونهٔ معتبر", "Time unchanged. Example")} <bdi dir="ltr">00:00.01</bdi> ·{" "}
          {t("حداکثر", "Max")} <bdi dir="ltr">{preciseClock(duration)}</bdi>
        </small>
      )}
    </>
  )
}

function useTask() {
  const [state, set] = useState<State>()
  const [error, fail] = useState("")
  const [pending, wait] = useState(false)
  const refresh = async () => set(await api<State>(base + "status"))
  useEffect(() => {
    let live = true,
      timer = 0
    const poll = async () => {
      try {
        const data = await api<State>(base + "status")
        if (live) set(data)
      } catch (e) {
        if (live) fail(String(e))
      }
      if (live) timer = window.setTimeout(poll, 700)
    }
    void poll()
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [])
  const run = async (work: () => Promise<void>) => {
    fail("")
    wait(true)
    try {
      await work()
      await refresh()
    } catch (e) {
      fail(String(e))
    } finally {
      wait(false)
    }
  }
  return { state, run, error, busy: pending || !!state?.job.busy }
}

function Progress({ job, t }: { job: Task; t: T }) {
  if (!job.busy)
    return job.error ? (
      <p role="alert" className="error" dir="auto">
        {job.error}
      </p>
    ) : null
  const n = job.progress ?? (job.total && job.saved ? (100 * job.saved) / job.total : undefined)
  return (
    <div className="row">
      <bdi>
        {job.component
          ? job.step + "/" + job.steps + " · " + job.component
          : job.file ||
            (job.phase === "ctc"
              ? t("تنظیم زمان واژه‌ها", "Timing words")
              : job.phase === "whisper"
                ? t("تبدیل گفتار به متن", "Transcribing audio")
                : job.phase)}{" "}
        {n !== undefined ? Math.floor(n) + "%" : ""}
      </bdi>
      <progress max={100} value={n} />
      <Button variant="outline" onClick={() => void api(base + "cancel", "POST")}>
        {t("لغو", "Cancel")}
      </Button>
    </div>
  )
}

const mb = (n: number) => (n >= 1000 ? (n / 1000).toFixed(2) + " GB" : Math.round(n) + " MB")

function WhisperOptions({ state, t }: { state?: State; t: T }) {
  return (
    <>
      {["turbo", "large"].map((id) => {
        const m = state?.models.find((c) => c.id === id)
        return (
          <option key={id} value={id}>
            {m?.name ?? (id === "turbo" ? "Whisper Large V3 Turbo Q5_0" : "Whisper Large V3")}
            {m ? " · " + mb(m.size) : ""}
            {m?.recommended ? " · " + t("پیشنهادی", "Recommended") : ""}
            {m?.ready ? " · " + t("نصب‌شده", "Installed") : ""}
          </option>
        )
      })}
    </>
  )
}

export function TranscriptSetup({ t }: Props) {
  const { state, run, error, busy } = useTask()
  const heading = (
    <h2 id="transcription-models">
      {t("مدل‌های تبدیل صوت به متن و هم‌ترازی", "Transcription & Alignment Models")}
    </h2>
  )
  if (!state)
    return (
      <>
        {heading}
        {error ? <p role="alert">{error}</p> : <progress />}
      </>
    )
  const { models, selected, reason, ram, cpu, free, job } = state
  const model = models.find((c) => c.id === selected)!
  const components = ["runtime", selected, "ctc", "fa", "en"].map((k) => models.find((c) => c.id === k)!)
  const missing = components.filter((c) => !c.ready)
  const ready = !missing.length
  const runtime = missing.some((c) => !c.size)
  const weights = missing.reduce((total, c) => total + (c.size || 0), 0)
  const reserve = weights + (runtime ? 3000 : 512)
  const enough = free >= reserve * 1e6
  const hardware = [cpu, ram ? Math.round(ram / 1024 ** 3) + " GB RAM" : ""].filter(Boolean).join(" · ")
  const reasons: Record<string, string> = {
    lighter: t(
      "توربو برای این دستگاه پیشنهاد می‌شود. حافظهٔ کمتری مصرف می‌کند و برای پیاده‌سازی سریع نریشن مناسب است.",
      "Turbo is recommended for faster narration transcription with lower memory use.",
    ),
    capacity: t(
      "پردازنده و حافظهٔ این دستگاه برای اجرای مدل کامل Large V3 مناسب‌اند. برای سرعت بیشتر می‌توانی توربو را انتخاب کنی.",
      "Your CPU and memory suit the full Large V3 model. Choose Turbo for faster processing.",
    ),
    space: t("با فضای آزاد فعلی، توربو انتخاب مناسب‌تری است.", "Turbo fits the available disk space."),
    memory: t(
      "رم دستگاه برای اجرای مطمئن این مدل‌ها محدود است.",
      "System memory is limited for these models.",
    ),
    pressure: t(
      "حافظهٔ آزاد کم است. بعد از آزاد شدن حافظه پیشنهاد به‌روز می‌شود.",
      "Available memory is low. The recommendation will update when memory is available.",
    ),
    disk: t("فضای کافی برای دریافت مدل وجود ندارد.", "Insufficient space to download a model."),
  }
  const labels: Record<string, string> = {
    runtime: t("خواندن صوت و تشخیص گفتار", "Decode audio and recognize speech"),
    ctc: t("موتور هم‌ترازی واژه‌ها", "Word alignment runtime"),
    fa: t("هم‌ترازی فارسی", "Persian alignment"),
    en: t("هم‌ترازی انگلیسی", "English alignment"),
    [selected]: t("مدل انتخاب‌شده", "Selected speech recognition model"),
  }
  const manage = (route: string, method = "POST") =>
    void run(async () => {
      await api(base + route, method)
    })
  const task = job.key === "package" || models.some((c) => c.id === job.key) ? job : null
  const remove = (c: Card) => {
    if (confirm(t("این مورد حذف شود؟", "Remove this component?") + " " + c.name))
      manage("models/" + c.id + "?confirmed=true", "DELETE")
  }
  return (
    <>
      {heading}
      <section className="panel tx-package">
        <div className="panel-heading">
          <h2>{t("بستهٔ تبدیل صوت به متن و هم‌ترازی", "Transcription & Alignment Package")}</h2>
          <div className="model-status">
            <span className={"model-badge " + (ready ? "model-badge-ready" : "")}>
              {ready ? (
                <>
                  <CheckIcon size={15} />
                  {t("آماده", "Ready")}
                </>
              ) : (
                t("نیاز به تکمیل نصب", "Setup incomplete")
              )}
            </span>
          </div>
        </div>
        <p>
          {t(
            "تبدیل گفتار فارسی و انگلیسی به متن و تعیین زمان هر واژه با متن مرجع. بسته فقط اجزای نصب‌نشده و مدل انتخابی را دریافت می‌کند.",
            "Transcribe Persian and English speech and align words to a reference. Only missing components and your chosen Whisper model are downloaded.",
          )}
        </p>
        <label>
          {t("مدل تشخیص گفتار", "Speech recognition model")}
          <Select
            disabled={busy}
            value={selected}
            onChange={(e) => manage("selection/" + e.target.value, "PUT")}
          >
            <WhisperOptions state={state} t={t} />
          </Select>
        </label>
        <div className="tx-recommend">
          <div className="row spread">
            <strong>{t("پیشنهاد برای این دستگاه", "Device recommendation")}</strong>
            <bdi dir="ltr">{hardware}</bdi>
          </div>
          <p>{reasons[reason]}</p>
        </div>
        <dl className="metrics">
          <div>
            <dt>{t("دانلود باقی‌مانده", "Remaining download")}</dt>
            <dd dir="ltr">
              {runtime ? (weights ? mb(weights) + " + " : "") + t("موتور", "Runtime") : mb(weights)}
            </dd>
          </div>
          <div>
            <dt>{t("فضای پیشنهادی نصب", "Setup space")}</dt>
            <dd dir="ltr">{mb(ready ? 0 : reserve)}</dd>
          </div>
          <div>
            <dt>{t("فضای آزاد", "Available space")}</dt>
            <dd dir="ltr">{mb(free / 1e6)}</dd>
          </div>
        </dl>
        <div className="tx-status">
          {[
            [t("تبدیل صوت به متن", "Transcription"), components[0].ready && model.ready],
            [
              t("هم‌ترازی فارسی", "Persian alignment"),
              components[0].ready && model.ready && components[2].ready && components[3].ready,
            ],
            [
              t("هم‌ترازی انگلیسی", "English alignment"),
              ready || (components[0].ready && model.ready && components[2].ready && components[4].ready),
            ],
          ].map(([label, ok]) => (
            <div key={String(label)}>
              <span>{label}</span>
              <span className={"model-badge " + (ok ? "model-badge-ready" : "")}>
                {ok ? (
                  <>
                    <CheckIcon size={14} />
                    {t("آماده", "Ready")}
                  </>
                ) : (
                  t("نیاز به نصب", "Not installed")
                )}
              </span>
            </div>
          ))}
        </div>
        {!ready && !enough && (
          <p role="alert">{t("فضای پیشنهادی نصب در دسترس نیست.", "Not enough free space for setup.")}</p>
        )}
        {error && <p role="alert">{error}</p>}
        {task && <Progress job={task} t={t} />}
        {!ready && (
          <div className="row">
            <Button disabled={busy || !enough} onClick={() => manage("package/" + selected)}>
              <DownloadIcon size={16} />
              {task?.error ? t("تلاش دوباره", "Retry") : t("نصب بسته", "Install package")}
              {!runtime && " · " + mb(weights)}
            </Button>
            {!model.ready && missing.length > 1 && (
              <Button
                variant="outline"
                disabled={busy || free < (model.size + 512) * 1e6}
                onClick={() => manage("models/" + selected)}
              >
                {t("فقط دانلود مدل انتخابی", "Download selected model only")}
              </Button>
            )}
          </div>
        )}
        <details>
          <summary>
            {t("اجزای بسته و مجوزها", "Package components and licenses")} ·{" "}
            {components.length - missing.length}/{components.length}
          </summary>
          {components.map((c) => (
            <div className="tx-component" key={c.id}>
              <div>
                <strong>{labels[c.id]}</strong>
                <br />
                <a href={c.license} target="_blank" rel="noreferrer" dir="ltr">
                  {c.name} ·{" "}
                  {c.id === "ctc"
                    ? "BSD / Apache-2.0"
                    : c.id.length === 2
                      ? "Apache-2.0"
                      : c.id === "runtime"
                        ? "MIT / FFmpeg"
                        : "MIT"}
                </a>
              </div>
              <div className="row">
                {c.ready ? (
                  <span className="model-badge model-badge-ready">
                    {c.managed ? t("نصب‌شده", "Installed") : t("شناسایی شد", "Detected")}
                  </span>
                ) : (
                  <bdi>{c.size ? mb(c.size) : t("وابسته به سیستم", "Platform dependent")}</bdi>
                )}
                {c.managed && (
                  <Button variant="ghost" disabled={busy} onClick={() => remove(c)}>
                    {t("حذف", "Remove")}
                  </Button>
                )}
              </div>
            </div>
          ))}
        </details>
      </section>
    </>
  )
}

function Downloads({ item, t }: { item: Item; t: T }) {
  const [kind, setKind] = useState(item.status === "approved" ? "srt" : "json")
  const [profile, setProfile] = useState("json")
  const format = kind === "srt" ? kind : profile
  const board = item.mode !== "automatic" && !!item.reference
  const [error, fail] = useState("")
  const approved = item.status === "approved"
  const download = async () => {
    fail("")
    const response = await fetch("/api/" + path(item.id) + "/export/" + format)
    if (!response.ok) {
      fail((await response.json()).detail)
      return
    }
    const link = document.createElement("a")
    link.href = URL.createObjectURL(await response.blob())
    link.download =
      item.name.replace(/\.[^.]+$/, "") +
      (approved ? "" : ".draft") +
      (format === "whiteboard" ? ".whiteboard" : "") +
      (format === "srt" ? ".srt" : ".json")
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  }
  return (
    <div className="tx-download">
      {approved && (
        <>
          <label>
            {t("نوع فایل", "File type")}
            <Select
              value={kind}
              onChange={(e) => {
                fail("")
                setKind(e.target.value)
              }}
            >
              <option value="srt">{t("زیرنویس ویدیو (SRT)", "Video subtitles (SRT)")}</option>
              <option value="json">{t("متن و زمان واژه‌ها (JSON)", "Timed transcript (JSON)")}</option>
            </Select>
          </label>
          {kind === "json" && board && (
            <label>
              {t("برای استفاده در", "Use with")}
              <Select
                value={profile}
                onChange={(e) => {
                  fail("")
                  setProfile(e.target.value)
                }}
              >
                <option value="json">
                  {t("سایر برنامه‌ها (JSON استاندارد)", "Other apps (Standard JSON)")}
                </option>
                <option value="whiteboard">Modern Whiteboard Studio</option>
              </Select>
            </label>
          )}
        </>
      )}
      <Button variant="default" onClick={() => void download().catch((e) => fail(String(e)))}>
        <DownloadIcon size={16} />
        {approved ? t("دانلود فایل", "Download file") : t("دانلود JSON", "Download JSON")}
      </Button>
      {error && (
        <small role="alert" className="error">
          {error}
        </small>
      )}
    </div>
  )
}

export function TranscriptHistory({
  t,
  open,
  reset,
}: Props & { open: (id: string) => void; reset: () => void }) {
  const [items, set] = useState<Item[]>([])
  const [q, query] = useState("")
  const [old, sort] = useState(false)
  const { state, busy, error, run } = useTask()
  const refresh = async () => set(await api<Item[]>(base + "projects"))
  useEffect(() => {
    void run(refresh)
  }, [state?.job.phase])
  const remove = (id?: string) => {
    if (
      confirm(
        id
          ? t("این پروژه و صدایش حذف شود؟", "Delete this project and audio?")
          : t("همهٔ پروژه‌های تبدیل صوت به متن حذف شوند؟", "Delete all transcription projects?"),
      )
    )
      void run(async () => {
        await api(base + "projects?confirmed=true" + (id ? "&uid=" + id : ""), "DELETE")
        reset()
        await refresh()
      })
  }
  return (
    <div
      className="stack"
      id="history-panel-transcription"
      role="tabpanel"
      aria-labelledby="history-tab-transcription"
    >
      <div className="row">
        <input
          type="search"
          placeholder={t("جست‌وجو در پروژه‌ها", "Search projects")}
          value={q}
          onChange={(e) => query(e.target.value)}
        />
        <Button variant="outline" onClick={() => sort(!old)}>
          {old ? t("قدیمی‌ترین", "Oldest") : t("جدیدترین", "Newest")}
        </Button>
        <Button variant="outline" disabled={busy || !items.length} onClick={() => remove()}>
          {t("حذف همه", "Delete all")}
        </Button>
      </div>
      {error && <p role="alert">{error}</p>}
      {state?.job.key === "process" && <Progress job={state.job} t={t} />}
      {!items.length && (
        <p className="empty-state">{t("هنوز پروژه‌ای ذخیره نشده است.", "No saved projects.")}</p>
      )}
      {items
        .filter((x) => (x.name + " " + x.text + " " + x.reference).toLowerCase().includes(q.toLowerCase()))
        .sort((a, b) => (a.created - b.created) * (old ? 1 : -1))
        .map((x) => (
          <section className="panel" key={x.id}>
            <div className="panel-heading">
              <h2 dir="auto">{x.name}</h2>
              <span className="model-badge">
                {x.status === "draft" ? t("نیاز به بررسی", "Needs review") : t("تأییدشده", "Approved")}
              </span>
            </div>
            <small dir="ltr">
              {new Date(x.created * 1000).toLocaleString()} · {clock(x.duration)} · {x.language} · Whisper{" "}
              {x.model}{" "}
              {x.mode === "reference"
                ? t(" · با متن مرجع", " · Reference text")
                : x.mode === "manual"
                  ? t(" · دستی", " · Manual")
                  : ""}
            </small>
            <audio controls preload="none" src={media(x.id)} />
            <details>
              <summary>{t("مشاهدهٔ متن", "View transcript")}</summary>
              <p dir="auto">{x.text || x.reference}</p>
            </details>
            <div className="row">
              <Button onClick={() => open(x.id)}>{t("باز کردن", "Open")}</Button>
              <Button
                variant="outline"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    const p = await api<Project>(path(x.id))
                    if (
                      confirm(
                        t(
                          "نتیجهٔ ذخیره‌شده با پیش‌نویس جدید جایگزین شود؟",
                          "Replace the saved result with a new draft?",
                        ),
                      )
                    )
                      await api(path(x.id), "POST", settings(p))
                  })
                }
              >
                {t("پردازش دوباره", "Reprocess")}
              </Button>
              <Button variant="ghost" disabled={busy} onClick={() => remove(x.id)}>
                {t("حذف", "Delete")}
              </Button>
            </div>
            <Downloads item={x} t={t} />
          </section>
        ))}
    </div>
  )
}

const defaults = {
  mode: "automatic",
  language: "fa",
  device: "cpu",
  threads: 4,
  beam: 5,
  model: "turbo",
  reference: "",
}
function settings({ mode, language, device, threads, beam, model, reference }: Project) {
  return { mode: mode === "manual" ? "automatic" : mode, language, device, threads, beam, model, reference }
}

export function Transcription({
  t,
  id,
  select,
  setup,
}: Props & { id?: string; select: (id?: string) => void; setup: () => void }) {
  const [o, change] = useState(defaults)
  const [configure, showConfig] = useState(false)
  const [compare, setCompare] = useState(false)
  const [modified, setModified] = useState(false)
  const leave = () =>
    !modified ||
    confirm(t("تغییرات ذخیره نشده‌اند. بدون ذخیره خارج می‌شوید؟", "Leave without saving your changes?"))
  const [file, choose] = useState<File>()
  const [p, set] = useState<Project>()
  const { state, busy, error, run } = useTask()
  const task = state?.job
  const tracking = useRef("")
  const initialized = useRef(false)
  useEffect(() => {
    if (!id && !initialized.current && state?.selected) {
      initialized.current = true
      change((prev) => ({ ...prev, model: state.selected }))
    }
  }, [state?.selected, id])
  const load = async (key: string) => {
    const data = await api<Project>(path(key))
    set(data)
    if (window.location.hash.startsWith("#transcription="))
      window.history.replaceState(null, "", "#transcription=" + key)
    change(settings(data))
    setModified(false)
    showConfig(!data.words.length)
    setCompare(!!data.reference)
    choose(undefined)
  }
  useEffect(() => {
    if (id) void run(() => load(id))
  }, [id])
  useEffect(() => {
    if (task?.key !== "process") return
    if (task.busy) tracking.current = task.id
    else if (task.id === tracking.current && task.project) {
      tracking.current = ""
      if (task.project === id) void run(() => load(task.project!))
      else select(task.project)
    }
  }, [task?.phase, task?.id, task?.busy])
  const submit = (start?: number, end?: number) =>
    run(async () => {
      if (
        p &&
        !file &&
        !confirm(t("نتیجهٔ فعلی با پردازش جدید جایگزین شود؟", "Replace the current result with a new draft?"))
      )
        return
      const options =
        start != null && p
          ? { ...settings(p), start, end }
          : { ...o, reference: o.mode === "automatic" && !compare ? "" : o.reference, start, end }
      let result: Task
      if (file) {
        const data = new FormData()
        data.append("audio", file)
        data.append("options", JSON.stringify(options))
        result = await api(base + "projects", "POST", data)
      } else if (p) result = await api(path(p.id), "POST", options)
      else return
      tracking.current = result.id
      showConfig(false)
    })
  const needed = ["runtime", o.model, ...(o.mode === "reference" ? ["ctc", o.language] : [])]
  const missing = state?.models.filter((c) => needed.includes(c.id) && !c.ready) ?? []
  return (
    <div className="stack transcript">
      <div className="row">
        {p ? (
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => {
              if (!leave()) return
              change({ ...defaults, model: state?.selected || defaults.model })
              setCompare(false)
              setModified(false)
              set(undefined)
              select(undefined)
              choose(undefined)
              showConfig(false)
              if (window.location.hash.startsWith("#transcription="))
                window.history.replaceState(null, "", window.location.pathname)
            }}
          >
            <AddIcon size={17} />
            {t("فایل جدید", "New file")}
          </Button>
        ) : (
          <h2>{t("انتخاب صدا", "Choose audio")}</h2>
        )}
        {p && (
          <Button
            variant="ghost"
            disabled={busy || modified}
            aria-expanded={configure}
            onClick={() => {
              change(settings(p))
              showConfig(!configure)
            }}
          >
            {configure ? t("بستن تنظیمات", "Close settings") : t("پردازش دوباره", "Reprocess")}
          </Button>
        )}
      </div>
      {(!p || configure) && (
        <section className="panel">
          {!p && (
            <label className="tx-upload">
              <MusicIcon size={26} />
              <strong>
                <bdi>{file?.name || t("انتخاب فایل صوتی", "Choose audio file")}</bdi>
              </strong>
              <small>
                {file ? t("برای تغییر فایل کلیک کن", "Click to replace audio") : "MP3 · WAV · M4A · FLAC"}
              </small>
              <input
                type="file"
                accept="audio/*,.m4a,.flac,.wav,.mp3"
                disabled={busy}
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) choose(f)
                }}
              />
            </label>
          )}
          <div className="editor-modes">
            {["automatic", "reference"].map((m) => (
              <Button
                key={m}
                variant="ghost"
                aria-pressed={o.mode === m}
                onClick={() => change({ ...o, mode: m })}
              >
                {m === "automatic"
                  ? t("تبدیل خودکار", "Automatic transcription")
                  : t("هماهنگ‌سازی متن با صدا", "Sync an existing script")}
              </Button>
            ))}
          </div>
          <p>
            {o.mode === "automatic"
              ? t("واجین آنچه را می‌شنود می‌نویسد.", "Vajin writes down what it hears.")
              : t(
                  "متن خودت را وارد کن تا زمان هر واژه با صدا هماهنگ شود. برای وایت‌برد از این حالت استفاده کن.",
                  "Add your script to match each word to the audio. Use this mode for Whiteboard.",
                )}
          </p>
          {o.mode === "automatic" && (
            <label className="tx-check">
              <input type="checkbox" checked={compare} onChange={(e) => setCompare(e.target.checked)} />
              {t("مقایسه با متن خودم", "Compare with my script")}
            </label>
          )}
          {(o.mode === "reference" || compare) && (
            <>
              <div className="panel-heading">
                <strong>{t("متن اصلی", "Your script")}</strong>
                <label className="tx-import">
                  {t("انتخاب فایل متنی (TXT)", "Import text file (TXT)")}
                  <input
                    type="file"
                    accept=".txt,text/plain"
                    onChange={async (e) => {
                      const f = e.target.files?.[0]
                      if (f) {
                        const reference = await f.text()
                        change((prev) => ({ ...prev, reference }))
                      }
                    }}
                  />
                </label>
              </div>
              <textarea
                dir="auto"
                rows={4}
                value={o.reference}
                placeholder={
                  o.mode === "reference"
                    ? t("متن اصلی نریشن", "Original narration")
                    : t("متن اختیاری برای مقایسه", "Optional reference for comparison")
                }
                onChange={(e) => change({ ...o, reference: e.target.value })}
              />
            </>
          )}
          <div className="tx-grid">
            <label>
              {t("زبان گفتار", "Spoken language")}
              <Select value={o.language} onChange={(e) => change({ ...o, language: e.target.value })}>
                <option value="fa">فارسی</option>
                <option value="en">English</option>
              </Select>
            </label>
            <label>
              {t("مدل", "Model")}
              <Select
                value={o.model}
                onChange={(e) => {
                  const model = e.target.value
                  change({ ...o, model })
                  void run(async () => {
                    await api(base + "selection/" + model, "PUT")
                  })
                }}
              >
                <WhisperOptions state={state} t={t} />
              </Select>
            </label>
          </div>
          <details className="advanced">
            <summary className="advanced-summary">
              {t("تنظیمات پیشرفته", "Advanced settings")}
              <DownIcon className="advanced-chevron" size={18} />
            </summary>
            <div className="advanced-content">
              <div className="row">
                <label>
                  {t("پردازنده", "Device")}
                  <Select value={o.device} onChange={(e) => change({ ...o, device: e.target.value })}>
                    <option value="cpu">CPU</option>
                    <option value="auto">Auto · Metal / MPS / CPU</option>
                  </Select>
                </label>
                {(["threads", "beam"] as const).map((k) => (
                  <label key={k}>
                    {k === "beam" ? t("عرض پرتو", "Beam size") : t("رشته‌ها", "Threads")}
                    <input
                      type="number"
                      min={1}
                      max={k === "beam" ? 8 : 16}
                      value={o[k]}
                      onChange={(e) => change({ ...o, [k]: +e.target.value })}
                    />
                  </label>
                ))}
              </div>
            </div>
          </details>
          {missing.length > 0 && (
            <p className="note">
              {t("نیاز به نصب", "Install first")} · {missing.map((x) => x.name).join(" · ")}
            </p>
          )}
          <div className="row">
            <Button
              disabled={
                busy ||
                modified ||
                !!missing.length ||
                (!file && !p) ||
                (o.mode === "reference" && !o.reference.trim())
              }
              onClick={() => void submit()}
            >
              {o.mode === "reference"
                ? t("شروع هم‌ترازی", "Start alignment")
                : p
                  ? t("پردازش دوباره", "Reprocess")
                  : t("شروع پردازش", "Start processing")}
            </Button>
            {!!missing.length && (
              <Button variant="outline" onClick={setup}>
                {t("راه‌اندازی مدل‌ها", "Model setup")}
              </Button>
            )}
          </div>
          {p && p.reference.trim() && p.mode !== "manual" && (
            <details className="advanced">
              <summary className="advanced-summary">
                {t("زمان‌بندی دستی از ابتدا", "Start over manually")}
                <DownIcon className="advanced-chevron" size={18} />
              </summary>
              <div className="advanced-content">
                <Button
                  variant="outline"
                  disabled={busy || modified}
                  onClick={() => {
                    if (
                      confirm(
                        t(
                          "زمان‌های فعلی پاک شوند و زمان‌بندی دستی از متن مرجع شروع شود؟",
                          "Clear current timings and start manual alignment from the reference?",
                        ),
                      )
                    )
                      void run(async () =>
                        set(await api<Project>(path(p.id) + "/manual?revision=" + p.revision, "POST")),
                      )
                  }}
                >
                  {t("شروع زمان‌بندی دستی با متن ذخیره‌شده", "Start manual alignment from saved reference")}
                </Button>
              </div>
            </details>
          )}
        </section>
      )}
      {task?.key === "process" && <Progress job={task} t={t} />}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {p && !!p.words.length && (
        <Editor
          configure={configure}
          onModified={setModified}
          key={p.revision}
          p={p}
          t={t}
          busy={busy}
          repair={() =>
            void run(async () => {
              const result = await api<Task>(
                path(p.id) + "/repair?revision=" + encodeURIComponent(p.revision),
                "POST",
              )
              tracking.current = result.id
            })
          }
          range={submit}
          save={(words, approved) =>
            void run(async () =>
              set(await api<Project>(path(p.id), "PUT", { revision: p.revision, words, approved })),
            )
          }
        />
      )}
    </div>
  )
}

function Editor({
  p,
  t,
  save,
  range,
  repair,
  configure,
  onModified,
  busy,
}: Props & {
  p: Project
  save: (words: Word[], approved: boolean) => void
  configure: boolean
  onModified: (v: boolean) => void
  repair: () => void
  range: (a: number, b: number) => void
  busy: boolean
}) {
  const audio = useRef<HTMLAudioElement>(null)
  const limit = useRef<number | null>(null)
  const [time, tick] = useState(0)
  useEffect(() => {
    let frame = 0
    const node = audio.current
    const track = () => {
      if (node && !node.paused) {
        if (limit.current !== null && node.currentTime >= limit.current) {
          node.pause()
          return
        }
        tick(Math.round(node.currentTime * 100) / 100)
        frame = requestAnimationFrame(track)
      }
    }
    const stop = () => cancelAnimationFrame(frame)
    node?.addEventListener("play", track)
    node?.addEventListener("pause", stop)
    return () => {
      stop()
      node?.removeEventListener("play", track)
      node?.removeEventListener("pause", stop)
    }
  }, [])
  const [copyState, copyStatus] = useState("")
  const copyText = async () => {
    try {
      await navigator.clipboard.writeText(
        p.mode !== "automatic" && p.reference && p.quality.tokens_match
          ? p.reference
          : words.map((w) => w.text).join(" "),
      )
      copyStatus(t("کپی شد", "Copied"))
    } catch {
      copyStatus(t("کپی نشد", "Copy failed"))
    }
    window.setTimeout(() => copyStatus(""), 2200)
  }
  const [tab, setTab] = useState("review")
  const [editing, setEditing] = useState(false)
  const [times, showTimes] = useState(false)
  const [index, pick] = useState(0)
  const [query, search] = useState("")
  const [stack, write] = useState([p.words])
  const [pos, move] = useState(0)
  const [start, markIn] = useState(0),
    [end, markOut] = useState(p.duration)
  const words = stack[pos],
    word = words[index],
    q = p.quality
  const dirty = words !== p.words
  useEffect(() => onModified(dirty), [dirty, onModified])
  const active = words.findIndex((w) => w.start !== null && w.end !== null && w.start <= time && time < w.end)
  const seek = (s: number) => {
    limit.current = null
    setPreview(null)
    if (audio.current) {
      audio.current.currentTime = s
      tick(s)
    }
  }
  const jump = (i: number) => {
    setEditing(true)
    requestAnimationFrame(() => document.querySelector(".tx-edit")?.scrollIntoView({ block: "nearest" }))
    pick(i)
    const s = words[i]?.start
    audio.current?.pause()
    if (s != null) seek(s)
    else {
      const context = p.quality.review?.find((e) => e.index === i)
      if (context) seek(context.start)
    }
  }
  const edit = (change: Partial<Word>) => {
    const next = words.slice()
    next[index] = { ...word, ...change }
    const history = stack
      .slice(0, pos + 1)
      .concat([next])
      .slice(-100)
    write(history)
    move(history.length - 1)
  }
  useEffect(() => {
    if (active >= 0 && audio.current && !audio.current.paused) {
      const el = document.getElementById("tx-" + active)
      const list = el?.parentElement
      if (
        el &&
        list &&
        (el.offsetTop < list.scrollTop || el.offsetTop + el.offsetHeight > list.scrollTop + list.clientHeight)
      )
        list.scrollTop = el.offsetTop
    }
  }, [active])
  const [filter, setFilter] = useState("all")
  const [preview, setPreview] = useState<number | null>(null)
  const [playError, setPlayError] = useState(false)
  const review = q.review ?? []
  const red = review.filter((e) => e.level === "error")
  const marked = new Set(red.map((e) => e.index))
  const labels: Record<string, string> = {
    omission: t("حذف احتمالی", "Possible omission"),
    extra: t("گفتار اضافهٔ احتمالی", "Possible extra speech"),
    silence: t("تطبیق در سکوت", "Matched silence"),
    repeat: t("تکرار احتمالی", "Possible repeated take"),
    weak: t("شواهد صوتی ضعیف", "Weak acoustic evidence"),
    difference: t("اختلاف با متن", "Text mismatch"),
    duration: t("مدت غیرعادی", "Unusual duration"),
    gap: t("صوت بدون واژه", "Unmapped activity"),
    overlap: t("هم‌پوشانی", "Overlap"),
    unsupported: t("نویسهٔ پشتیبانی‌نشده", "Unsupported character"),
    invalid: t("زمان نامعتبر یا نامشخص", "Invalid or missing interval"),
    no_path: t("تطبیق پیدا نشد", "No alignment"),
    pause: t("مکث در واژه", "Pause within word"),
  }
  const listen = (e: ReviewItem, n: number, focus = false) => {
    const node = audio.current
    if (!node) return
    if (preview === n && !node.paused) {
      node.pause()
      return
    }
    if (focus && e.index != null) {
      pick(e.index)
      search("")
      requestAnimationFrame(() =>
        document.getElementById("tx-" + e.index)?.scrollIntoView({ block: "nearest" }),
      )
    }
    const inside = words.filter((w) => w.start != null && w.end != null && w.start < e.end && w.end > e.start)
    markIn(Math.min(e.start, inside[0]?.start ?? e.start))
    markOut(Math.max(e.end, inside.at(-1)?.end ?? e.end))
    seek(e.start)
    limit.current = e.end
    setPreview(n)
    setPlayError(false)
    void node.play().catch(() => {
      limit.current = null
      setPreview(null)
      setPlayError(true)
    })
  }
  const position = () => Math.min(p.duration, Math.round((audio.current?.currentTime ?? time) * 100) / 100)
  const nudge = (delta: number) => {
    audio.current?.pause()
    seek(Math.max(0, Math.min(p.duration, Math.round((position() + delta) * 100) / 100)))
  }
  const blocked = Array.from(new Set([...q.invalid, ...q.overlaps])).sort((a, b) => a - b)
  const matches = p.mode === "automatic" || q.tokens_match
  const canRepair = p.mode === "reference" && p.status === "draft" && q.tokens_match && !!q.suspicious.length
  const visible = review
    .map((item, n) => ({ item, n }))
    .filter(({ item }) => filter === "all" || item.level === filter)
  const openWord = (i: number) => {
    search("")
    jump(i)
    requestAnimationFrame(() => {
      const el = document.getElementById("tx-" + i)
      if (el?.parentElement) el.parentElement.scrollTop = el.offsetTop - el.parentElement.clientHeight / 2
    })
  }
  const issues = new Set([...q.suspicious, ...q.overlaps, ...q.invalid])
  return (
    <>
      {configure && p.mode !== "manual" && (
        <section className="panel">
          <details className="advanced">
            <summary className="advanced-summary">
              {t("پردازش دوبارهٔ بخشی از صدا", "Reprocess part of the recording")}
              <DownIcon className="advanced-chevron" size={18} />
            </summary>
            <div className="advanced-content">
              <div className="row">
                <label>
                  {t("از", "From")}
                  <TimeField
                    t={t}
                    value={start}
                    duration={p.duration}
                    onEdit={(v) => {
                      if (v != null) markIn(v)
                    }}
                  />
                </label>
                <label>
                  {t("تا", "To")}
                  <TimeField
                    t={t}
                    value={end}
                    duration={p.duration}
                    onEdit={(v) => {
                      if (v != null) markOut(v)
                    }}
                  />
                </label>
                <Button
                  variant="outline"
                  disabled={p.mode === "manual" || dirty || busy || end <= start || !words.length}
                  onClick={() => range(start, end)}
                >
                  {t("پردازش محدوده", "Reprocess range")}
                </Button>
              </div>
            </div>
          </details>
        </section>
      )}
      <section className="panel">
        <div className="panel-heading">
          <h2>
            <span className="panel-icon">
              <MusicIcon size={18} />
            </span>
            <bdi>{p.name}</bdi>
          </h2>
          <Button variant="outline" onClick={copyText} aria-live="polite">
            {copyState || t("کپی متن", "Copy text")}
          </Button>
        </div>
        <audio
          controls
          ref={audio}
          onPause={(event) => {
            tick(event.currentTarget.currentTime)
            limit.current = null
            setPreview(null)
          }}
          src={media(p.id)}
          onTimeUpdate={(e) => tick(e.currentTarget.currentTime)}
        />
        <div className="panel-heading tx-text-header">
          <h2>
            <span className="panel-icon">
              <EditorIcon size={18} />
            </span>
            {t("متن", "Transcript")}
          </h2>
          <div className="tx-tools">
            <input
              type="search"
              value={query}
              aria-label={t("جست‌وجو در متن", "Search transcript")}
              placeholder={t("جست‌وجو در متن", "Search transcript")}
              onChange={(e) => search(e.target.value)}
            />
            <label className="tx-check">
              <input type="checkbox" checked={times} onChange={(e) => showTimes(e.target.checked)} />
              {t("نمایش زمان‌ها", "Show timings")}
            </label>
          </div>
        </div>
        <small>
          {p.mode === "automatic"
            ? t("برای ویرایش متن یا زمان، روی واژه کلیک کن.", "Select a word to edit its text or timing.")
            : t(
                "برای تنظیم زمان، روی واژه کلیک کن. متن اصلی حفظ می‌شود.",
                "Select a word to adjust its timing. Your script stays intact.",
              )}
        </small>
        <div
          className="tx-words tx-reading tx-inset"
          data-times={times}
          dir={p.language === "fa" ? "rtl" : "ltr"}
        >
          {words.map(
            (w, i) =>
              w.text.toLowerCase().includes(query.toLowerCase()) && (
                <button
                  key={i}
                  id={"tx-" + i}
                  onClick={() => jump(i)}
                  aria-pressed={editing && i === index}
                  aria-current={active === i}
                  data-level={
                    marked.has(i) || w.start == null || w.end == null
                      ? "error"
                      : issues.has(i)
                        ? "check"
                        : w.source === "ctc"
                          ? "supported"
                          : "neutral"
                  }
                  title={
                    marked.has(i)
                      ? t("خطا", "Error")
                      : issues.has(i)
                        ? t("نیاز به بررسی", "Review")
                        : w.source === "ctc"
                          ? t("دارای شواهد صوتی", "Acoustic support")
                          : t("ویرایش", "Edit")
                  }
                >
                  {w.text}
                  {times && (
                    <small dir="ltr">
                      {preciseClock(w.start)} – {preciseClock(w.end)}
                    </small>
                  )}
                </button>
              ),
          )}
        </div>

        {query && !words.some((w) => w.text.toLowerCase().includes(query.toLowerCase())) && (
          <p>{t("واژه‌ای پیدا نشد.", "No matches.")}</p>
        )}
        {editing && word && (
          <div className="tx-edit">
            <div className="panel-heading">
              <strong>
                {p.mode === "automatic"
                  ? t("ویرایش واژه", "Edit word")
                  : t("تنظیم زمان واژه", "Adjust timing")}
              </strong>
              <Button variant="ghost" onClick={() => setEditing(false)}>
                {t("بستن", "Close")}
              </Button>
            </div>
            <div className="tx-wave" dir="ltr">
              <svg viewBox="0 0 1600 100" preserveAspectRatio="none" aria-hidden="true">
                <path
                  stroke="currentColor"
                  strokeWidth="0.8"
                  d={p.waveform
                    .map((v, i) => "M" + (i * 1600) / p.waveform.length + " " + (50 - 49 * v) + "v" + 98 * v)
                    .join("")}
                />
                {word.start != null && word.end != null && (
                  <rect
                    x={(1600 * word.start) / p.duration}
                    y={0}
                    width={Math.max(0, (1600 * (word.end - word.start)) / p.duration)}
                    height={100}
                    fill="currentColor"
                    opacity=".3"
                  />
                )}
                <line
                  x1={(1600 * time) / p.duration}
                  x2={(1600 * time) / p.duration}
                  y1={0}
                  y2={100}
                  stroke="var(--danger)"
                  strokeWidth={4}
                />
              </svg>
              <input
                aria-label={t("موقعیت پخش", "Playhead")}
                type="range"
                min={0}
                max={p.duration}
                step={0.01}
                value={time}
                onChange={(e) => {
                  audio.current?.pause()
                  seek(+e.target.value)
                }}
              />
            </div>
            <div className="panel-heading tx-position">
              <strong>
                {t("موقعیت پخش", "Playhead")} <bdi dir="ltr">{preciseClock(time)}</bdi>
              </strong>
              <div className="row" dir="ltr">
                <Button
                  variant="outline"
                  aria-label={t("یک صدم ثانیه عقب", "Back one hundredth of a second")}
                  onClick={() => nudge(-0.01)}
                >
                  −0.01
                </Button>
                <Button
                  variant="outline"
                  aria-label={t("یک صدم ثانیه جلو", "Forward one hundredth of a second")}
                  onClick={() => nudge(0.01)}
                >
                  +0.01
                </Button>
              </div>
            </div>
            <small>
              {t(
                "زمان را به شکل دقیقه، ثانیه و صدم ثانیه وارد کن یا با نشانگر ثبت کن.",
                "Enter minutes, seconds and hundredths or use the playhead.",
              )}{" "}
              <bdi dir="ltr">03:12.54</bdi>
            </small>
            {(word.start == null || word.end == null) && (
              <small>
                {t(
                  "زمان دقیق این واژه پیدا نشد. زمان پخش برای شنیدن جمله است.",
                  "The exact word timing is unknown. The playback position is for context.",
                )}
              </small>
            )}
            <div className="tx-grid fields">
              <label>
                {t("واژه", "Word")} · {index + 1}
                <input
                  dir="auto"
                  readOnly={p.mode !== "automatic"}
                  value={word.text}
                  onChange={(e) => edit({ text: e.target.value })}
                />
              </label>
              {(["start", "end"] as const).map((k) => (
                <label key={k}>
                  {k === "start" ? t("شروع", "Start") : t("پایان", "End")}
                  <TimeField
                    key={index}
                    value={word[k]}
                    t={t}
                    duration={p.duration}
                    onEdit={(v) => edit({ [k]: v })}
                  />
                </label>
              ))}
            </div>
            <div className="row">
              <Button variant="outline" onClick={() => edit({ start: position() })}>
                {t("ثبت شروع", "Set start")}
              </Button>
              <Button variant="outline" onClick={() => edit({ end: position() })}>
                {t("ثبت پایان", "Set end")}
              </Button>
              <Button variant="ghost" disabled={!pos} onClick={() => move(pos - 1)}>
                {t("واگرد", "Undo")}
              </Button>
              <Button variant="ghost" disabled={pos === stack.length - 1} onClick={() => move(pos + 1)}>
                {t("انجام دوباره", "Redo")}
              </Button>
            </div>
          </div>
        )}
        {dirty && (
          <div className="panel-heading">
            <p>{t("تغییرات هنوز ذخیره نشده‌اند.", "You have unsaved changes.")}</p>
            <Button disabled={busy} onClick={() => save(words, false)}>
              {t("ذخیرهٔ تغییرات", "Save changes")}
            </Button>
          </div>
        )}
      </section>
      <section className="panel">
        <div className="panel-heading">
          <h2>
            <span className="panel-icon">
              <DownloadIcon size={18} />
            </span>
            {t("دریافت فایل", "Download")}
          </h2>
          <span className="model-badge">
            {!dirty && p.status === "approved"
              ? t("آمادهٔ دانلود", "Ready")
              : t("نیاز به بررسی", "Needs review")}
          </span>
        </div>
        {dirty ? (
          <p>{t("برای دریافت فایل، تغییرات را ذخیره کن.", "Save your edits before downloading.")}</p>
        ) : (
          <>
            {p.status !== "approved" && (
              <div className={blocked.length ? "tx-inset tx-corrections" : undefined}>
                <p>
                  {blocked.length
                    ? t(
                        `زمان ${blocked.length.toLocaleString("fa-IR")} واژه نیاز به اصلاح دارد. برای شنیدن و تنظیم زمان هر واژه، روی آن بزن.`,
                        `Timing needs a correction for ${blocked.length} ${blocked.length === 1 ? "word" : "words"}. Select a word to listen and adjust it.`,
                      )
                    : !matches
                      ? t(
                          "واژه‌ها با متن اصلی یکسان نیستند. متن را بررسی و دوباره پردازش کن.",
                          "The words differ from your script. Check it and reprocess.",
                        )
                      : t(
                          "متن و زمان واژه‌ها را با صدا بررسی کن. پس از تأیید می‌توانی زیرنویس یا فایل زمان‌بندی را دانلود کنی.",
                          "Check the text and timings against the audio. Approval unlocks subtitles and timed transcripts.",
                        )}
                </p>
                {blocked.length > 0 && (
                  <div className="row tx-fixes">
                    {blocked.map((i) => {
                      const issue = review.find((e) => e.index === i)
                      return (
                        <Button
                          key={i}
                          variant="outline"
                          aria-pressed={editing && index === i}
                          onClick={() => {
                            search("")
                            setEditing(true)
                            jump(i)
                            if (issue) listen(issue, review.indexOf(issue), true)
                            requestAnimationFrame(() =>
                              document.querySelector(".tx-edit")?.scrollIntoView({ block: "nearest" }),
                            )
                          }}
                        >
                          <bdi>{words[i]?.text}</bdi>
                          <bdi dir="ltr">{issue ? "▶ " + preciseClock(issue.start) : "#" + (i + 1)}</bdi>
                        </Button>
                      )
                    })}
                  </div>
                )}
              </div>
            )}
            {p.status !== "approved" && (
              <small>
                {blocked.length
                  ? t(
                      "فایل JSON فعلی کامل نیست. بعد از اصلاح و تأیید زمان‌ها، خروجی نهایی در دسترس است.",
                      "This JSON is incomplete. Correct and approve the timings for final export.",
                    )
                  : t(
                      "تا پیش از تأیید، فایل JSON به‌صورت پیش‌نویس ذخیره می‌شود.",
                      "Until approval, JSON downloads are saved as drafts.",
                    )}
              </small>
            )}
            <div className="row">
              {p.status !== "approved" && !blocked.length && matches && (
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() => {
                    if (
                      confirm(
                        t(
                          "متن و زمان واژه‌ها را با صدا بررسی کرده‌ای؟",
                          "Have you checked the transcript and timings against the audio?",
                        ),
                      )
                    )
                      save(words, true)
                  }}
                >
                  {t("تأیید و انتخاب نوع فایل", "Approve and choose file type")}
                </Button>
              )}
              <Downloads key={p.revision} item={p} t={t} />
            </div>
            {p.mode === "automatic" && (
              <small>
                {t(
                  "برای خروجی وایت‌برد، فایل را با متن اصلی هماهنگ کن.",
                  "For Whiteboard, reprocess with your original script.",
                )}
              </small>
            )}
          </>
        )}
      </section>
      {(review.length > 0 || !!p.reference) && (
        <details
          className="panel tx-more"
          onToggle={(e) => {
            if (!e.currentTarget.open && preview !== null) audio.current?.pause()
          }}
        >
          <summary>
            <span className="tx-review-title">
              <span className="panel-icon">
                <HistoryIcon size={18} />
              </span>
              {t("بازبینی صدا و متن", "Review audio and text")}
            </span>
            <DownIcon className="advanced-chevron" size={18} />
          </summary>
          <div className="tx-review">
            {!!p.reference && (
              <div className="editor-modes" role="group" aria-label={t("نوع بازبینی", "Review mode")}>
                {[
                  ["review", t("شنیدن بخش‌ها", "Listen")],
                  ["compare", t("مقایسهٔ متن‌ها", "Compare text")],
                  ...(canRepair || p.repair_stats ? [["repair", t("اصلاح خودکار", "Auto repair")]] : []),
                ].map(([id, title]) => (
                  <Button
                    key={id}
                    variant="ghost"
                    aria-pressed={tab === id}
                    onClick={() => {
                      if (preview !== null) audio.current?.pause()
                      setTab(id)
                    }}
                  >
                    {title}
                  </Button>
                ))}
              </div>
            )}
            {tab === "review" && (
              <>
                <div className="panel-heading">
                  <p>{t("روی واژه بزن تا آن را در جمله بشنوی.", "Select a word to hear it in context.")}</p>
                  <Select
                    aria-label={t("فیلتر موارد", "Filter items")}
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                  >
                    <option value="all">
                      {t("همه", "All")} ({review.length})
                    </option>
                    <option value="error">
                      {t("اولویت بالا", "High priority")} ({red.length})
                    </option>
                    <option value="check">
                      {t("سایر موارد", "Other items")} ({review.length - red.length})
                    </option>
                  </Select>
                </div>
                <div className="tx-queue">
                  {visible.map(({ item: e, n }) => (
                    <div key={n} className="tx-listen-row">
                      <button className="tx-hear" aria-pressed={preview === n} onClick={() => listen(e, n)}>
                        <span className="tx-play">{preview === n ? "Ⅱ" : <PlayIcon size={15} />}</span>
                        <span>
                          <strong>
                            <bdi>{e.text}</bdi>
                          </strong>
                          <small data-level={e.level}>
                            {labels[e.reason] ?? e.reason}
                            {e.preferred != null && (
                              <>
                                {" "}
                                · {t("برداشت پیشنهادی", "Suggested take")} <bdi dir="ltr">{e.preferred}</bdi>
                              </>
                            )}
                          </small>
                        </span>
                        <bdi dir="ltr">
                          {preciseClock(e.start)} – {preciseClock(e.end)}
                        </bdi>
                      </button>
                      {e.index != null && (
                        <Button variant="ghost" onClick={() => openWord(e.index!)}>
                          {t("ویرایش", "Edit")}
                        </Button>
                      )}
                    </div>
                  ))}
                  {!visible.length && <p>{t("موردی برای بررسی وجود ندارد.", "Nothing to review.")}</p>}
                </div>
              </>
            )}
            {tab === "compare" && (
              <>
                <p>
                  {t(
                    "تفاوت‌های متن اصلی و گفتار تشخیص‌داده‌شده را بررسی کن. بعضی تفاوت‌ها فقط املایی‌اند.",
                    "Compare your script with the recognized speech. Some differences are spelling only.",
                  )}
                </p>
                {q.edits.length ? (
                  <div className="tx-queue">
                    <table className="tx-comparison">
                      <thead>
                        <tr>
                          <th>{t("متن اصلی", "Script")}</th>
                          <th>{t("گفتار تشخیص‌داده‌شده", "Recognized speech")}</th>
                          <th>{t("تفاوت", "Difference")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {q.edits.map((e, i) => {
                          const target = p.mode === "automatic" ? e.heard_index : e.reference_index
                          const heard = e.heard_index == null ? null : p.asr[e.heard_index]
                          const kind =
                            e.kind === "deletion"
                              ? t("حذف احتمالی", "Possible omission")
                              : e.kind === "insertion"
                                ? t("گفتار اضافه", "Extra speech")
                                : t("جایگزینی", "Substitution")
                          return (
                            <tr key={i}>
                              <td>
                                {target != null && e.reference ? (
                                  <button onClick={() => openWord(target)}>
                                    <bdi>{e.reference}</bdi>
                                  </button>
                                ) : (
                                  e.reference || "—"
                                )}
                              </td>
                              <td>
                                {heard?.start != null && heard.end != null ? (
                                  <button
                                    aria-pressed={preview === review.length + i}
                                    onClick={() =>
                                      listen(
                                        {
                                          index: null,
                                          start: Math.max(0, heard.start! - 0.45),
                                          end: Math.min(p.duration, heard.end! + 0.45),
                                          text: e.heard,
                                          reason: "difference",
                                          level: "check",
                                        },
                                        review.length + i,
                                      )
                                    }
                                  >
                                    {preview === review.length + i ? "Ⅱ" : <PlayIcon size={14} />}{" "}
                                    <bdi>{e.heard}</bdi>
                                  </button>
                                ) : (
                                  e.heard || "—"
                                )}
                              </td>
                              <td>{kind}</td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p>{t("تفاوتی پیدا نشد.", "No differences found.")}</p>
                )}
                <details className="tx-full-text">
                  <summary>{t("مشاهدهٔ متن کامل تشخیص‌داده‌شده", "View full recognized transcript")}</summary>
                  <p dir="auto" className="tx-recognized">
                    {p.asr.map((w) => w.text).join(" ")}
                  </p>
                </details>
              </>
            )}
            {tab === "repair" && (
              <>
                {canRepair && (
                  <div className="tx-repair-action">
                    <p>
                      {t(
                        "واجین زمان واژه‌های مشکوک را دوباره بررسی می‌کند و نتیجه را در یک نسخهٔ جدا ذخیره می‌کند.",
                        "Vajin checks uncertain timings again and saves the result in a separate copy.",
                      )}
                    </p>
                    <Button variant="outline" disabled={busy || dirty} onClick={repair}>
                      {t("شروع اصلاح", "Start repair")}
                    </Button>
                  </div>
                )}
                {dirty && <p>{t("اول تغییرات را ذخیره کن.", "Save your edits first.")}</p>}
                {p.repair_stats && (
                  <>
                    <strong>{t("نتیجهٔ آخرین اصلاح", "Last repair")}</strong>
                    <p>
                      {t("واژه‌های بررسی‌شده", "Words checked")} {p.repair_stats.checked} ·{" "}
                      {t("واژه‌های اصلاح‌شده", "Words changed")} {p.repair_stats.changed.length}
                    </p>
                    <div className="tx-queue">
                      {p.repair_stats.changed.map((i) => {
                        const w = words[i]
                        if (w?.start == null || w.end == null) return null
                        const start = Math.max(0, w.start - 0.45),
                          end = Math.min(p.duration, w.end + 0.45)
                        return (
                          <button
                            key={i}
                            className="tx-hear"
                            aria-pressed={preview === -i - 1}
                            onClick={() =>
                              listen(
                                { index: i, text: w.text, start, end, reason: "repair", level: "check" },
                                -i - 1,
                              )
                            }
                          >
                            <span className="tx-play">
                              {preview === -i - 1 ? "Ⅱ" : <PlayIcon size={15} />}
                            </span>
                            <bdi>{w.text}</bdi>
                            <bdi dir="ltr">
                              {preciseClock(w.start)} – {preciseClock(w.end)}
                            </bdi>
                          </button>
                        )
                      })}
                    </div>
                  </>
                )}
              </>
            )}
            {playError && (
              <p role="alert" className="error">
                {t("پخش ممکن نشد.", "Playback failed.")}
              </p>
            )}
          </div>
        </details>
      )}
    </>
  )
}
