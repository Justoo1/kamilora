/**
 * The reply in flight: steps in words (never tool names), a progress line,
 * text that types out rather than landing all at once, and a handover to the
 * saved answer only once it is fully shown.
 */

import { act, fireEvent, render, screen } from "@/test-utils";
import {
  LiveTurnBubble,
  ProgressLine,
  StepsSummary,
} from "@/app/(dashboard)/ai-assistant/components/LiveReply";
import { toolStep } from "@/lib/ai-assistant";

describe("toolStep", () => {
  it("says what a step does in words, with the area's real name", () => {
    expect(toolStep("search_records", { module: "sop_tracker", q: "gowning" }).doing).toBe(
      "Searching Procedures for “gowning”",
    );
    expect(toolStep("get_record", { module: "qadm", entity: "deviations" }).done).toBe(
      "Read the deviation",
    );
    expect(toolStep("get_record", { entity: "capas", check: true }).doing).toBe(
      "Checking the capa for gaps",
    );
    expect(toolStep("open_app", { app: "sop_tracker" }).doing).toBe("Finding the right area");
    expect(toolStep("something_new").doing).toBe("Working");
  });
});

describe("ProgressLine", () => {
  it("shows the running step and opens to every step", () => {
    render(
      <ProgressLine
        startedAt={Date.now()}
        running
        writing={false}
        steps={[
          { label: "Found the right area", state: "done" },
          { label: "Searching Procedures", state: "running" },
        ]}
      />,
    );
    expect(screen.getByText("Searching Procedures…")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /show the steps/ }));
    expect(screen.getByText("Found the right area")).toBeInTheDocument();
  });

  it("says Thinking before any step", () => {
    render(<ProgressLine startedAt={Date.now()} running writing={false} steps={[]} />);
    expect(screen.getByText("Thinking…")).toBeInTheDocument();
  });
});

describe("LiveTurnBubble", () => {
  beforeEach(() => jest.useFakeTimers());
  afterEach(() => jest.useRealTimers());

  it("types the answer out and hands over only when it is all shown", () => {
    const onFinished = jest.fn();
    const answer = "The barrier gowning order is coverall, overshoes, then gloves.";
    const { container } = render(
      <LiveTurnBubble
        text=""
        finalText={answer}
        steps={[]}
        startedAt={Date.now()}
        onFinished={onFinished}
      />,
    );
    act(() => {
      jest.advanceTimersByTime(25);
    });
    const partial = container.textContent ?? "";
    expect(partial).not.toContain(answer); // not all at once
    expect(onFinished).not.toHaveBeenCalled();

    // Tick by tick, as the browser would: each tick reveals more.
    for (let i = 0; i < 200; i++) {
      act(() => {
        jest.advanceTimersByTime(25);
      });
    }
    expect(container.textContent).toContain(answer);
    expect(onFinished).toHaveBeenCalledTimes(1);
  });
});

describe("StepsSummary", () => {
  it("folds a finished reply's steps into one line", () => {
    render(
      <StepsSummary
        steps={[
          { label: "Searched Procedures", state: "done" },
          { label: "Read the document", state: "done" },
        ]}
      />,
    );
    expect(
      screen.getByText("2 steps — Searched Procedures · Read the document"),
    ).toBeInTheDocument();
  });
});
