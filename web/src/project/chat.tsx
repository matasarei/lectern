import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Fragment, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { TFunction } from "i18next";
import { AtSign, Paperclip, SendHorizontal, Square, Volume2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import { EmptyNote, OpenLight } from "../open-light";
import { apiFetch, apiPost, apiRaw, ApiError } from "../api/client";
import type {
  Artifact,
  CardField,
  Chat,
  ChatMessage,
  CutOff,
  ProjectItems,
  StoredCard,
  Tab,
  ToolCall,
  ToolRef,
} from "../api/types";
import { isToolRef } from "../api/types";
import { uploadFile } from "../api/upload";
import { useIsAdmin } from "../api/session";
import { ErrorNote } from "../components";
import { FileList, listKey, matchingFiles, optionId } from "./file-picker";
import { formatTokens } from "../format";
import { ImageSparkleIcon } from "../icons";
import { useLanguageName } from "../hooks/useLanguageName";
import { useRuntime } from "../hooks/useRuntime";
import { useStickToBottom } from "../hooks/useStickToBottom";
import { Markdown } from "../lazy-markdown";
import { ExportButtons } from "./export-buttons";
import { ImagePreview } from "./file";
import { OcrLine } from "./ocr-line";
import { modelWaitText } from "../status";
import { type LiveTurn, useSessionEvents } from "../hooks/useSessionEvents";
import { player } from "../voice/player";
import { ReadAloud } from "../voice/read-aloud";
import { useAutoRead } from "../voice/use-auto-read";

const ARGS_SHOWN = 80;
// The Image toggle's shapes (image.generate's `shape`).
const IMAGE_SHAPES = ["square", "portrait", "landscape", "large"] as const;
const RESULT_SHOWN = 120;

/** A chat: the transcript, the reply streaming in, tool calls as grey lines, cards that ask
 * before something is deleted, and the message box. */
export function ChatTab({
  projectId,
  sessionId,
  onOpen,
}: {
  projectId: number;
  sessionId: number;
  onOpen: (tab: Tab, focus?: boolean) => void; // focus false: add the tab without showing it
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const base = `/api/projects/${projectId}/sessions/${sessionId}`;
  const chat = useQuery({
    queryKey: ["chat", projectId, sessionId],
    queryFn: () => apiFetch<Chat>(base),
  });
  // Read replies aloud: when a turn ends while the page watches, its reply is read. `readAfter`
  // is the message that turn answered, so the reply read is the one after it, not an older one
  // still on screen before the transcript is fetched again. A follow-up's turn answers no
  // message: for it, that is the newest message there was when the turn started.
  const [autoRead, setAutoRead] = useAutoRead();
  const [readAfter, setReadAfter] = useState<number | null>(null);
  const autoReadRef = useRef(autoRead);
  const turnRef = useRef(0);
  const onTurnEnded = useCallback(() => {
    if (autoReadRef.current) setReadAfter(turnRef.current);
  }, []);
  const live = useSessionEvents(projectId, sessionId, onOpen, onTurnEnded);
  const newest = chat.data?.messages.at(-1)?.id ?? 0;
  const wasRunning = useRef(false);
  useEffect(() => {
    autoReadRef.current = autoRead;
    if (live.running && !wasRunning.current) turnRef.current = live.messageId ?? newest;
    wasRunning.current = live.running;
  }, [autoRead, live.running, live.messageId, newest]);

  // The transcript follows what's added to it, unless the person has scrolled up to read.
  const { ref: stickToBottom, follow: followTranscript } = useStickToBottom<HTMLDivElement>();

  const [started, setStarted] = useState(false);
  const [text, setText] = useState("");
  const [attached, setAttached] = useState<Artifact[]>([]);
  // The Image toggle: the next message asks for a picture, in this shape. It goes off once
  // the message is sent, so a picture is always a choice made for that message.
  const [image, setImage] = useState<(typeof IMAGE_SHAPES)[number] | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  // Choosing a file already in the project: from the button, or "@name" in the box (`start`:
  // where the "@" is, so the "@name" text goes when a file is chosen).
  const [pick, setPick] = useState<{ query: string; start: number | null } | null>(null);
  const [active, setActive] = useState(0);
  const listId = useId();
  const items = useQuery({
    queryKey: ["items", projectId],
    queryFn: () => apiFetch<ProjectItems>(`/api/projects/${projectId}/items`),
    enabled: pick !== null,
  });

  const send = useMutation({
    mutationFn: () =>
      apiPost<{ message_id: number }>(`${base}/messages`, {
        text,
        attachments: attached.map((a) => a.id),
        ...(image ? { tool: { name: "image.generate", arguments: { shape: image } } } : {}),
      }),
    onSuccess: () => {
      setText("");
      setAttached([]);
      setImage(null);
      setPick(null); // a list left open belongs to the text that just went
      followTranscript(); // what was sent, and its reply, are what they want to see
      void queryClient.invalidateQueries({ queryKey: ["chat", projectId, sessionId] });
    },
  });
  const stop = useMutation({ mutationFn: () => apiPost(`${base}/stop`) });
  const cancel = useMutation({
    mutationFn: (id: string) => apiFetch(`${base}/followups/${id}`, { method: "DELETE" }),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["chat", projectId, sessionId] }),
  });
  const decide = useMutation({
    mutationFn: ({ id, approve, values }: { id: number; approve: boolean; values?: CardValues }) =>
      apiPost(`${base}/confirmations/${id}`, { approve, values }),
  });
  // Stops one tool at work (an image being made); the turn goes on.
  const stopTool = useMutation({
    mutationFn: (callId: string) => apiPost(`${base}/tools/${encodeURIComponent(callId)}/stop`),
  });
  const attach = useMutation({
    mutationFn: async (files: File[]) => {
      const added: Artifact[] = [];
      for (const file of files) added.push(await uploadFile(projectId, file));
      return added;
    },
    onSuccess: (added) => {
      setAttached((prev) => [...prev, ...added]);
      void queryClient.invalidateQueries({ queryKey: ["items", projectId] });
    },
  });

  if (chat.isError) {
    return (
      <ErrorNote message={chat.error instanceof ApiError ? chat.error.detail : t("common.loadFailed")} />
    );
  }
  if (!chat.data) return <p className="p-4 text-muted">{t("common.loading")}</p>;

  const attachLabel = attach.isPending ? t("chat.attaching") : t("chat.attach");
  const choices = pick
    ? matchingFiles(items.data?.artifacts ?? [], pick.query, attached.map((a) => a.id))
    : [];
  const choose = (file: Artifact) => {
    setAttached((prev) => [...prev, file]);
    if (pick?.start != null) {
      setText(text.slice(0, pick.start) + text.slice(pick.start + 1 + pick.query.length));
    }
    setPick(null);
  };
  // The field the list belongs to names it and its active option, for screen readers.
  const listAria = (open: boolean) =>
    open
      ? {
          "aria-controls": listId,
          "aria-expanded": true,
          "aria-autocomplete": "list" as const,
          "aria-activedescendant": choices[active] ? optionId(listId, choices[active]) : undefined,
        }
      : {};
  const onListKey = (key: string) =>
    pick !== null && listKey(key, choices, active, setActive, choose, () => setPick(null));

  // What waits for an OCR session to run; a notice (no tool) is only a message, not a step
  const steps = chat.data.followups.filter((f) => f.tool !== "");
  const busy = live.running || chat.data.state !== "idle";
  const canSend = !busy && text.trim().length > 0 && !send.isPending && !attach.isPending;
  const error =
    send.error ?? stop.error ?? decide.error ?? stopTool.error ?? attach.error ?? cancel.error;

  // Before the first message: the light, the mark and the line. They go when it is sent, and the
  // sheet comes. That stays so: for a moment between a turn's events and the reloaded
  // transcript (a turn that ends at once, a stream that reconnects) neither says that the chat
  // has begun, and the page must not blink back. ChatTab is keyed by the session.
  const begun = chat.data.messages.length > 0 || live.running;
  if (begun && !started) setStarted(true);
  const fresh = !begun && !started;

  return (
    // relative, and no z-index here or above: the sheet (z-index -1) lies over the light and under the text
    <div className="relative grid h-full max-h-full grid-rows-[minmax(0,1fr)_auto] pb-4">
      {/* Outside the transcript, whose fading end would cut the light off. */}
      <OpenLight on={fresh} />
      {/* After the light, so that it lies on top of it; outside the transcript, so it never scrolls */}
      <div className="chat-sheet" data-on={!fresh || undefined} aria-hidden data-testid="chat-sheet" />
      <div
        ref={stickToBottom}
        className="fade-end overflow-y-auto"
        data-testid="transcript"
      >
        {/* The column of text; the box around it scrolls, so its scrollbar is at the window's
            edge and the wheel works anywhere in the tab. */}
        <div className={`mx-auto grid max-w-3xl grid-cols-[minmax(0,1fr)] gap-5 px-4 py-5 ${fresh ? "min-h-full content-center" : "content-start"}`}>
          {fresh && <EmptyNote large>{t("chat.empty")}</EmptyNote>}
          <Transcript
            projectId={projectId}
            chatId={sessionId}
            messages={chat.data.messages}
            stored={chat.data.cards}
            summarised={chat.data.summary.messages}
            live={live}
            followups={chat.data.followups}
            onOpen={onOpen}
            onDecide={(id, approve, values) => decide.mutate({ id, approve, values })}
            onStopTool={(callId) => stopTool.mutate(callId)}
            readAfter={readAfter}
            onReadStarted={() => setReadAfter(null)}
            liveReply={
              hasLiveReply(live) && (
                <LiveReply
                  live={live}
                  placed={new Set(chat.data.messages.flatMap((m) => m.tool_calls?.map((c) => c.id) ?? []))}
                  onDecide={(id, approve, values) => decide.mutate({ id, approve, values })}
                />
              )
            }
          />
          {live.error && <ErrorNote message={live.error} />}
          {live.stopped && <p className="text-sm text-muted">{t("chat.stopped")}</p>}
          <CompactionNote state={live.compaction} />
          {error && (
            <ErrorNote message={error instanceof ApiError ? error.detail : t("common.loadFailed")} />
          )}
        </div>
      </div>

      <form
        className="mx-4 grid gap-2 message-box p-3 md:mx-auto md:w-full md:max-w-[46rem]"
        onSubmit={(e) => {
          e.preventDefault();
          if (canSend) send.mutate();
        }}
      >
        <PinnedStrip projectId={projectId} sessionId={sessionId} pinned={chat.data.pinned} />
        {steps.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-xs" data-testid="followups">
            <span className="font-semibold text-muted">{t("chat.followups")}</span>
            {steps.map((f) => (
              <span key={f.id} className="flex items-center gap-1 rounded-full bg-sunken px-3 py-0.5">
                {f.label}
                <button
                  type="button"
                  aria-label={t("chat.cancelFollowup", { label: f.label })}
                  disabled={cancel.isPending}
                  onClick={() => cancel.mutate(f.id)}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
        {attached.length > 0 && (
          <ul className="flex flex-wrap gap-2">
            {attached.map((a) => (
              <li key={a.id} className="flex items-center gap-1 rounded-full bg-sunken px-3 py-0.5 text-xs">
                {a.name}
                <button
                  type="button"
                  aria-label={t("chat.removeAttachment", { name: a.name })}
                  onClick={() => setAttached((prev) => prev.filter((p) => p.id !== a.id))}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
        <textarea
          aria-label={t("chat.inputLabel")}
          placeholder={image ? t("chat.imagePlaceholder") : t("chat.placeholder")}
          rows={2}
          className="field-sizing-content max-h-60 min-h-12 w-full resize-none bg-transparent px-1 text-[0.9375rem] outline-none"
          value={text}
          {...listAria(pick?.start != null)}
          onChange={(e) => {
            setText(e.target.value);
            // "@" at the start or after a space opens the list; what follows filters it.
            const caret = e.target.selectionStart ?? e.target.value.length;
            const at = /(^|\s)@([^\s@]*)$/.exec(e.target.value.slice(0, caret));
            if (at) {
              setPick({ query: at[2], start: caret - at[2].length - 1 });
              setActive(0);
            } else if (pick?.start != null) setPick(null);
          }}
          onKeyDown={(e) => {
            if (pick?.start != null && onListKey(e.key)) {
              e.preventDefault();
              return;
            }
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              if (canSend) send.mutate();
            }
          }}
        />
        {pick && (
          <div className="grid gap-1">
            {pick.start === null && (
              <input
                type="search"
                autoFocus
                aria-label={t("chat.pickerSearch")}
                placeholder={t("chat.pickerSearch")}
                className="input px-2 py-1 text-sm"
                value={pick.query}
                {...listAria(true)}
                onChange={(e) => {
                  setPick({ query: e.target.value, start: null });
                  setActive(0);
                }}
                onKeyDown={(e) => {
                  if (onListKey(e.key)) e.preventDefault();
                }}
              />
            )}
            <FileList
              id={listId}
              files={choices}
              active={active}
              onPick={choose}
              loading={items.isPending}
            />
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="btn-secondary btn-icon"
            aria-label={attachLabel}
            title={attachLabel}
            onClick={() => picker.current?.click()}
          >
            {attach.isPending ? <span className="spinner size-4" /> : <Paperclip className="size-5" />}
          </button>
          <button
            type="button"
            className="btn-secondary btn-icon"
            aria-label={t("chat.mention")}
            title={t("chat.mention")}
            onClick={() => {
              setPick(pick?.start === null ? null : { query: "", start: null });
              setActive(0);
            }}
          >
            <AtSign className="size-5" />
          </button>
          <button
            type="button"
            className={`${image ? "btn-primary" : "btn-secondary"} btn-icon`}
            aria-pressed={image !== null}
            aria-label={t("chat.imageToggle")}
            title={t("chat.imageToggleHint")}
            onClick={() => setImage(image ? null : "square")}
          >
            <ImageSparkleIcon className="size-5" />
          </button>
          <button
            type="button"
            className={`${autoRead ? "btn-primary" : "btn-secondary"} btn-icon`}
            aria-pressed={autoRead}
            aria-label={t("voice.autoRead")}
            title={t("voice.autoReadHint")}
            onClick={() => {
              if (autoRead) player.stop();
              setAutoRead(!autoRead);
            }}
          >
            <Volume2 className="size-5" />
          </button>
          {image && (
            <select
              aria-label={t("chat.imageShape")}
              className="input px-2 py-1 text-sm"
              value={image}
              onChange={(e) => setImage(e.target.value as (typeof IMAGE_SHAPES)[number])}
            >
              {IMAGE_SHAPES.map((shape) => (
                <option key={shape} value={shape}>
                  {t(`chat.choice.shape.${shape}`)}
                </option>
              ))}
            </select>
          )}
          <input
            ref={picker}
            type="file"
            multiple
            hidden
            data-testid="attach-picker"
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              if (files.length) attach.mutate(files);
              e.target.value = "";
            }}
          />
          <span className="ml-auto" />
          {busy ? (
            <button
              type="button"
              className="btn-secondary btn-icon bg-hover text-ink"
              aria-label={t("chat.stop")}
              title={t("chat.stop")}
              onClick={() => stop.mutate()}
            >
              <Square className="size-4 fill-current" />
            </button>
          ) : (
            <button
              type="submit"
              className="btn-primary btn-icon"
              aria-label={t("chat.send")}
              title={t("chat.send")}
              disabled={!canSend}
            >
              <SendHorizontal className="size-5" />
            </button>
          )}
        </div>
        {/* Their own line: in the buttons' row they wrapped it, and Send went alone below. */}
        {(live.model || live.usage) && (
          <div className="flex flex-wrap gap-x-3 gap-y-0.5">
            {live.model && (
              <span className="text-xs text-muted" data-testid="model-line">
                {t("chat.model", { model: live.model.model_id, ctx: live.model.ctx.toLocaleString("en") })}
              </span>
            )}
            {live.usage && <UsageLine usage={live.usage} />}
          </div>
        )}
      </form>
    </div>
  );
}

type Group = { kind: "user" | "reply"; start: number; messages: ChatMessage[] };

/** The transcript as the person's messages and the model's replies: a reply is the run of
 * assistant and tool messages up to the next message from the person. A run also breaks at
 * each of `breaks` (message indexes where a marker goes), so the marker sits between cards. */
export function groupReplies(messages: ChatMessage[], breaks: number[]): Group[] {
  const groups: Group[] = [];
  messages.forEach((message, index) => {
    const kind = message.role === "user" ? "user" : "reply";
    const open = groups.at(-1);
    if (kind === "reply" && open?.kind === "reply" && !breaks.includes(index)) {
      open.messages.push(message);
    } else {
      groups.push({ kind, start: index, messages: [message] });
    }
  });
  return groups;
}

/** The newest message that draws a live line for each OCR session (a session's id → the
 * message's): a notice from the model, or ocr.start's result. */
function newestAboutSession(messages: ChatMessage[]): Map<number, number> {
  const newest = new Map<number, number>();
  for (const message of messages) {
    if (message.role !== "assistant" && message.tool_name !== "ocr.start") continue;
    for (const ref of message.refs) if (ref.kind === "session") newest.set(ref.id, message.id);
  }
  return newest;
}

/** Whether a reply has anything of its own to show (tool results only show under their call). */
function shows(group: Group): boolean {
  return group.messages.some((m) => m.role === "assistant" && (m.content || m.tool_calls?.length));
}

/** What a reply says, as Markdown: its messages' text, without the tool lines. */
function replyText(messages: ChatMessage[]): string {
  return messages
    .filter((m) => m.role === "assistant" && m.content)
    .map((m) => m.content)
    .join("\n\n");
}

/** What a reply's Read aloud reads: the whole reply, or, when Read replies aloud has a new
 * reply to read, only its messages after `readAfter` and started unasked. A follow-up's reply
 * joins the card of the reply before it, which was read already. */
function reading(group: Group, readAfter: number | null): { markdown: string; autoStart: boolean } {
  const unread = readAfter === null ? "" : replyText(group.messages.filter((m) => m.id > readAfter));
  return unread ? { markdown: unread, autoStart: true } : { markdown: replyText(group.messages), autoStart: false };
}

/** One reply from the model: its tool lines, its text, and, while it runs, the live part. */
function Reply({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="grid w-full min-w-0 grid-cols-[minmax(0,1fr)] gap-2"
      data-testid="reply"
    >
      {children}
    </div>
  );
}

function Transcript({
  projectId,
  chatId,
  messages,
  stored,
  summarised,
  live,
  liveReply,
  followups,
  onOpen,
  onDecide,
  onStopTool,
  readAfter,
  onReadStarted,
}: {
  projectId: number;
  chatId: number;
  messages: ChatMessage[];
  stored: StoredCard[]; // the chat's cards no longer waiting, as they were left
  summarised: number; // how many of the first messages the summary stands in for
  live: LiveTurn;
  liveReply: React.ReactNode; // the reply as it streams in; it joins the last reply's card
  followups: Chat["followups"];
  onOpen: (tab: Tab) => void;
  onDecide: Decide;
  onStopTool: (callId: string) => void;
  readAfter: number | null; // read the newest reply aloud, if it comes after this message
  onReadStarted: () => void;
}) {
  const { t } = useTranslation();
  const results = new Map(
    messages.filter((m) => m.role === "tool").map((m) => [m.tool_call_id, m] as const),
  );
  // A card shows under the line of the call it asks about (the live reply has the others):
  // the live turn's as it goes, else the stored one, so it's still there after a reload.
  const cards = new Map<string, LiveTurn["cards"][number]>(
    stored.map((card) => [card.call_id, fromStored(card)] as const),
  );
  for (const card of live.cards) cards.set(card.call_id, card);
  const newest = newestAboutSession(messages);
  // The markers go where the model's view starts: after the messages covered by the summary,
  // and after any it had to leave out of the last call (counted from the summary on).
  const leftOut = live.context?.left_out ?? 0;
  const viewStarts = summarised + leftOut;
  const groups = groupReplies(messages, [summarised, viewStarts]);
  const last = groups.at(-1);
  // The live reply joins the last card only when that card answers this turn's message: until
  // the transcript is read again, the last card is still the previous turn's. A follow-up's
  // turn has no message of its own and continues the last reply.
  const liveJoins =
    last?.kind === "reply" &&
    (live.messageId === null || groups.at(-2)?.messages[0].id === live.messageId);
  return (
    <>
      {groups.map((group) => (
        <div key={group.messages[0].id} className="grid grid-cols-[minmax(0,1fr)] gap-2">
          {summarised > 0 && group.start === summarised && (
            <p className="border-y border-dashed border-line py-1 text-center text-xs text-muted" role="note">
              {t("chat.summarised", { count: summarised })}
            </p>
          )}
          {leftOut > 0 && group.start === viewStarts && (
            <p className="border-y border-dashed border-line py-1 text-center text-xs text-muted" role="note">
              {t("chat.leftOut", { count: leftOut })}
            </p>
          )}
          {group.kind === "user" ? (
            <UserMessage message={group.messages[0]} />
          ) : (
            (shows(group) || (group === last && liveJoins && liveReply)) && (
              <Reply>
                {group.messages
                  .filter((message) => message.role === "assistant") // results show under their call
                  .map((message) => (
                    <Fragment key={message.id}>
                      {message.tool_calls?.map((call) => (
                        <Fragment key={call.id}>
                          <ToolLine
                            projectId={projectId}
                            call={call}
                            result={results.get(call.id)}
                            progress={live.progress[call.id]}
                            followups={followups}
                            newestAbout={newest}
                            onOpen={onOpen}
                            onStop={() => onStopTool(call.id)}
                          />
                          {cards.has(call.id) && <ConfirmCard card={cards.get(call.id)!} onDecide={onDecide} />}
                        </Fragment>
                      ))}
                      {message.content && <Markdown text={message.content} />}
                      {/* The notice says where the session stood when it was written; the
                          line under the newest about it says where it stands now. */}
                      {message.refs
                        .filter(isToolRef)
                        .filter((r) => r.kind === "session" && newest.get(r.id) === message.id)
                        .map((r) => (
                          <OcrLine
                            key={r.id}
                            projectId={projectId}
                            sessionId={r.id}
                            then={followups
                              .filter((f) => f.ocr_session_id === r.id && f.tool !== "")
                              .map((f) => f.what || f.label)}
                            onOpen={onOpen}
                          />
                        ))}
                      {message.refs.length > 0 && (
                        <FinishedActions
                          projectId={projectId}
                          chatId={chatId}
                          refs={message.refs.filter(isToolRef)}
                          followups={followups}
                          onOpen={onOpen}
                        />
                      )}
                    </Fragment>
                  ))}
                {group === last && liveJoins && liveReply}
                {/* Read aloud once the reply is finished: not while its turn still writes it. */}
                {!(group === last && liveJoins && live.running) && (
                  <ReadAloud
                    readingKey={`${chatId}:${group.messages[0].id}`}
                    {...reading(group, group === last ? readAfter : null)}
                    onAutoStarted={onReadStarted}
                  />
                )}
              </Reply>
            )
          )}
        </div>
      ))}
      {!liveJoins && liveReply && <Reply>{liveReply}</Reply>}
      {live.context && live.context.released > 0 && (
        <p className="text-xs text-muted" role="note">
          {t("chat.released", { count: live.context.released })}
        </p>
      )}
      {live.context && live.context.stubbed_files.length > 0 && (
        <p className="text-xs text-muted" role="note">
          {t("chat.tooLong", { names: live.context.stubbed_files.join(", ") })}
        </p>
      )}
    </>
  );
}

/** Under a chat's "OCR · … finished" message (the only assistant message with refs): open its
 * Document, or export it, without asking the model. */
function FinishedActions({
  projectId,
  chatId,
  refs,
  followups,
  onOpen,
}: {
  projectId: number;
  chatId: number;
  refs: ToolRef[];
  followups: Chat["followups"];
  onOpen: (tab: Tab) => void;
}) {
  const { t } = useTranslation();
  const exportNow = useMutation({
    mutationFn: (id: string) =>
      apiPost(`/api/projects/${projectId}/sessions/${chatId}/followups/${id}/run`),
  });
  const session = refs.find((r) => r.kind === "session");
  const document = refs.find((r) => r.kind === "artifact");
  if (!session) return null;
  // An export queued for this session that waits for its Document to be clear: the way on
  // is to finish it (the Document, the OCR tab) or to run that export now. The format
  // buttons would make a second file beside it, so they stay out of the way.
  const waiting = followups.filter((f) => f.ocr_session_id === session.id && f.tool !== "");
  if (waiting.length > 0) {
    return (
      <div className="grid gap-2" data-testid="finished">
        <div className="flex flex-wrap gap-3 text-sm">
          {document && (
            <button
              className="text-accent hover:underline"
              onClick={() => onOpen({ kind: "document", id: session.id })}
            >
              {t("chat.openDocument")}
            </button>
          )}
          <button className="text-accent hover:underline" onClick={() => onOpen({ kind: "session", id: session.id })}>
            {t("chat.openOcr")}
          </button>
        </div>
        <div className="flex flex-wrap gap-2">
          {waiting.map((f) => (
            <button
              key={f.id}
              className="btn-secondary px-2 py-0.5 text-xs"
              disabled={exportNow.isPending}
              onClick={() => exportNow.mutate(f.id)}
            >
              {t("chat.exportNow", { what: capitalised(f.what || f.label) })}
            </button>
          ))}
        </div>
        {exportNow.error && (
          <ErrorNote
            message={exportNow.error instanceof ApiError ? exportNow.error.detail : t("common.loadFailed")}
          />
        )}
      </div>
    );
  }
  if (!document) return null; // a session that stopped: nothing to open yet
  return (
    <div className="grid gap-2" data-testid="finished">
      <button
        className="w-fit text-left text-sm text-accent hover:underline"
        onClick={() => onOpen({ kind: "document", id: session.id })}
      >
        {t("chat.openDocument")}
      </button>
      {/* A hold message whose exports have run: they're in the chat below it, and Export
          buttons here would only make a second file. */}
      {!session.hold && <ExportButtons projectId={projectId} artifactId={document.id} onOpen={onOpen} />}
    </div>
  );
}

/** "export to DOCX" → "Export to DOCX". */
function capitalised(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function UserMessage({ message }: { message: ChatMessage }) {
  const { t } = useTranslation();
  return (
    <div
      className="ml-auto grid max-w-[85%] gap-1 rounded-2xl rounded-br-md bg-accent-soft shadow-rest px-4 py-2.5 text-[0.9375rem]"
      data-testid="user-message"
    >
      <p className="whitespace-pre-wrap">{message.content}</p>
      {message.attachments.length > 0 && (
        <p className="text-xs text-muted">
          {t("chat.attachments", {
            names: message.attachments.map((a) => a.name ?? "?").join(", "),
          })}
        </p>
      )}
    </div>
  );
}

function ToolLine({
  projectId,
  call,
  result,
  progress,
  followups,
  newestAbout,
  onOpen,
  onStop,
}: {
  projectId: number;
  call: ToolCall;
  result: ChatMessage | undefined;
  progress: LiveTurn["progress"][string] | undefined;
  followups: Chat["followups"];
  newestAbout: Map<number, number>;
  onOpen: (tab: Tab) => void;
  onStop: () => void;
}) {
  const { t } = useTranslation();
  const name = result?.tool_name ?? call.function.name;
  const args = shortArgs(call.function.arguments);
  const first = result?.content.split("\n")[0] ?? t("chat.noResult");
  const script = result && name === "code.write" ? writtenScript(result.content) : null;
  // The session ocr.start began: its progress shows under the line
  const ocr =
    name === "ocr.start"
      ? result?.refs.filter(isToolRef).find((r) => r.kind === "session")
      : undefined;
  // A language worth adding, when the chat model translated: under the line, with the way there
  const language =
    name === "translate" ? result?.refs.find((r) => r.kind === "language") : undefined;
  return (
    // min-w-0: the one-row line mustn't widen the reply past its bubble; it is cut with … instead
    <div className="grid min-w-0 gap-1">
      <details className="tool-line -mx-2 min-w-0 text-xs text-muted" data-testid="tool-line">
        {/* One row, cut with … where it doesn't fit: the whole call and result are in the fold */}
        <summary className="cursor-pointer overflow-hidden text-ellipsis whitespace-nowrap font-mono">
          {t("chat.toolCall", { name, args })} → {cut(first, RESULT_SHOWN)}
        </summary>
        {/* The whole call, which the line cuts short: there before the result is (a card waits) */}
        <pre className="mt-1 whitespace-pre-wrap rounded-lg bg-sunken p-3 font-mono" data-testid="tool-arguments">
          {fullArgs(call.function.arguments)}
        </pre>
        {result && <pre className="mt-1 whitespace-pre-wrap rounded-lg bg-sunken p-3">{result.content}</pre>}
      </details>
      {!result && progress && <Progress progress={progress} onStop={onStop} />}
      {script && <ScriptCode projectId={projectId} path={script} />}
      {language?.kind === "language" && <LanguageHint code={language.code} />}
      {ocr && newestAbout.get(ocr.id) === result?.id && (
        <OcrLine
          projectId={projectId}
          sessionId={ocr.id}
          then={followups
            .filter((f) => f.ocr_session_id === ocr.id && f.tool !== "")
            .map((f) => f.what || f.label)}
          onOpen={onOpen}
        />
      )}
    </div>
  );
}

/** Under a translation the chat model made: the language has a model made for translation on
 * this computer. An admin gets the way to add it; anyone else, who to ask. */
function LanguageHint({ code }: { code: string }) {
  const { t } = useTranslation();
  const admin = useIsAdmin();
  const language = useLanguageName()(code);
  return (
    <p className="text-xs text-muted" role="note" data-testid="language-hint">
      {t("chat.languageHint", { language })}{" "}
      {admin ? (
        <Link to="/settings/languages" className="text-accent underline-offset-4 hover:underline">
          {t("chat.languageHintAdd", { language })}
        </Link>
      ) : (
        t("chat.languageHintAsk", { language })
      )}
    </p>
  );
}

function Progress({ progress, onStop }: { progress: LiveTurn["progress"][string]; onStop: () => void }) {
  const { t } = useTranslation();
  const { label, done, total, line, seconds, stoppable } = progress;
  // A tool that can be stopped on its own (an image being made) has its own Stop.
  const stop = stoppable ? (
    <button type="button" className="btn-secondary px-2 py-0.5 text-xs" onClick={onStop}>
      {t("chat.stopTool")}
    </button>
  ) : null;
  if (done !== undefined && total) {
    const pct = Math.min(100, Math.floor((done / total) * 100));
    return (
      <div className="grid gap-1 text-xs text-muted" data-testid="progress">
        <span className="flex items-center justify-between gap-2">
          {t("chat.progressBar", { label, pct })}
          {stop}
        </span>
        <progress className="h-1.5 w-full overflow-hidden rounded-full [&::-moz-progress-bar]:bg-accent [&::-webkit-progress-bar]:bg-sunken [&::-webkit-progress-value]:bg-accent" max={100} value={pct} />
      </div>
    );
  }
  return (
    <div className="flex items-start justify-between gap-2 text-xs text-muted" data-testid="progress">
      <p>
        {seconds !== undefined ? t("chat.progressSeconds", { label, seconds }) : label}
        {line ? <span className="block truncate font-mono">{line}</span> : null}
      </p>
      {stop}
    </div>
  );
}

/** "Wrote scripts/penalty.py (3 lines) …" → "scripts/penalty.py". */
export function writtenScript(text: string): string | null {
  return /^Wrote (scripts\/.+?\.py) \(/.exec(text)?.[1] ?? null;
}

/** The script code.write saved, shown in the chat so the person sees what computed the answer. */
function ScriptCode({ projectId, path }: { projectId: number; path: string }) {
  const { t } = useTranslation();
  const items = useQuery({
    queryKey: ["items", projectId],
    queryFn: () => apiFetch<ProjectItems>(`/api/projects/${projectId}/items`),
  });
  const id = items.data?.artifacts.find((a) => a.name === path)?.id;
  const code = useQuery({
    queryKey: ["file-text", projectId, id],
    queryFn: async () => (await apiRaw(`/api/projects/${projectId}/artifacts/${id}/content`)).text(),
    enabled: id !== undefined,
  });
  return (
    <details className="text-xs" data-testid="script">
      <summary className="cursor-pointer text-muted">
        {t("chat.script")} · <span className="font-mono">{path}</span>
      </summary>
      <pre className="mt-1 overflow-x-auto rounded-lg bg-sunken p-3 font-mono">
        {code.data ?? t("chat.scriptLoading")}
      </pre>
    </details>
  );
}

/** `text` up to `limit` characters, with … when it was longer. */
function cut(text: string, limit: number): string {
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
}

/** A call's arguments in full, one per line: the JSON indented, or as it came when it isn't. */
export function fullArgs(json: string): string {
  try {
    return JSON.stringify(JSON.parse(json || "{}"), null, 2);
  } catch {
    return json;
  }
}

/** `{"query": "lease"}` → `"lease"`; several arguments → `query="lease", kind="files"`. */
export function shortArgs(json: string): string {
  let parsed: unknown;
  try {
    parsed = JSON.parse(json || "{}");
  } catch {
    return json.slice(0, ARGS_SHOWN);
  }
  if (!parsed || typeof parsed !== "object") return "";
  const entries = Object.entries(parsed as Record<string, unknown>);
  const text =
    entries.length === 1
      ? JSON.stringify(entries[0][1])
      : entries.map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ");
  return text.length > ARGS_SHOWN ? `${text.slice(0, ARGS_SHOWN)}…` : text;
}

/** Whether the live reply has anything to show: it runs, asks, streams, or reports its speed. */
function hasLiveReply(live: LiveTurn): boolean {
  return live.running || live.cards.length > 0 || live.text !== "" || Boolean(live.stats?.tps);
}

/** What the person left in a card's fields, by field name: a text or a choice, or the pictures
 * of an "images" field they kept. */
type CardValues = Record<string, string | string[]>;
type Decide = (confirmationId: number, approve: boolean, values?: CardValues) => void;

/** "about 40 s", "about 3 min": an estimate, said as one. */
export function waitText(t: TFunction, seconds: number): string {
  return seconds < 60
    ? t("chat.aboutSeconds", { seconds: Math.max(5, Math.round(seconds / 5) * 5) })
    : t("chat.aboutMinutes", { minutes: Math.round(seconds / 60) });
}

/** The pictures a card offers to work from, each with a thumbnail: the person can take one off
 * (and put it back) before running it, not add another. */
function CardPictures({
  field,
  kept,
  onChange,
}: {
  field: Extract<CardField, { kind: "images" }>;
  kept: string[];
  onChange: (value: string[]) => void;
}) {
  const { t } = useTranslation();
  return (
    <fieldset className="grid gap-1">
      <legend className="text-xs text-muted">{t(`chat.field.${field.name}`)}</legend>
      <div className="flex flex-wrap gap-2">
        {field.choices.map((choice) => {
          const on = kept.includes(choice.value);
          return (
            <div key={choice.value} className="grid w-24 gap-1 text-xs">
              <ImagePreview
                url={choice.url}
                name={choice.value}
                className={`h-24 w-24 rounded border border-line object-cover ${on ? "" : "opacity-40"}`}
              />
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={on}
                  onChange={() =>
                    onChange(
                      on
                        ? kept.filter((path) => path !== choice.value)
                        : field.value.filter((path) => path === choice.value || kept.includes(path)),
                    )
                  }
                />
                <span className="truncate" title={choice.value}>
                  {choice.value.split("/").pop()}
                </span>
              </label>
            </div>
          );
        })}
      </div>
      {kept.length < field.value.length && (
        <p className="text-xs text-muted">{t("chat.picturesTakenOff")}</p>
      )}
    </fieldset>
  );
}

/** A card's text box, as tall as its text up to its max-h (then it scrolls), so a long prompt
 * is read whole, not three lines at a time. It fits again as the text changes and as the window
 * does, since a narrower box wraps the same text onto more lines. */
function CardText({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const box = useRef<HTMLTextAreaElement>(null);
  const fit = useCallback(() => {
    const element = box.current;
    if (!element) return;
    element.style.height = "auto";
    // scrollHeight is the text and padding; the border-box height adds the border
    const border = element.offsetHeight - element.clientHeight;
    element.style.height = `${element.scrollHeight + border}px`;
  }, []);
  useLayoutEffect(fit, [fit, value]); // again whenever the text changes
  useEffect(() => {
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [fit]);
  return (
    <textarea
      ref={box}
      className="input max-h-80 min-h-16 font-normal"
      rows={3}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

/** The fields of a card the person can change before running it: a text, a choice, or the
 * pictures to work from. */
function CardFields({
  fields,
  values,
  onChange,
}: {
  fields: CardField[];
  values: CardValues;
  onChange: (name: string, value: string | string[]) => void;
}) {
  const { t } = useTranslation();
  const text = (name: string): string => {
    const value = values[name];
    return typeof value === "string" ? value : "";
  };
  return (
    <div className="grid gap-2">
      {fields.map((field) =>
        field.kind === "images" ? (
          <CardPictures
            key={field.name}
            field={field}
            kept={Array.isArray(values[field.name]) ? (values[field.name] as string[]) : []}
            onChange={(kept) => onChange(field.name, kept)}
          />
        ) : field.kind === "text" ? (
          <label key={field.name} className="grid gap-1">
            <span className="text-xs text-muted">{t(`chat.field.${field.name}`)}</span>
            <CardText value={text(field.name)} onChange={(value) => onChange(field.name, value)} />
          </label>
        ) : (
          <fieldset key={field.name} className="grid gap-1">
            <legend className="text-xs text-muted">{t(`chat.field.${field.name}`)}</legend>
            {(field.choices ?? []).map((choice) => (
              <label key={choice.value} className="flex items-center gap-2">
                <input
                  type="radio"
                  name={field.name}
                  value={choice.value}
                  checked={text(field.name) === choice.value}
                  onChange={() => onChange(field.name, choice.value)}
                />
                <span>{t(`chat.choice.${field.name}.${choice.value}`)}</span>
                {choice.width && choice.height && choice.seconds !== undefined && (
                  <span className="text-xs text-muted">
                    {t("chat.choiceSize", {
                      width: choice.width,
                      height: choice.height,
                      wait: waitText(t, choice.seconds),
                    })}
                  </span>
                )}
              </label>
            ))}
          </fieldset>
        ),
      )}
    </div>
  );
}

/** A stored card in the live card's shape: answered, so no fields to show. */
function fromStored(card: StoredCard): LiveTurn["cards"][number] {
  return {
    confirmation_id: card.confirmation_id,
    call_id: card.call_id,
    name: card.name,
    text: card.text ?? card.name, // kept from p0012 on; the tool's name stands in before
    kind: card.kind ?? "allow",
    fields: [],
    approved: card.status === "approved",
    reason: card.status === "cancelled" ? card.reason : null,
  };
}

const CUT_OFF: Record<CutOff, string> = {
  stopped: "chat.cutOff.stopped",
  shutdown: "chat.cutOff.shutdown",
};

/** A card that asks before a tool runs: Run or Cancel, then which it was (greyed), or why it
 * ended unanswered. A card with fields lets the person change them first; the tool runs with
 * what they leave there. */
function ConfirmCard({ card, onDecide }: { card: LiveTurn["cards"][number]; onDecide: Decide }) {
  const { t } = useTranslation();
  const [values, setValues] = useState<CardValues>(() =>
    Object.fromEntries(card.fields.map((f) => [f.name, f.value])),
  );
  const editable = card.fields.length > 0;
  // A card's kind names its buttons; the first means yes either way.
  const [title, yes, no, said, unsaid] =
    card.kind === "retry"
      ? ["chat.retryTitle", "chat.tryAgain", "chat.stop", "chat.triedAgain", "chat.searchStopped"]
      : ["chat.confirmTitle", "chat.run", "chat.cancel", "chat.ran", "chat.cancelled"];
  return (
    <div
      className={`grid max-w-xl gap-3 rounded-xl border p-4 text-sm ${
        card.approved === null ? "border-accent bg-raised shadow-waiting" : "border-line bg-sunken"
      }`}
      role="alertdialog"
      aria-label={t(title)}
    >
      <p className="font-semibold">{card.text}</p>
      {editable && card.approved === null && (
        <CardFields
          fields={card.fields}
          values={values}
          onChange={(name, value) => setValues((prev) => ({ ...prev, [name]: value }))}
        />
      )}
      {card.approved === null ? (
        <div className="flex gap-2">
          <button
            className="btn-primary"
            disabled={
              editable &&
              card.fields.some((f) => {
                const value = values[f.name];
                return f.kind === "text" && !(typeof value === "string" && value.trim());
              })
            }
            onClick={() => onDecide(card.confirmation_id, true, editable ? values : undefined)}
          >
            {t(yes)}
          </button>
          <button className="btn-secondary" onClick={() => onDecide(card.confirmation_id, false)}>
            {t(no)}
          </button>
        </div>
      ) : (
        <p className="text-muted">
          {card.approved ? t(said) : card.reason ? t(CUT_OFF[card.reason]) : t(unsaid)}
        </p>
      )}
    </div>
  );
}

function LiveReply({
  live,
  placed,
  onDecide,
}: {
  live: LiveTurn;
  placed: Set<string>; // the calls already in the transcript: their cards show under them
  onDecide: Decide;
}) {
  const { t } = useTranslation();
  return (
    <>
      {live.cards
        .filter((card) => !placed.has(card.call_id))
        .map((card) => (
          <ConfirmCard key={card.confirmation_id} card={card} onDecide={onDecide} />
        ))}
      {live.text && (
        <div data-testid="streaming">
          <Markdown text={live.text} />
        </div>
      )}
      {live.running && live.followup && (
        <p className="text-xs text-muted" data-testid="followup-turn">
          {t("chat.followupRunning", { label: live.followup })}
        </p>
      )}
      {live.running && !live.text && live.cards.every((c) => c.approved !== null) && (
        <p className="flex items-center gap-2 text-sm text-muted" role="status">
          <span className="spinner" aria-hidden />
          {live.queued ? t("chat.waitingTurn") : live.model ? t("chat.working") : <ModelWait />}
        </p>
      )}
      {!live.running && live.stats?.tps && (
        <p className="text-xs text-muted">
          {t("chat.stats", { tps: live.stats.tps, ttft: live.stats.ttft ?? "?" })}
        </p>
      )}
    </>
  );
}

function PinnedStrip({
  projectId,
  sessionId,
  pinned,
}: {
  projectId: number;
  sessionId: number;
  pinned: Chat["pinned"];
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const unpin = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/api/projects/${projectId}/sessions/${sessionId}/pins/${id}`, { method: "DELETE" }),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["chat", projectId, sessionId] }),
  });
  if (pinned.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs" data-testid="pinned">
      <span className="font-semibold text-muted">{t("chat.pinned")}</span>
      {pinned.map((pin) => (
        <span key={pin.id} className="flex items-center gap-1 rounded-full bg-accent-soft px-3 py-0.5">
          <span className="text-muted">{t(`chat.pinnedKind.${pin.kind}`)}</span> {pin.text}
          <button
            type="button"
            aria-label={t("chat.unpin", { text: pin.text })}
            disabled={unpin.isPending}
            onClick={() => unpin.mutate(pin.id)}
          >
            ×
          </button>
        </span>
      ))}
    </div>
  );
}

const USAGE_PARTS = ["pinned", "files", "summary", "turns"] as const;

function UsageLine({ usage }: { usage: NonNullable<LiveTurn["usage"]> }) {
  const { t } = useTranslation();
  const used = Object.values(usage.parts).reduce((sum, n) => sum + n, 0);
  const parts = USAGE_PARTS.filter((name) => (usage.parts[name] ?? 0) > 0).map((name) =>
    t("chat.usagePart", { name: t(`chat.usageParts.${name}`), tokens: formatTokens(usage.parts[name]) }),
  );
  return (
    <span className="text-xs text-muted" data-testid="usage">
      {[t("chat.usage", { used: formatTokens(used), budget: formatTokens(usage.budget) }), ...parts].join(" · ")}
    </span>
  );
}

function CompactionNote({ state }: { state: LiveTurn["compaction"] }) {
  const { t } = useTranslation();
  if (state === null) return null;
  const text =
    state === "working"
      ? t("chat.compacting")
      : "failed" in state
        ? t("chat.compactionFailed", { detail: state.failed })
        : t("chat.compacted", { count: state.summarised });
  return (
    <p className="text-xs text-muted" role="status" data-testid="compaction">
      {text}
    </p>
  );
}

/** Before the model answers: what it's waiting for (the engine, a load, an OCR page). */
function ModelWait() {
  const { t } = useTranslation();
  const runtime = useRuntime();
  return <>{modelWaitText(runtime.data, t)}</>;
}
