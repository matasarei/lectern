export type Tier = "below_minimum" | "minimum" | "recommended" | "comfortable";
export type Role = "main" | "ocr" | "ocr.hand" | "code" | "image" | "translate" | "voice" | "layout";
/** What a model can be chosen for in Models & memory: a role, or cleanup of scanned pages
 * ("clean"), which a chat model does and which is leased as the chat role's. */
export type ChoiceRole = Role | "clean";

export interface Gpu {
  vendor: "nvidia" | "apple" | "amd" | "intel";
  name: string;
  memory_total: number;
  memory_free: number | null;
  unified: boolean;
  shared: boolean; // an integrated GPU on a PC: what it uses is system RAM
  cuda_driver: string | null;
}

export interface SystemReport {
  hardware: {
    os: "linux" | "macos" | "windows";
    arch: string;
    cpu: string;
    cpu_cores: number;
    ram_total: number;
    ram_available: number;
    gpus: Gpu[];
    gpu_budget: number;
  };
  tier: Tier;
  disk_free: number;
  sandbox: SandboxStatus;
}

export interface SandboxStatus {
  runtime: "podman" | "docker" | null;
  version: string | null;
  engine_running: boolean;
}

export type DownloadStatus =
  | "none"
  | "queued"
  | "downloading"
  | "verifying"
  | "done"
  | "failed"
  | "paused";

export interface DownloadState {
  model_id: string;
  status: DownloadStatus;
  bytes_done: number;
  bytes_total: number;
  rate: number;
  error: string | null;
}

export interface CatalogModel {
  id: string;
  title: string;
  quant: string;
  roles: Role[];
  size: number;
  licence: string;
  licence_notice: boolean;
  notes: string | null;
  repo: string;
  format: "gguf" | "mlx";
  /** An MLX build: the id of the model it runs in place of, on a Mac with MLX switched on. */
  replaces: string | null;
  /** Listed for this computer's tier. One that isn't can still be chosen, with a warning. */
  suits_tier: boolean;
  download: DownloadState;
  /** What of it is on disk, or null. No revision: a download that isn't finished, or files
   * that weren't downloaded through Lectern. */
  installed: { revision: string | null; at: string | null; bytes: number } | null;
  /** The roles that use it now. */
  used_by: ChoiceRole[];
  /** The catalog pins a newer revision than the one on disk. */
  update_available: boolean;
  /** That update, while it runs or after it failed. */
  update: UpdateState | null;
}

export interface UpdateState {
  model_id: string;
  /** checking: what's on disk against the new version; updating: fetching what differs;
   * waiting: all fetched, for the model to be free. */
  status: "checking" | "updating" | "waiting" | "failed";
  bytes_done: number;
  bytes_total: number;
  rate: number;
  error: string | null;
}

export interface ModelsResponse {
  tier: Tier;
  /** The model recommended for each role on this computer. It follows the hardware. */
  defaults: Partial<Record<ChoiceRole, string>>;
  /** The model each role uses: the recommended one, unless another was chosen. */
  chosen: Partial<Record<ChoiceRole, string>>;
  /** The models each can be given, as catalog ids. */
  choices: Partial<Record<ChoiceRole, string[]>>;
  models: CatalogModel[];
  /** Folders in the models directory that no catalog model owns. */
  unlisted: { name: string; bytes: number }[];
}

/** A model the chat can be given, as first-run lists it. */
export interface FirstRunModel {
  id: string;
  title: string;
  quant: string;
  size: number;
  licence: string;
  /** The default for this computer's hardware. */
  recommended: boolean;
  /** Listed for this computer's tier; one that isn't may be slow or not load. */
  suits_tier: boolean;
  download: DownloadState;
  /** The same model in MLX's format: it runs in the model's place with MLX switched on. */
  mlx_build: {
    id: string;
    title: string;
    size: number;
    licence: string;
    download: DownloadState;
  } | null;
}

export interface FirstRun {
  step: "hardware" | "download" | "done";
  /** The model the chat uses: the recommended one unless another was chosen. */
  chat_model: FirstRunModel;
  chat_models: FirstRunModel[];
  /** MLX on this computer: an Apple Silicon Mac, installed, and switched on. */
  mlx: { supported: boolean; available: boolean; enabled: boolean };
  /** The llama.cpp build for this machine; null where there's none to download. */
  engine: EngineState | null;
  can_finish: boolean;
}

export interface EngineState {
  variant: string;
  status: "none" | "downloading" | "done" | "failed";
  bytes_done: number;
  bytes_total: number;
  rate: number; // bytes per second, 0 when unknown
  stalled: boolean; // no bytes for 30 s
  error: string | null;
}

/** What a model is loaded as: a role, or a role and a model by name ("main@qwen3.5-9b",
 * OCR cleanup's copy of the chat model while the chat runs on its MLX build). */
export type LeaseKey = Role | `${Role}@${string}`;

export interface Resident {
  role: LeaseKey;
  model_id: string;
  bytes: number;
  ctx: number;
  kv_type: string;
  on_gpu: boolean;
  leases: number;
  status: "loaded" | "crashed";
  pid: number;
}

export interface RuntimeState {
  tier: Tier;
  budget: number;
  unified: boolean;
  shared: boolean; // the GPU's memory is system RAM, so a model is fitted to what's free
  used: number;
  swaps: number;
  waiting: number;
  residents: Resident[];
  /** What a wait is for when it isn't a model in use. */
  activity: RuntimeActivity | null;
  /** A job waiting for the chat: resume_in seconds of the idle window, or null until the
   * chat's reply ends. */
  hold: { role: Role; resume_in: number | null } | null;
}

export type RuntimeActivity =
  | { kind: "engine"; variant: string; done: number; total: number }
  | { kind: "loading"; role: Role; model_id: string };

export interface RuntimeSettingsValues {
  mlx_enabled: boolean;
  when_models_dont_fit: "swap_between_phases" | "keep_one_loaded";
  chat_during_job: "pause_job_after_current_item" | "chat_waits";
}

export interface RuntimeSettings {
  values: RuntimeSettingsValues;
  implemented: Record<"when_models_dont_fit" | "chat_during_job", string[]>;
  /** MLX runs only on Apple Silicon Macs; the switch is hidden elsewhere. */
  mlx_supported: boolean;
  /** And only where MLX is installed: without it the switch shows, off and disabled. */
  mlx_available: boolean;
}

export type CardKind = "allow" | "retry";

/** Why a card ended unanswered: the person's Stop, or Lectern shutting down. */
export type CutOff = "stopped" | "shutdown";

/** A card no longer waiting, kept with its chat to draw under its call. Cards from before
 * they kept their question and kind have neither. */
export interface StoredCard {
  confirmation_id: number;
  call_id: string;
  name: string;
  text: string | null;
  kind: CardKind | null;
  status: "approved" | "declined" | "cancelled";
  reason: CutOff | null;
}

// --- languages (the translate module) ---------------------------------------------------

/** A model a language can be given on this computer (GET /api/languages). */
export interface LanguageOption {
  id: string;
  title: string;
  size: number;
  licence: string;
  /** A restricted licence: it has to be read and accepted before the download. */
  licence_notice: boolean;
  /** What the licence limits, in a sentence; null for an open licence. */
  notes: string | null;
  /** chrF into and out of English, measured (`lectern dev translate-check`): higher is better.
   * Null: not measured for this language (a model the language has, no longer offered). */
  score: number | null;
  /** The best results of the options. */
  best: boolean;
  /** The best of the options with an open licence. */
  open_licence: boolean;
  /** False: the language's own model, no longer offered on this computer; `not_offered` says
   * why. It is still the language's, and can be downloaded again. */
  offered: boolean;
  /** Null: offered. Else why not: a newer version replaces it (`newer`, when this language is
   * offered that one), it's more than this computer is meant for, or it isn't measured
   * translating the language better than the chat model. */
  not_offered: {
    reason: "superseded" | "tier" | "chat_model";
    newer: { id: string; title: string } | null;
  } | null;
  download: DownloadState;
}

export interface Language {
  /** ISO 639-1 (or 639-3 where there's no two-letter code); the page names it. */
  code: string;
  /** Null: not added. `previous` translates until `model` is on disk. */
  added: { model: string; previous: string | null } | null;
  /** Best first. None: the chat model translates it as well as anything this computer runs. */
  options: LanguageOption[];
  /** How well the chat model translates it, which every option beats; null: not measured. */
  chat_score: number | null;
}

export interface LanguagesResponse {
  tier: Tier;
  /** The chat model the options were measured against. */
  chat_model: string | null;
  languages: Language[];
}

// --- voices (the voice module) -----------------------------------------------------------

/** A voice that speaks a language (GET /api/voice). */
export interface VoiceOption {
  id: string;
  title: string;
  quant: string;
  size: number;
  licence: string;
  /** A restricted licence: it has to be read and accepted before the download. */
  licence_notice: boolean;
  /** What the licence limits, in a sentence; null for an open licence. */
  notes: string | null;
  /** The language's voice when an admin picked none. */
  default: boolean;
  installed: boolean;
  download: DownloadState;
}

export interface VoiceLanguage {
  /** ISO 639-1; the page names it. */
  code: string;
  /** The voice it speaks with now. */
  voice: string;
  /** The voice an admin picked; null: the default. */
  chosen: string | null;
  voices: VoiceOption[];
}

export interface VoicesResponse {
  languages: VoiceLanguage[];
}

export interface WebSettings {
  values: { enabled: boolean };
  /** Whether an admin set a Brave Search API key. The key itself is never sent. */
  brave_key: boolean;
  /** Where searches go, in the order they're tried; pages opened go to their own sites. */
  hosts: string[];
}

// --- projects ------------------------------------------------------------------------

export interface Project {
  id: number;
  name: string;
  folder: string;
  created_at: string | null;
  first_chat_id?: number | null;
}

export interface SessionSummary {
  id: number;
  kind: "chat" | "ocr";
  title: string;
  messages: number;
  // An OCR session's pages, where its job stands, its output folder and its Document
  // (version 0: none yet; figures are its image regions); null for a chat.
  ocr: {
    pages: number;
    status: OcrStatus;
    folder: string;
    document_version: number;
    open_doubts: number;
    figures: number;
    failed_pages: number[]; // read or cleanup failed: their text isn't final
    clear: boolean; // done, every page cleaned, no question open: what a queued export waits for
  } | null;
  created_at: string;
  updated_at: string;
}

export interface Artifact {
  id: number;
  name: string;
  kind: "imported" | "generated";
  mime: string;
  size: number;
  text: "none" | "indexed" | "failed";
  text_note: string | null;
  /** How the file tab shows it (`lectern.projects.preview`); null: it can't. */
  preview: "markdown" | "text" | "html" | "image" | "pdf" | "document" | "legacy" | null;
  from: {
    kind: "import" | "session" | "artifact";
    id: number | null;
    note: string | null;
    title: string | null;
  };
  created_at: string;
  modified_at: string;
}

export interface ProjectItems {
  sessions: SessionSummary[];
  artifacts: Artifact[];
}

export interface SearchHit {
  artifact_id: number;
  name: string;
  ref: string;
  heading: string;
  snippet: string;
}

export interface Tab {
  kind: "session" | "artifact" | "document"; // a document tab's id is its OCR session's
  id: number;
  page?: number; // an OCR tab: the page to show when it opens (never saved)
  questions?: boolean; // an OCR tab: open at its first open question instead (never saved)
}

export interface Tabs {
  open: Tab[];
  active: Tab | null; // null: Overview
}

// --- chat ----------------------------------------------------------------------------

export interface ToolCall {
  id: string;
  type: "function";
  function: { name: string; arguments: string };
}

export interface ChatMessage {
  id: number;
  role: "user" | "assistant" | "tool";
  content: string;
  tool_calls: ToolCall[] | null;
  tool_call_id: string | null;
  tool_name: string | null;
  attachments: { id: number; name: string | null }[];
  refs: MessageRef[]; // what a tool result pointed at (an OCR session ocr.start began)
  created_at: string;
}

export interface Chat {
  id: number;
  kind: "chat";
  title: string;
  state: "idle" | "running" | "waiting";
  messages: ChatMessage[];
  pending: { confirmation_id: number; call_id: string; name: string }[];
  cards: StoredCard[]; // answered, or cut off by Stop or a shutdown
  pinned: { id: string; kind: "instruction" | "fact"; text: string }[];
  // Waiting for an OCR session to finish. tool "": a notice (a message when it ends), not a step.
  followups: { id: string; label: string; ocr_session_id: number; tool: string; what: string }[];
  // Messages up to `upto` reach the model only as the summary.
  summary: { upto: number; version: number; messages: number };
}

export interface ToolRef {
  kind: "artifact" | "session";
  id: number;
  name: string;
  ref: string | null;
  hold?: boolean; // on the session of a message saying its exports wait for the Document
}

/** On a `translate` result the chat model translated: a language worth adding, which has a
 * model made for translation on this computer. */
export interface LanguageRef {
  kind: "language";
  code: string;
}

/** What a stored message or a tool result points at. */
export type MessageRef = ToolRef | LanguageRef;

export const isToolRef = (ref: MessageRef): ref is ToolRef => ref.kind !== "language";

/** What the chat's event stream sends. Every event also has `seq`. */
/** /api/projects/{id}/events: a tab one of the project's chats opened. Live only. */
export type ProjectEvent =
  | { type: "replayed"; seq: number }
  | { type: "open_tab"; seq: number; session_id: number; tab: Tab };

export type ChatEvent = { seq: number } & (
  | { type: "turn"; status: "running"; message_id: number; text: string; attachments: number[] }
  | { type: "turn"; status: "running"; followup: string } // a follow-up's turn: no message
  | { type: "turn"; status: "done" | "error" | "stopped" }
  | { type: "model"; model_id: string; ctx: number }
  /** A model call waits for room in the model's context, which the chats at once share. */
  | { type: "queue"; waiting: boolean }
  | { type: "usage"; parts: Record<string, number>; budget: number }
  | { type: "context"; left_out: number; released: number; stubbed_files: string[] }
  | { type: "delta"; text: string }
  | { type: "assistant"; message_id: number; tool_calls: ToolCall[] }
  | { type: "tool"; call_id: string; name: string; arguments: string }
  | {
      type: "confirm";
      confirmation_id: number;
      call_id: string;
      name: string;
      text: string;
      /** Which buttons: Run / Cancel, or Try again / Stop. Older servers send none. */
      kind?: CardKind;
      /** What the person can change before running it (image.generate: prompt, shape). */
      fields?: CardField[];
    }
  /** reason: the turn ended before the person answered (Stop, or a shutdown). */
  | { type: "confirmed"; confirmation_id: number; approved: boolean; reason?: CutOff }
  | {
      type: "tool_result";
      call_id: string;
      text: string;
      error: boolean;
      refs: MessageRef[];
      action: { type: "open_tab"; tab: Tab; focus?: boolean } | null; // focus false: added, not shown
    }
  | { type: "done"; ttft: number | null; tps: number | null; tokens: number }
  | { type: "error"; detail: string }
  | { type: "stopped" }
  | { type: "replayed" } // sent once, where the replay of the current turn ends; seq is 0
  | { type: "compacting" }
  | { type: "compacted"; summarised: number; before: number; after: number; budget: number }
  | { type: "compaction_failed"; detail: string }
  | {
      // A tool at work: a download (done/total), an image build (line), a model getting ready.
      type: "progress";
      call_id: string;
      label: string;
      done?: number;
      total?: number;
      line?: string;
      seconds?: number;
      /** The tool can be stopped on its own (an image being made): the turn goes on. */
      stoppable?: boolean;
    }
);

/** A field on a confirmation card: the tool runs with the value the person leaves in it. A
 * text or a choice holds one value; "images" holds the pictures to work from, which the person
 * can only take off (the server refuses any it didn't offer). */
export type CardField =
  | {
      name: string; // the tool's parameter
      kind: "text" | "choice";
      value: string;
      // For a choice: each option, with what it means here (an image shape's size and wait).
      choices?: { value: string; width?: number; height?: number; seconds?: number }[];
    }
  | {
      name: string;
      kind: "images";
      value: string[]; // the pictures' paths in the project
      choices: { value: string; artifact_id: number; url: string }[];
    };

// --- OCR sessions ---------------------------------------------------------------------

export type OcrStatus = "queued" | "running" | "paused" | "done" | "failed";
export type OcrPhase = "rasterise" | "recognise" | "clean" | "assemble";

export interface OcrPage {
  number: number;
  key: string; // "p001"
  status: "pending" | "recognising" | "done" | "failed";
  model_id: string | null; // the model that last read it
  lease_key: string | null; // the model chosen for its next reading, "ocr.hand@qwen3-vl-8b"
  handwritten: boolean;
  note: string;
  seconds: number | null;
  cut_off: boolean;
  looped: boolean;
  error: string | null;
  width: number;
  height: number;
  has_hint: boolean;
  clean_status: "pending" | "cleaning" | "done" | "failed"; // M3a: the chat model's cleanup
  clean_error: string | null;
  step_started_at: string | null; // when its reading or cleanup began (UTC, with its zone)
}

export interface OcrSession {
  id: number;
  kind: "ocr";
  title: string;
  folder: string;
  status: OcrStatus;
  paused_reason: string | null;
  error: string | null;
  pages_total: number;
  source_artifact_id: number;
  chat_id: number | null; // the chat that started it (ocr.start); none from the Files tab
  // The Document the session published (document.md is the artifact), once assembled.
  // has_layout: read with its pages' layout, so Word can have an exact copy.
  document: { version: number; artifact_id: number; open_doubts: number; has_layout?: boolean } | null;
  updated_at: string;
  pages: OcrPage[];
}

/** The Document an OCR session publishes (document.json, `lectern.document/1`). */
export interface DocDoubt {
  id: string; // "d3.1": page 3's first doubt
  raw: string; // what the page seems to say
  status: "open" | "resolved";
  candidates: string[];
  reason: string;
  source: "clean" | "ocr" | "repeat";
  value: string | null; // the reading chosen
  resolved_by: string | null;
}

export interface DocBlock {
  id: string; // "b3.2"
  type: "heading" | "paragraph" | "table" | "list" | "signature" | "stamp" | "figure";
  page: number;
  pages: number[] | null; // every page it spans
  level: number | null;
  text: string; // "{d3.1}" marks where a doubt sits
  rows: string[][] | null;
  label: string | null;
  doubts: DocDoubt[];
}

export interface OcrDocument {
  schema: string;
  title: string;
  version: number;
  source: { artifact: string; pages: number };
  pages: { n: number; image: string; size: [number, number]; note: string; blocks: string[]; failed: string | null }[];
  blocks: DocBlock[];
  // Decisions whose text is no longer on their page (it was read or cleaned again).
  unplaced: { page: number; doubt_id: string; raw: string; value: string; action: string }[];
}

export interface OcrModel {
  id: string;
  title: string;
  role: "ocr" | "ocr.hand";
  downloaded: boolean;
}

/** What an OCR session's event stream sends. Every event also has `seq`. */
export type OcrEvent = { seq: number } & (
  | { type: "session"; status: OcrStatus; reason: string | null; error: string | null }
  | { type: "phase"; phase: OcrPhase }
  | { type: "document"; version: number; artifact_id: number }
  | ({ type: "page" } & OcrPage)
  | { type: "waiting"; reason: "chat"; resume_in?: number | null }
  | { type: "replayed" }
);
