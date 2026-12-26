import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { EmptyNote, OpenLight } from "./open-light";

afterEach(cleanup);

describe("the light on an empty page", () => {
  it("stays mounted when it goes off, so that it can fade", () => {
    const { rerender } = render(<OpenLight on />);
    expect(screen.getByTestId("open-light").dataset.on).toBe("true");
    rerender(<OpenLight on={false} />);
    expect(screen.getByTestId("open-light").dataset.on).toBeUndefined();
  });

  it("is hidden from screen readers, and so is the mark; the line is read", () => {
    const { container } = render(
      <>
        <OpenLight on />
        <EmptyNote>Nothing here</EmptyNote>
      </>,
    );
    expect(screen.getByTestId("open-light").getAttribute("aria-hidden")).toBe("true");
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
    expect(screen.getByText("Nothing here").tagName).toBe("P");
  });
});
