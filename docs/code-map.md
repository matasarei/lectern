# Code map

Lookup index of Python modules, large-file landmarks, HTTP/WebSocket routes, agent tools,
database tables, and frontend components. Narrative documentation: [`docs/README.md`](README.md).

## 1. Python modules (`src/lectern/`)

| File | Lines | Purpose | Key symbols |
|---|---:|---|---|
| `src/lectern/app.py` | 201 | FastAPI app factory, lifespan, middleware, `/health` | `create_app` |
| `src/lectern/cli.py` | 920 | `lectern` CLI (`serve`, `url`, `user *`, `doctor`, `chat`, `bench`, `dev *`) | `serve`, `url`, `user_init`, `user_add`, `LecternServer`, `doctor`, `sandbox_check`, `bench` |
| `src/lectern/config.py` | 64 | `LECTERN_HOME` and data/model/runner paths | `Paths`, `lectern_home`, `get_paths` |
| `src/lectern/web.py` | 31 | Serves built SPA (`src/lectern/web_dist/`) | `mount_web` |
| `src/lectern/core/security.py` | 392 | Host, Origin, `X-Lectern-Token`/WS subprotocol guard, CSP headers | `LocalGuard`, `load_or_create_token`, `parse_public_urls`, `login_cookie` |
| `src/lectern/core/secret_files.py` | 30 | Secrets in files of their own (the Brave Search key), owner-readable | `read_secret`, `write_secret` |
| `src/lectern/core/auth.py` | 52 | Route dependencies for signed-in and admin users | `User`, `LOCAL_USER`, `current_user`, `require_admin` |
| `src/lectern/core/accounts.py` | 377 | Users, sign-in rate-limit/backoff, login cookies (`logins` table) | `init_admin`, `add_user`, `set_child`, `children`, `sign_in`, `open_login`, `end_login`, `Logins` |
| `src/lectern/core/passwords.py` | 65 | Argon2id password hashing and 15-char policy | `hash_password`, `verify`, `verify_nobody`, `check_new`, `WeakPassword` |
| `src/lectern/core/db.py` | 79 | SQLite engine setup (WAL, foreign keys) and in-process Alembic migration | `make_engine`, `migrate`, `make_sessionmaker`, `get_session` |
| `src/lectern/core/settings.py` | 83 | Key-value settings in the app database | `get`, `update`, `put` |
| `src/lectern/core/tables.py` | 135 | App DB ORM models (`lectern.sqlite`) | `Base`, `UserRow`, `LoginRow`, `SettingRow`, `ProjectRow`, `DownloadRow`, `ImageTimingRow` |
| `src/lectern/core/winevent.py` | 69 | Windows named-event stop signal for tray app (`serve --stop-event`) | `wait_for`, `set_event` |
| `src/lectern/core/winloop.py` | 91 | Windows ProactorEventLoop wrapper surviving dropped accepts | `gone_before_accepted`, `new_loop` |
| `src/lectern/api/__init__.py` | 58 | Mounts `open_api_router` (`/api/login`) and `api_router` (`current_user`) | `open_api_router`, `api_router` |
| `src/lectern/api/accounts.py` | 222 | `/api/login`, `/api/logout`, `/api/password`, `/api/users` | `SignInGate`, `whoami`, `sign_in`, `sign_out`, `change_password`, `list_users`, `add_user` |
| `src/lectern/api/projects.py` | 366 | Project CRUD, file import/download/markdown preview, items, search, tabs | `list_projects`, `create_project`, `import_file`, `artifact_content`, `project_items`, `search_project` |
| `src/lectern/api/sessions.py` | 346 | Chat session routes, message send, confirmations, stop, follow-ups, pins | `new_chat`, `get_chat`, `send`, `events`, `decide`, `stop`, `stop_tool`, `run_follow_up` |
| `src/lectern/api/models.py` | 270 | Model catalog, role assignments, downloads, updates, removal | `list_models`, `set_role_model`, `start_download`, `update_model`, `remove_model` |
| `src/lectern/api/runtime.py` | 88 | Runtime state, event stream/WS, unload, runtime settings | `get_runtime`, `runtime_events`, `unload`, `get_settings`, `put_settings` |
| `src/lectern/api/firstrun.py` | 164 | First-run wizard state and llama-server download | `get_first_run`, `advance_first_run`, `download_engine` |
| `src/lectern/api/export.py` | 90 | Document and file export endpoints | `exporters`, `export` |
| `src/lectern/api/chat.py` | 149 | Direct single-turn `/api/chat` streaming endpoint (used by `lectern chat`) | `chat`, `ChatRequest` |
| `src/lectern/api/system.py` | 56 | Hardware/tier report and sandbox engine probe | `system_report`, `get_system`, `check_sandbox` |
| `src/lectern/api/view.py` | 184 | One-time ticketed `/view/{ticket}` sandboxed HTML viewer | `ViewTickets`, `view`, `view_page`, `view_nothing` |
| `src/lectern/api/sse.py` | 120 | Server-Sent Events stream helpers with periodic login re-check | `hub_stream`, `event_response`, `follow`, `pump` |
| `src/lectern/api/ws.py` | 126 | WebSocket event helpers with periodic login re-check | `hub_socket`, `socket_events`, `refuse`, `refuse_as` |
| `src/lectern/api/dev.py` | 52 | Admin `/api/dev/swap-test` routes (enabled by `LECTERN_DEV=1`) | `start_swap_test`, `get_swap_test` |
| `src/lectern/projects/store.py` | 279 | Project folder creation, rename, trash, and per-project DB sessionmaker | `Project`, `ProjectStore`, `ProjectNotFound`, `NameMismatch`, `touch` |
| `src/lectern/projects/files.py` | 291 | Path confinement (`inside`), file import/write, text indexing, trash | `inside`, `safe_name`, `free_name`, `import_stream`, `write_bytes`, `trash` |
| `src/lectern/projects/tables.py` | 285 | Project DB ORM models (`<project>/.lectern/project.sqlite`) | `ProjectBase`, `SessionRow`, `MessageRow`, `ConfirmationRow`, `ArtifactRow`, `OcrSessionRow` |
| `src/lectern/projects/text.py` | 478 | MIME detection and text/chunk extraction (PDF, DOCX, ODT, text); the guarded DOCX/ODT reader | `mime_for`, `extract`, `pdf_pages`, `scanned_pages`, `read_document`, `DocumentTooLarge`, `docx_markdown`, `odt_markdown`, `odt_preview_markdown` |
| `src/lectern/projects/search.py` | 109 | SQLite FTS5 indexing and prefix search over `artifact_text` | `index`, `remove`, `chunks`, `match_expression`, `search` |
| `src/lectern/projects/preview.py` | 79 | File tab preview classification and DOCX/ODT-to-Markdown conversion | `preview_kind`, `document_markdown` |
| `src/lectern/projects/html_page.py` | 292 | Bundles a project HTML file's local CSS/images/scripts as `data:` URLs for `/view` | `inline_page` |
| `src/lectern/agent/loop.py` | 1252 | Agent turn loop, tool execution, confirmation cards, exact-number checks | `TurnRun`, `run_turn`, `run_tool`, `call_model`, `load_history`, `maybe_compact` |
| `src/lectern/agent/turns.py` | 616 | Concurrent turn manager, SSE/WS replay channels, follow-up scheduling | `TurnManager`, `Channel`, `Busy` |
| `src/lectern/agent/core_tools.py` | 665 | Core chat tools (`project.*`, `document.*`, `artifact.*`, `session.*`, `tab.*`, `chat.*`) | `core_registry`, `asked_for_file`, `asked_to_delete`, `said_by_person` |
| `src/lectern/agent/export_tools.py` | 234 | `export.formats` and `export.run` tools | `export_tools`, `write_export` |
| `src/lectern/agent/followups.py` | 315 | Queued post-OCR tool calls (`task.after`) | `FollowUp`, `add`, `mark_held`, `pending`, `task_after_tool` |
| `src/lectern/agent/context.py` | 341 | Context window assembly (pins, files, summary, turns), token budgeting, and one request's share of a model's context | `build`, `split_turns`, `answer_reserve`, `ContextTooSmall`, `runner_tokenizer`, `hold_request`, `TooLong` |
| `src/lectern/agent/compaction.py` | 123 | Summarises older turns when context exceeds 75% | `fold_point`, `write_summary`, `summary_request` |
| `src/lectern/agent/prompts.py` | 156 | System prompt builder for chat turns; the model-facing checks; a child's account's rules | `system_prompt`, `CALC_ARGUMENTS`, `CALC_OR_NOTHING`, `CHILD_RULES`, `child_rules` |
| `src/lectern/agent/numbers.py` | 200 | Extracts numbers from text/tool arguments; tells a number worked out in a reply from one given, for the exact-calculation guard | `numbers_in`, `written_numbers`, `worked_out`, `asks_to_work_out` |
| `src/lectern/agent/translation.py` | 47 | Tells a message that plainly asks for a translation (opens with the ask, names a language), so Lectern starts `translate` itself | `asks_to_translate` |
| `src/lectern/agent/state.py` | 118 | Chat session pins and compaction summary persistence | `ChatState`, `load`, `pin`, `unpin`, `save_summary` |
| `src/lectern/agent/tools.py` | 204 | `AgentTool` definition (`prepare`, card fields, `card_when_forced`, `retries`), JSON schema validation, result pagination | `AgentTool`, `ToolContext`, `ToolResult`, `Registry`, `CardValue`, `page` |
| `src/lectern/agent/model_download.py` | 51 | Downloads a missing role model inside a tool after card confirmation | `on_disk`, `why_not`, `download` |
| `src/lectern/documents/document.py` | 277 | `lectern.document/1` schema (`document.json`) and `document.md` rendering | `Document`, `Block`, `Doubt`, `PageInfo`, `render_markdown` |
| `src/lectern/documents/export.py` | 228 | Exporter protocol, loss calculation, and doubt/figure formatting | `Exporter`, `ExportOptions`, `lost`, `resolved_options`, `segments` |
| `src/lectern/documents/fonts.py` | 118 | The installed fonts, by PostScript name | `InstalledFonts`, `installed` |
| `src/lectern/documents/standard.py` | 51 | The fonts and paper sizes that reading a page and writing it go by | `FACES`, `FONT_NAMES`, `SHEETS`, `sheet_of_size`, `sheet_of_shape` |
| `src/lectern/documents/from_text.py` | 123 | Converts Markdown, plain text, PDF text layer, or DOCX into a `Document` | `parse_markdown`, `parse_text`, `parse_pages` |
| `src/lectern/modules/__init__.py` | 146 | Entry-point loader (`lectern.modules`) and per-turn tool registry assembly | `Module`, `ToolEnv`, `load_modules`, `tool_registry`, `EnvProbe` |
| `src/lectern/modules/ocr/jobs.py` | 720 | Background OCR worker queue (rasterise → recognise → clean → assemble) | `OcrJobs`, `page_dict` |
| `src/lectern/modules/ocr/clean.py` | 853 | LLM page cleanup, JSON schema validation, hallucination/drop guards | `clean_page`, `page_message`, `keep_this_page`, `restore_missing_lines`, `upright_tables` |
| `src/lectern/modules/ocr/assemble.py` | 480 | Multi-page assembly (drops running headers/footers, merges split blocks/tables) | `assemble`, `PageInput` |
| `src/lectern/modules/ocr/store.py` | 556 | OCR session DB/disk persistence and `document.json`/`document.md` publishing | `create_session`, `save_reading`, `save_cleaned`, `publish_document` |
| `src/lectern/modules/ocr/api.py` | 457 | `/api/projects/{id}/ocr/*` routes | `new_ocr`, `get_ocr`, `answer_doubt`, `answer_others`, `rerun_page`, `clean_page_again` |
| `src/lectern/modules/ocr/tools.py` | 298 | `ocr.start` and `ocr.note` chat tools | `StartParams`, `NoteParams` |
| `src/lectern/modules/ocr/pages.py` | 203 | PDF 300-dpi rasterisation (pypdfium2) and image normalisation (Pillow) | `rasterise`, `page_count`, `page_file`, `page_dpi` |
| `src/lectern/modules/ocr/recognise.py` | 128 | Calls vision runner on a page PNG and collects token logprobs | `recognise`, `model_input`, `PageText` |
| `src/lectern/modules/ocr/layout.py` | 172 | PP-DocLayoutV4 on the CPU, in process: a page's tables, pictures and text blocks | `LayoutFinder`, `Region`, `regions_from` |
| `src/lectern/modules/ocr/leftovers.py` | 147 | Finds what is on a page and in nothing found there | `find`, `is_background` |
| `src/lectern/modules/ocr/spotting.py` | 524 | Reads a page with its lines' places and its tables' cells; composes its text | `read_page`, `parse_lines`, `parse_table`, `arrange`, `PageLayout` |
| `src/lectern/modules/ocr/style.py` | 858 | Measures a page's fonts, sizes, weights, table lines and shading on its image | `measure`, `measured`, `plain_style` |
| `src/lectern/modules/ocr/place.py` | 552 | Puts the finished blocks' words on the page's lines (`PageInfo.placed`); cuts pictures out | `place_pages`, `cut_pictures` |
| `src/lectern/modules/ocr/repaint.py` | 75 | A piece of a page with its words painted out | `without` |
| `src/lectern/modules/ocr/doubts.py` | 191 | Flags low-logprob OCR words (`< -3.0`) as unsure, shaky ones (`< -0.8`) and picture symbols as questions | `unsure_words`, `mark_unsure`, `ocr_doubts`, `shaky_words`, `shaky_doubt`, `symbol_doubts`, `neighbour` |
| `src/lectern/modules/ocr/review.py` | 150 | Matches and applies stored user decisions (`ocr_decisions`) to assembled blocks; an answer to a shaky or symbol question only while its page is unchanged (`answer_page`) | `Decision`, `page_fingerprint`, `answer_page`, `match_decisions`, `apply_decisions` |
| `src/lectern/modules/ocr/text.py` | 75 | Detects and trims trailing repetition loops in OCR readings | `normalise`, `looped`, `cut_trailing_loop` |
| `src/lectern/modules/sandbox/container.py` | 482 | Locked-down Podman/Docker execution (`lectern-sandbox:3`): the files themselves, or labelled copies where they carry an SELinux label; the check script, also run when a failed run may be the sandbox's | `Sandbox`, `Sandbox.check`, `Sandbox.remove_job`, `RunResult`, `SandboxError`, `LOCKDOWN`, `_mounts`, `_label_for_containers` |
| `src/lectern/modules/sandbox/tools.py` | 854 | `code.write` (the chat's model, or a chosen coder, + test loop; returns the output) and `code.run` tools | `job_folder`, `clear_leftovers`, `run_script`, `stored_run`, `coder_request`, `ensure_coder`, `clean_script_name` |
| `src/lectern/modules/pdf_edit/engine.py` | 709 | In-place PDF text replacement preserving embedded/system fonts (pypdfium2) | `apply_edits`, `Edit`, `Change`, `Result`, `EditFailed` |
| `src/lectern/modules/pdf_edit/forms.py` | 300 | Reads and fills PDF AcroForm text fields and checkboxes | `form_fields`, `fill_form`, `Field`, `Filled` |
| `src/lectern/modules/pdf_edit/embed.py` | 214 | Embeds an installed font in the fonts PDFium draws filled values in but doesn't embed (pypdf) | `embed_fonts`, `Embedded`, `FALLBACK_SANS` |
| `src/lectern/modules/pdf_edit/fonts.py` | 85 | Subsets an installed TrueType font for a PDF edit | `subset_for`, `NotEmbeddable` |
| `src/lectern/modules/pdf_edit/tools.py` | 186 | `pdf.edit` and `pdf.fill` chat tools | `pdf_tools`, `EditParams`, `FillParams` |
| `src/lectern/modules/image/generate.py` | 469 | Runs `sd-cli` per image (reference pictures with `-r`), tracks step progress, strips PNG metadata | `generate`, `Reference`, `size_settings`, `memory_flags`, `need_bytes` |
| `src/lectern/modules/image/references.py` | 117 | Finds reference pictures among the person's files, checks them by content, rewrites them as scaled PNGs | `find`, `load`, `Found` |
| `src/lectern/modules/image/prompt_gate.py` | 248 | Rewrites the chat's prompt by the image model's guide before the card (vision model with references) | `rewrite`, `clean`, `Shown`, `Gated` |
| `src/lectern/modules/image/tools.py` | 437 | `image.generate` chat tool: `prepare` (references, the gate), card with prompt, pictures and shape | `GenerateParams`, `Prepared`, `shape_size`, `wait_text` |
| `src/lectern/modules/web/fetch.py` | 205 | SSRF-guarded public HTTP/HTTPS fetcher with DNS-pinned IP connection | `fetch`, `check_url`, `is_public`, `FetchRefused` |
| `src/lectern/modules/web/sources.py` | 190 | DuckDuckGo and Yahoo search engines with 30s rate-limit cooldown | `DuckDuckGo`, `Yahoo`, `ScrapedEngine` |
| `src/lectern/modules/web/brave.py` | 68 | Brave Search API client | `BraveApi` |
| `src/lectern/modules/web/wiki.py` | 90 | Wikipedia API lookup | `lookup`, `Article` |
| `src/lectern/modules/web/page.py` | 163 | HTML-to-Markdown conversion for fetched web pages | `decode`, `to_text`, `Page` |
| `src/lectern/modules/web/tools.py` | 299 | `web.search`, `wiki.lookup`, and `web.fetch` chat tools | `web_tools`, `search_tool` |
| `src/lectern/modules/web/api.py` | 67 | `/api/web/settings` and `/api/web/key` admin routes | `get_settings`, `put_settings`, `put_key`, `delete_key` |
| `src/lectern/modules/voice/__init__.py` | 19 | Voice module: replies read aloud (no agent tool) | `VoiceModule` |
| `src/lectern/modules/voice/speak.py` | 197 | Piper voices on the CPU, in process: load, keep two, idle drop, one sentence at a time | `Voices`, `load_piper`, `PiperSpeaker`, `VoiceError` |
| `src/lectern/modules/voice/normalize.py` | 705 | Russian numbers in words, in case and gender, before a voice reads them (pymorphy3, imported when first needed) | `normalize` |
| `src/lectern/modules/voice/language.py` | 40 | A reply's language among the voiced ones (uk/ru by letters, else py3langid) | `detect` |
| `src/lectern/modules/voice/api.py` | 164 | `/api/voice` routes: list, choose a language's voice, a reply's language, speak | `list_voices`, `choose_voice`, `reply_language`, `speak`, `voice_of` |
| `src/lectern/modules/export_md/__init__.py` | 81 | Markdown exporter module (`export-md`) | `MarkdownExporter`, `MarkdownModule` |
| `src/lectern/modules/export_docx/__init__.py` | 269 | DOCX exporter module (`export-docx`, python-docx) | `DocxExporter`, `DocxModule` |
| `src/lectern/modules/export_docx/exact.py` | 460 | A scanned page as a Word page: frames, floating tables, pictures | `add_page`, `add_section`, `alignment` |
| `src/lectern/modules/export_docx/joined.py` | 90 | The part of a block over a page break that a page written as running text has | `part_on`, `lines_of` |
| `src/lectern/modules/export_odt/__init__.py` | 122 | ODT exporter module (`export-odt`, odfdo) | `OdtExporter`, `OdtModule` |
| `src/lectern/runtime/supervisor.py` | 776 | Model lease supervisor, LRU eviction, memory budget, image reservations, shared-context room | `ModelRuntime`, `Lease`, `Reservation`, `Priority` |
| `src/lectern/runtime/planner.py` | 244 | Estimates model + KV-cache memory (sliding-window layers sized apart, their checkpoints capped and held where they grow) and selects context/quantisation plan | `plan`, `read_shape`, `kv_bytes`, `swa_cells`, `checkpoints_bytes`, `FitPlan`, `DoesNotFit` |
| `src/lectern/runtime/wiring.py` | 342 | Connects catalog, hardware budget, and runners into `ModelRuntime` | `budget_for`, `role_model`, `code_key`, `choices`, `cleanup_model`, `build_runtime` |
| `src/lectern/runtime/gguf_header.py` | 95 | Fast GGUF header metadata reader (skips tokenizer arrays; per-layer arrays whole on request) | `read_metadata` |
| `src/lectern/runners/base.py` | 62 | Runner protocol and spec types | `Runner`, `RunnerHandle`, `RunnerSpec`, `MeasuredMemory` |
| `src/lectern/runners/llamacpp.py` | 292 | Spawns and monitors `llama-server` processes on `127.0.0.1` | `LlamaCppRunner`, `LlamaCppHandle`, `InstallingLlamaCppRunner` |
| `src/lectern/runners/binaries.py` | 306 | Pinned `llama.cpp` release assets, variant selection, SHA-256 installer | `LlamaCppInstaller`, `select_variant`, `LLAMA_CPP_BUILD` |
| `src/lectern/runners/sdcpp.py` | 225 | Pinned `stable-diffusion.cpp` (`sd-cli`) release installer | `SdCppInstaller`, `select_variant`, `SD_CPP_BUILD` |
| `src/lectern/hardware/probe.py` | 184 | Unified GPU/RAM hardware probe (NVIDIA, Vulkan, Apple Silicon, CPU) | `probe`, `HardwareInfo`, `Gpu`, `best_gpu`, `gpu_budget` |
| `src/lectern/hardware/tiers.py` | 91 | Classifies hardware into `comfortable`, `recommended`, `minimum`, `below_minimum`, and whether a comfortable machine is roomy (the 35B chat default) | `Tier`, `tier_for`, `roomy`, `effective_tier` |
| `src/lectern/hardware/nvidia.py` | 61 | NVML GPU memory and CUDA version probe | `probe`, `cuda_version` |
| `src/lectern/hardware/vulkan.py` | 101 | Parses `llama-server --list-devices` for AMD/Intel/UMA GPUs | `list_devices`, `parse_devices`, `gpus_from_devices` |
| `src/lectern/hardware/apple.py` | 56 | macOS `sysctl` Apple Silicon unified memory probe | `probe`, `MacInfo` |
| `src/lectern/hardware/sandbox.py` | 50 | Detects Podman or Docker CLI availability | `detect`, `SandboxRuntime` |
| `src/lectern/catalog/catalog.py` | 455 | Loads and validates `src/lectern/catalog/models.yaml` | `Catalog`, `CatalogEntry`, `load_catalog`, `parse` |
| `src/lectern/downloads/manager.py` | 680 | Resumable Hugging Face model downloads, staging updates, disk-space checks | `DownloadManager`, `DownloadState`, `UpdateState`, `EventHub` |
| `src/lectern/downloads/fetch.py` | 86 | Resumable `.part` file downloader with SHA-256 verification | `fetch_verified`, `DownloadError` |
| `src/lectern/dev/agent_check.py` | 445 | `lectern dev agent-check` harness (`calc`, `tools`, `long`, `web`, `ocr`, `pdf`) | `run_agent_check`, `load_set`, `answer_matches` |
| `src/lectern/dev/ocr_check.py` | 413 | `lectern dev ocr-check` CER/WER benchmark harness | `run_ocr_check`, `cer`, `wer` |
| `src/lectern/dev/layout_check.py` | 168 | How far an exact Word copy's lines are from the scan's (LibreOffice in a container) | `check`, `score` |
| `src/lectern/dev/pdf_files.py` | 160 | Generates synthetic PDF fixtures for `agent-check --set pdf` | `write_agreement`, `write_form`, `pdf_text`, `form_values` |
| `src/lectern/dev/swap_test.py` | 97 | `lectern dev swap-test` workload | `run_swap_test`, `SwapTestResult` |

## 2. Landmarks in large files (600+ lines)

| File | Line range | Section / symbols |
|---|---|---|
| `src/lectern/agent/loop.py` (1252L) | `L84-198` | `TurnRun`, `History`, `load_history`, `as_openai`, `store_message`, `Reply` |
| | `L201-391` | `call_model`, `build_context`, `maybe_compact`, `_stream` |
| | `L394-663` | `run_tool` (a tool's `prepare`, then its card), `_lift` (a call that worked lifts a failed one: `AgentTool.retries`), `_with_card_values`, `_run_stoppable`, `_ask` (confirmation card wait) |
| | `L666-1021` | `run_turn` (8-step loop), `_forced_call` (Image toggle), `_lecterns_call` (a call Lectern makes for the model), `_write_arguments` (held to a JSON schema) |
| | `L1024-1252` | Exact-number guards: `_may_check`, `NOT_CALCULATED`, `_Calc` (a failed calculation: `ToolResult.failed`), `_worked_out`, `_calculate` (Lectern starts code.write; a way out when the question asked for no number), `QUICK_FIXES`, `CALC_FAILED`, `_Held`, `_unchecked`, `_with_call_check` |
| `src/lectern/modules/ocr/clean.py` (800L) | `L81-187` | `CleanBlock`, `CleanDoubt`, `CleanFix`, `CleanedPage`, `SCHEMA`, `page_message` |
| | `L190-269` | `clean_page`, `_what_was_wrong`, `_say_loop_left_out` |
| | `L332-504` | `keep_this_page` (neighbour-copy drop), `_narrow`, `_widen`, `_place_doubts` |
| | `L568-790` | `restore_lookalikes`, `restore_missing_lines`, `upright_tables`, `ask_about_unmade_fixes` |
| `src/lectern/cli.py` (920L) | `L38-168` | `serve`, `where_it_runs`, `url` |
| | `L170-359` | `user_init`, `user_add`, `user_password`, `user_list`, `user_disable`, `user_enable`, `user_child` |
| | `L362-484` | `LecternServer` (graceful shutdown & Windows stop event), `server_config`, `open_when_listening` |
| | `L487-920` | `doctor`, `sandbox_check`, `chat`, `bench`, `agent_check`, `swap_test`, `ocr_check` |
| `src/lectern/modules/sandbox/tools.py` (854L) | `L50-316` | `script_stem`, `find_script`, `find_inputs`, `job_folder`, `clear_leftovers`, `ensure_image`, `run_script`, `stored_run`, `describe_run` |
| | `L317-368` | `RunParams`, `_code_run`, `code.run` tool definition |
| | `L370-845` | `clean_script_name`, `WriteParams`, `_code_write`, `_write_and_test` (3-try coder loop), `_ask_coder` (holds context), `_sheet_previews`, `_runs_the_script` (its `retries`), `code.write` tool |
| `src/lectern/modules/pdf_edit/engine.py` (709L) | `L47-106` | `EditFailed`, `Edit`, `Change`, `Result`, `apply_edits` |
| | `L122-207` | `_Char`, `_Line`, `_PageText`, `_read`, `_Spot`, `_occurrences` |
| | `L210-616` | `_Editor`: `apply`, `_locate`, `_close_match`, `_replace`, `_draw`, `_shift_rest` |
| | `L623-709` | `_Style`, `_colour`, `_font_name`, `_zero_width`, `_object_text` |
| `src/lectern/runtime/supervisor.py` (776L) | `L64-127` | `Priority`, `ModelChoice`, `Resident`, `Lease`, `Reservation` |
| | `L130-368` | `ModelRuntime.__init__`, `state`, `needs_room`, `turn_started`, `waiting_for_person` |
| | `L373-591` | `lease`, `hold_context` (room in a model's shared context), `_acquire`, `job_hold`, `reserve` (image VRAM reservation), `_try_reserve` |
| | `L593-767` | `_try_admit`, `_spare_ram`, `_commit_short`, `_load`, `_unload`, `unload_idle`, `stop_all` |
| `src/lectern/modules/ocr/jobs.py` (709L) | `L91-289` | `OcrJobs`: `settle`, `summary`, `start`, `resume`, `pause`, `rerun`, `reclean`, `stop_all` |
| | `L293-396` | `_work` queue loop, `_asked_for_more`, `notice`, `_run` |
| | `L398-576` | Phases: `_rasterise`, `_recognise`, `_clean`, `_assemble`, `_leased_unless_paused` |
| `src/lectern/downloads/manager.py` (680L) | `L45-126` | `DownloadState`, `Installed`, `UpdateState`, `EventHub` |
| | `L129-330` | `DownloadManager`: `installed`, `start`, `resume_interrupted`, `stop`, `removable`, `remove` |
| | `L337-559` | Model updates: `update_available`, `start_update`, `_update`, `_carry_over`, `_swap`, `_recover` |
| `src/lectern/agent/core_tools.py` (665L) | `L111-251` | `project.list` (`L140`), `project.find` (`L205`), `project.search` (`L240`) |
| | `L254-347` | `document.outline` (`L277`), `document.read` (`L335`) |
| | `L350-497` | `artifact.write` (`L411`), `artifact.trash` (`L485`, `asked_to_delete`) |
| | `L500-665` | `session.status` (`L533`), `tab.open` (`L561`), `chat.pin` (`L626`), `chat.unpin` (`L650`) |
| `src/lectern/agent/turns.py` (616L) | `L40-84` | `Channel` (live turn event buffer & subscriber broadcast) |
| | `L93-239` | `TurnManager`: `send`, `_start`, `_new_run` |
| | `L243-471` | Follow-ups: `after_session`, `resume_follow_ups`, `run_follow_up_now`, `_hold`, `_follow_up` |
| | `L478-551` | `decide` (card answer), `stop_tool`, `stop`, `stop_project` |
| `web/src/project/chat.tsx` (1291L) | `L47-448` | `ChatTab` (message input, `@file` autocomplete, Image toggle, attachments, transcript kept at its bottom) |
| | `L452-742` | `groupReplies`, `Transcript`, `FinishedActions` (export buttons & OCR step links) |
| | `L744-1174` | `UserMessage`, `ToolLine`, `Progress`, `ScriptCode`, `CardFields`, `ConfirmCard` |
| | `L1176-1291` | `LiveReply`, `PinnedStrip`, `UsageLine`, `CompactionNote`, `ModelWait` |
| `web/src/routes/settings/models.tsx` (832L) | `L58-260` | `ModelsPage`, `writesWithTheChats` |
| | `L262-582` | `RoleRow` (role selector + download/licence prompt), `InstalledCard` (update/remove) |
| | `L583-832` | `MemoryGauge`, `SettingsCard`, `WebSearchCard`, `BraveKey`, `HeldFor` |

## 3. HTTP & WebSocket routes

All `/api/*` routes except `/api/login` require `current_user` (`src/lectern/api/__init__.py:36`).

| Method & path | Auth | Handler (`file:line`) |
|---|---|---|
| `GET /health` | host check | `src/lectern/app.py:180 (health)` |
| `GET /view/{ticket}` | 1-use ticket | `src/lectern/api/view.py:106 (view)` |
| `GET /view/{ticket}/page` | frame ticket | `src/lectern/api/view.py:125 (view_page)` |
| `GET /api/login` | `open_router` | `src/lectern/api/accounts.py:116 (whoami)` |
| `POST /api/login` | `open_router` | `src/lectern/api/accounts.py:128 (sign_in)` |
| `POST /api/logout` | `current_user` | `src/lectern/api/accounts.py:144 (sign_out)` |
| `POST /api/password` | `current_user` | `src/lectern/api/accounts.py:153 (change_password)` |
| `GET /api/users` | `require_admin` | `src/lectern/api/accounts.py:180 (list_users)` |
| `POST /api/users` | `require_admin` | `src/lectern/api/accounts.py:185 (add_user)` |
| `POST /api/users/{login}/password` | `require_admin` | `src/lectern/api/accounts.py:199 (reset_password)` |
| `POST /api/users/{login}/disabled` | `require_admin` | `src/lectern/api/accounts.py:211 (set_disabled)` |
| `GET /api/system` | `current_user` | `src/lectern/api/system.py:35 (get_system)` |
| `GET /api/system/sandbox` | `current_user` | `src/lectern/api/system.py:42 (check_sandbox)` |
| `GET /api/first-run` | `current_user` | `src/lectern/api/firstrun.py:146 (get_first_run)` |
| `POST /api/first-run` | `require_admin` | `src/lectern/api/firstrun.py:156 (advance_first_run)` |
| `POST /api/first-run/engine` | `require_admin` | `src/lectern/api/firstrun.py:133 (download_engine)` |
| `GET /api/models` | `current_user` | `src/lectern/api/models.py:39 (list_models)` |
| `PUT /api/models/roles/{role}` | `require_admin` | `src/lectern/api/models.py:140 (set_role_model)` |
| `POST /api/models/{model_id}/download` | `require_admin` | `src/lectern/api/models.py:197 (start_download)` |
| `POST /api/models/{model_id}/update` | `require_admin` | `src/lectern/api/models.py:221 (update_model)` |
| `DELETE /api/models/{name}` | `require_admin` | `src/lectern/api/models.py:237 (remove_model)` |
| `GET /api/models/events` (SSE + WS) | `current_user` | `src/lectern/api/models.py:261 (model_events)`, `:268 (model_events_socket)` |
| `GET /api/runtime` | `current_user` | `src/lectern/api/runtime.py:27 (get_runtime)` |
| `GET /api/runtime/events` (SSE + WS) | `current_user` | `src/lectern/api/runtime.py:35 (runtime_events)`, `:41 (runtime_events_socket)` |
| `POST /api/runtime/unload` | `require_admin` | `src/lectern/api/runtime.py:52 (unload)` |
| `GET /api/runtime/settings` | `current_user` | `src/lectern/api/runtime.py:71 (get_settings)` |
| `PUT /api/runtime/settings` | `require_admin` | `src/lectern/api/runtime.py:82 (put_settings)` |
| `GET /api/projects` | `current_user` | `src/lectern/api/projects.py:73 (list_projects)` |
| `POST /api/projects` | `current_user` | `src/lectern/api/projects.py:78 (create_project)` |
| `GET /api/projects/{project_id}` | `current_user` | `src/lectern/api/projects.py:86 (get_project)` |
| `PATCH /api/projects/{project_id}` | `current_user` | `src/lectern/api/projects.py:91 (rename_project)` |
| `DELETE /api/projects/{project_id}` | `current_user` | `src/lectern/api/projects.py:99 (remove_project)` |
| `PUT /api/projects/{project_id}/files` | `current_user` | `src/lectern/api/projects.py:142 (import_file)` |
| `GET /api/projects/{project_id}/artifacts/{artifact_id}/content` | `current_user` | `src/lectern/api/projects.py:191 (artifact_content)` |
| `GET /api/projects/{project_id}/artifacts/{artifact_id}/markdown` | `current_user` | `src/lectern/api/projects.py:206 (artifact_markdown)` |
| `POST /api/projects/{project_id}/artifacts/{artifact_id}/view` | `current_user` | `src/lectern/api/projects.py:224 (artifact_view_link)` |
| `GET /api/projects/{project_id}/items` | `current_user` | `src/lectern/api/projects.py:240 (project_items)` |
| `GET /api/projects/{project_id}/search` | `current_user` | `src/lectern/api/projects.py:294 (search_project)` |
| `GET /api/projects/{project_id}/tabs` | `current_user` | `src/lectern/api/projects.py:331 (get_tabs)` |
| `PUT /api/projects/{project_id}/tabs` | `current_user` | `src/lectern/api/projects.py:358 (put_tabs)` |
| `GET /api/projects/{project_id}/events` (SSE + WS) | `current_user` | `src/lectern/api/sessions.py:244 (project_events)`, `:260 (project_events_socket)` |
| `POST /api/projects/{project_id}/sessions` | `current_user` | `src/lectern/api/sessions.py:105 (new_chat)` |
| `GET /api/projects/{project_id}/sessions/{session_id}` | `current_user` | `src/lectern/api/sessions.py:116 (get_chat)` |
| `PATCH /api/projects/{project_id}/sessions/{session_id}` | `current_user` | `src/lectern/api/sessions.py:182 (retitle)` |
| `POST /api/projects/{project_id}/sessions/{session_id}/messages` | `current_user` | `src/lectern/api/sessions.py:195 (send)` |
| `GET /api/projects/{project_id}/sessions/{session_id}/events` (SSE + WS) | `current_user` | `src/lectern/api/sessions.py:210 (events)`, `:228 (events_socket)` |
| `POST /api/projects/{project_id}/sessions/{session_id}/confirmations/{confirmation_id}` | `current_user` | `src/lectern/api/sessions.py:273 (decide)` |
| `POST /api/projects/{project_id}/sessions/{session_id}/stop` | `current_user` | `src/lectern/api/sessions.py:290 (stop)` |
| `POST /api/projects/{project_id}/sessions/{session_id}/tools/{call_id}/stop` | `current_user` | `src/lectern/api/sessions.py:296 (stop_tool)` |
| `POST /api/projects/{project_id}/sessions/{session_id}/followups/{followup_id}/run` | `current_user` | `src/lectern/api/sessions.py:308 (run_follow_up)` |
| `DELETE /api/projects/{project_id}/sessions/{session_id}/followups/{followup_id}` | `current_user` | `src/lectern/api/sessions.py:322 (cancel_follow_up)` |
| `DELETE /api/projects/{project_id}/sessions/{session_id}/pins/{pin_id}` | `current_user` | `src/lectern/api/sessions.py:336 (unpin)` |
| `GET /api/exporters` | `current_user` | `src/lectern/api/export.py:44 (exporters)` |
| `POST /api/projects/{project_id}/export` | `current_user` | `src/lectern/api/export.py:54 (export)` |
| `POST /api/projects/{project_id}/ocr` | `current_user` | `src/lectern/modules/ocr/api.py:168 (new_ocr)` |
| `GET /api/projects/{project_id}/ocr/models` | `current_user` | `src/lectern/modules/ocr/api.py:193 (ocr_models)` |
| `GET /api/projects/{project_id}/ocr/{session_id}` | `current_user` | `src/lectern/modules/ocr/api.py:210 (get_ocr)` |
| `GET /api/projects/{project_id}/ocr/{session_id}/pages/{number}/image` | `current_user` | `src/lectern/modules/ocr/api.py:216 (page_image)` |
| `GET /api/projects/{project_id}/ocr/{session_id}/pages/{number}/text` | `current_user` | `src/lectern/modules/ocr/api.py:228 (page_text)` |
| `GET /api/projects/{project_id}/ocr/{session_id}/document` | `current_user` | `src/lectern/modules/ocr/api.py:241 (get_document)` |
| `PUT /api/projects/{project_id}/ocr/{session_id}/doubts/{doubt_id}` | `current_user` | `src/lectern/modules/ocr/api.py:259 (answer_doubt)` |
| `POST /api/projects/{project_id}/ocr/{session_id}/doubts/{doubt_id}/others` | `current_user` | `src/lectern/modules/ocr/api.py:292 (answer_others)` |
| `DELETE /api/projects/{project_id}/ocr/{session_id}/doubts/{doubt_id}` | `current_user` | `src/lectern/modules/ocr/api.py:320 (reopen_doubt)` |
| `PATCH /api/projects/{project_id}/ocr/{session_id}/pages/{number}` | `current_user` | `src/lectern/modules/ocr/api.py:344 (change_page)` |
| `POST /api/projects/{project_id}/ocr/{session_id}/pages/{number}/rerun` | `current_user` | `src/lectern/modules/ocr/api.py:369 (rerun_page)` |
| `POST /api/projects/{project_id}/ocr/{session_id}/pages/{number}/clean` | `current_user` | `src/lectern/modules/ocr/api.py:390 (clean_page_again)` |
| `POST /api/projects/{project_id}/ocr/{session_id}/start-now` | `current_user` | `src/lectern/modules/ocr/api.py:403 (start_now)` |
| `POST /api/projects/{project_id}/ocr/{session_id}/pause` | `current_user` | `src/lectern/modules/ocr/api.py:412 (pause)` |
| `POST /api/projects/{project_id}/ocr/{session_id}/resume` | `current_user` | `src/lectern/modules/ocr/api.py:422 (resume)` |
| `GET /api/projects/{project_id}/ocr/{session_id}/events` (SSE + WS) | `current_user` | `src/lectern/modules/ocr/api.py:432 (events)`, `:446 (events_socket)` |
| `GET /api/web/settings` | `current_user` | `src/lectern/modules/web/api.py:40 (get_settings)` |
| `PUT /api/web/settings` | `require_admin` | `src/lectern/modules/web/api.py:50 (put_settings)` |
| `PUT /api/web/key` | `require_admin` | `src/lectern/modules/web/api.py:57 (put_key)` |
| `DELETE /api/web/key` | `require_admin` | `src/lectern/modules/web/api.py:64 (delete_key)` |
| `GET /api/voice` | `current_user` | `src/lectern/modules/voice/api.py:49 (list_voices)` |
| `PUT /api/voice/{code}` | `require_admin` | `src/lectern/modules/voice/api.py:67 (choose_voice)` |
| `POST /api/voice/language` | `current_user` | `src/lectern/modules/voice/api.py:89 (reply_language)` |
| `POST /api/voice/speak` | `current_user` | `src/lectern/modules/voice/api.py:96 (speak)` |
| `POST /api/chat` | `current_user` | `src/lectern/api/chat.py:70 (chat)` |
| `POST /api/dev/swap-test`, `GET /api/dev/swap-test` | `require_admin` | `src/lectern/api/dev.py:24 (start_swap_test)`, `:48 (get_swap_test)` |

## 4. Agent tools (`24` tools)

Models receive tool names with `_` in place of `.` (e.g. `project_find`).

| Tool name | Source | Confirmation card | Definition (`file:line`) |
|---|---|---|---|
| `project.list` | core | no | `src/lectern/agent/core_tools.py:140` |
| `project.find` | core | no | `src/lectern/agent/core_tools.py:205` |
| `project.search` | core | no | `src/lectern/agent/core_tools.py:240` |
| `document.outline` | core | no | `src/lectern/agent/core_tools.py:277` |
| `document.read` | core | no | `src/lectern/agent/core_tools.py:335` |
| `artifact.write` | core | when message didn't ask for a file | `src/lectern/agent/core_tools.py:411` |
| `artifact.trash` | core | always | `src/lectern/agent/core_tools.py:485` |
| `session.status` | core | no | `src/lectern/agent/core_tools.py:533` |
| `tab.open` | core | no | `src/lectern/agent/core_tools.py:561` |
| `chat.pin` | core | when words aren't the user's | `src/lectern/agent/core_tools.py:626` |
| `chat.unpin` | core | no | `src/lectern/agent/core_tools.py:650` |
| `export.formats` | core | no | `src/lectern/agent/export_tools.py:104` |
| `export.run` | core | when format loses capabilities | `src/lectern/agent/export_tools.py:112` |
| `task.after` | core | always | `src/lectern/agent/followups.py:306` |
| `code.run` | `sandbox` | no | `src/lectern/modules/sandbox/tools.py:359` |
| `code.write` | `sandbox` | only to build image / download a coder an admin chose | `src/lectern/modules/sandbox/tools.py:842` |
| `ocr.start` | `ocr` | always | `src/lectern/modules/ocr/tools.py:229` |
| `ocr.note` | `ocr` | no | `src/lectern/modules/ocr/tools.py:287` |
| `pdf.edit` | `pdf_edit` | when the page would look different | `src/lectern/modules/pdf_edit/tools.py:53` |
| `pdf.fill` | `pdf_edit` | no | `src/lectern/modules/pdf_edit/tools.py:67` |
| `image.generate` | `image` | always, with the Image toggle too | `src/lectern/modules/image/tools.py:397` |
| `web.search` | `web` | always | `src/lectern/modules/web/tools.py:120` |
| `wiki.lookup` | `web` | always | `src/lectern/modules/web/tools.py:176` |
| `web.fetch` | `web` | always | `src/lectern/modules/web/tools.py:280` |

## 5. Database tables

| Database & Alembic tree | Table name | ORM model (`file:line`) | Purpose |
|---|---|---|---|
| `lectern.sqlite` (`src/lectern/migrations/`) | `users` | `src/lectern/core/tables.py:38 (UserRow)` | Local user (`id=1`) and accounts (`login`, `password_hash`, `role`, `disabled`, `child`, 0008) |
| | `logins` | `src/lectern/core/tables.py:60 (LoginRow)` | Active browser logins (`id_hash` SHA-256, per-login `token`, expiry) |
| | `settings` | `src/lectern/core/tables.py:75 (SettingRow)` | App settings (role models, runtime settings, web search enabled) |
| | `projects` | `src/lectern/core/tables.py:82 (ProjectRow)` | Projects (`owner_id`, `uuid`, `name`, `root_path`, `removed_at`) |
| | `downloads` | `src/lectern/core/tables.py:104 (DownloadRow)` | Model download status, progress, and installed Hugging Face `revision` |
| | `image_timings` | `src/lectern/core/tables.py:121 (ImageTimingRow)` | Last generation duration per image model and pixel count |
| `project.sqlite` (`src/lectern/project_migrations/`) | `sessions` | `src/lectern/projects/tables.py:50 (SessionRow)` | Chat (`kind='chat'`) and OCR (`kind='ocr'`) sessions |
| | `messages` | `src/lectern/projects/tables.py:66 (MessageRow)` | Chat transcript (`role`, `content`, `tool_calls`, `attachments`) |
| | `confirmations` | `src/lectern/projects/tables.py:88 (ConfirmationRow)` | Tool confirmation cards (`pending`, `approved`, `declined`, `cancelled` with a `reason`), with their question and kind (p0012) |
| | `artifacts` | `src/lectern/projects/tables.py:108 (ArtifactRow)` | Project files, MIME, text extraction status, provenance (`from_kind`, `from_id`) |
| | `script_runs` | `src/lectern/projects/tables.py:136 (ScriptRunRow)` | Sandbox script executions, input SHA-256, stdout/stderr, outputs |
| | `chat_state` | `src/lectern/projects/tables.py:156 (ChatStateRow)` | Per-chat pins, compaction summary, and queued `follow_ups` JSON |
| | `ui_state` | `src/lectern/projects/tables.py:171 (UiStateRow)` | Open and active project tabs (`key='tabs'`) |
| | `ocr_sessions` | `src/lectern/projects/tables.py:185 (OcrSessionRow)` | OCR job state, source artifact, page counts, published document artifact |
| | `ocr_pages` | `src/lectern/projects/tables.py:208 (OcrPageRow)` | Per-page OCR status, flags (`handwritten`, `cut_off`, `looped`), note, model |
| | `ocr_decisions` | `src/lectern/projects/tables.py:261 (OcrDecisionRow)` | Review answers (`accept`, `keep`, `edit`, `remove`) preserved across re-cleans, with the page fingerprint of a shaky or symbol question (`page_fingerprint`, p0013) |
| | `artifact_chunk_labels` | `src/lectern/projects/tables.py:243 (ChunkLabelRow)` | Maps `(artifact_id, chunk)` to Document block ids (`#b3.2`) |
| | `artifact_text` | `src/lectern/project_migrations/versions/0001_project.py:89` | SQLite FTS5 virtual table queried in `src/lectern/projects/search.py` |

## 6. Frontend routes & project tabs (`web/src/`)

| Route / tab | Source file | API / state hooks | Test file |
|---|---|---|---|
| Router & auth guard | `web/src/router.tsx` | `web/src/api/session.ts`, `web/src/api/client.ts` | `web/src/router.test.tsx` |
| `/login` | `web/src/routes/login.tsx` | `POST /api/login`, `POST /api/password` | `web/src/routes/login.test.tsx` |
| `/first-run` | `web/src/routes/first-run.tsx` | `/api/first-run`, `useDownloadEvents.ts` | `web/src/routes/first-run.test.tsx` |
| `/projects` | `web/src/routes/projects.tsx` | `/api/projects`, `useRuntime.ts` | `web/src/routes/projects.test.tsx` |
| `/projects/$projectId` | `web/src/routes/project.tsx` | `web/src/project/tabs.ts`, `useProjectEvents.ts` | `web/src/routes/project.test.tsx` |
| `/settings/models` | `web/src/routes/settings/models.tsx` | `/api/models`, `/api/runtime`, `/api/web/*`, `/api/voice` (`web/src/voice/voices-card.tsx`) | `web/src/routes/settings/models.test.tsx`, `web/src/voice/voices-card.test.tsx` |
| `/settings/users` | `web/src/routes/settings/users.tsx` | `/api/users` | `web/src/routes/settings/users.test.tsx` |
| Tab: Overview | `web/src/project/overview.tsx` | `/api/projects/{id}/items`, `web/src/api/upload.ts` | `web/src/project/overview.test.tsx` |
| Tab: Chat session | `web/src/project/chat.tsx` | `useSessionEvents.ts`, `useStickToBottom.ts`, `web/src/project/file-picker.tsx` | `web/src/project/chat.test.tsx` |
| Theme: System, Light, Dark | `web/src/theme.ts`, `web/src/appearance-card.tsx`, `web/public/theme.js` | `localStorage` `lectern.theme`, other tabs followed from `web/src/main.tsx` (`themeFollowsOtherTabs`); the colours in `web/src/index.css` | `web/src/theme.test.ts`, `web/src/appearance-card.test.tsx`, `web/src/theme-contrast.test.ts` |
| Depth: the light behind the page, shadows, glow, the sheet a chat lies on | `web/src/index.css` (`--open`, `--depth`, `body::before`, `.open-light`, `.chat-sheet`), `web/src/project/chat.tsx` (`chat-sheet`, `started`), `web/src/open-light.tsx` (`OpenLight`, `EmptyNote`: empty chat, Projects with 0 to 4) | — | `web/src/open-light.test.tsx`, `web/src/theme-contrast.test.ts` |
| Read aloud (chat replies) | `web/src/voice/read-aloud.tsx`, `player.ts`, `speech-text.ts`, `use-auto-read.ts` | `/api/voice/language`, `/api/voice/speak`, Web Audio | `web/src/voice/*.test.ts(x)` |
| Tab: OCR session | `web/src/project/ocr.tsx` | `web/src/project/ocr-api.ts`, `ocr-steps.tsx`, `ocr-line.tsx` | `web/src/project/ocr.test.tsx` |
| Tab: OCR review | `web/src/project/review.tsx` | `PUT /doubts/{id}`, `POST /doubts/{id}/others` | `web/src/project/review.test.tsx` |
| Tab: Document | `web/src/project/document.tsx` | `web/src/project/export-buttons.tsx` | `web/src/project/document.test.tsx` |
| Tab: File preview | `web/src/project/file.tsx` | `/artifacts/{id}/content`, `/markdown`, `/view` | `web/src/project/file.test.tsx` |
