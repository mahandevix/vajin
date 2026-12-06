import { useEffect, useRef, useState, type FormEvent } from "react"
import { api, ApiError, type Prefs, type Voice } from "./api"
import { Button } from "./ui"

export function ReferenceTranscriptField({ t, value, onChange }: {
  t: (fa: string, en: string) => string
  value?: string
  onChange?: (value: string) => void
}) {
  return <label>
    {t("متن دقیق صدای مرجع", "Reference recording transcript")}
    <textarea name="reference_text" dir="auto" rows={3} maxLength={4000} value={value}
      onChange={onChange && (event => onChange(event.target.value))} />
    <small>{t("برای استفاده از این صدا در OmniVoice، متن همان فایل صوتی را بنویس.",
      "To use this voice with OmniVoice, enter the exact words spoken in the recording.")}</small>
  </label>
}

export function MissingVoiceTranscriptDialog({ voice, t, onEdit, onClose }: {
  voice: Voice
  t: (fa: string, en: string) => string
  onEdit: () => void
  onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const node = dialog.current
    node?.showModal()
    return () => node?.close()
  }, [])

  return <dialog ref={dialog} className="form-dialog" aria-labelledby="missing-transcript-title"
    aria-describedby="missing-transcript-description" onCancel={event => { event.preventDefault(); onClose() }}>
    <h2 id="missing-transcript-title">{t("صدای مرجع به متن نیاز دارد", "This reference voice needs a transcript")}</h2>
    <p id="missing-transcript-description">{t(
      `برای استفاده از «${voice.name}» با OmniVoice، در بخش صداها متن دقیق همان فایل صوتی را وارد و ذخیره کن.`,
      `To use “${voice.name}” with OmniVoice, save the exact words spoken in its recording in Voices.`,
    )}</p>
    <div className="row">
      <Button onClick={onEdit}>{t("ویرایش صدا", "Edit voice")}</Button>
      <Button variant="outline" onClick={onClose}>{t("بعداً", "Later")}</Button>
    </div>
  </dialog>
}

export function ReferenceVoiceDialog({ t, language, runtimeReady, onSave, onClose }: {
  t: (fa: string, en: string) => string
  language: Prefs["language"]
  runtimeReady: boolean
  onSave: (voice: Voice) => void
  onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [referencePreview, setReferencePreview] = useState("")
  const [voiceError, setVoiceError] = useState("")
  const [savingVoice, setSavingVoice] = useState(false)

  useEffect(() => { dialog.current?.showModal() }, [])
  useEffect(() => () => { if (referencePreview) URL.revokeObjectURL(referencePreview) }, [referencePreview])

  async function saveVoice(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (savingVoice) return
    const form = event.currentTarget
    setVoiceError("")
    setSavingVoice(true)
    try {
      const saved = await api<Voice>("voices", "POST", new FormData(form))
      onSave(saved)
      dialog.current?.close()
    } catch (error) {
      const detail = error instanceof ApiError ? error.detail as { code?: string; seconds?: number } | null : null
      switch (detail?.code) {
        case "voice_duration": {
          const duration = detail.seconds?.toLocaleString(language, { maximumFractionDigits: 2 })
          setVoiceError(t(`مدت فایل ${duration} ثانیه است. یک نمونهٔ ۵ تا ۳۰ ثانیه‌ای وارد کن.`, `The recording is ${duration} seconds. Choose a 5–30 second clip.`))
          break
        }
        case "voice_silent":
          setVoiceError(t("فایل انتخاب‌شده صدای قابل‌تشخیص ندارد.", "No audible sound was found in the recording."))
          break
        case "voice_format":
          setVoiceError(t("فایل باید نرخ نمونه‌برداری ۸ تا ۹۶ کیلوهرتز و حداکثر ۸ کانال داشته باشد.", "Use a recording at 8–96 kHz with up to 8 channels."))
          break
        case "voice_decode":
          setVoiceError(t("فایل خوانده نشد. یک فایل صوتی سالم با فرمت WAV، MP3، FLAC یا OGG وارد کن.", "The file could not be read. Choose a valid WAV, MP3, FLAC, or OGG recording."))
          break
        case "voice_form":
          setVoiceError(t("نام صدا را وارد کن و اجازهٔ استفاده از نمونه را تأیید کن.", "Enter a name and confirm permission to use the recording."))
          break
        default:
          setVoiceError(error instanceof Error ? error.message : String(error))
      }
    } finally {
      setSavingVoice(false)
    }
  }

  return <dialog ref={dialog} className="form-dialog" aria-labelledby="reference-voice-title" onClose={onClose}
    onCancel={event => { if (savingVoice) event.preventDefault() }}>
    <div className="spread">
      <h2 id="reference-voice-title">{t("افزودن صدای مرجع", "Add a reference voice")}</h2>
      <Button variant="ghost" disabled={savingVoice} onClick={() => dialog.current?.close()}>{t("بستن", "Close")}</Button>
    </div>
    <p>{t("از فایل‌هایی استفاده کن که اجازهٔ استفاده از صدای ضبط‌شده را داری.", "Use recordings you have permission to use.")}</p>
    <form className="stack" onSubmit={saveVoice}>
      <label>{t("نام صدا", "Voice name")}<input name="name" required maxLength={80}/></label>
      <label>{t("توضیحات", "Description")}<input name="description" maxLength={400}/></label>
      <label>{t("نمونهٔ صوتی", "Reference recording")}<input name="audio" type="file" accept=".wav,.mp3,.flac,.ogg" required onChange={event => { const file = event.target.files?.[0]; setReferencePreview(file ? URL.createObjectURL(file) : "") }} /></label>
      {referencePreview && <audio controls src={referencePreview} />}
      <ReferenceTranscriptField t={t} />
      <p>{t("WAV، MP3، FLAC یا OGG، از ۵ تا ۳۰ ثانیه و حداکثر ۲۵ مگابایت.", "WAV, MP3, FLAC, or OGG, 5–30 seconds and up to 25 MB.")}</p>
      <label className="check"><input name="consent" type="checkbox" required value="true" />{t("برای استفاده از این صدا اجازه دارم.", "I have permission to use this voice.")}</label>
      {voiceError && <p className="error" role="alert" dir="auto">{voiceError}</p>}
      <Button type="submit" disabled={savingVoice || !runtimeReady}>
        {savingVoice ? t("در حال ذخیره…", "Saving…") : t("ذخیرهٔ صدا", "Save voice")}
      </Button>
    </form>
  </dialog>
}
