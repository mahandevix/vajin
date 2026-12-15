import { Transcription, TranscriptSetup, TranscriptHistory } from "./transcription"
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { createRoot } from "react-dom/client"
import { AdvancedSettings } from "./advanced-settings"
import { AddIcon, BookIcon, CheckIcon, ChipIcon, DatabaseIcon, DownIcon, DownloadIcon, EditorIcon, FlagIcon, GlobeIcon, HelpIcon, HistoryIcon, MusicIcon, RepeatIcon, SettingsIcon, VoiceIcon } from "./solar-icons"
import { api, ApiError, exportNarration, type Entry, type ModelId, type OmniOptions, type Options, type Page, type Prefs, type SfxModel, type SfxOutput, type SpeechModel, type Status, type Voice } from "./api"
import { NarrationOutput, updateNarration, type Paragraph } from "./narration"
import { PronunciationDialog, PronunciationPage, selectedPronunciationWord } from "./pronunciation"
import { MissingVoiceTranscriptDialog, ReferenceTranscriptField, ReferenceVoiceDialog } from "./reference-voice"
import { RestartInstructions, StopServerButton, type StopResult } from "./server-stop"
import { Button, Select } from "./ui"
import "./style.css"

const defaults: Options = { exaggeration: .55, temperature: .60, cfg_weight: .50, repetition_penalty: 1.6, seed: null }
const omniDefaults: OmniOptions = { num_step: 32, speed: 1, guidance_scale: 2, seed: null }
const presets = [
  ["Default", "پیش‌فرض", .55], ["Formal", "رسمی", .40], ["Conversational", "محاوره‌ای", .57],
  ["Documentary", "مستند", .44], ["Dramatic", "نمایشی", .67], ["News", "خبری", .37],
] as const
const pages = [
  ["studio", "استودیو", "Studio", EditorIcon],
  ["sfx", "افکت صوتی", "Sound Effects", MusicIcon],
  ["transcription", "تبدیل صوت به متن", "Transcription", VoiceIcon],
  ["voices", "صداها", "Voices", VoiceIcon],
  ["dictionary", "واژه‌نامه", "Dictionary", BookIcon],
  ["history", "تاریخچه", "History", HistoryIcon],
  ["settings", "تنظیمات", "Settings", SettingsIcon],
  ["setup", "راه‌اندازی", "Setup", FlagIcon],
] as const
type Translate = (fa: string, en: string) => string
const tabs = ["speech", "sfx", "transcription"] as const
type HistoryTab = typeof tabs[number]
type Action = (path: string, method?: string, data?: object) => Promise<boolean>
const audioUrl = (entry: Entry) => `/api/history/${entry.id}/audio`
const size = (n: number) => n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : `${(n / 1e6).toFixed(1)} MB`
const fallback: Prefs = { language: "fa", theme: "system", device: "auto" }
const editorCharacterLimit = 2000

function SpeechTags({ tags, t, onInsert }: { tags: string[]; t: Translate; onInsert: (tag: string) => void }) {
  const [expanded, setExpanded] = useState(false)
  const list = useRef<HTMLDivElement>(null)
  function toggle() {
    if (expanded && list.current) list.current.scrollTop = 0
    setExpanded(!expanded)
  }

  return <section className="advanced speech-tags" aria-labelledby="speech-tags-title">
    <div className="speech-tags-heading">
      <h3 id="speech-tags-title">{t("تگ‌های گفتاری", "Speech tags")}</h3>
      {tags.length > 1 && <Button variant="ghost" aria-expanded={expanded} aria-controls="speech-tags-list" onClick={toggle}>
        {expanded ? t("کمتر", "Less") : t("بیشتر", "More")}
      </Button>}
    </div>
    <div id="speech-tags-list" ref={list} className={expanded ? "speech-tag-list is-expanded" : "speech-tag-list"}
      role="group" aria-labelledby="speech-tags-title">
      {tags.map(tag => <Button key={tag} variant="outline" onClick={() => onInsert(tag)}>
        <bdi dir="ltr">{tag}</bdi>
      </Button>)}
    </div>
  </section>
}

function Panel({ title, icon, headingActions, children, className = "" }: {
  title: string; icon?: ReactNode; headingActions?: ReactNode; children: ReactNode; className?: string
}) {
  const heading = <h2>{icon && <span className="panel-icon">{icon}</span>}{title}</h2>
  return <section className={`panel ${className}`}>
    {headingActions ? <div className="panel-heading">{heading}{headingActions}</div> : heading}
    {children}
  </section>
}

function StartupDialog({ t, connectionLost }: { t: Translate; connectionLost: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const node = dialog.current
    node?.showModal()
    return () => node?.close()
  }, [])

  return <dialog ref={dialog} className="startup-dialog" aria-labelledby="startup-title"
    aria-describedby="startup-description" onCancel={event => event.preventDefault()}>
    <img className="startup-mark" src="/vajin-icon-180.png" width={52} height={52} alt="" />
    <h2 id="startup-title">{t("در حال بررسی آمادگی استودیو", "Checking studio readiness")}</h2>
    <p id="startup-description" role="status">{connectionLost
      ? t("سرور محلی هنوز در دسترس نیست. دوباره در حال اتصال هستیم.", "The local server is unavailable. Reconnecting…")
      : t("داریم محیط پردازش و فایل‌های مدل را بررسی می‌کنیم.", "We’re checking the processing environment and model files.")}</p>
    <div className="startup-progress" aria-hidden="true" />
  </dialog>
}

function modelLabel(model: SpeechModel, status: Status, t: Translate) {
  const name = model.variant ? `${model.name} · ${model.variant}` : model.name
  return model.id !== "chatterbox" && model.id === status.recommended_model
    ? `${name} · ${t("پیشنهادی", "Recommended")}` : name
}

function ModelMetrics({ model, t, downloadLabel }: {
  model: Pick<SpeechModel, "download_bytes" | "required_bytes" | "free_bytes" | "memory_bytes">
  t: Translate; downloadLabel?: string
}) {
  return <dl className="metrics">
    <div><dt>{downloadLabel ?? t("حجم تقریبی دانلود", "Estimated download")}</dt><dd dir="ltr">{size(model.download_bytes)}</dd></div>
    <div><dt>{t("فضای پیشنهادی", "Recommended space")}</dt><dd dir="ltr">{size(model.required_bytes)}</dd></div>
    <div><dt>{t("فضای آزاد", "Available space")}</dt><dd dir="ltr">{size(model.free_bytes)}</dd></div>
    {model.memory_bytes != null && <div>
      <dt>{t("رم تخمینی هنگام اجرا", "Estimated runtime memory")}</dt><dd dir="ltr">{model.memory_bytes / 1024 ** 3} GiB</dd>
    </div>}
  </dl>
}

function ModelTransfer({ name, transfer, job, t }: {
  name: string; transfer: { saved: number; total: number }; job: SpeechModel["job"]; t: Translate
}) {
  return <div className="transfer">
    <div className="spread">
      <span>{t("پیشرفت دانلود", "Download progress")}</span>
      <span dir="ltr">{size(transfer.saved)} / {size(transfer.total)}</span>
    </div>
    <progress aria-label={`${t("پیشرفت دانلود", "Download progress")} · ${name}`}
      value={transfer.saved} max={transfer.total || undefined} />
    {job.file && <p role="status">
      {job.phase === "checking_prefix" ? t("در حال بررسی فایل ناقص", "Checking the saved download") :
        job.phase === "verifying" ? t("در حال بررسی سلامت فایل", "Verifying file integrity") :
        job.phase === "extracting" ? t("در حال آماده‌سازی موتور", "Preparing the local runtime") :
        job.phase === "connecting" ? t("در حال اتصال", "Connecting") :
        t("در حال دریافت فایل", "Downloading")} · <bdi>{job.file}</bdi>
      {!!job.speed && <> · <bdi>{size(job.speed)}/s</bdi></>}
    </p>}
  </div>
}

const omniEngines = { torch: "PyTorch", onnx: "ONNX Runtime", mlx: "Apple MLX" }
type OmniEngine = keyof typeof omniEngines

function omniEngine(model: SpeechModel): OmniEngine {
  if (model.runtime) return model.runtime
  if (model.id.startsWith("omnivoice-mlx-")) return "mlx"
  if (model.id.startsWith("omnivoice-onnx-")) return "onnx"
  return "torch"
}

function omniVersion(model: SpeechModel) {
  return model.variant?.replace(/^(?:PyTorch|ONNX|MLX) /, "") ?? model.name
}

function OmniVariantDialog({ variants, current, status, t, action, mode, onChoose, close }: {
  variants: SpeechModel[]; current: SpeechModel; status: Status; t: Translate; action: Action
  mode: "choose" | "remove"; onChoose: (id: ModelId) => void; close: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const removing = mode === "remove"
  const [engine, setEngine] = useState<OmniEngine | "">(removing ? "" : omniEngine(current))
  const [id, setId] = useState<ModelId | "">(removing ? "" : current.id)
  const [deleting, setDeleting] = useState(false)
  const [deleteFailed, setDeleteFailed] = useState(false)
  const selected = variants.find(variant => variant.id === id && omniEngine(variant) === engine)
  const recommended = variants.find(variant => variant.id === status.recommended_model)
  const engines = Array.from(new Set(variants.map(omniEngine)))
  const engineVariants = variants.filter(variant => omniEngine(variant) === engine)
  const recommendationLabel = t("پیشنهادی", "Recommended")
  const canSubmit = selected && !deleting && (!removing ||
    !["install", "validate"].includes(selected.job.state))

  function changeEngine(next: OmniEngine | "") {
    setEngine(next)
    setDeleteFailed(false)
    const matching = variants.filter(variant => omniEngine(variant) === next)
    const preferred = matching.find(variant => variant.id === recommended?.id) ??
      matching.find(variant => variant.id === current.id) ?? matching.find(variant => variant.supported) ?? matching[0]
    setId(removing ? "" : preferred?.id ?? "")
  }

  useEffect(() => {
    const node = dialog.current
    node?.showModal()
    return () => node?.close()
  }, [])

  async function submitVersion() {
    if (!canSubmit) return
    if (!removing) {
      onChoose(selected.id)
      return
    }
    setDeleteFailed(false)
    setDeleting(true)
    if (await action(`models/${selected.id}?confirmed=true`, "DELETE")) close()
    else {
      setDeleting(false)
      setDeleteFailed(true)
    }
  }

  function versionLabel(variant: SpeechModel) {
    const name = omniVersion(variant)
    if (!removing) return variant.id === recommended?.id ? `${name} · ${recommendationLabel}` : name
    const labels = [name]
    if (variant.id === status.active_model) labels.push(t("فعال", "Active"))
    if (variant.ready) labels.push(t("نصب‌شده", "Installed"))
    else if (variant.installed) labels.push(t("فایل‌های نصب", "Installation files"))
    return labels.join(" · ")
  }

  return <dialog ref={dialog} className="form-dialog omni-variant-dialog" aria-labelledby="omni-variant-title"
    onCancel={event => { event.preventDefault(); if (!deleting) close() }}>
    <h2 id="omni-variant-title">{removing
      ? t("حذف یک نسخهٔ OmniVoice", "Remove an OmniVoice version")
      : t("نسخه‌های OmniVoice", "OmniVoice versions")}</h2>
    {removing && <p>{t("نسخه‌ای را برای حذف انتخاب کنید. فایل‌های مشترک و نسخه‌های دیگر باقی می‌مانند.", "Choose one version to remove. Shared files and other versions are kept.")}</p>}
    <fieldset className="omni-selectors" disabled={deleting}>
      <label>{t("موتور اجرا", "Runtime engine")}
        <Select value={engine} onChange={event => changeEngine(event.target.value as OmniEngine | "")}>
          {removing && <option value="">{t("انتخاب موتور", "Choose an engine")}</option>}
          {engines.map(item => <option key={item} value={item}>
            {omniEngines[item]}{!removing && recommended && item === omniEngine(recommended) && ` · ${recommendationLabel}`}
          </option>)}
        </Select>
      </label>
      <label>{t("مدل", "Model")}
        <Select value={selected?.id ?? ""} disabled={!engine}
          onChange={event => { setId(event.target.value as ModelId | ""); setDeleteFailed(false) }}>
          {(removing || !selected) && <option value="">{t("انتخاب مدل", "Choose a model")}</option>}
          {engineVariants.map(variant => <option key={variant.id} value={variant.id}
            disabled={removing && ["install", "validate"].includes(variant.job.state)}>{versionLabel(variant)}</option>)}
        </Select>
      </label>
    </fieldset>
    {removing && selected && <p>{t("فایل‌های این مدل حذف می‌شوند.", "This model’s files will be deleted.")}</p>}
    {deleteFailed && <p className="error" role="alert">{t("حذف نسخه انجام نشد. دوباره تلاش کنید.", "The version could not be removed. Try again.")}</p>}
    <div className="row">
      <Button disabled={!canSubmit} onClick={() => void submitVersion()}>
        {removing ? t("تأیید حذف", "Confirm deletion") : t("انتخاب نسخه", "Select version")}
      </Button>
      <Button variant="outline" disabled={deleting} onClick={close}>{t("انصراف", "Cancel")}</Button>
    </div>
  </dialog>
}

function ModelSetup({ model, status, t, action, chooseVariant, removeVariant }: {
  model: SpeechModel; status: Status; t: Translate; action: Action
  chooseVariant?: () => void; removeVariant?: () => void
}) {
  const [folder, setFolder] = useState("")
  const [deleting, setDeleting] = useState(false)
  const { runtime, generation, runtime_installation: installation } = status
  const { job, download_progress: transfer } = model
  const provisioning = job.state === "install" || job.state === "validate"
  const busy = provisioning || deleting
  const generating = generation.state === "running"
  const omni = model.id !== "chatterbox"
  const route = `models/${model.id}`
  const test = generation.model_id === model.id
  const runtimeBusy = runtime.state === "installing" || runtime.state === "checking"
  const omniSetupBusy = omni && status.models.some(item => item.id !== "chatterbox" &&
    ["install", "validate"].includes(item.job.state))
  const pressure = status.hardware?.memory_pressure
  const memoryBusy = pressure === "warning" || pressure === "critical"
  async function deleteModel() {
    const name = model.variant ? `${model.name} ${model.variant}` : model.name
    if (!confirm(t(
      `فایل‌های مدل ${name} حذف شوند؟ برای استفادهٔ دوباره باید مدل را نصب کنید.`,
      `Delete the ${name} model files? You’ll need to reinstall the model to use it again.`,
    ))) return
    setDeleting(true)
    try {
      await action(`${route}?confirmed=true`, "DELETE")
    } finally {
      setDeleting(false)
    }
  }

  const deleteButton = omni
    ? removeVariant && <Button variant="outline" className="clear-history" aria-haspopup="dialog"
      disabled={generating || omniSetupBusy} onClick={removeVariant}>
      {t("حذف یک نسخه", "Remove a version")}
    </Button>
    : model.installed && <Button variant="outline" className="clear-history"
      disabled={busy || generating} onClick={() => void deleteModel()}>
      {deleting ? t("در حال حذف…", "Deleting…") : t("حذف فایل‌های مدل", "Delete model files")}
    </Button>

  return <Panel title={model.name} headingActions={<div className="model-status">
    {model.usable
      ? <span className="model-badge model-badge-ready"><CheckIcon size={15} />{t("آماده", "Ready")}</span>
      : model.supported && <span className="model-badge">{busy ? t("در حال آماده‌سازی…", "Preparing…") : t("نیاز به نصب", "Installation required")}</span>}
    {status.active_model === model.id && <span className="model-badge">{t("مدل فعال", "Active model")}</span>}
  </div>}>
    <p>{omni ? t("مدل تبدیل متن به گفتار و بازآفرینی صدای مرجع؛ برای نریشن و دیالوگ.", "Text-to-speech and reference voice cloning for narration and dialogue.") : t("مدل گفتار فارسی با کنترل لحن و بازآفرینی صدای مرجع؛ برای نریشن و دیالوگ.", "Expressive Persian text-to-speech with reference voice cloning for narration and dialogue.")}</p>
    {chooseVariant && <div className="row spread">
      <span>{t("موتور و مدل", "Engine and model")} · <bdi>{omniEngines[omniEngine(model)]} / {omniVersion(model)}</bdi>
        {status.recommended_model === model.id && <> · {t("پیشنهادی", "Recommended")}</>}
      </span>
      <Button variant="outline" aria-haspopup="dialog" onClick={chooseVariant}>
        {t("انتخاب موتور و مدل", "Choose engine and model")}
      </Button>
    </div>}
    {chooseVariant && !status.recommended_model && <p role="status">
      {memoryBusy
        ? t("فشار حافظهٔ دستگاه بالاست. پیشنهاد مدل پس از عادی‌شدن وضعیت حافظه نمایش داده می‌شود.",
          "Memory pressure is elevated. A recommendation can appear once memory pressure returns to normal.")
        : t("در شرایط فعلی دستگاه، نسخه‌ای پیشنهاد نشده است.",
          "No version is recommended under the current system conditions.")}
    </p>}
    {!model.supported ? <>
      <p>{t("این مدل برای سیستم‌عامل یا پردازندهٔ فعلی در دسترس نیست.", "This model is unavailable on this operating system or processor.")}</p>
      {deleteButton && <div className="row">{deleteButton}</div>}
    </> : <>
      {!omni && runtime.state !== "ready" && <div className="stack">
        <p>{t("این مدل به محیط پردازش Chatterbox نیاز دارد.", "This model needs the Chatterbox processing runtime.")}</p>
        <div className="row">
          <Button variant="outline" disabled={runtimeBusy} onClick={() => action("runtime")}>
            {runtimeBusy ? t("در حال آماده‌سازی…", "Preparing runtime…") : t("نصب محیط پردازش", "Install runtime")}
          </Button>
        </div>
        <details>
          <summary>{t("پیش‌نیازهای محیط پردازش", "Runtime prerequisites")}</summary>
          <p><bdi>Python {installation.python_supported}</bdi>
            {installation.estimate && <bdi> · ~{installation.estimate.download_mb.join("–")} MB</bdi>}</p>
          <ul>{installation.packages.map(dependency => <li key={dependency}><bdi>{dependency.replace("==", " ")}</bdi></li>)}</ul>
          <code dir="ltr">python -m pip install -r backend/requirements-engine.txt</code>
        </details>
        {runtime.error && <p className="error" dir="auto">{runtime.error}</p>}
      </div>}
      {omni && <p>{t("در اولین نصب، وابستگی‌های موتور جداگانه نصب می‌شوند. وزن‌ها برای استفادهٔ غیرتجاری منتشر شده‌اند.",
        "The first installation also installs the separate runtime. The weights are released for non-commercial use.")}{" "}
        <a href={model.source_url} target="_blank" rel="noreferrer">{t("منبع و مجوز", "Source and license")}</a></p>}
      <ModelMetrics model={model} t={t} />
      {model.benchmark && <p>{t(
        `آزمایش روی این دستگاه: ${model.benchmark.elapsed.toFixed(1)} ثانیه برای تولید ${model.benchmark.duration.toFixed(1)} ثانیه صدا`,
        `Local test: ${model.benchmark.elapsed.toFixed(1)} s to generate ${model.benchmark.duration.toFixed(1)} s of audio`,
      )}</p>}
      {job.phase === "runtime" && <p role="status">{t("در حال نصب موتور OmniVoice…", "Installing the OmniVoice runtime…")}</p>}
      {!model.usable && transfer && job.phase !== "runtime" && (provisioning || transfer.saved > 0) &&
        <ModelTransfer name={model.name} transfer={transfer} job={job} t={t} />}
      {job.error && <p className="error" dir="auto">{job.error}</p>}
      <div className="row">
        {!model.ready && <Button disabled={busy || generating || omniSetupBusy} onClick={() => action(`${route}/install`, "POST", {})}>
          <DownloadIcon size={16} />{t("دانلود مدل", "Download model")}
        </Button>}
        {provisioning && <Button variant="outline" onClick={() => action(`${route}/cancel`)}>{t("لغو", "Cancel")}</Button>}
        {model.usable && <Button variant="outline" disabled={busy || generating} onClick={() => action(`${route}/test`)}>
          {t("آزمایش مدل", "Test model")}
        </Button>}
        {deleteButton}
        {test && generating && generation.testing && <Button variant="outline" onClick={() => action("generate/cancel")}>{t("لغو آزمایش", "Cancel test")}</Button>}
        {test && generation.checked && <span className="good">{t("آزمایش تولید صدا موفق بود", "Speech test passed")}</span>}
      </div>
      {test && generation.error && <p className="error" dir="auto">{generation.error}</p>}
      {!model.ready && <details className="advanced model-import">
        <summary className="advanced-summary">
          {t("وارد کردن فایل‌های دانلودشده", "Import downloaded files")}
          <DownIcon className="advanced-chevron" size={18} />
        </summary>
        <div className="advanced-content model-import-content">
          <p>{t("این فایل‌ها را در یک پوشه قرار دهید و مسیر همان پوشه را وارد کنید.",
            "Put these files in one folder and enter that folder’s path.")}</p>
          <ul className="model-import-files">
            {model.files.map(file => <li key={file.name}>
              <bdi dir="ltr">{file.name}</bdi>
              <a className="download model-import-download" href={file.url} target="_blank" rel="noreferrer"
                aria-label={`${t("دانلود", "Download")} ${file.name}`}>
                <DownloadIcon size={16} />{t("دانلود", "Download")}
              </a>
            </li>)}
          </ul>
          <form className="model-import-form" onSubmit={event => {
            event.preventDefault()
            void action(`${route}/install`, "POST", { directory: folder })
          }}>
            <label>{t("مسیر پوشه", "Folder path")}
              <input dir="ltr" value={folder} onChange={event => setFolder(event.target.value)} required />
            </label>
            <Button type="submit" variant="outline" disabled={busy || generating || omniSetupBusy}>
              <CheckIcon size={16} />{t("بررسی و وارد کردن", "Validate and import")}
            </Button>
          </form>
        </div>
      </details>}
    </>}
  </Panel>
}

function currentSfxModel(status: Status) {
  const { models, selected_model, recommended_model } = status.sfx
  return models.find(model => model.id === selected_model && model.supported)
    ?? models.find(model => model.id === recommended_model)
    ?? models.find(model => model.supported)
    ?? models[0]
}

function SfxModelPicker({ status, t, action, showSize = false }: {
  status: Status; t: Translate; action: Action; showSize?: boolean
}) {
  const [selecting, setSelecting] = useState(false)
  const model = currentSfxModel(status)
  const recommended = status.sfx.recommended_model
  return <label>
    {t("موتور و مدل افکت صوتی", "Sound effect engine and model")}
    <Select value={model.id} disabled={selecting || !status.sfx.models.some(option => option.supported)}
      onChange={async event => {
        setSelecting(true)
        try { await action("v1/sfx/selection", "PUT", { model_id: event.target.value }) }
        finally { setSelecting(false) }
      }}>
      {status.sfx.models.map(option => <option key={option.id} value={option.id} disabled={!option.supported}>
        {option.engine} · {option.name}{showSize ? ` · ${size(option.download_bytes)}` : ""}
        {option.id === recommended ? t(" · پیشنهادی", " · Recommended") : ""}
        {!option.supported ? t(" · ناسازگار", " · Incompatible") : ""}
      </option>)}
    </Select>
  </label>
}

function sfxEnginePackageSize(model: SfxModel, hardware: Status["hardware"]) {
  // Published MLX/MLX Metal wheel sizes across releases and ai-edge-litert
  // 2.2.0 wheels for each platform. Other dependencies are separate.
  if (model.id === "sa3-mlx") return "≈ 48–82 MB"
  if (hardware.system === "Windows") return "≈ 18 MB"
  if (hardware.system === "Darwin") return "≈ 11 MB"
  return /arm|aarch/i.test(hardware.architecture) ? "≈ 14 MB" : "≈ 21 MB"
}

function SfxInstallation({ model, status, t, action }: { model: SfxModel; status: Status; t: Translate; action: Action }) {
  const [accepted, setAccepted] = useState(false)
  const [pending, setPending] = useState(false)
  const job = model.job
  const transfer = model.download_progress
  const installing = job.state === "runtime" || job.state === "install"
  const installingEngine = job.state === "runtime" || job.phase === "runtime"
  const busy = pending || installing || job.state === "validate" || status.sfx.job.state === "running"
  const route = `v1/sfx/models/${model.id}`
  const manage = async (path: string, method?: string, data?: object) => {
    setPending(true)
    try { await action(path, method, data) } finally { setPending(false) }
  }
  return <Panel title={model.name} headingActions={<div className="model-status">
    {model.ready
      ? <span className="model-badge model-badge-ready"><CheckIcon size={15} />{t("آماده", "Ready")}</span>
      : model.supported && <span className="model-badge">
        {installing || job.state === "validate" ? t("در حال آماده‌سازی…", "Preparing…") : t("نیاز به نصب", "Installation required")}
      </span>}
    {model.id === status.sfx.selected_model && model.ready && <span className="model-badge">{t("مدل فعال", "Active model")}</span>}
    <span className="model-badge">{t("آزمایشی", "Experimental")}</span>
  </div>}>
    <p>{model.id === "sa3-mlx"
      ? t("برای افکت‌ها و صداهای محیطی، با پردازندهٔ گرافیکی مک‌های Apple Silicon.", "For sound effects and ambience using the Apple Silicon GPU.")
      : t("برای افکت‌ها و صداهای محیطی، با پردازندهٔ مرکزی و نسخهٔ INT8 مدل.", "For sound effects and ambience using the CPU and INT8 model variant.")}</p>
    <SfxModelPicker status={status} t={t} action={action} showSize />
    <ModelMetrics model={model} t={t} downloadLabel={t("حجم دانلود وزن‌های مدل", "Model weights download")} />
    {!model.supported && <p role="status">{t("در این سیستم موتور سازگاری برای تولید افکت در دسترس نیست.",
      "No compatible sound effect engine is available on this system.")}</p>}
    {model.supported && <div className="stack">
      {!model.engine_installed && <p>{t("این مدل به نصب محیط پردازش نیاز دارد. بعد از نصب موتور می‌توانی وزن‌ها را دانلود کنی.",
        "This model requires a processing runtime. Install the engine before downloading the weights.")}</p>}
      <details>
        <summary>{t("حجم بستهٔ اصلی موتور", "Core runtime package size")}{" · "}
          <bdi>{sfxEnginePackageSize(model, status.hardware)}</bdi>
        </summary>
        <p>{t("حجم کل دانلود موتور به وابستگی‌های سیستم بستگی دارد.",
          "Total runtime download size depends on the system’s dependencies.")}</p>
      </details>
      {!model.engine_installed && <div className="row">
        <Button variant="outline" disabled={busy} onClick={() => void manage(`${route}/runtime`)}>
          {installingEngine ? t("در حال نصب محیط پردازش…", "Installing runtime…") : t("نصب محیط پردازش", "Install runtime")}
        </Button>
        {installingEngine && <Button variant="outline" disabled={pending} onClick={() => void manage(`${route}/cancel`)}>
          {t("لغو", "Cancel")}
        </Button>}
      </div>}
      {installingEngine && <progress aria-label={t("در حال نصب محیط پردازش", "Installing runtime")} />}
      <a href={model.license_url} target="_blank" rel="noreferrer">{t("منبع و مجوز", "Source and license")}</a>
      {!model.ready && !installingEngine && (installing || transfer.saved > 0) &&
        <ModelTransfer name={model.name} transfer={transfer} job={job} t={t} />}
      {job.error && <p role="alert" className="error" dir="auto">{job.error}</p>}
      {model.engine_installed && !model.ready && !installing && <label className="check">
        <input type="checkbox" checked={accepted} onChange={event => setAccepted(event.target.checked)} />
        {t("شرایط مجوز مدل را خوانده‌ام و می‌پذیرم.", "I have read and accept the model license terms.")}
      </label>}
      <div className="row">
        {!model.ready && model.engine_installed && <Button disabled={busy || !accepted}
          onClick={() => void manage(`${route}/install`, "POST", { license_accepted: true })}>
          <DownloadIcon size={16} />{t("دانلود مدل", "Download model")}
        </Button>}
        {installing && !installingEngine && <Button variant="outline" disabled={pending} onClick={() => void manage(`${route}/cancel`)}>
          {t("لغو", "Cancel")}
        </Button>}
        {model.installed && !installing && <Button variant="outline" className="clear-history" disabled={busy} onClick={() => {
          if (confirm(t("وزن‌های این مدل حذف شوند؟", "Remove this model’s weights?"))) {
            void manage(`${route}?confirmed=true`, "DELETE")
          }
        }}>{t("حذف وزن‌های مدل", "Delete model weights")}</Button>}
      </div>
    </div>}
  </Panel>
}

function SfxModelCards({ status, t, action }: { status: Status; t: Translate; action: Action }) {
  const model = currentSfxModel(status)
  return <>
    <SfxInstallation key={model.id} model={model} status={status} t={t} action={action} />
    <Panel title="Stable Audio Open Small" headingActions={<span className="model-badge">{t("در انتظار آزمون", "Awaiting validation")}</span>}>
      <p>{t("مدل سبک‌تر برای افکت‌های کوتاه و صداهای محیطی. نصب پس از آزمون موتور فعال می‌شود.",
        "A lighter candidate for short sound effects and ambience. Installation requires runtime validation.")}</p>
      <a href="https://huggingface.co/stabilityai/stable-audio-open-small" target="_blank" rel="noreferrer">
        {t("مدل و شرایط مجوز", "Model and license terms")}
      </a>
    </Panel>
  </>
}

function SfxStudio({ status, t, action, openSetup, openHistory }: {
  status: Status; t: Translate; action: Action; openSetup: () => void; openHistory: () => void
}) {
  const [prompt, setPrompt] = useState("")
  const [duration, setDuration] = useState("5")
  const [seed, setSeed] = useState("")
  const [pending, setPending] = useState(false)
  const [savedOutput, setSavedOutput] = useState<SfxOutput>()
  const { job, latest_output: latestOutput } = status.sfx
  const needsHistoryLookup = latestOutput === undefined
  const latest = needsHistoryLookup ? job.output ?? savedOutput : latestOutput
  const model = currentSfxModel(status)
  const running = job.state === "running"

  useEffect(() => {
    // Older servers still publish the completed job and persist its WAV in history.
    if (!needsHistoryLookup) return
    if (job.output) {
      setSavedOutput(job.output)
      return
    }
    let current = true
    void api<SfxOutput[]>("v1/sfx/outputs").then(items => {
      if (current) setSavedOutput(items[0])
    }).catch(() => {
      // The next status update or studio visit can resync the saved output.
    })
    return () => { current = false }
  }, [needsHistoryLookup, job.id, job.state, job.output?.id])

  return <div className="stack">
    return <Panel title={t("استودیوی افکت صوتی", "Sound effects studio")} icon={<MusicIcon size={18} />}
      headingActions={<Button variant="outline" onClick={openSetup}>{t("مدیریت مدل‌ها", "Manage models")}</Button>}>
      <SfxModelPicker status={status} t={t} action={action} />
      {!model.ready && <p role="status">{t("برای تولید افکت، مدل آزمایشی را از بخش راه‌اندازی نصب کن.",
        "Install the experimental model in Setup to generate effects.")}</p>}
      <form className="stack" onSubmit={async event => {
        event.preventDefault()
        setPending(true)
        try {
          await action("v1/sfx/jobs", "POST", {
            model_id: model.id, prompt: prompt.trim(), duration: Number(duration), seed: seed === "" ? null : Number(seed),
          })
        } finally { setPending(false) }
      }}>
        <label className="stack">{t("توضیح افکت به انگلیسی", "Effect description in English")}
          <textarea rows={4} dir="ltr" value={prompt} maxLength={500} required
            placeholder="Heavy rain on a window, with distant thunder"
            onChange={event => setPrompt(event.target.value)} />
        </label>
        <div className="row sfx-options">
          <label>{t("مدت (ثانیه)", "Duration (seconds)")}
            <input type="number" dir="ltr" min={1} max={model.max_seconds} step={1} required value={duration}
              onChange={event => setDuration(event.target.value)} />
          </label>
          <label>{t("سید (اختیاری)", "Seed (optional)")}
            <input type="number" dir="ltr" min={0} max={4294967295} step={1} value={seed}
              onChange={event => setSeed(event.target.value)} />
          </label>
        </div>
        <div className="row">
          <Button type="submit" disabled={!model.ready || running || pending || !prompt.trim() || status.generation.state === "running"}>
            {running ? t("در حال تولید…", "Generating…") : t("تولید افکت", "Generate effect")}
          </Button>
          {running && <Button variant="outline" onClick={() => void action(`v1/sfx/jobs/${job.id}/cancel`)}>
            {t("لغو تولید", "Cancel generation")}
          </Button>}
          {job.state === "cancelled" && <span role="status">{t("تولید لغو شد.", "Generation cancelled.")}</span>}
        </div>
      </form>
      {job.error && <p className="error" role="alert" dir="auto">{job.error}</p>}
    </Panel>
    <Panel title={t("خروجی صدا", "Audio output")} icon={<MusicIcon size={18} />}
      headingActions={latest && <Button variant="outline" onClick={openHistory}>
        {t("تاریخچهٔ افکت صوتی", "Sound effect history")}
      </Button>}>
      {latest ? <SfxPlayer key={latest.id} output={latest} status={status} t={t} preload="metadata" /> :
        running ? <div role="status">
          <p className="row"><span className="activity-spinner" aria-hidden="true" />
            {t("در حال تولید افکت صوتی…", "Generating sound effect…")}</p>
          <progress aria-label={t("وضعیت تولید افکت", "Sound effect generation status")} />
        </div> : <div className="empty-state"><MusicIcon size={24} />
          <p>{t("خروجی پس از تولید در اینجا نمایش داده می‌شود.", "Generated audio appears here.")}</p>
        </div>}
    </Panel>
  </div>
}

function SfxPlayer({ output, status, t, actions, preload = "none" }: {
  output: SfxOutput; status: Status; t: Translate; actions?: ReactNode; preload?: "none" | "metadata"
}) {
  const sound = `/api/v1/sfx/outputs/${output.id}/audio`
  const engine = status.sfx.models.find(option => option.id === output.model_id)?.engine
  return <div className="audio-output">
    <p dir="auto" className="original">{output.prompt}</p>
    <audio controls preload={preload} src={sound} aria-label={t("پخش افکت", "Play effect")} />
    <div className="spread audio-output-details">
      <span><bdi>{output.duration} s</bdi> · {t("سید", "Seed")} <bdi>{output.seed}</bdi>
        {engine && <> · <bdi>{engine}</bdi></>}</span>
      <div className="row">
        <a className="download" href={`${sound}?download=true`} download>{t("دانلود WAV", "Download WAV")}</a>
        {actions}
      </div>
    </div>
  </div>
}

function SfxHistory({ outputs, status, t, clearing, onDelete }: {
  outputs: SfxOutput[] | undefined; status: Status; t: Translate; clearing: boolean
  onDelete: (id: string) => Promise<void>
}) {
  if (!outputs) return <p role="status">{t("در حال دریافت تاریخچهٔ افکت‌ها…", "Loading sound effect history…")}</p>
  if (!outputs.length) return <div className="empty-state"><HistoryIcon size={24} />
    <p>{t("هنوز افکت صوتی ذخیره نشده است.", "No sound effects saved yet.")}</p>
  </div>
  return <div className="stack">
    {outputs.map(item => <article className="panel" key={item.id}>
      <SfxPlayer output={item} status={status} t={t}
        actions={<Button variant="ghost" disabled={clearing} onClick={() => void onDelete(item.id)}>
          {t("حذف", "Delete")}
        </Button>} />
    </article>)}
  </div>
}

function Setup({ status, t, action, openStudio }: { status: Status; t: Translate; action: Action; openStudio: () => void }) {
  const [selectedOmni, setSelectedOmni] = useState<ModelId>()
  const [omniDialog, setOmniDialog] = useState<"choose" | "remove">()
  const chatterbox = status.models.find(model => model.id === "chatterbox")
  const variants = status.models.filter(model => model.id.startsWith("omnivoice"))
  const installed = variants.filter(variant => variant.installed)
  const findOmni = (id: ModelId | null | undefined) => variants.find(model => model.id === id)
  const omni = findOmni(selectedOmni) ?? findOmni(status.active_model) ?? findOmni(status.recommended_model) ?? variants[0]
  return <div className="setup">
    <div className="row spread">
      <p>{t("مدل موردنیاز خود را نصب کن. برای گفتار یک مدل کافی است؛ مدل‌های افکت صوتی اختیاری و مستقل هستند.", "Install the model you need. One model is enough for speech; sound effect models are optional and independent.")}</p>
      {status.active_model && <Button onClick={openStudio}>{t("ورود به استودیو", "Open Studio")}</Button>}
    </div>
    <h2>{t("مدل‌های گفتار", "Speech models")}</h2>
    {chatterbox && <ModelSetup model={chatterbox} status={status} t={t} action={action} />}
    {omni && <ModelSetup key={omni.id} model={omni} status={status} t={t} action={action}
      chooseVariant={() => setOmniDialog("choose")} removeVariant={installed.length ? () => setOmniDialog("remove") : undefined} />}
    <h2 id="sfx-models">{t("مدل‌های افکت صوتی", "Sound effect models")}</h2>
    <SfxModelCards status={status} t={t} action={action} />
    <TranscriptSetup t={t} />
    {omni && omniDialog && <OmniVariantDialog variants={omniDialog === "remove" ? installed : variants}
      current={omni} status={status} t={t} action={action} mode={omniDialog}
      onChoose={id => { setSelectedOmni(id); setOmniDialog(undefined) }} close={() => setOmniDialog(undefined)} />}
  </div>
}

function AudioOutput({ entry, t, showGenerationTime = false }: { entry: Entry; t: Translate; showGenerationTime?: boolean }) {
  return <div className="audio-output">
    <audio controls preload="metadata" src={audioUrl(entry)} aria-label={t("پخش صدای تولیدشده", "Play generated speech")} />
    <div className="spread audio-output-details">
      <span>{showGenerationTime && <>{t("زمان تولید", "Generation time")}{" "}</>}
        <bdi dir="ltr">{(showGenerationTime ? entry.elapsed : entry.duration).toFixed(1)} s · {entry.device.toUpperCase()}</bdi>
      </span>
      <div className="row">
        <a className="download" href={audioUrl(entry) + "?download=true"} download>{t("دانلود WAV", "Download WAV")}</a>
        <a className="download" href={audioUrl(entry) + "?format=mp3"} download>{t("دانلود MP3", "Download MP3")}</a>
      </div>
    </div>
  </div>
}

const initialTranscript = window.location.hash.match(/^#transcription=([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/)?.[1]

function App() {
  const [status, setStatus] = useState<Status>()
  const [page, setPage] = useState<Page | undefined>(initialTranscript ? "transcription" : undefined)
  const [voices, setVoices] = useState<Voice[]>([])
  const [history, setHistory] = useState<Entry[]>([])
  const [transcript, setTranscript] = useState<string | undefined>(initialTranscript)
  const [historyTab, setHistoryTab] = useState<HistoryTab>("speech")
  const [sfxHistory, setSfxHistory] = useState<SfxOutput[]>()
  const [sfxHistoryVersion, setSfxHistoryVersion] = useState(0)
  const [{ text, paragraphs }, setSpeech] = useState({ text: "", paragraphs: [] as Paragraph[], nextKey: 0 })
  const [selectedWord, setSelectedWord] = useState("")
  const [pronunciationSelection, setPronunciationSelection] = useState("")
  const [paragraphMode, setParagraphMode] = useState(false)
  const [narrationAudio, setNarrationAudio] = useState(() => new Map<string, string>())
  const [activeParagraph, setActiveParagraph] = useState<string>()
  const [exportingNarration, setExportingNarration] = useState(false)
  const [narrationDownload, setNarrationDownload] = useState<{ key: string; url: string }>()
  const [narrationExportError, setNarrationExportError] = useState("")
  const narrationDownloadLink = useRef<HTMLAnchorElement>(null)
  const [voice, setVoice] = useState("")
  const [options, setOptions] = useState(defaults)
  const [preset, setPreset] = useState("Default")
  const [query, setQuery] = useState("")
  const [oldest, setOldest] = useState(false)
  const [message, setMessage] = useState("")
  const [connectionLost, setConnectionLost] = useState(false)
  const [stopped, setStopped] = useState<StopResult>()
  const [elapsedClock, setElapsedClock] = useState(() => Date.now())
  const [editing, setEditing] = useState<Voice>()
  const [transcriptPrompt, setTranscriptPrompt] = useState<Voice>()
  const promptedVoice = useRef<string | undefined>(undefined)
  const speechEditor = useRef<HTMLTextAreaElement>(null)
  const [savingVoiceEdit, setSavingVoiceEdit] = useState(false)
  const [addingVoice, setAddingVoice] = useState(false)
  const [clearingHistory, setClearingHistory] = useState(false)
  const pref = status?.preferences ?? fallback
  const t: Translate = (fa, en) => pref.language === "fa" ? fa : en
  const { language, theme, device } = pref
  const editorOverLimit = text.length > editorCharacterLimit
  const pronunciationShortcut = status?.platform.startsWith("Darwin") ? "Option + Shift + D" : "Alt + Shift + D"
  const restartTerminal = status?.platform.startsWith("Windows") ? "PowerShell" : "Terminal"
  const canOpenTerminal = /^(Darwin|Windows) /.test(status?.platform ?? "")
  const characterLimitLabel = editorCharacterLimit.toLocaleString(pref.language)
  const setText = (next: string) => {
    setSelectedWord("")
    setSpeech(current => updateNarration(current, next))
  }
  const lastStatusRequest = useRef(0)
  const previousActiveModel = useRef<ModelId | null | undefined>(undefined)
  const refresh = async () => {
    const request = ++lastStatusRequest.current
    const next = await api<Status>("status")
    if (request !== lastStatusRequest.current) return next
    const lostModel = previousActiveModel.current && !next.active_model && next.startup_page === "setup"
    if (next.active_model || next.startup_page === "setup") previousActiveModel.current = next.active_model
    setStatus(next)
    setElapsedClock(Date.now())
    setPage(current => lostModel ? "setup" : current ?? next.startup_page ?? undefined)
    return next
  }
  const refreshItems = async () => {
    const [savedVoices, savedHistory] = await Promise.all([api<Voice[]>("voices"), api<Entry[]>("history")])
    setVoices(savedVoices)
    setHistory(savedHistory)
  }
  const showError = (error: unknown) => setMessage(error instanceof Error ? error.message : String(error))
  const modelDeletionError = (error: unknown) => {
    const detail = error instanceof ApiError ? error.detail as { code?: string } | null : null
    switch (detail?.code) {
      case "generation_busy": return t("صبر کنید تا تولید صدا تمام شود.", "Wait for generation to finish.")
      case "model_busy": return t("صبر کنید تا آماده‌سازی مدل تمام شود.", "Wait for model provisioning to finish.")
      default: return t("حذف فایل‌های مدل کامل نشد. دوباره تلاش کنید.", "Could not finish deleting the model files. Try again.")
    }
  }
  useEffect(() => {
    if (stopped) return
    void refreshItems().catch(showError)
    let ended = false
    let timer: ReturnType<typeof setTimeout>
    let generation = ""
    async function poll() {
      try {
        const next = await refresh()
        if (ended) return
        setConnectionLost(false)
        const id = next.generation.item?.id ?? ""
        if (id && id !== generation) {
          generation = id
          await refreshItems().catch(showError)
        }
      } catch {
        if (!ended) setConnectionLost(true)
      } finally {
        if (!ended) timer = setTimeout(poll, 1200)
      }
    }
    void poll()
    return () => { ended = true; clearTimeout(timer) }
  }, [stopped])
  useEffect(() => {
    document.documentElement.lang = pref.language
    document.documentElement.dir = pref.language === "fa" ? "rtl" : "ltr"
    document.documentElement.dataset.theme = pref.theme
    const title = pref.language === "fa" ? "واجین – استودیوی هوشمند گفتار فارسی" : "Vajin – Persian AI Voice Studio"
    const slogan = pref.language === "fa" ? "به واژه‌ها صدا بده." : "Give words a voice."
    document.title = title
    document.querySelector('meta[name="description"]')?.setAttribute("content", slogan)
    document.querySelector('meta[property="og:title"]')?.setAttribute("content", title)
    document.querySelector('meta[property="og:description"]')?.setAttribute("content", slogan)
  }, [pref.language, pref.theme])
  useEffect(() => {
    if (narrationDownload) return () => URL.revokeObjectURL(narrationDownload.url)
  }, [narrationDownload])

  const sfxJob = status?.sfx.job
  useEffect(() => {
    if (page !== "history" || historyTab !== "sfx" || stopped) return
    let current = true
    void api<SfxOutput[]>("v1/sfx/outputs").then(items => {
      if (current) setSfxHistory(items)
    }).catch(error => {
      if (current) showError(error)
    })
    return () => { current = false }
  }, [page, historyTab, stopped, sfxHistoryVersion, sfxJob?.id, sfxJob?.state])

  const action: Action = async (path, method = "POST", data) => {
    setMessage("")
    try {
      await api(path, method, data)
      if (path.startsWith("v1/sfx/")) await refresh()
      else await Promise.all([refresh(), refreshItems()])
      return true
    } catch (error) {
      if (method === "DELETE" && path.startsWith("models/")) {
        setMessage(modelDeletionError(error))
      } else {
        showError(error)
      }
      return false
    }
  }

  async function saveVoiceEdit(draft: Voice) {
    if (savingVoiceEdit) return
    const transcript = (draft.reference_text ?? "").trim()
    setMessage("")
    setSavingVoiceEdit(true)
    try {
      const saved = await api<Voice>(`voices/${draft.id}`, "PUT", {
        name: draft.name, description: draft.description, reference_text: transcript,
      })
      if ((saved.reference_text ?? "") !== transcript) {
        setMessage(t("متن مرجع ذخیره نشد. سرور واجین را دوباره راه‌اندازی کن و متن را در بخش صداها ذخیره کن.",
          "The transcript was not saved. Restart the Vajin server and save the transcript in Voices."))
        return
      }
      setVoices(current => current.map(item => item.id === saved.id ? saved : item))
      setEditing(undefined)
    } catch (error) {
      showError(error)
    } finally {
      setSavingVoiceEdit(false)
    }
  }

  async function deleteSoundEffect(id: string) {
    if (confirm(t("این افکت صوتی حذف شود؟", "Delete this sound effect?")) &&
        await action(`v1/sfx/outputs/${id}?confirmed=true`, "DELETE")) {
      setSfxHistoryVersion(version => version + 1)
    }
  }

  async function clearHistory(tab: HistoryTab) {
    const effects = tab === "sfx"
    if (clearingHistory || !confirm(effects
      ? t("همهٔ فایل‌های افکت صوتی و تاریخچهٔ آن‌ها حذف شوند؟ این کار قابل بازگشت نیست.",
          "Delete all sound effect files and their history? This cannot be undone.")
      : t("همهٔ فایل‌های گفتار و تاریخچهٔ آن‌ها حذف شوند؟ این کار قابل بازگشت نیست.",
          "Delete all speech files and their history? This cannot be undone."))) return
    setClearingHistory(true)
    setMessage("")
    try {
      const route = effects ? "v1/sfx/outputs?confirmed=true" : "history"
      const { failed } = await api<{ deleted: number; failed: number }>(route, "DELETE")
      if (effects) {
        setSfxHistoryVersion(version => version + 1)
        await refresh()
      } else {
        setNarrationDownload(undefined)
        setQuery("")
        await Promise.all([refresh(), refreshItems()])
      }
      if (failed) {
        const count = failed.toLocaleString(pref.language)
        setMessage(t(`${count} خروجی حذف نشد. پخش یا دانلود آن را متوقف کن و دوباره تلاش کن.`,
          `${count} audio files could not be removed. Stop any playback or downloads and try again.`))
      }
    } catch (error) {
      showError(error)
    } finally {
      setClearingHistory(false)
    }
  }

  const [omniOptions, setOmniOptions] = useState<OmniOptions>(omniDefaults)

  const generate = (draft: string, selected: string, settings: Options | OmniOptions) => {
    const reference = voices.find(item => item.id === selected)
    if (usesOmni && reference && !reference.reference_text?.trim()) {
      setTranscriptPrompt(reference)
      return
    }
    return action("generate", "POST", {
      text: draft, voice_id: selected || null, options: "num_step" in settings ? options : settings,
      omni_options: "num_step" in settings ? settings : omniOptions,
    })
  }
  const generateParagraph = async (paragraph: Paragraph) => {
    setActiveParagraph(paragraph.key)
    setMessage("")
    try {
      const { id } = await api<Status["generation"]>("generate", "POST", {
        text: paragraph.text, voice_id: voice || null, options, omni_options: omniOptions,
      })
      if (!id) throw new Error(t("شناسهٔ تولید صدا دریافت نشد.", "The generation ID is missing."))
      let job = (await api<Status>("status")).generation
      while (job.id === id && job.state === "running") {
        await new Promise(resolve => setTimeout(resolve, 1200))
        job = (await api<Status>("status")).generation
      }
      if (job.id === id && job.state === "cancelled") return
      if (job.id === id && job.error) throw new Error(job.error)
      const clip = job.id === id ? job.item : (await api<Entry[]>("history")).find(item => item.id === id)
      if (!clip) throw new Error(t("صدای این پاراگراف ساخته نشد.", "This paragraph did not produce audio."))
      setNarrationAudio(current => new Map(current).set(paragraph.key, clip.id))
      setHistory(current => [clip, ...current.filter(item => item.id !== clip.id)])
    } catch (error) {
      showError(error)
    } finally {
      setActiveParagraph(undefined)
    }
  }
  const downloadNarration = async (clips: string[]) => {
    setExportingNarration(true)
    setNarrationDownload(undefined)
    setNarrationExportError("")
    try {
      const file = await exportNarration(clips)
      if (!file.size || file.type !== "audio/wav") {
        throw new Error(t("فایل صوتی قابل دانلود دریافت نشد.", "The server did not return a downloadable WAV."))
      }
      setNarrationDownload({ key: clips.join(","), url: URL.createObjectURL(file) })
    } catch (error) {
      setNarrationExportError(error instanceof Error ? error.message : String(error))
    } finally {
      setExportingNarration(false)
    }
  }
  const reuse = (entry: Entry) => {
    setText(entry.text)
    setParagraphMode(false)
    setVoice(entry.voice_id && voices.some(item => item.id === entry.voice_id) ? entry.voice_id : "")
    setPreset("")
    if ("num_step" in entry.options) setOmniOptions(entry.options)
    else if ("temperature" in entry.options) setOptions(entry.options)
    setPage("studio")
  }
  const activeModel = status?.models.find(model => model.id === status.active_model)
  const availableModels = status?.models.filter(model => model.usable) ?? []
  const ready = Boolean(activeModel?.usable)
  const usesOmni = Boolean(activeModel?.id.startsWith("omnivoice"))
  const selectedVoice = voices.find(item => item.id === voice)
  const needsReferenceText = usesOmni && Boolean(voice) && !selectedVoice?.reference_text?.trim()
  useEffect(() => {
    if (!needsReferenceText) promptedVoice.current = undefined
    if (page === "studio" && needsReferenceText && selectedVoice && promptedVoice.current !== selectedVoice.id) {
      promptedVoice.current = selectedVoice.id
      setTranscriptPrompt(selectedVoice)
    }
  }, [needsReferenceText, page, selectedVoice])

  function insertSpeechTag(tag: string) {
    const editor = speechEditor.current
    if (!editor) return
    const { selectionStart, selectionEnd } = editor
    const next = text.slice(0, selectionStart) + tag + text.slice(selectionEnd)
    if (next.length > editorCharacterLimit) {
      setMessage(t("برای درج تگ، کمی از متن را کوتاه کن.", "Shorten the text to make room for the tag."))
      return
    }
    setMessage("")
    setText(next)
    requestAnimationFrame(() => {
      if (speechEditor.current !== editor) return
      editor.focus({ preventScroll: true })
      const caret = selectionStart + tag.length
      editor.setSelectionRange(caret, caret)
    })
  }

  const running = status?.generation.state === "running"
  const entry = status?.generation.item
  const audioById = useMemo(() => new Map(history.map(item => [item.id, item])), [history])
  const clips = paragraphs.map(paragraph => audioById.get(narrationAudio.get(paragraph.key) ?? ""))
  const clipIds = clips.flatMap(clip => clip ? [clip.id] : [])
  const downloadUrl = clipIds.length === paragraphs.length && narrationDownload?.key === clipIds.join(",")
    ? narrationDownload.url : undefined
  useEffect(() => {
    if (downloadUrl) narrationDownloadLink.current?.click()
  }, [downloadUrl])
  const filtered = history.filter(item => `${item.text} ${item.voice ?? ""}`.toLowerCase().includes(query.toLowerCase()))
  if (oldest) filtered.reverse()
  const currentPage = pages.find(item => item[0] === page)
  const description = {
    studio: t("متن فارسی را به گفتار تبدیل کن.", "Turn Persian text into speech."),
    setup: t("مدل‌ها و محیط‌های پردازش را روی این دستگاه مدیریت کن.", "Manage models and processing runtimes on this device."),
    transcription: t("صدا را به متن تبدیل کن یا متنی را که داری با صدا هماهنگ کن.", "Transcribe audio or align each word to a reference script."),
    sfx: t("افکت‌های صوتی و صداهای محیطی تولید کن.", "Generate sound effects and ambience."),
    voices: t("نمونه‌های صدای مرجع را اضافه و مدیریت کن.", "Add and manage reference recordings."),
    dictionary: "",
    history: "",
    settings: "",
  }
  return <div className="shell">
    {!page && <StartupDialog t={t} connectionLost={connectionLost} />}
    <aside className="rail">
      <div className="brand"><img className="brand-mark" src="/vajin-icon-180.png" width={42} height={42} alt="" /><div><strong>{t("واجین", "Vajin")}</strong><small>{t("به واژه‌ها صدا بده.", "Give words a voice.")}</small></div></div>
      <nav aria-label={t("بخش‌های برنامه", "Application sections")}>{pages.map(([id, fa, en, Icon]) =>
        <button key={id} disabled={!page || Boolean(stopped)} aria-current={page === id ? "page" : undefined} onClick={() => {
          if (page !== id) setSelectedWord("")
          setPage(id)
        }}><Icon size={18} weight="line-duotone" />{t(fa, en)}</button>)}</nav>
      <div className="local"><span />{t("پردازش روی این دستگاه", "On-device processing")}</div>
    </aside>
    <main>
      <div className={page && page !== "studio" ? "content content-narrow" : "content"}>
        {page !== "dictionary" && <header className={page === "voices" ? "page-header page-header-actions" : "page-header"}>
          <div>
            {currentPage && <h1>{t(currentPage[1], currentPage[2])}</h1>}
            {page && description[page] && <p>{description[page]}</p>}
          </div>
          {!stopped && page === "voices" && <Button aria-haspopup="dialog" onClick={() => setAddingVoice(true)}>
            <AddIcon size={18} />{t("افزودن صدای مرجع", "Add a reference voice")}
          </Button>}
        </header>}
        {message && <div role="alert" className="error note" dir="auto">{message}</div>}
        {page && !stopped && connectionLost && <p role="status" className="note">{t("اتصال به سرور محلی قطع شده. دوباره در حال اتصال هستیم.", "Connection to the local server was lost. Reconnecting…")}</p>}
        {stopped ? <Panel title={t("سرور متوقف شد", "Server stopped")}>
          <RestartInstructions result={stopped} terminal={restartTerminal} t={t} />
        </Panel> :
          status && page && <>
          {page === "setup" && <Setup status={status} t={t} action={action} openStudio={() => setPage("studio")} />}
          {page === "transcription" && <Transcription t={t} id={transcript} select={setTranscript}
            setup={() => {setPage("setup"); requestAnimationFrame(() => document.getElementById("transcription-models")?.scrollIntoView())}}
            />}
          {page === "sfx" && <SfxStudio status={status} t={t} action={action} openHistory={() => {
            setHistoryTab("sfx")
            setPage("history")
          }} openSetup={() => {
            setPage("setup")
            requestAnimationFrame(() => document.getElementById("sfx-models")?.scrollIntoView())
          }} />}
          {page === "dictionary" && <PronunciationPage t={t} />}
          {page === "studio" && <>
            {usesOmni && transcriptPrompt && <MissingVoiceTranscriptDialog key={transcriptPrompt.id} voice={transcriptPrompt} t={t}
              onClose={() => setTranscriptPrompt(undefined)} onEdit={() => {
                setEditing(transcriptPrompt)
                setTranscriptPrompt(undefined)
                setPage("voices")
              }} />}

            {!ready && <p className="note">{t("برای تولید صدا، راه‌اندازی را کامل کنید.", "Complete setup to generate speech.")} <Button variant="outline" onClick={() => setPage("setup")}>{t("راه‌اندازی", "Setup")}</Button></p>}
            <div className="studio-grid">
              <Panel className="editor-panel" title={t("متن گفتار", "Speech text")} icon={<EditorIcon size={18} />}>
                  <div className="editor-modes" role="group" aria-label={t("حالت ویرایش متن", "Text editor mode")}>
                    <Button variant="ghost" aria-pressed={!paragraphMode} onClick={() => setParagraphMode(false)}>{t("متن یکپارچه", "Single text")}</Button>
                    <Button variant="ghost" aria-pressed={paragraphMode} onClick={() => setParagraphMode(true)}>{t("نریشن پاراگرافی", "Paragraph narration")}</Button>
                  </div>
                  {paragraphMode && <p id="narration-hint">{t("بین پاراگراف‌ها یک سطر خالی بگذارید. صدای هر پاراگراف را در بخش‌های نریشن بسازید.", "Leave a blank line between paragraphs. Generate each paragraph in the narration sections.")}</p>}
                  <textarea ref={speechEditor} className="editor" dir="auto" aria-label={t("متن گفتار", "Speech text")} aria-describedby={paragraphMode ? "narration-hint editor-count pronunciation-hint" : "editor-count pronunciation-hint"} aria-invalid={editorOverLimit || undefined} maxLength={editorCharacterLimit} value={text}
                    onChange={event => setText(event.target.value)}
                    onSelect={event => setSelectedWord(selectedPronunciationWord(event.currentTarget))}
                    onKeyDown={event => {
                      if (event.code !== "KeyD" || !event.altKey || !event.shiftKey || event.metaKey || event.ctrlKey || event.nativeEvent.isComposing) return
                      const word = selectedPronunciationWord(event.currentTarget)
                      if (!word) return
                      event.preventDefault()
                      setPronunciationSelection(word)
                    }}
                    placeholder={t("متن فارسی را اینجا بنویسید…", "Write your Persian text here…")} />
                  {selectedWord && <div className="row">
                    <Button variant="outline" className="pronunciation-action" aria-haspopup="dialog" aria-keyshortcuts="Alt+Shift+D" onClick={() => setPronunciationSelection(selectedWord)}>
                      {t("ثبت تلفظ", "Save pronunciation")} <kbd dir="ltr" aria-hidden="true">{pronunciationShortcut}</kbd>
                    </Button>
                  </div>}
                  {pronunciationSelection && <PronunciationDialog selection={pronunciationSelection} t={t} onClose={() => setPronunciationSelection("")} />}
                  {!!activeModel?.speech_tags?.length && <SpeechTags key={activeModel.id} tags={activeModel.speech_tags} t={t} onInsert={insertSpeechTag} />}
                  <div className="spread"><span id="editor-count">{text.length.toLocaleString(pref.language)} / {characterLimitLabel} {t("نویسه", "characters")} · {text.trim().split(/\s+/).filter(Boolean).length.toLocaleString(pref.language)} {t("واژه", "words")}</span><Button variant="ghost" disabled={!text} onClick={() => setText("")}>{t("پاک کردن", "Clear")}</Button></div>
                  {editorOverLimit && <p className="error">{t(`برای تولید صدا، متن را به ${characterLimitLabel} نویسه یا کمتر برسانید.`, `Shorten the text to ${characterLimitLabel} characters or fewer to generate speech.`)}</p>}
                </Panel>
              <div className="studio-controls">
                <Panel title={t("تنظیمات صدا", "Voice controls")} icon={<SettingsIcon size={18} />}>
                  {activeModel && <p>{t("مدل فعال", "Active model")} · <bdi>{activeModel.name}</bdi></p>}
                  <div className="voice-field">
                    <label>
                      {t("صدا", "Voice")}
                      <Select value={voice} onChange={event => {
                        const selected = event.target.value
                        if (selected === "add-reference-voice") {
                          setAddingVoice(true)
                          setPage("voices")
                        }
                        else setVoice(selected)
                      }}>
                        <option value="">{t("صدای پیش‌فرض مدل", "Model default voice")}</option>
                        {voices.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
                        <option value="add-reference-voice">{t("افزودن صدای مرجع", "Add reference voice")}</option>
                      </Select>
                    </label>
                    {voice && <audio controls preload="metadata"
                      aria-label={t("پیش‌نمایش صدای مرجع", "Reference voice preview")} src={`/api/voices/${voice}/audio`} />}
                  </div>
                  {usesOmni ? <>
                    <details className="advanced">
                      <summary className="advanced-summary">{t("تنظیمات پیشرفته", "Advanced settings")}<DownIcon className="advanced-chevron" size={18} /></summary>
                      <div className="advanced-content">
                        <label>{t("گام‌های تولید", "Diffusion steps")}
                          <input type="range" dir="ltr" min={8} max={64} step={1} value={omniOptions.num_step}
                            onChange={event => setOmniOptions({ ...omniOptions, num_step: Number(event.target.value) })} />
                          <output>{omniOptions.num_step}</output>
                        </label>
                        <label>{t("سرعت گفتار", "Speaking speed")}
                          <input type="range" dir="ltr" min={0.5} max={2} step={0.05} value={omniOptions.speed}
                            onChange={event => setOmniOptions({ ...omniOptions, speed: Number(event.target.value) })} />
                          <output>{omniOptions.speed}×</output>
                        </label>
                        <label>{t("شدت هدایت مدل", "Guidance scale")}
                          <input type="range" dir="ltr" min={0} max={6} step={0.1} value={omniOptions.guidance_scale}
                            onChange={event => setOmniOptions({ ...omniOptions, guidance_scale: Number(event.target.value) })} />
                          <output>{omniOptions.guidance_scale}</output>
                        </label>
                        <label>{t("بذر تولید (اختیاری)", "Seed (optional)")}
                          <input type="number" dir="ltr" min={0} max={4294967295} step={1} value={omniOptions.seed ?? ""}
                            onChange={event => setOmniOptions({ ...omniOptions, seed: event.target.value ? Math.min(4294967295, Math.max(0, Math.trunc(Number(event.target.value)))) : null })} />
                        </label>
                        <Button variant="ghost" onClick={() => setOmniOptions(omniDefaults)}>{t("بازنشانی", "Reset")}</Button>
                      </div>
                    </details>
                  </> : <>
                    <label>{t("پیش‌تنظیم", "Preset")}<Select value={preset} onChange={event => { setPreset(event.target.value); setOptions({ ...defaults, exaggeration: presets.find(item => item[0] === event.target.value)?.[2] ?? defaults.exaggeration }) }}><option value="" disabled>{t("سفارشی", "Custom")}</option>{presets.map(([en, fa]) => <option key={en} value={en}>{t(fa, en)}</option>)}</Select></label>
                    <AdvancedSettings t={t} options={options}
                      onChange={next => { setOptions(next); setPreset("") }}
                      onReset={() => { setOptions(defaults); setPreset("Default") }} />
                  </>}
                  {running ? <Button className="w-full generate-action" variant="outline" onClick={() => action("generate/cancel")}>{t("لغو تولید", "Cancel generation")}</Button> :
                    !paragraphMode && <Button className="w-full generate-action" disabled={!ready || needsReferenceText || !text.trim() || editorOverLimit || Boolean(activeParagraph)} onClick={() => generate(text, voice, options)}><MusicIcon size={16} />{t("تولید صدا", "Generate speech")}</Button>}
                </Panel>
                <Panel title={t("راهنمای ثبت تلفظ", "Pronunciation help")} icon={<HelpIcon size={18} />}>
                  <p id="pronunciation-hint" className="pronunciation-hint">
                    {t("روی یک واژه در متن دوبار کلیک کن یا آن را انتخاب کن تا دکمهٔ «ثبت تلفظ» ظاهر شود. دکمه را بزن یا از",
                      "Double-click or select a word in the text to show the Save pronunciation button. Click it or press")}{" "}
                    <kbd dir="ltr">{pronunciationShortcut}</kbd>{t(" استفاده کن.", ".")}
                  </p>
                </Panel>
              </div>
              <Panel className="output-panel" title={paragraphMode ? t("بخش‌های نریشن", "Narration sections") : t("خروجی صدا", "Audio output")} icon={<MusicIcon size={18} />}>
                  {paragraphMode ? <NarrationOutput paragraphs={paragraphs} clips={clips} active={activeParagraph} t={t}
                    busy={running || Boolean(activeParagraph)} canGenerate={Boolean(ready) && !needsReferenceText && !editorOverLimit} exporting={exportingNarration} language={pref.language}
                    downloadUrl={downloadUrl} downloadLink={narrationDownloadLink} exportError={narrationExportError}
                    onGenerate={generateParagraph} onExport={() => downloadNarration(clipIds)} /> :
                    running ? <div role="status">
                      <p className="row"><span className="activity-spinner" aria-hidden="true" />
                        {t("در حال تولید صدا…", "Generating speech…")} · {status.generation.device?.toUpperCase()} · {Math.max(0, Math.floor(elapsedClock / 1000 - (status.generation.started ?? elapsedClock / 1000)))} s
                      </p>
                      <progress aria-label={t("وضعیت تولید صدا", "Speech generation status")} />
                    </div> : entry ?
                    <><AudioOutput entry={entry} t={t} showGenerationTime /><div className="row"><Button variant="outline" onClick={() => generate(entry.text, entry.voice_id ?? "", entry.options)}><RepeatIcon size={16} />{t("تولید دوباره", "Regenerate")}</Button><Button variant="ghost" onClick={() => { if (confirm(t("این خروجی حذف شود؟", "Delete this audio?"))) void action(`history/${entry.id}`, "DELETE") }}>{t("حذف", "Delete")}</Button></div></> :
                    <div className="empty-state"><MusicIcon size={24} /><p>{t("خروجی پس از تولید در اینجا نمایش داده می‌شود.", "Generated audio appears here.")}</p></div>}
                  {!paragraphMode && status.generation.error && <p className="error" dir="auto">{status.generation.error}</p>}
                </Panel>
            </div>
          </>}
          {page === "voices" && <>
            {addingVoice && <ReferenceVoiceDialog t={t} language={pref.language} runtimeReady={ready || status.runtime.state === "ready"}
              onClose={() => setAddingVoice(false)} onSave={saved => setVoices(current => [saved, ...current.filter(item => item.id !== saved.id)])} />}
            <div className="stack">
              {voices.length === 0 && <div className="empty-state"><VoiceIcon size={24} /><p>{t("هنوز صدایی ذخیره نشده است.", "No voices saved yet.")}</p></div>}
              {voices.map(item => <Panel key={item.id} className="saved-voice-panel" title={item.name}>
                {editing?.id === item.id ? <form onSubmit={event => {
                  event.preventDefault()
                  void saveVoiceEdit(editing)
                }}>
                  <fieldset className="stack" disabled={savingVoiceEdit}>
                    <label>{t("نام صدا", "Voice name")}<input value={editing.name} onChange={event => setEditing({ ...editing, name: event.target.value })} required maxLength={80} /></label>
                    <label>{t("توضیحات", "Description")}<input value={editing.description} onChange={event => setEditing({ ...editing, description: event.target.value })} maxLength={400} /></label>
                    <ReferenceTranscriptField t={t} value={editing.reference_text ?? ""}
                      onChange={reference_text => setEditing({ ...editing, reference_text })} />
                    <div className="row"><Button type="submit">{t("ذخیره", "Save")}</Button><Button variant="ghost" onClick={() => setEditing(undefined)}>{t("لغو", "Cancel")}</Button></div>
                  </fieldset>
                </form> : item.description && <p>{item.description}</p>}
                <audio controls preload="none" src={`/api/voices/${item.id}/audio`}
                  aria-label={t(`پخش صدای ${item.name}`, `Play ${item.name}`)} />
                <div className="row">
                  <Button variant="outline" onClick={() => { promptedVoice.current = undefined; setVoice(item.id); setPage("studio") }}>{t("استفاده در استودیو", "Use in Studio")}</Button>
                  <Button variant="ghost" disabled={savingVoiceEdit || editing?.id === item.id} onClick={() => setEditing(item)}>{t("ویرایش", "Edit")}</Button>
                  <Button variant="ghost" onClick={async () => { if (confirm(t("این صدا حذف شود؟", "Delete this voice?")) && await action(`voices/${item.id}`, "DELETE") && voice === item.id) setVoice("") }}>{t("حذف", "Delete")}</Button>
                </div>
              </Panel>)}
            </div>
          </>}
          {page === "history" && <>
            <div className="row spread history-toolbar">
              <div className="editor-modes" role="tablist" aria-label={t("نوع تاریخچه", "History type")}>
                {tabs.map(tab => <Button key={tab} role="tab" id={`history-tab-${tab}`}
                  aria-controls={`history-panel-${tab}`} aria-selected={historyTab === tab}
                  tabIndex={historyTab === tab ? 0 : -1} variant="ghost" onClick={() => setHistoryTab(tab)}
                  onKeyDown={event => {
                    let next: HistoryTab
                    if (event.key === "Home") next = "speech"
                    else if (event.key === "End") next = "transcription"
                    else if (event.key === "ArrowLeft" || event.key === "ArrowRight") next = tabs[(tabs.indexOf(tab) + (event.key === "ArrowRight" ? 1 : 2)) % 3]
                    else return
                    event.preventDefault()
                    setHistoryTab(next)
                    document.getElementById(`history-tab-${next}`)?.focus()
                  }}>
                  {tab === "speech" ? t("تاریخچهٔ گفتار", "Speech history") : tab === "sfx" ? t("افکت صوتی", "Sound Effects") : t("تبدیل صوت به متن", "Transcription")}
                </Button>)}
              </div>
              {historyTab !== "transcription" && <Button variant="outline" className="clear-history"
                disabled={clearingHistory || (historyTab === "speech" ? !history.length || running : !sfxHistory?.length || sfxJob?.state === "running")}
                onClick={() => void clearHistory(historyTab)}>
                {clearingHistory ? t("در حال حذف…", "Deleting…") : historyTab === "speech"
                  ? t("حذف همهٔ خروجی‌های گفتار", "Delete all speech audio")
                  : t("حذف همهٔ افکت‌های صوتی", "Delete all sound effects")}
              </Button>}
            </div>
            <div id="history-panel-speech" role="tabpanel" aria-labelledby="history-tab-speech"
              hidden={historyTab !== "speech"}>
              {historyTab === "speech" && <>
                <div className="row search"><label>{t("جست‌وجو", "Search")}<input value={query} onChange={event => setQuery(event.target.value)} /></label><label>{t("ترتیب", "Sort")}<Select value={oldest ? "old" : "new"} onChange={event => setOldest(event.target.value === "old")}><option value="new">{t("جدیدترین", "Newest")}</option><option value="old">{t("قدیمی‌ترین", "Oldest")}</option></Select></label></div>
                <div className="stack">
                  {!filtered.length && <div className="empty-state"><HistoryIcon size={24} /><p>{query ? t("نتیجه‌ای پیدا نشد.", "No matching results.") : t("هنوز خروجی‌ای ذخیره نشده است.", "No generated audio yet.")}</p></div>}
                  {filtered.map(item => <Panel key={item.id} title={item.voice || t("صدای پیش‌فرض", "Default voice")}>
                    <p>{new Date(item.created).toLocaleString(pref.language)} · {item.elapsed.toFixed(1)} s · <bdi>{item.model_id?.startsWith("omnivoice") ? `OmniVoice ${item.model}` : item.model_id?.startsWith("fish-s2-pro") ? `Fish Audio ${item.model}` : `Chatterbox V${item.model}`}</bdi></p>
                    <details><summary>{t("متن و تنظیمات", "Text and settings")}</summary><p dir="auto" className="original">{item.text}</p><pre dir="ltr">{JSON.stringify(item.model_id?.startsWith("fish-s2-pro") ? { seed: item.options.seed } : item.options, null, 2)}</pre></details>
                    <AudioOutput entry={item} t={t} />
                    <div className="row"><Button variant="outline" onClick={() => reuse(item)}>{t("باز کردن در استودیو", "Reuse in Studio")}</Button>
                      <Button variant="outline" disabled={!ready || running || Boolean(item.voice_id && !voices.some(saved => saved.id === item.voice_id))} onClick={() => { reuse(item); void generate(item.text, item.voice_id ?? "", item.options) }}>{t("تولید دوباره", "Regenerate")}</Button>
                      <Button variant="ghost" onClick={() => { if (confirm(t("این خروجی حذف شود؟", "Delete this audio?"))) void action(`history/${item.id}`, "DELETE") }}>{t("حذف", "Delete")}</Button></div>
                  </Panel>)}
                </div>
              </>}
            </div>
            {historyTab === "transcription" && <TranscriptHistory t={t} open={id => {setTranscript(id); setPage("transcription")}} reset={() => setTranscript(undefined)} />}
            <div id="history-panel-sfx" role="tabpanel" aria-labelledby="history-tab-sfx" hidden={historyTab !== "sfx"}>
              {historyTab === "sfx" && <SfxHistory outputs={sfxHistory} status={status} t={t}
                clearing={clearingHistory} onDelete={deleteSoundEffect} />}
            </div>
          </>}
          {page === "settings" && <>

            <div className="stack settings-panels">
              <Panel title={t("ظاهر و زبان", "Appearance and language")} icon={<GlobeIcon size={18} />}>
                <label>{t("زبان", "Language")}<Select value={pref.language} onChange={event => action("preferences", "PUT", { theme, device, language: event.target.value })}><option value="fa">فارسی</option><option value="en">English</option></Select></label>
                <label>{t("پوسته", "Theme")}<Select value={pref.theme} onChange={event => action("preferences", "PUT", { language, device, theme: event.target.value })}><option value="system">{t("سیستم", "System")}</option><option value="light">{t("روشن", "Light")}</option><option value="dark">{t("تیره", "Dark")}</option></Select></label>
              </Panel>
              <Panel title={t("مدل و پردازش", "Model and processing")} icon={<ChipIcon size={18} />}>
                <label>{t("مدل گفتار", "Speech model")}
                  <Select value={status.active_model ?? ""} disabled={availableModels.length < 2}
                    onChange={event => action("preferences", "PUT", { language, theme, device, model_id: event.target.value as ModelId })}>
                    {!status.active_model && <option value="">{t("مدلی نصب نشده است", "No model installed")}</option>}
                    {availableModels.map(model => <option key={model.id} value={model.id}>{modelLabel(model, status, t)}</option>)}
                  </Select>
                </label>
                {activeModel && (() => {
                  const devices = usesOmni
                    ? [activeModel.processing_device ?? "cpu"]
                    : status.runtime.devices.filter(item => item !== "auto")
                  const label = t("دستگاه پردازش", "Processing device")
                  if (devices.length === 0) return null
                  if (devices.length === 1) return <p>{label} · <bdi>{devices[0].toUpperCase()}</bdi></p>
                  return <label>{label}
                    <Select value={devices.includes(device) ? device : "auto"}
                      onChange={event => action("preferences", "PUT", { language, theme, device: event.target.value })}>
                      <option value="auto">{t("خودکار", "Auto")}</option>
                      {devices.map(item => <option key={item} value={item}>{item.toUpperCase()}</option>)}
                    </Select>
                  </label>
                })()}
              </Panel>
              <Panel title={t("سازنده", "Creator")} icon={<VoiceIcon size={18} />}>
                <div className="row spread">
                  <strong>{t("با ماهان بساز", "Build with Mahan")}</strong>
                  <a href="https://www.youtube.com/channel/UCjZrmGq81L2otaxe0NCAhZQ" target="_blank" rel="noreferrer">
                    {t("کانال یوتیوب", "YouTube channel")}
                  </a>
                </div>
              </Panel>
              <Panel title={t("داده‌ها و برنامه", "Data and application")} icon={<DatabaseIcon size={18} />}>
                <p className="path" dir="ltr">{status.data}</p>
                <p>{t("واجین – استودیوی هوشمند گفتار فارسی", "Vajin – Persian AI Voice Studio")} · <bdi>{status.version}</bdi></p>
                <div className="row application-actions" dir="ltr"><a dir="auto" href={usesOmni ? activeModel?.source_url ?? "https://huggingface.co/k2-fsa/OmniVoice" : "https://huggingface.co/ramin-mahmoodi/Chatterbox-Persian-Expressive"} target="_blank" rel="noreferrer">{t("منبع و مجوز مدل", "Model source and license")}</a>
                  <div dir={language === "fa" ? "rtl" : "ltr"}><StopServerButton terminal={canOpenTerminal ? restartTerminal : undefined} onStop={setStopped} t={t} /></div>
                </div>
              </Panel>
            </div>
          </>}
        </>}
      </div>
    </main>
  </div>
}

createRoot(document.getElementById("root")!).render(<App />)
