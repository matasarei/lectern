import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { cleanup, render, screen } from "@testing-library/react";
import { SlidersHorizontal } from "lucide-react";
import { afterEach, describe, expect, it } from "vitest";

import { BackLink, BackSeparator } from "./back-link";

afterEach(cleanup);

function renderIn(children: React.ReactNode) {
  const rootRoute = createRootRoute({ component: () => <>{children}</> });
  const router = createRouter({ routeTree: rootRoute, history: createMemoryHistory({ initialEntries: ["/"] }) });
  return render(<RouterProvider router={router} />);
}

describe("BackLink", () => {
  it("is a link named by its text alone, to where it leads", async () => {
    renderIn(
      <>
        <BackLink to="/projects">Projects</BackLink>
        <BackSeparator />
      </>,
    );
    const link = await screen.findByRole("link", { name: "Projects" });
    expect(link.getAttribute("href")).toBe("/projects");
    expect(link.className).toContain("back-link");
    // The folder icon and the separator are drawn for the eye only
    expect(document.querySelectorAll("svg").length).toBe(2);
    document.querySelectorAll("svg").forEach((svg) => expect(svg.getAttribute("aria-hidden")).toBe("true"));
  });

  it("takes another icon where it leads elsewhere", async () => {
    renderIn(
      <BackLink to="/settings/models" icon={SlidersHorizontal}>
        Models &amp; memory
      </BackLink>,
    );
    const link = await screen.findByRole("link", { name: "Models & memory" });
    expect(link.getAttribute("href")).toBe("/settings/models");
    expect(link.querySelector("svg")?.classList.contains("lucide-sliders-horizontal")).toBe(true);
  });
});
