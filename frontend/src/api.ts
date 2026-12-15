export type Page = "setup" | "studio" | "sfx" | "transcription" | "voices" | "dictionary" | "history" | "settings"
export type ModelId = "chatterbox" | "omnivoice" | "omnivoice-onnx-int4" | "omnivoice-onnx-int8" | "omnivoice-onnx-fp16"
  | `omnivoice-mlx-${"int4" | "int8" | "bf16" | "fp32"}`
export type OmniOptions = { num_step: number; speed: number; guidance_scale: number; seed: number | null }
export type Prefs = { language: "fa" | "en"; theme: "system" | "dark" | "light"; device: string; model_id?: ModelId | null }
export type Options = { exaggeration: number; temperature: number; cfg_weight: number; repetition_penalty: number; seed: number | null }
export type Voice = { id: string; name: string; description: string; duration: number; reference_text?: string }
export type Entry = { id: string; text: string; created: string; duration: number; elapsed: number; voice_id: string | null; voice: string | null; model: string; model_id?: string; device: string; options: Options | OmniOptions }
export type SpeechModel = {
  id: ModelId; name: string; version: string; directory: string; ready: boolean; supported: boolean; usable: boolean; installed: boolean
  speech_tags?: string[]
  runtime?: "onnx" | "torch" | "mlx"
  variant?: string
  memory_bytes?: number
  benchmark?: { elapsed: number; duration: number; peak_rss_bytes?: number; peak_gpu_bytes?: number }
  source_url?: string
  processing_device?: string
  files: { name: string; url: string }[]
  download_bytes: number; required_bytes: number; free_bytes: number
  download_progress?: { saved: number; total: number }
  job: { state: string; error?: string; file?: string; phase?: string; speed?: number }
}
export type SfxModelId = "sa3-mlx" | "sa3-cpu"
export type SfxModel = {
  id: SfxModelId; name: string; engine: string; supported: boolean; ready: boolean; installed: boolean; engine_installed: boolean
  max_seconds: number; license_url: string; download_bytes: number; required_bytes: number; free_bytes: number
  download_progress: { saved: number; total: number }
  job: { state: string; phase?: string; file?: string; error?: string; speed?: number }
}
export type SfxOutput = { id: string; model_id?: SfxModelId; prompt: string; duration: number; seed: number; elapsed: number }
export type SfxJob = {
  id?: string; state: "idle" | "running" | "completed" | "cancelled" | "failed"
  error?: string; output?: SfxOutput
}
export type Status = {
  token: string; platform: string; python: string; data: string; version: string
  startup_page: "setup" | "studio" | null
  runtime_installation: {
    packages: string[]; python_supported: string; python_installer_version: string
    estimate: { download_mb: [number, number]; workspace_gb: number; python_installer_mb: number } | null
  }
  active_device: string | null; preferences: Prefs
  sfx: {
    models: SfxModel[]; selected_model: SfxModelId | null; recommended_model: SfxModelId | null
    job: SfxJob; latest_output?: SfxOutput | null
  }
  runtime: { state: string; devices: string[]; error?: string }
  models: SpeechModel[]
  active_model: ModelId | null
  recommended_model: ModelId | null
  hardware: { system: string; architecture: string; logical_cpus: number | null; memory_bytes: number | null
    memory_pressure?: "normal" | "warning" | "critical" | null
  }
  generation: { state: string; id?: string; checked?: boolean; testing?: boolean; item?: Entry; started?: number; device?: string; error?: string; model_id?: ModelId }
}

let token = ""

export class ApiError extends Error {
  constructor(message: string, readonly detail: unknown, readonly status: number) {
    super(message)
  }
}

async function request(path: string, method: string, data?: FormData | object): Promise<Response> {
  const headers: Record<string, string> = {}
  if (method !== "GET") headers["x-studio-token"] = token
  if (data && !(data instanceof FormData)) headers["Content-Type"] = "application/json"
  const response = await fetch(`/api/${path}`, {
    method, headers, body: data instanceof FormData ? data : data ? JSON.stringify(data) : undefined,
  })
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    const detail = error?.detail
    throw new ApiError(typeof detail === "string" ? detail : (detail?.message ?? detail?.[0]?.msg ?? `HTTP ${response.status}`), detail, response.status)
  }
  return response
}

export async function api<T = unknown>(path: string, method = "GET", data?: FormData | object): Promise<T> {
  const response = await request(path, method, data)
  const value = await response.json()
  if (path === "status") token = value.token
  return value
}

export async function exportNarration(clips: string[]): Promise<Blob> {
  const response = await request("narration/export", "POST", { clips })
  return response.blob()
}
