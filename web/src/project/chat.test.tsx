import "../i18n";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { forgetSession, setSession } from "../api/session";
import type { Chat, ChatMessage, Tab } from "../api/types";
import { installFakeSockets } from "../test/fake-socket";
import { fakeScrollBox } from "../test/scroll-box";
import { ChatTab, groupReplies, shortArgs, writtenScript } from "./chat";

// The hint under a translation links to Languages; the chat is tested without a router.
vi.mock("@tanstack/react-router", async (original) => ({
  ...(await original<typeof import("@tanstack/react-router")>()),
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => <a href={to}>{children}</a>,
}));

const message = (id: number, over: Partial<ChatMessage>): ChatMessage => ({
  id, role: "user", content: "", tool_calls: null, tool_call_id: null, tool_name: null,
  attachments: [], refs: [], created_at: "", ...over,
});

let chat: Chat;
let posts: { url: string; body: unknown }[] = [];
let push: (event: object) => void = () => {};
let pushOcr: (event: object) => void = () => {}; // an OCR session's own stream
let ocrStreams = 0;
let items: Record<string, unknown> = {};
let ocrSession: Record<string, unknown> = {};

// The runtime the page reads for "what it's waiting for"; its own event stream is empty.
let runtimeState: Record<string, unknown> = {};

beforeEach(() => {
  runtimeState = { residents: [], activity: null, hold: null };
  posts = [];
  ocrStreams = 0;
  items = {
    sessions: [],
    artifacts: [
      { id: 11, name: "scripts/penalty.py" },
      { id: 21, name: "lease-1998.docx" },
      { id: 22, name: "notes.md" },
    ],
  };
  ocrSession = {};
  chat = {
    id: 1, kind: "chat", title: "Payment terms", state: "idle", pending: [], cards: [], pinned: [], followups: [],
    summary: { upto: 0, version: 0, messages: 0 },
    messages: [
      message(1, { content: "Is there a lease file?", attachments: [{ id: 3, name: "notes.md" }] }),
      message(2, {
        role: "assistant",
        tool_calls: [{ id: "c1", type: "function", function: { name: "project_find", arguments: '{"query":"lease"}' } }],
      }),
      message(3, { role: "tool", tool_call_id: "c1", tool_name: "project.find", content: "lease.md · file · 24 B\nmore" }),
      message(4, { role: "assistant", content: "Yes: lease.md." }),
    ],
  };
  window.sessionStorage.setItem("lectern.token", "t");
  // The event streams: the runtime's stays silent; the chat's and an OCR session's send
  // what a test pushes.
  installFakeSockets((socket) => {
    socket.open();
    if (socket.path === "/api/runtime/events") return;
    if (socket.path.includes("/ocr/")) {
      ocrStreams += 1;
      pushOcr = (event) => socket.push(event);
    } else {
      push = (event) => socket.push(event);
    }
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/runtime") return new Response(JSON.stringify(runtimeState));
      if (url === "/api/voice") return new Response(JSON.stringify({ languages: [] }));
      if (url === "/api/voice/language") {
        posts.push({ url, body: JSON.parse(String(init?.body ?? "null")) });
        return new Response(JSON.stringify({ language: "en" }));
      }
      if (url === "/api/exporters") {
        return new Response(JSON.stringify([{ format: "docx", extension: ".docx", capabilities: [] }]));
      }
      if (url.includes("/ocr/")) return new Response(JSON.stringify(ocrSession));
      if (url === "/api/projects/1/items") return new Response(JSON.stringify(items));
      if (url === "/api/projects/1/artifacts/11/content") {
        return new Response("print('penalty', 62.5)\n");
      }
      if (init?.method === "DELETE") {
        posts.push({ url, body: "DELETE" });
        return new Response(JSON.stringify({ id: "p1", text: "x" }));
      }
      if (init?.method === "POST" || init?.method === "PUT") {
        posts.push({ url, body: init.body instanceof File ? init.body : JSON.parse(String(init.body ?? "null")) });
        if (url.includes("/files?")) return new Response(JSON.stringify({ id: 9, name: "terms.md" }));
        return new Response(JSON.stringify({ message_id: 5 }));
      }
      return new Response(JSON.stringify(chat));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

function renderChat(onOpen: (tab: Tab, focus?: boolean) => void = () => {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ChatTab projectId={1} sessionId={1} onOpen={onOpen} />
    </QueryClientProvider>,
  );
}

async function events(...list: object[]) {
  await act(async () => {
    list.forEach((event, i) => push({ seq: i + 1, ...event }));
    await new Promise((r) => setTimeout(r, 10));
  });
}

describe("Chat", () => {
  it("greets an empty chat with the light, the mark and its line, until the first message", async () => {
    chat = { ...chat, messages: [] };
    renderChat();
    const note = await screen.findByTestId("empty-note");
    expect(within(note).getByText("What are we working on?").tagName).toBe("P");
    expect(screen.getByTestId("open-light").dataset.on).toBe("true");

    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "What is the rent?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await events({ type: "turn", status: "running", message_id: 5, text: "What is the rent?", attachments: [] });

    // The mark and the line go at once; the light stays mounted, off, so it fades
    expect(screen.queryByTestId("empty-note")).toBeNull();
    expect(screen.getByTestId("open-light").dataset.on).toBeUndefined();
  });

  it("lies on a sheet from the first message on, and does not blink back to the empty page", async () => {
    chat = { ...chat, messages: [] }; // the chat as fetched stays empty: no refetch lands here
    renderChat();
    expect(await screen.findByTestId("empty-note")).toBeTruthy();
    const sheet = screen.getByTestId("chat-sheet");
    const light = screen.getByTestId("open-light");
    expect(sheet.dataset.on).toBeUndefined();
    expect(sheet.getAttribute("aria-hidden")).toBe("true");
    expect(screen.getByTestId("transcript").contains(sheet)).toBe(false); // it must not scroll

    await events({ type: "turn", status: "running", message_id: 5, text: "Hi", attachments: [] });
    expect(sheet.dataset.on).toBe("true");
    expect(light.dataset.on).toBeUndefined();
    expect(screen.queryByTestId("empty-note")).toBeNull();

    // Over at once (it failed), and the transcript not read again: it still has no message
    await events(
      { type: "turn", status: "running", message_id: 5, text: "Hi", attachments: [] },
      { type: "turn", status: "failed" },
    );
    expect(screen.getByTestId("chat-sheet")).toBe(sheet);
    expect(sheet.dataset.on).toBe("true");
    expect(light.dataset.on).toBeUndefined();
    expect(screen.queryByTestId("empty-note")).toBeNull();
  });

  it("never shows the light or the mark on a chat that has messages", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    expect(screen.queryByTestId("empty-note")).toBeNull();
    expect(screen.getByTestId("open-light").dataset.on).toBeUndefined();
    // The sheet is there from the first frame: nothing fades in on an opened chat
    expect(screen.getByTestId("chat-sheet").dataset.on).toBe("true");
  });

  it("shows the transcript with tool calls as collapsible lines", async () => {
    renderChat();
    expect(await screen.findByText("Yes: lease.md.")).toBeTruthy();
    expect(screen.getByText("Is there a lease file?")).toBeTruthy();
    expect(screen.getByText("Attached: notes.md")).toBeTruthy();
    const line = screen.getByTestId("tool-line");
    expect(within(line).getByText('project.find("lease") → lease.md · file · 24 B')).toBeTruthy();
    expect(line.hasAttribute("open")).toBe(false);
    expect(line.textContent).toContain("more"); // the full result, inside the fold
  });

  it("renders a reply's Markdown, and leaves the person's text as they typed it", async () => {
    chat.messages = [
      message(1, { content: "show **me**" }),
      message(2, { role: "assistant", content: "Two **files**:\n\n- a.md\n- b.md" }),
    ];
    const { container } = renderChat();
    expect(await screen.findByText("files")).toBeTruthy();
    expect(container.querySelector("strong")?.textContent).toBe("files");
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["a.md", "b.md"]);
    expect(screen.getByText("show **me**")).toBeTruthy();
  });

  it("shows the person's messages as bubbles and each reply as one card", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    const bubble = screen.getByTestId("user-message");
    expect(within(bubble).getByText("Is there a lease file?")).toBeTruthy();
    expect(within(bubble).getByText("Attached: notes.md")).toBeTruthy();
    const replies = screen.getAllByTestId("reply");
    expect(replies).toHaveLength(1); // the tool call and the answer are one reply
    expect(within(replies[0]).getByTestId("tool-line")).toBeTruthy();
    expect(within(replies[0]).getByText("Yes: lease.md.")).toBeTruthy();
    // the tool's result shows only inside its folded line, not again as text in the card
    const outsideFold = within(replies[0])
      .queryAllByText(/^lease\.md · file · 24 B/)
      .filter((el) => !el.closest("details"));
    expect(outsideFold).toEqual([]);
  });

  it("streams a new reply into its own card, after the person's message", async () => {
    chat.messages = [...chat.messages, message(5, { content: "And the term?" })];
    renderChat();
    await screen.findByText("And the term?");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "And the term?", attachments: [] },
      { type: "delta", text: "Ten years." },
    );
    const replies = screen.getAllByTestId("reply");
    expect(replies).toHaveLength(2);
    expect(within(replies[1]).getByTestId("streaming").textContent).toBe("Ten years.");
  });

  it("keeps the newest of the transcript in view as a reply streams in", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    const box = fakeScrollBox(screen.getByTestId("transcript"), 1000, 300);
    box.top = 700;
    box.content = 1400;
    await events(
      { type: "turn", status: "running", message_id: 4, text: "", attachments: [] },
      { type: "delta", text: "Ten years." },
    );
    expect(box.top).toBe(1100);
  });

  it("doesn't stream into the previous reply's card before the new message is in the transcript", async () => {
    renderChat(); // ends with a reply; message 5 isn't loaded yet
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "And the term?", attachments: [] },
      { type: "delta", text: "Ten years." },
    );
    const replies = screen.getAllByTestId("reply");
    expect(replies).toHaveLength(2);
    expect(within(replies[0]).queryByTestId("streaming")).toBeNull();
    expect(within(replies[1]).getByTestId("streaming").textContent).toBe("Ten years.");
  });

  it("streams a follow-up's turn (no message of its own) into the last reply's card", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", followup: "Export DOCX" },
      { type: "delta", text: "Exporting." },
    );
    const replies = screen.getAllByTestId("reply");
    expect(replies).toHaveLength(1);
    expect(within(replies[0]).getByTestId("streaming").textContent).toBe("Exporting.");
  });

  it("says what the reply waits for: the engine downloading, then the model loading", async () => {
    runtimeState = {
      residents: [], hold: null,
      activity: { kind: "engine", variant: "linux-cuda12", done: 120 * 10 ** 6, total: 420 * 10 ** 6 },
    };
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events({ type: "turn", status: "running", message_id: 5, text: "hi", attachments: [] });

    expect((await screen.findByRole("status")).textContent).toBe(
      "Downloading the llama.cpp engine · 120 MB of 420 MB",
    );
  });

  it("says when the reply waits for an OCR page to finish", async () => {
    runtimeState = {
      activity: null, hold: null,
      residents: [{ role: "ocr", model_id: "paddleocr-vl-1.6", leases: 1, bytes: 1, ctx: 4096,
                    kv_type: "f16", on_gpu: true, status: "loaded", pid: 1 }],
    };
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events({ type: "turn", status: "running", message_id: 5, text: "hi", attachments: [] });

    expect((await screen.findByRole("status")).textContent).toBe(
      "Waiting for the OCR job to finish its page…",
    );
  });

  it("streams a reply and offers Stop while it runs", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "hi", attachments: [] },
      { type: "model", model_id: "qwen3.5-4b", ctx: 8192 },
      { type: "delta", text: "Hel" },
      { type: "delta", text: "lo" },
    );

    expect(screen.getByTestId("streaming").textContent).toBe("Hello");
    expect(screen.getByTestId("model-line").textContent).toBe("main · qwen3.5-4b · 8,192 tokens of context");
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(posts.map((p) => p.url)).toEqual(["/api/projects/1/sessions/1/stop"]));
  });

  it("asks before deleting, and sends the answer", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "delete", attachments: [] },
      { type: "confirm", confirmation_id: 7, call_id: "c9", name: "artifact.trash", text: "Move old.md to the trash?" },
    );

    const card = screen.getByRole("alertdialog", { name: "Run this?" });
    expect(within(card).getByText("Move old.md to the trash?")).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: "Run" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({ url: "/api/projects/1/sessions/1/confirmations/7", body: { approve: true } });

    await act(async () => {
      push({ seq: 3, type: "confirmed", confirmation_id: 7, approved: true });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(within(card).getByText("Ran")).toBeTruthy();
  });

  it("asks Try again or Stop when a search couldn't be done, and sends the answer", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "search", attachments: [] },
      { type: "confirm", confirmation_id: 8, call_id: "c9", name: "web.search", kind: "retry",
        text: "Web search didn't answer after 4 tries (DuckDuckGo is resting). Try again?" },
    );

    const card = screen.getByRole("alertdialog", { name: "Try again?" });
    expect(within(card).queryByRole("button", { name: "Run" })).toBeNull();
    expect(within(card).getByRole("button", { name: "Stop" })).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({ url: "/api/projects/1/sessions/1/confirmations/8", body: { approve: true } });

    await act(async () => {
      push({ seq: 3, type: "confirmed", confirmation_id: 8, approved: true });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(within(card).getByText("Trying again")).toBeTruthy();
  });

  it("stops a search from the card", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "search", attachments: [] },
      { type: "confirm", confirmation_id: 8, call_id: "c9", name: "web.search", kind: "retry",
        text: "Web search didn't answer after 4 tries. Try again?" },
    );
    const card = screen.getByRole("alertdialog", { name: "Try again?" });
    fireEvent.click(within(card).getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body).toEqual({ approve: false }); // the card's Stop, not the turn's
    expect(posts[0].url).toBe("/api/projects/1/sessions/1/confirmations/8");
  });

  it("lets the person change an image's prompt and shape on its card, and sends what they left", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "draw", attachments: [] },
      {
        type: "confirm", confirmation_id: 9, call_id: "i1", name: "image.generate",
        text: "Make a 768×768 picture with FLUX.2 klein 4B? It should take about 2 min.",
        fields: [
          { name: "prompt", kind: "text", value: "a lighthouse" },
          {
            name: "shape", kind: "choice", value: "square",
            choices: [
              { value: "square", width: 768, height: 768, seconds: 90 },
              { value: "landscape", width: 880, height: 656, seconds: 40 },
            ],
          },
        ],
      },
    );

    const card = screen.getByRole("alertdialog", { name: "Run this?" });
    const prompt = within(card).getByLabelText("What the picture shows") as HTMLTextAreaElement;
    expect(prompt.value).toBe("a lighthouse");
    expect(within(card).getByText("768×768 · about 2 min")).toBeTruthy();
    expect(within(card).getByText("880×656 · about 40 s")).toBeTruthy();

    fireEvent.change(prompt, { target: { value: "a lighthouse in fog" } });
    fireEvent.click(within(card).getByLabelText(/Landscape/));
    fireEvent.click(within(card).getByRole("button", { name: "Run" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({
      url: "/api/projects/1/sessions/1/confirmations/9",
      body: { approve: true, values: { prompt: "a lighthouse in fog", shape: "landscape" } },
    });
  });

  it("keeps a card cut off by a shutdown under its call after a reload, and says why", async () => {
    chat.messages = [
      message(1, { content: "Delete old.md" }),
      message(2, {
        role: "assistant",
        tool_calls: [{ id: "t1", type: "function", function: { name: "artifact_trash", arguments: '{"name":"old.md"}' } }],
      }),
      message(3, {
        role: "tool", tool_call_id: "t1", tool_name: "artifact.trash",
        content: "Not run: Lectern shut down before the person answered the card.",
      }),
    ];
    chat.cards = [
      { confirmation_id: 7, call_id: "t1", name: "artifact.trash", text: "Move old.md to the trash?",
        kind: "allow", status: "cancelled", reason: "shutdown" },
    ];
    renderChat();

    const card = await screen.findByRole("alertdialog", { name: "Run this?" });
    expect(within(card).getByText("Move old.md to the trash?")).toBeTruthy();
    expect(within(card).getByText("Cancelled: Lectern shut down before you answered")).toBeTruthy();
    expect(within(card).queryByRole("button")).toBeNull();
  });

  it("shows answered cards as they were left after a reload", async () => {
    const call = (id: string, name: string) => ({ id, type: "function" as const, function: { name, arguments: "{}" } });
    chat.messages = [
      message(1, { content: "Search, then delete old.md" }),
      message(2, { role: "assistant", tool_calls: [call("w1", "web_search"), call("t1", "artifact_trash"), call("t2", "artifact_trash")] }),
    ];
    chat.cards = [
      { confirmation_id: 1, call_id: "w1", name: "web.search", text: "Try again?", kind: "retry", status: "approved", reason: null },
      { confirmation_id: 2, call_id: "t1", name: "artifact.trash", text: "Move old.md to the trash?", kind: "allow", status: "approved", reason: null },
      // From before cards kept their question: the tool's name stands in
      { confirmation_id: 3, call_id: "t2", name: "artifact.trash", text: null, kind: null, status: "declined", reason: null },
    ];
    renderChat();

    const retry = await screen.findByRole("alertdialog", { name: "Try again?" });
    expect(within(retry).getByText("Trying again")).toBeTruthy();
    const [ran, old] = screen.getAllByRole("alertdialog", { name: "Run this?" });
    expect(within(ran).getByText("Ran")).toBeTruthy();
    expect(within(old).getByText("artifact.trash")).toBeTruthy();
    expect(within(old).getByText("Cancelled")).toBeTruthy();
  });

  it("says why a card was cut off when the turn is stopped", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "delete old.md", attachments: [] },
      { type: "confirm", confirmation_id: 9, call_id: "t9", name: "artifact.trash", text: "Move old.md to the trash?" },
      { type: "confirmed", confirmation_id: 9, approved: false, reason: "stopped" },
    );

    const card = screen.getByRole("alertdialog", { name: "Run this?" });
    expect(within(card).getByText("Cancelled: stopped before you answered")).toBeTruthy();
    expect(within(card).queryByRole("button")).toBeNull();
  });

  it("grows an image card's prompt box to fit its text", async () => {
    // jsdom lays nothing out: here a text is 24 px a line, one line a sentence
    const lines = (box: HTMLTextAreaElement) => box.value.split(". ").length;
    const scrollHeight = vi
      .spyOn(HTMLTextAreaElement.prototype, "scrollHeight", "get")
      .mockImplementation(function (this: HTMLTextAreaElement) { return lines(this) * 24; });
    try {
      renderChat();
      await screen.findByText("Yes: lease.md.");
      await events(
        { type: "turn", status: "running", message_id: 5, text: "draw", attachments: [] },
        {
          type: "confirm", confirmation_id: 9, call_id: "i1", name: "image.generate",
          text: "Make a picture?",
          fields: [{ name: "prompt", kind: "text", value: "A lighthouse. On a cliff" }],
        },
      );
      const card = screen.getByRole("alertdialog", { name: "Run this?" });
      const prompt = within(card).getByLabelText("What the picture shows") as HTMLTextAreaElement;
      expect(prompt.style.height).toBe("48px");

      fireEvent.change(prompt, { target: { value: "A lighthouse. On a cliff. In fog. At dusk. Gulls" } });
      expect(prompt.style.height).toBe("120px");
    } finally {
      scrollHeight.mockRestore();
    }
  });

  it("shows the pictures to work from on an image's card and sends only those kept", async () => {
    vi.stubGlobal("URL", class extends URL {
      static createObjectURL = () => "blob:thumb";
      static revokeObjectURL = () => {};
    });
    renderChat();
    await screen.findByText("Yes: lease.md.");
    const picture = (path: string, id: number) => ({
      value: path, artifact_id: id, url: `/api/projects/1/artifacts/${id}/content`,
    });
    await events(
      { type: "turn", status: "running", message_id: 5, text: "draw", attachments: [] },
      {
        type: "confirm", confirmation_id: 9, call_id: "i1", name: "image.generate", text: "Make a picture?",
        fields: [
          { name: "prompt", kind: "text", value: "The cat from image 1 as a watercolour." },
          {
            name: "references", kind: "images", value: ["photos/cat.jpg", "art/style.png"],
            choices: [picture("photos/cat.jpg", 21), picture("art/style.png", 22)],
          },
        ],
      },
    );

    const card = screen.getByRole("alertdialog", { name: "Run this?" });
    const pictures = within(card).getByRole("group", { name: "Pictures to work from" });
    await waitFor(() => expect(within(pictures).getAllByRole("img")).toHaveLength(2));
    const style = within(pictures).getByRole("checkbox", { name: "style.png" }) as HTMLInputElement;
    expect(style.checked).toBe(true);
    const hint = "The prompt may still name a picture you took off: change it to match.";
    expect(within(card).queryByText(hint)).toBeNull();
    fireEvent.click(style); // taken off
    expect(style.checked).toBe(false);
    expect(within(card).getByText(hint)).toBeTruthy();
    fireEvent.click(within(pictures).getByRole("checkbox", { name: "cat.jpg" }));
    fireEvent.click(within(pictures).getByRole("checkbox", { name: "cat.jpg" })); // and back on
    fireEvent.click(within(card).getByRole("button", { name: "Run" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body).toEqual({
      approve: true,
      values: { prompt: "The cat from image 1 as a watercolour.", references: ["photos/cat.jpg"] },
    });
  });

  it("won't allow an image card whose prompt was emptied", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "draw", attachments: [] },
      {
        type: "confirm", confirmation_id: 9, call_id: "i1", name: "image.generate", text: "Make a picture?",
        fields: [{ name: "prompt", kind: "text", value: "a lighthouse" }],
      },
    );
    const card = screen.getByRole("alertdialog", { name: "Run this?" });
    fireEvent.change(within(card).getByLabelText("What the picture shows"), { target: { value: "  " } });
    expect((within(card).getByRole("button", { name: "Run" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(within(card).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body).toEqual({ approve: false });
  });

  it("unfolds a call to its whole arguments, before it has a result too", async () => {
    const prompt =
      "A purple elephant with the PHP logo design, featuring the distinctive PHP elephant " +
      "mascot standing on a white background, flat vector illustration";
    chat.messages.push(
      message(5, { content: "Draw the PHP elephant" }),
      message(6, {
        role: "assistant",
        tool_calls: [
          { id: "i1", type: "function", function: { name: "image_generate", arguments: JSON.stringify({ prompt, shape: "square" }) } },
        ],
      }),
    );
    renderChat();
    await screen.findByText("Yes: lease.md.");
    const line = screen.getAllByTestId("tool-line").at(-1)!;
    expect(line.querySelector("summary")!.textContent).not.toContain("flat vector"); // cut on the line
    const unfolded = within(line).getByTestId("tool-arguments");
    expect(unfolded.textContent).toContain(prompt); // whole, inside the fold
    expect(unfolded.textContent).toContain('"shape": "square"');
  });

  it("keeps a call's line to one row, its cut parts ending in …", async () => {
    const made =
      "Made images/a-purple-elephant-with-the-php.png (1024×1024, seed 68647420) with FLUX.2 " +
      "klein 4B. It is open in a tab; tell the person in a sentence, without describing it.";
    chat.messages.push(
      message(5, { content: "Draw the PHP elephant" }),
      message(6, {
        role: "assistant",
        tool_calls: [{ id: "i1", type: "function", function: { name: "image_generate", arguments: '{"prompt":"x"}' } }],
      }),
      message(7, { role: "tool", tool_call_id: "i1", tool_name: "image.generate", content: made }),
    );
    renderChat();
    await screen.findByText("Yes: lease.md.");
    const summary = screen.getAllByTestId("tool-line").at(-1)!.querySelector("summary")!;
    expect(summary.textContent).toMatch(/It is open in a tab; tel…$/); // cut, and says so
    expect(summary.className).toContain("whitespace-nowrap"); // one row: the rest is in the fold
    expect(summary.className).toContain("text-ellipsis");
  });

  it("shows an image's steps with a Stop that stops only that tool", async () => {
    chat.messages.push(
      message(5, { content: "Draw a lighthouse" }),
      message(6, {
        role: "assistant",
        tool_calls: [{ id: "i1", type: "function", function: { name: "image_generate", arguments: '{"prompt":"x"}' } }],
      }),
    );
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "x", attachments: [] },
      { type: "progress", call_id: "i1", label: "Making the picture", done: 2, total: 4, stoppable: true },
    );
    const progress = screen.getByTestId("progress");
    expect(within(progress).getByText(/Making the picture: 50%/)).toBeTruthy();
    fireEvent.click(within(progress).getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].url).toBe("/api/projects/1/sessions/1/tools/i1/stop");
  });

  it("offers no Stop under a tool that can't be stopped on its own", async () => {
    chat.messages.push(
      message(5, { content: "x" }),
      message(6, {
        role: "assistant",
        tool_calls: [{ id: "w1", type: "function", function: { name: "code_write", arguments: "{}" } }],
      }),
    );
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "x", attachments: [] },
      { type: "progress", call_id: "w1", label: "Downloading", done: 1, total: 2 },
    );
    expect(within(screen.getByTestId("progress")).queryByRole("button")).toBeNull();
  });

  it("puts a card under the line of the call it asks about, not below the reply's text", async () => {
    chat.messages.push(
      message(5, { content: "delete old.md" }),
      message(6, {
        role: "assistant",
        content: "Moving it now.",
        tool_calls: [{ id: "c9", type: "function", function: { name: "artifact_trash", arguments: '{"name":"old.md"}' } }],
      }),
    );
    renderChat();
    await screen.findByText("Moving it now.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "delete old.md", attachments: [] },
      { type: "confirm", confirmation_id: 7, call_id: "c9", name: "artifact.trash", text: "Move old.md to the trash?" },
    );

    const cards = screen.getAllByRole("alertdialog", { name: "Run this?" });
    expect(cards).toHaveLength(1); // not again in the live part of the reply
    expect(screen.getAllByTestId("tool-line").at(-1)!.parentElement!.nextElementSibling).toBe(cards[0]);
    const text = screen.getByText("Moving it now.");
    expect(cards[0].compareDocumentPosition(text) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("marks where the model's view starts when older messages were left out", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "x", attachments: [] },
      { type: "context", left_out: 2, released: 0, stubbed_files: [] },
    );
    const note = screen.getByRole("note");
    expect(note.textContent).toBe("2 older messages aren't in what the model sees now. They're still here.");
  });

  it("ignores events it has already seen when a stream replays them", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "x", attachments: [] },
      { type: "delta", text: "Dear " },
    );
    await act(async () => {
      push({ seq: 2, type: "delta", text: "Dear " }); // replayed
      push({ seq: 3, type: "delta", text: "tenant" });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(screen.getByTestId("streaming").textContent).toBe("Dear tenant");
  });

  it("sends a message with attached files", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    const file = new File(["# Terms"], "terms.md");
    fireEvent.change(screen.getByTestId("attach-picker"), { target: { files: [file] } });
    expect(await screen.findByLabelText("Remove terms.md")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Summarise it" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });

    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[0].url).toBe("/api/projects/1/files?name=terms.md");
    expect(posts[1]).toEqual({
      url: "/api/projects/1/sessions/1/messages",
      body: { text: "Summarise it", attachments: [9] },
    });
  });

  it("asks for a picture with the Image toggle, in the shape chosen, and turns it off once sent", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    const toggle = screen.getByRole("button", { name: "Image" });
    expect(toggle.getAttribute("aria-pressed")).toBe("false");
    expect(screen.queryByLabelText("Picture shape")).toBeNull();

    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    expect((screen.getByLabelText("Message") as HTMLTextAreaElement).placeholder).toBe("Describe the picture…");
    fireEvent.change(screen.getByLabelText("Picture shape"), { target: { value: "portrait" } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "a lighthouse in fog" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({
      url: "/api/projects/1/sessions/1/messages",
      body: {
        text: "a lighthouse in fog",
        attachments: [],
        tool: { name: "image.generate", arguments: { shape: "portrait" } },
      },
    });
    await waitFor(() => expect(toggle.getAttribute("aria-pressed")).toBe("false"));
  });

  it("sends a plain message once the Image toggle is switched off again", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    const toggle = screen.getByRole("button", { name: "Image" });
    fireEvent.click(toggle);
    fireEvent.click(toggle);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hello" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].body).toEqual({ text: "hello", attachments: [] });
  });

  it("opens a tab when a tool asks for it, but not again when the turn is replayed", async () => {
    const openTab = {
      type: "tool_result", call_id: "c2", text: "Opened", error: false, refs: [],
      action: { type: "open_tab", tab: { kind: "artifact", id: 3 } },
    };
    const opened: Tab[] = [];
    renderChat((tab) => opened.push(tab));
    await screen.findByText("Yes: lease.md.");
    await act(async () => {
      push({ seq: 1, ...openTab }); // replayed: it already happened
      push({ seq: 0, type: "replayed" });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(opened).toEqual([]);

    await act(async () => {
      push({ seq: 2, ...openTab, call_id: "c3" }); // live
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(opened).toEqual([{ kind: "artifact", id: 3 }]);
  });

  it("adds an OCR session's tab without showing it when the tool says focus: false", async () => {
    const calls: [Tab, boolean | undefined][] = [];
    renderChat((tab, focus) => calls.push([tab, focus]));
    await screen.findByText("Yes: lease.md.");
    await act(async () => {
      push({ seq: 0, type: "replayed" });
      push({
        seq: 1, type: "tool_result", call_id: "c2", text: "Started", error: false, refs: [],
        action: { type: "open_tab", tab: { kind: "session", id: 8 }, focus: false },
      });
      push({
        seq: 2, type: "tool_result", call_id: "c3", text: "Exported", error: false, refs: [],
        action: { type: "open_tab", tab: { kind: "artifact", id: 4 } },
      });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(calls).toEqual([
      [{ kind: "session", id: 8 }, false],
      [{ kind: "artifact", id: 4 }, true],
    ]);
  });
});

describe("shortArgs", () => {
  it("groups a run of assistant and tool messages, breaking where a marker goes", () => {
    const run = [
      message(1, {}),
      message(2, { role: "assistant", content: "a" }),
      message(3, { role: "tool", tool_call_id: "c" }),
      message(4, { role: "assistant", content: "b" }),
      message(5, {}),
      message(6, { role: "assistant", content: "c" }),
    ];
    const kinds = (breaks: number[]) =>
      groupReplies(run, breaks).map((g) => `${g.kind}:${g.messages.map((m) => m.id).join(",")}`);
    expect(kinds([])).toEqual(["user:1", "reply:2,3,4", "user:5", "reply:6"]);
    expect(kinds([3])).toEqual(["user:1", "reply:2,3", "reply:4", "user:5", "reply:6"]);
    expect(groupReplies([], [])).toEqual([]);
  });

  it("shows one argument as its value and several as name=value", () => {
    expect(shortArgs('{"query":"lease"}')).toBe('"lease"');
    expect(shortArgs('{"name":"a.md","refs":["#c1"]}')).toBe('name="a.md", refs=["#c1"]');
    expect(shortArgs("{not json")).toBe("{not json");
    expect(shortArgs("")).toBe("");
  });
});

describe("Tools at work", () => {
  it("shows a download bar, then a build line, under the tool that's working", async () => {
    chat.messages.push(
      message(5, { content: "What's the penalty?" }),
      message(6, {
        role: "assistant",
        tool_calls: [{ id: "w1", type: "function", function: { name: "code_write", arguments: '{"name":"penalty"}' } }],
      }),
    );
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "x", attachments: [] },
      { type: "progress", call_id: "w1", label: "Downloading Qwen2.5-Coder 1.5B", done: 550, total: 1100 },
    );
    expect(screen.getByTestId("progress").textContent).toBe("Downloading Qwen2.5-Coder 1.5B: 50%");

    await act(async () => {
      push({ seq: 3, type: "progress", call_id: "w1", label: "Building the script sandbox", line: "Step 2/3 : RUN pip install" });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(screen.getByTestId("progress").textContent).toBe("Building the script sandboxStep 2/3 : RUN pip install");
  });

  it("shows the script code.write saved", async () => {
    chat.messages.push(
      message(5, {
        role: "assistant",
        tool_calls: [{ id: "w1", type: "function", function: { name: "code_write", arguments: '{"name":"penalty"}' } }],
      }),
      message(6, {
        role: "tool", tool_call_id: "w1", tool_name: "code.write",
        content: "Wrote scripts/penalty.py (1 lines) with coder; its test run passed in 0.3 s.",
      }),
    );
    renderChat();
    const block = await screen.findByTestId("script");
    expect(block.textContent).toContain("scripts/penalty.py");
    await waitFor(() => expect(block.textContent).toContain("print('penalty', 62.5)"));
  });
});

describe("writtenScript", () => {
  it("finds the script's path in code.write's result", () => {
    expect(writtenScript("Wrote scripts/penalty (2).py (4 lines) with x")).toBe("scripts/penalty (2).py");
    expect(writtenScript("Error: couldn't write a working script")).toBeNull();
  });
});

describe("Pinned items, the summary and the context", () => {
  it("shows what's pinned and unpins on ×", async () => {
    chat.pinned = [{ id: "p1", kind: "instruction", text: "Answer in Ukrainian" }];
    renderChat();
    const strip = await screen.findByTestId("pinned");
    expect(strip.textContent).toContain("instruction Answer in Ukrainian");
    fireEvent.click(screen.getByLabelText("Unpin: Answer in Ukrainian"));
    await waitFor(() => expect(posts).toEqual([{ url: "/api/projects/1/sessions/1/pins/p1", body: "DELETE" }]));
  });

  it("shows the follow-ups waiting for an OCR session, and says when one runs", async () => {
    chat.followups = [
      { id: "f1", label: "after OCR · lease-scan.pdf: export to ODT", ocr_session_id: 2, tool: "export.run", what: "export to ODT" },
      { id: "f2", label: "after OCR · lease-scan.pdf: say it's done", ocr_session_id: 2, tool: "", what: "" },
    ];
    renderChat();
    const strip = await screen.findByTestId("followups");
    expect(strip.textContent).toBe("Waitingafter OCR · lease-scan.pdf: export to ODT×");
    await events({ type: "turn", status: "running", followup: "after OCR · lease-scan.pdf: export to ODT" });
    expect(screen.getByTestId("followup-turn").textContent).toBe(
      "Follow-up: after OCR · lease-scan.pdf: export to ODT",
    );
  });

  it("cancels a waiting follow-up with its ×", async () => {
    chat.followups = [
      { id: "f1", label: "after OCR · lease-scan.pdf: export to ODT", ocr_session_id: 2, tool: "export.run", what: "export to ODT" },
    ];
    renderChat();
    fireEvent.click(await screen.findByRole("button", { name: "Cancel: after OCR · lease-scan.pdf: export to ODT" }));
    await waitFor(() => expect(posts).toEqual([{ url: "/api/projects/1/sessions/1/followups/f1", body: "DELETE" }]));
  });

  it("marks where the summary ends", async () => {
    chat.summary = { upto: 2, version: 1, messages: 2 };
    renderChat();
    await screen.findByText("Yes: lease.md.");
    const notes = screen.getAllByRole("note");
    expect(notes[0].textContent).toBe("2 earlier messages are summarised for the model. They're all still here.");
  });

  it("keeps the model and context lines out of the buttons' row, so Send stays beside Attach", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "x", attachments: [] },
      { type: "model", model_id: "qwen3.5-4b", ctx: 8192 },
      { type: "usage", budget: 6656, parts: { system: 400, tools: 1300, pinned: 20, files: 0, summary: 0, turns: 2780 } },
      { type: "turn", status: "done" },
    );
    const row = screen.getByRole("button", { name: "Attach" }).parentElement!;
    expect(row.contains(screen.getByRole("button", { name: "Send" }))).toBe(true);
    // Long lines in this row wrap it, and Send lands alone on the next line.
    expect(row.contains(screen.getByTestId("model-line"))).toBe(false);
    expect(row.contains(screen.getByTestId("usage"))).toBe(false);
  });

  it("shows the composer's buttons as icons, named for screen readers and in a tooltip", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    const tooltips: Record<string, string> = {
      Attach: "Attach",
      "Mention a file from the project": "Mention a file from the project",
      Image: "Make a picture from this message: you see the prompt before it runs",
      "Read replies aloud": "Read each new reply aloud when it's finished, in this browser",
      Send: "Send",
    };
    for (const [name, title] of Object.entries(tooltips)) {
      const button = screen.getByRole("button", { name });
      expect(button.textContent).toBe(""); // no words on it: the icon says it
      expect(button.getAttribute("title")).toBe(title);
      expect(button.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
    }

    // A toggle that's on still looks pressed, not only says so.
    const image = screen.getByRole("button", { name: "Image" });
    expect(image.className).toContain("btn-secondary");
    fireEvent.click(image);
    expect(image.getAttribute("aria-pressed")).toBe("true");
    expect(image.className).toContain("btn-primary");

    // While a turn runs, Stop takes Send's place, an icon of the same kind.
    await events({ type: "turn", status: "running", message_id: 5, text: "x", attachments: [] });
    expect(screen.queryByRole("button", { name: "Send" })).toBeNull();
    const stop = screen.getByRole("button", { name: "Stop" });
    expect(stop.textContent).toBe("");
    expect(stop.getAttribute("title")).toBe("Stop");
    expect(stop.className).toContain("btn-icon");
  });

  it("shows a spinner on Attach while files upload, named Attaching…", async () => {
    const answer = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((url, init) =>
      String(url).includes("/files?") ? new Promise(() => {}) : answer(url, init),
    );
    renderChat();
    await screen.findByText("Yes: lease.md.");
    fireEvent.change(screen.getByTestId("attach-picker"), { target: { files: [new File(["x"], "terms.md")] } });

    const button = await screen.findByRole("button", { name: "Attaching…" });
    expect(button.getAttribute("title")).toBe("Attaching…");
    expect(button.querySelector(".spinner")).not.toBeNull();
  });

  it("shows how the context is used, and when it was compacted", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "x", attachments: [] },
      { type: "usage", budget: 6656, parts: { system: 400, tools: 1300, pinned: 20, files: 0, summary: 600, turns: 2780 } },
      { type: "compacting" },
    );
    expect(screen.getByTestId("usage").textContent).toBe("Context 5.1k of 6.7k · pinned 20 · summary 600 · recent 2.8k");
    expect(screen.getByTestId("compaction").textContent).toBe("Tidying up the context…");
    await act(async () => {
      push({ seq: 4, type: "compacted", summarised: 12, before: 5100, after: 3000, budget: 6656 });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(screen.getByTestId("compaction").textContent).toBe("Folded 12 older messages into the summary.");
  });

  it("says a chat waits for its turn while other chats fill the model's context, until it goes", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "x", attachments: [] },
      { type: "model", model_id: "qwen3.5-4b", ctx: 16384 },
      { type: "queue", waiting: true },
    );
    expect(screen.getByRole("status").textContent).toBe("Waiting for its turn: other chats are using the model…");
    await act(async () => {
      push({ seq: 4, type: "queue", waiting: false });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(screen.getByRole("status").textContent).toBe("Working…");
    // A sign of life beside the words, for the eye only: its name is still just the words
    const spinner = screen.getByRole("status").querySelector(".spinner");
    expect(spinner?.getAttribute("aria-hidden")).toBe("true");
  });
});


describe("Adding files already in the project", () => {
  const box = () => screen.getByRole("textbox", { name: "Message" });

  it("@ opens the project's files, filters as you type, and Enter attaches one", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");

    fireEvent.change(box(), { target: { value: "read @lea", selectionStart: 9 } });
    const list = await screen.findByRole("listbox", { name: "Project files" });
    const options = await within(list).findAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["lease-1998.docx"]);

    fireEvent.keyDown(box(), { key: "Enter" });

    expect(screen.queryByRole("listbox")).toBeNull();
    expect(screen.getByRole("button", { name: "Remove lease-1998.docx" })).toBeTruthy();
    expect((box() as HTMLTextAreaElement).value).toBe("read "); // the @lea is gone
    expect(posts).toEqual([]); // Enter picked; it didn't send
  });

  it("with no matching file, Enter sends the message (\"@\" is just text then)", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");

    fireEvent.change(box(), { target: { value: "ping @team", selectionStart: 10 } });
    await screen.findByText("No file matches");
    fireEvent.keyDown(box(), { key: "Enter" });

    await waitFor(() =>
      expect(posts).toContainEqual({
        url: "/api/projects/1/sessions/1/messages",
        body: { text: "ping @team", attachments: [] },
      }),
    );
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("sending with the button closes a list left open", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");

    fireEvent.change(box(), { target: { value: "see @lea", selectionStart: 8 } });
    await screen.findAllByRole("option");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(posts.map((p) => p.url)).toContain("/api/projects/1/sessions/1/messages"));
    await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
  });

  it("arrows move through the list and Escape closes it", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");

    fireEvent.change(box(), { target: { value: "@", selectionStart: 1 } });
    await screen.findAllByRole("option"); // the project's three files
    fireEvent.keyDown(box(), { key: "ArrowDown" });
    expect(screen.getByRole("option", { selected: true }).textContent).toBe("lease-1998.docx");
    // A screen reader follows the active option: the box names the list and the option.
    const listId = screen.getByRole("listbox").id;
    expect(box().getAttribute("aria-controls")).toBe(listId);
    expect(box().getAttribute("aria-activedescendant")).toBe(
      screen.getByRole("option", { selected: true }).id,
    );
    fireEvent.keyDown(box(), { key: "Escape" });

    expect(screen.queryByRole("listbox")).toBeNull();
    expect(box().getAttribute("aria-activedescendant")).toBeNull();
    expect((box() as HTMLTextAreaElement).value).toBe("@");
  });

  it("@ (a file from the project) lists the files to pick from, and the message is sent with it", async () => {
    renderChat();
    await screen.findByText("Yes: lease.md.");

    const mention = screen.getByRole("button", { name: "Mention a file from the project" });
    expect(mention.querySelector("svg")).not.toBeNull(); // the @ icon, like the buttons beside it
    fireEvent.click(mention);
    fireEvent.change(await screen.findByRole("searchbox", { name: "Find a file" }), {
      target: { value: "notes" },
    });
    fireEvent.mouseDown(await screen.findByRole("option", { name: "notes.md" }));
    fireEvent.change(box(), { target: { value: "what's next?", selectionStart: 12 } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() =>
      expect(posts).toContainEqual({
        url: "/api/projects/1/sessions/1/messages",
        body: { text: "what's next?", attachments: [22] },
      }),
    );
  });
});

describe("The OCR line under ocr.start", () => {
  const ocrSummary = (status: string) => ({
    id: 8, kind: "ocr", title: "scan.jpg", messages: 0, created_at: "", updated_at: "",
    ocr: { pages: 2, status, folder: "scan", document_version: 0, open_doubts: 1, figures: 0, failed_pages: [], clear: false },
  });
  const started = () => {
    chat.messages = [
      message(1, { content: "Read the scan and prepare DOCX from it" }),
      message(2, {
        role: "assistant",
        tool_calls: [{ id: "c1", type: "function", function: { name: "ocr_start", arguments: '{"name":"scan.jpg"}' } }],
      }),
      message(3, {
        role: "tool", tool_call_id: "c1", tool_name: "ocr.start", content: "Started an OCR session for scan.jpg",
        refs: [{ kind: "session", id: 8, name: "scan.jpg", ref: null }],
      }),
    ];
    chat.followups = [
      { id: "f1", label: "after OCR · scan.jpg: export to DOCX", ocr_session_id: 8, tool: "export.run", what: "export to DOCX" },
      { id: "f2", label: "after OCR · scan.jpg: say it's done", ocr_session_id: 8, tool: "", what: "" },
    ];
  };
  const page = (number: number, status: string, clean_status = "pending") => ({
    number, key: `p00${number}`, status, clean_status, model_id: null, lease_key: null,
    handwritten: false, note: "", seconds: null, cut_off: false, looped: false, error: null,
  });

  it("follows the session's events, and says what runs after it", async () => {
    started();
    items = { ...items, sessions: [ocrSummary("running")] };
    ocrSession = {
      id: 8, kind: "ocr", title: "scan.jpg", folder: "scan", status: "running", paused_reason: null,
      error: null, pages_total: 2, source_artifact_id: 3, document: null, updated_at: "",
      pages: [page(1, "pending"), page(2, "pending")],
    };
    renderChat();
    const line = await screen.findByTestId("ocr-line");
    // running, nothing read yet: where it is comes from its pages until an event arrives
    await waitFor(() => expect(line.textContent).toContain("Reading· reading page 1 of 2"));
    expect(line.getAttribute("role")).toBe("status"); // announced as it moves on
    expect(line.textContent).toContain("Export to DOCX"); // the last step: what waits for it
    expect(line.textContent).not.toContain("say it's done"); // a notice isn't a step

    await act(async () => {
      pushOcr({ seq: 1, type: "waiting", reason: "chat", resume_in: null });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(line.textContent).toContain("Reading· starts after this reply");
    expect(within(line).queryByRole("button", { name: "Start now" })).toBeNull(); // not in the chat

    ocrSession = { ...ocrSession, pages: [page(1, "done"), page(2, "pending")] }; // as the server has it
    await act(async () => {
      pushOcr({ seq: 2, type: "phase", phase: "recognise" });
      pushOcr({ seq: 3, type: "page", ...page(1, "done") });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(line.textContent).toContain("reading page 2 of 2");

    ocrSession = { ...ocrSession, pages: [page(1, "done"), page(2, "done")] };
    await act(async () => {
      pushOcr({ seq: 4, type: "page", ...page(2, "done") });
      pushOcr({ seq: 5, type: "phase", phase: "clean" });
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(line.textContent).toContain("cleaning page 1 of 2"); // model loading: status.test.ts
  });

  it("shows a finished session from the project's list, without opening its event stream", async () => {
    started();
    items = { ...items, sessions: [ocrSummary("done")] };
    renderChat();
    const line = await screen.findByTestId("ocr-line");
    // done, but a question is open: it stays at Your questions, the export after it
    await waitFor(() => expect(line.textContent).toContain("Your questions· 1 open question→Export to DOCX"));
    expect(line.textContent).not.toContain("Done");
    expect(line.getAttribute("role")).toBeNull(); // it won't change: no live region
    expect(ocrStreams).toBe(0);
  });

  it("opens the session's tab when clicked", async () => {
    started();
    items = { ...items, sessions: [ocrSummary("done")] };
    const opened: Tab[] = [];
    renderChat((tab) => opened.push(tab));
    fireEvent.click(await screen.findByRole("button", { name: "OCR · scan.jpg" }));
    expect(opened).toEqual([{ kind: "session", id: 8 }]);
  });

  it("opens the session's tab at its questions from \"N open questions\"", async () => {
    started();
    items = { ...items, sessions: [ocrSummary("done")] };
    const opened: Tab[] = [];
    renderChat((tab) => opened.push(tab));
    fireEvent.click(await screen.findByRole("button", { name: "1 open question" }));
    expect(opened).toEqual([{ kind: "session", id: 8, questions: true }]);
  });
});

describe("The chat's message when an OCR session finishes", () => {
  it("says under a notice written earlier where the session stands now", async () => {
    chat.messages = [
      message(2, {
        role: "assistant",
        content: "OCR · scan.jpg isn't finished yet: 2 pages read · 2 open questions.",
        refs: [{ kind: "session", id: 8, name: "scan.jpg", ref: null }],
      }),
    ];
    // Since then, every question was answered in the OCR tab.
    items = {
      ...items,
      sessions: [{
        id: 8, kind: "ocr", title: "scan.jpg", messages: 0, created_at: "", updated_at: "",
        ocr: { pages: 2, status: "done", folder: "scan", document_version: 3, open_doubts: 0, figures: 0,
               failed_pages: [], clear: true },
      }],
    };
    renderChat();
    const line = await screen.findByTestId("ocr-line");
    await waitFor(() => expect(line.textContent).toContain("✓Done"));
    expect(screen.getByText(/isn't finished yet/)).toBeTruthy(); // what was said then, as it was
  });

  const notice = (id: number, sessionId = 8) =>
    message(id, {
      role: "assistant",
      content: `Notice ${id}: OCR · scan.jpg isn't finished yet.`,
      refs: [{ kind: "session", id: sessionId, name: "scan.jpg", ref: null }],
    });
  const startedChat = (more: ReturnType<typeof message>[]) => [
    message(1, { content: "Read the scan" }),
    message(2, {
      role: "assistant",
      tool_calls: [{ id: "c1", type: "function", function: { name: "ocr_start", arguments: "{}" } }],
    }),
    message(3, {
      role: "tool", tool_call_id: "c1", tool_name: "ocr.start", content: "Started an OCR session.",
      refs: [{ kind: "session", id: 8, name: "scan.jpg", ref: null }],
    }),
    ...more,
  ];
  const summary = (id: number) => ({
    id, kind: "ocr", title: `scan${id}.jpg`, messages: 0, created_at: "", updated_at: "",
    ocr: { pages: 2, status: "done", folder: `scan${id}`, document_version: 3, open_doubts: 0, figures: 0,
           failed_pages: [], clear: true },
  });

  it("shows a session's live line once, under the newest message about it", async () => {
    chat.messages = startedChat([notice(4), notice(5)]);
    items = { ...items, sessions: [summary(8)] };
    renderChat();
    const line = await screen.findByTestId("ocr-line");
    expect(screen.getAllByTestId("ocr-line")).toHaveLength(1);
    const newest = screen.getByText(/Notice 5/);
    expect(newest.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText(/Notice 4/)).toBeTruthy(); // what was said then stays
  });

  it("keeps the line under ocr.start until a notice comes", async () => {
    chat.messages = startedChat([]);
    items = { ...items, sessions: [summary(8)] };
    renderChat();
    expect(await screen.findByTestId("ocr-line")).toBeTruthy();
    expect(screen.getAllByTestId("ocr-line")).toHaveLength(1);
  });

  it("gives each session in a chat its own line", async () => {
    chat.messages = startedChat([notice(4), notice(5, 9), notice(6)]);
    items = { ...items, sessions: [summary(8), summary(9)] };
    renderChat();
    await screen.findAllByTestId("ocr-line");
    expect(screen.getAllByTestId("ocr-line")).toHaveLength(2);
  });

  it("opens the document or exports it, without asking the model", async () => {
    chat.messages = [
      message(1, { content: "Read the scan" }),
      message(2, {
        role: "assistant", content: "OCR · scan.jpg finished · 2 pages · 1 open question.",
        refs: [
          { kind: "session", id: 8, name: "scan.jpg", ref: null },
          { kind: "artifact", id: 40, name: "scan/document.md", ref: null },
        ],
      }),
    ];
    const opened: Tab[] = [];
    renderChat((tab) => opened.push(tab));
    const finished = await screen.findByTestId("finished");
    fireEvent.click(within(finished).getByRole("button", { name: "Open the document" }));
    expect(opened).toEqual([{ kind: "document", id: 8 }]);
    expect(await within(finished).findByRole("button", { name: "DOCX" })).toBeTruthy();
  });

  it("while an export waits for the questions: open them, or export now, and no format buttons", async () => {
    chat.messages = [
      message(2, {
        role: "assistant",
        content: "OCR · scan.jpg isn't finished yet: 2 open questions. Export to DOCX waits for it: …",
        refs: [
          { kind: "session", id: 8, name: "scan.jpg", ref: null },
          { kind: "artifact", id: 40, name: "scan/document.md", ref: null },
        ],
      }),
    ];
    chat.followups = [
      { id: "f1", label: "after OCR · scan.jpg: export to DOCX", ocr_session_id: 8, tool: "export.run", what: "export to DOCX" },
    ];
    const opened: Tab[] = [];
    renderChat((tab) => opened.push(tab));
    const finished = await screen.findByTestId("finished");
    fireEvent.click(within(finished).getByRole("button", { name: "Open the document" }));
    fireEvent.click(within(finished).getByRole("button", { name: "Open the OCR session" }));
    expect(opened).toEqual([{ kind: "document", id: 8 }, { kind: "session", id: 8 }]);
    expect(within(finished).queryByRole("button", { name: "DOCX" })).toBeNull(); // no second file

    fireEvent.click(within(finished).getByRole("button", { name: "Export to DOCX now, as it is" }));
    await waitFor(() =>
      expect(posts.map((p) => p.url)).toEqual(["/api/projects/1/sessions/1/followups/f1/run"]),
    );
  });

  it("once a hold message's export has run, offers its Document but no second export", async () => {
    chat.messages = [
      message(2, {
        role: "assistant",
        content: "OCR · scan.jpg isn't finished yet: 2 open questions. Export to DOCX waits for it: …",
        refs: [
          { kind: "session", id: 8, name: "scan.jpg", ref: null, hold: true },
          { kind: "artifact", id: 40, name: "scan/document.md", ref: null },
        ],
      }),
      // Another session's plain "finished": its buttons show once the formats have loaded
      message(3, {
        role: "assistant",
        content: "OCR · other.jpg finished.",
        refs: [
          { kind: "session", id: 9, name: "other.jpg", ref: null },
          { kind: "artifact", id: 41, name: "other/document.md", ref: null },
        ],
      }),
    ];
    chat.followups = []; // the questions were answered and the held export ran
    renderChat();
    const [held, plain] = await screen.findAllByTestId("finished");
    expect(await within(plain).findByRole("button", { name: "DOCX" })).toBeTruthy();
    expect(within(held).getByRole("button", { name: "Open the document" })).toBeTruthy();
    expect(within(held).queryByRole("button", { name: "DOCX" })).toBeNull();
    expect(within(held).queryByRole("button", { name: /now, as it is/ })).toBeNull();
  });

  it("offers nothing to open when the session stopped", async () => {
    chat.messages = [
      message(2, {
        role: "assistant", content: "OCR · scan.jpg stopped: no model.",
        refs: [{ kind: "session", id: 8, name: "scan.jpg", ref: null }],
      }),
    ];
    renderChat();
    await screen.findByText("OCR · scan.jpg stopped: no model.");
    expect(screen.queryByTestId("finished")).toBeNull();
  });
});

describe("The hint under a translation", () => {
  const translated = (refs: ChatMessage["refs"]) => {
    chat.messages = [
      message(1, { content: "Переклади англійською: добрий день" }),
      message(2, {
        role: "assistant",
        tool_calls: [
          {
            id: "c1",
            type: "function",
            function: { name: "translate", arguments: '{"source":"uk","target":"en","text":"добрий день"}' },
          },
        ],
      }),
      message(3, {
        role: "tool", tool_call_id: "c1", tool_name: "translate", refs,
        content: "Translated from Ukrainian into English by the chat model.",
      }),
      message(4, { role: "assistant", content: "Good afternoon" }),
    ];
  };

  afterEach(() => forgetSession());

  it("suggests adding the language, with the way there for an admin", async () => {
    setSession({ accounts: true, user: { login: "yevhen", role: "admin" } });
    translated([{ kind: "language", code: "uk" }]);
    renderChat();
    const hint = await screen.findByTestId("language-hint");
    expect(hint.textContent).toBe(
      "Ukrainian gets better translations from a model made for translation. Add Ukrainian in Languages.",
    );
    expect(within(hint).getByRole("link").getAttribute("href")).toBe("/settings/languages");
  });

  it("tells a member who can add it", async () => {
    setSession({ accounts: true, user: { login: "olena", role: "member" } });
    translated([{ kind: "language", code: "uk" }]);
    renderChat();
    const hint = await screen.findByTestId("language-hint");
    expect(hint.textContent).toBe(
      "Ukrainian gets better translations from a model made for translation. An admin can add Ukrainian in Languages.",
    );
    expect(within(hint).queryByRole("link")).toBeNull();
  });

  it("says nothing when the language's own model translated", async () => {
    translated([]);
    renderChat();
    await screen.findByText("Good afternoon");
    expect(screen.queryByTestId("language-hint")).toBeNull();
  });
});


describe("Read replies aloud", () => {
  const asked = () => posts.filter((p) => p.url === "/api/voice/language").map((p) => p.body);

  /** The model answers message 5 with message 6, stored before its turn ends. */
  function answered() {
    chat = {
      ...chat,
      messages: [
        ...chat.messages,
        message(5, { content: "And the total?" }),
        message(6, { role: "assistant", content: "The total is 42." }),
      ],
    };
  }

  it("is off until switched on, and stays on in this browser", async () => {
    const { unmount } = renderChat();
    const toggle = await screen.findByRole("button", { name: "Read replies aloud" });
    expect(toggle.getAttribute("aria-pressed")).toBe("false");

    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    unmount();

    renderChat();
    const again = await screen.findByRole("button", { name: "Read replies aloud" });
    expect(again.getAttribute("aria-pressed")).toBe("true");
  });

  it("reads the new reply when its turn ends", async () => {
    window.localStorage.setItem("lectern.voice.autoread", "1");
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events({ type: "replayed" });

    await events({ type: "turn", status: "running", message_id: 5, text: "And the total?", attachments: [] });
    answered();
    await act(async () => {
      push({ seq: 2, type: "turn", status: "done" });
      await new Promise((r) => setTimeout(r, 10));
    });

    await waitFor(() => expect(asked()).toEqual([{ text: "The total is 42." }]));
    expect(await screen.findByText("There's no voice for English.")).toBeTruthy(); // none here
  });

  it("reads a follow-up's reply, not the one before it, whenever the transcript catches up", async () => {
    window.localStorage.setItem("lectern.voice.autoread", "1");
    renderChat();
    await screen.findByText("Yes: lease.md.");
    await events({ type: "replayed" });

    // A follow-up's turn has no message of its own, and ends before its reply is fetched.
    await events({ type: "turn", status: "running", followup: "Export DOCX" });
    await act(async () => {
      push({ seq: 2, type: "turn", status: "done" });
      await new Promise((r) => setTimeout(r, 50));
    });
    expect(asked()).toEqual([]); // "Yes: lease.md." was there before the turn

    chat = { ...chat, messages: [...chat.messages, message(7, { role: "assistant", content: "Exported." })] };
    await act(async () => {
      push({ seq: 3, type: "assistant", message_id: 7 }); // stored: the transcript is fetched again
      await new Promise((r) => setTimeout(r, 50));
    });
    await waitFor(() => expect(asked()).toEqual([{ text: "Exported." }]));
  });

  it("doesn't read a turn replayed after a reload, nor with the toggle off", async () => {
    window.localStorage.setItem("lectern.voice.autoread", "1");
    answered();
    renderChat();
    await screen.findByText("The total is 42.");
    await events(
      { type: "turn", status: "running", message_id: 5, text: "And the total?", attachments: [] },
      { type: "turn", status: "done" },
    );
    await events({ type: "replayed" });
    await new Promise((r) => setTimeout(r, 50));
    expect(asked()).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: "Read replies aloud" })); // off
    await act(async () => {
      push({ seq: 3, type: "turn", status: "running", message_id: 5, text: "x", attachments: [] });
      push({ seq: 4, type: "turn", status: "done" });
      await new Promise((r) => setTimeout(r, 50));
    });
    expect(asked()).toEqual([]);
  });
});
