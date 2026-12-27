import "../i18n";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Artifact, ProjectItems, Tab } from "../api/types";
import { Overview } from "./overview";

const artifact = (id: number, name: string, over: Partial<Artifact> = {}): Artifact => ({
  id, name, kind: "imported", mime: "application/pdf", size: 14_200_000, text: "none",
  text_note: "no text layer (a scan: open it as an OCR session)", preview: "pdf",
  from: { kind: "import", id: null, note: null, title: null },
  created_at: "2026-09-28T10:00:00Z", modified_at: "2026-09-28T10:00:00Z", ...over,
});

const ITEMS: ProjectItems = {
  sessions: [
    { id: 1, kind: "chat", title: "Payment terms", messages: 14, ocr: null, created_at: "", updated_at: "2026-09-29T10:00:00Z" },
  ],
  artifacts: [
    artifact(3, "lease-1998-scan.pdf"),
    artifact(4, "reply-letter.md", {
      kind: "generated", mime: "text/markdown", size: 3000, text: "indexed", text_note: null,
      preview: "markdown", from: { kind: "session", id: 1, note: null, title: "Payment terms" },
      modified_at: "2026-09-29T11:00:00Z",
    }),
  ],
};

let requests: { url: string; init?: RequestInit }[] = [];

beforeEach(() => {
  requests = [];
  window.sessionStorage.setItem("lectern.token", "t");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      requests.push({ url, init });
      if (url.startsWith("/api/projects/1/search")) {
        return new Response(JSON.stringify([
          { artifact_id: 4, name: "reply-letter.md", ref: "#c2", heading: "Penalty", snippet: "0,5% a day" },
        ]));
      }
      if (url === "/api/projects/1/ocr") return new Response(JSON.stringify({ id: 7, kind: "ocr" }));
      if (url === "/api/projects/1/sessions") {
        return new Response(JSON.stringify({ id: 2, kind: "chat", title: "New chat", messages: 0 }));
      }
      return new Response(JSON.stringify({ id: 9, name: "x" }));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderOverview(onOpen: (tab: Tab) => void = () => {}, items: ProjectItems = ITEMS) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Overview projectId={1} items={items} onOpen={onOpen} />
    </QueryClientProvider>,
  );
}

describe("Overview", () => {
  it("shows an OCR session with its pages and status, and opens it in a tab", () => {
    const opened: Tab[] = [];
    const ocr = {
      id: 2, kind: "ocr" as const, title: "lease-1998-scan.pdf", messages: 0,
      ocr: { pages: 12, status: "paused" as const, folder: "lease-1998-scan", document_version: 0,
             open_doubts: 0, figures: 0, failed_pages: [], clear: false },
      created_at: "", updated_at: "2026-09-29T09:00:00Z",
    };
    renderOverview((tab) => opened.push(tab), { sessions: [ocr], artifacts: [] });
    const row = screen.getAllByRole("row")[1];
    expect(within(row).getByText("OCR session")).toBeTruthy();
    expect(within(row).getByText("12 pages · Paused")).toBeTruthy();
    fireEvent.click(row);
    expect(opened).toEqual([{ kind: "session", id: 2 }]);
  });

  it("offers OCR on a PDF's row, which opens the session and not the file", async () => {
    const opened: Tab[] = [];
    renderOverview((tab) => opened.push(tab));
    const buttons = screen.getAllByRole("button", { name: "Open as OCR session" });
    expect(buttons).toHaveLength(1); // the PDF, not the Markdown letter
    fireEvent.click(buttons[0]);
    await waitFor(() => expect(opened).toEqual([{ kind: "session", id: 7 }]));
    const posted = requests.find((r) => r.url === "/api/projects/1/ocr");
    expect(JSON.parse(String(posted?.init?.body))).toEqual({ artifact_id: 3 });
  });

  it("lists everything newest first, with kind, details and From", () => {
    renderOverview();
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows.map((r) => within(r).getAllByRole("cell")[0].textContent)).toEqual([
      "reply-letter.md", "Payment terms", "lease-1998-scan.pdf",
    ]);
    expect(within(rows[0]).getByText("Generated · Markdown")).toBeTruthy();
    expect(screen.getByTestId("from-4").textContent).toBe("written in Payment terms");
    expect(screen.getByTestId("from-3").textContent).toBe("imported");
    expect(within(rows[1]).getByText("14 messages")).toBeTruthy();
    expect(within(rows[2]).getByText(/14.2 MB · no text layer/)).toBeTruthy();
  });

  it("says which site a page opened from the web came from", () => {
    const page = artifact(9, "docs.python.org-html-parser.md", {
      mime: "text/markdown",
      from: { kind: "import", id: null, note: "https://docs.python.org/3/x.html", title: null },
    });
    renderOverview(() => {}, { ...ITEMS, artifacts: [...ITEMS.artifacts, page] });
    expect(screen.getByTestId("from-9").textContent).toBe("from docs.python.org");
    expect(screen.getByTestId("from-3").textContent).toBe("imported");
  });

  it("filters by what kind of item it is", () => {
    renderOverview();
    fireEvent.click(screen.getByRole("button", { name: "Produced 1" }));
    expect(screen.getAllByRole("row")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Sessions 1" }));
    expect(screen.getByText("Payment terms")).toBeTruthy();
    expect(screen.queryByText("reply-letter.md")).toBeNull();
  });

  it("opens a row in a tab", () => {
    const opened: Tab[] = [];
    renderOverview((tab) => opened.push(tab));
    fireEvent.click(screen.getByText("lease-1998-scan.pdf"));
    fireEvent.click(screen.getByText("Payment terms"));
    expect(opened).toEqual([{ kind: "artifact", id: 3 }, { kind: "session", id: 1 }]);
  });

  it("imports dropped files, one request per file with its name", async () => {
    renderOverview();
    const files = [new File(["a"], "notes.md"), new File(["b"], "Договір 1998.docx")];
    fireEvent.drop(screen.getByTestId("overview"), { dataTransfer: { files } });

    await waitFor(() => expect(requests.filter((r) => r.init?.method === "PUT")).toHaveLength(2));
    const puts = requests.filter((r) => r.init?.method === "PUT");
    expect(puts[0].url).toBe("/api/projects/1/files?name=notes.md");
    expect(puts[1].url).toBe(`/api/projects/1/files?name=${encodeURIComponent("Договір 1998.docx")}`);
    expect(puts[0].init?.body).toBe(files[0]);
  });

  it("lies on one card with the table inside it, and takes a drop in the margin round it", async () => {
    renderOverview();
    const card = await screen.findByTestId("files-card");
    expect(card.className).toContain("card");
    expect(card.contains(screen.getByRole("table"))).toBe(true);
    expect(card.querySelectorAll(".card")).toHaveLength(0); // no box in a box
    // The drop area is the whole tab, the card inside it
    expect(screen.getByTestId("overview").contains(card)).toBe(true);
    fireEvent.drop(screen.getByTestId("overview"), { dataTransfer: { files: [new File(["a"], "a.md")] } });
    await waitFor(() => expect(requests.filter((r) => r.init?.method === "PUT")).toHaveLength(1));
  });

  it("starts a new chat and opens it", async () => {
    const opened: Tab[] = [];
    renderOverview((tab) => opened.push(tab));
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    await waitFor(() => expect(opened).toEqual([{ kind: "session", id: 2 }]));
  });

  it("searches the files' text", async () => {
    const opened: Tab[] = [];
    renderOverview((tab) => opened.push(tab));
    fireEvent.change(screen.getByLabelText("Search the text of this project's files"), {
      target: { value: "пеня" },
    });
    fireEvent.click(await screen.findByText("0,5% a day"));
    expect(opened).toEqual([{ kind: "artifact", id: 4 }]);
    expect(requests.some((r) => r.url === `/api/projects/1/search?q=${encodeURIComponent("пеня")}`)).toBe(true);
  });

  it("puts a folder's files under one row, which expands", () => {
    renderOverview(() => {}, {
      sessions: [],
      artifacts: [
        artifact(5, "scripts/count.py", { kind: "generated", mime: "text/x-python", modified_at: "2026-09-29T12:00:00Z" }),
        artifact(6, "scripts/notes.md", { kind: "generated", mime: "text/markdown", modified_at: "2026-09-29T08:00:00Z" }),
        artifact(3, "lease-1998-scan.pdf"),
      ],
    });
    const rows = () => screen.getAllByRole("row").slice(1) as HTMLTableRowElement[];
    expect(rows().map((r) => r.cells[0].textContent)).toEqual(["▸ scripts/", "lease-1998-scan.pdf"]);
    const folder = rows()[0];
    expect(within(folder).getByText("Folder")).toBeTruthy();
    expect(within(folder).getByText("2 files")).toBeTruthy();
    fireEvent.click(folder);
    expect(rows().map((r) => r.cells[0].textContent)).toEqual([
      "▾ scripts/", "count.py", "notes.md", "lease-1998-scan.pdf",
    ]); // newest file first, inside the folder
    fireEvent.click(rows()[0]);
    expect(rows()).toHaveLength(2);
  });

  it("shows an OCR session's output folder with its Document, which opens the Document tab", () => {
    const opened: Tab[] = [];
    const ocr = {
      id: 2, kind: "ocr" as const, title: "lease-1998-scan.pdf", messages: 0,
      ocr: { pages: 12, status: "done" as const, folder: "Lease 1998", document_version: 7,
             open_doubts: 1, figures: 1, failed_pages: [], clear: false },
      created_at: "", updated_at: "2026-09-29T09:00:00Z",
    };
    const doc = artifact(8, "Lease 1998/document.md", {
      kind: "generated", mime: "text/markdown", text: "indexed",
      from: { kind: "session", id: 2, note: null, title: "lease-1998-scan.pdf" },
    });
    renderOverview((tab) => opened.push(tab), { sessions: [ocr], artifacts: [doc] });

    const folder = screen.getByText("▸ Lease 1998/").closest("tr")!;
    expect(within(folder).getByText("OCR output · folder")).toBeTruthy();
    expect(within(folder).getByText("document · 12 pages · 1 image region")).toBeTruthy();
    expect(within(folder).getByText("made by OCR · lease-1998-scan.pdf")).toBeTruthy();
    fireEvent.click(folder);
    const document = screen.getByText("Document").closest("tr")!;
    expect(within(document).getByText("version 7 · 1 open")).toBeTruthy();
    fireEvent.click(document);
    expect(opened).toEqual([{ kind: "document", id: 2 }]);
  });
});
