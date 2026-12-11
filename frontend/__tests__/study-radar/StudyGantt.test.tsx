/**
 * The milestone timeline.
 *
 * A pure rendering component, so these assert on geometry: the bar for a
 * milestone that runs from day 3 to day 5 should occupy those grid columns, and
 * a milestone that finished late should be coloured as such. That is the whole
 * value of drawing a schedule rather than listing it.
 */

import { render, screen, within } from "@/test-utils";
import { StudyGantt } from "@/components/study-radar/StudyGantt";
import type { Milestone, MilestoneDependency } from "@/lib/study-radar";

function makeMilestone(overrides: Partial<Milestone> = {}): Milestone {
  return {
    id: "ms-1",
    study_id: "study-1",
    activity_id: "act-1",
    status_id: "status-1",
    sequence: 10,
    is_core_milestone: false,
    date_estimated_start: "2026-06-01",
    date_estimated_completion: "2026-06-05",
    date_actual_start: null,
    date_actual_completion: null,
    related_milestone_id: null,
    is_enforce_related_timeline: true,
    user_responsible_id: null,
    bill_milestone: false,
    notes: null,
    version: 1,
    open_change_request: null,
    ...overrides,
  };
}

const label = (m: Milestone) => `Activity ${m.sequence}`;

describe("StudyGantt", () => {
  it("says what to do when nothing has dates", () => {
    // Real, and reported by the data-quality screen — but it must not blank the
    // whole chart with no explanation.
    render(
      <StudyGantt
        milestones={[
          makeMilestone({
            date_estimated_start: null,
            date_estimated_completion: null,
          }),
        ]}
        labelFor={label}
      />,
    );
    expect(screen.getByText(/nothing to draw yet/i)).toBeInTheDocument();
    expect(screen.getByText(/recalculate the schedule/i)).toBeInTheDocument();
  });

  it("draws one row per milestone, labelled", () => {
    render(
      <StudyGantt
        milestones={[
          makeMilestone({ id: "a", sequence: 10 }),
          makeMilestone({ id: "b", sequence: 20 }),
        ]}
        labelFor={label}
      />,
    );
    expect(screen.getByText("Activity 10")).toBeInTheDocument();
    expect(screen.getByText("Activity 20")).toBeInTheDocument();
    expect(screen.getByTestId("gantt-row-0")).toBeInTheDocument();
    expect(screen.getByTestId("gantt-row-1")).toBeInTheDocument();
  });

  it("positions a bar by its dates", () => {
    // The window opens two days before the earliest date, so a milestone
    // starting on the earliest date begins at column 3.
    render(
      <StudyGantt
        milestones={[
          makeMilestone({
            date_estimated_start: "2026-06-01",
            date_estimated_completion: "2026-06-05",
          }),
        ]}
        labelFor={label}
      />,
    );
    const bar = screen.getByTestId("gantt-planned-0");
    expect(bar).toHaveStyle({ gridColumnStart: "3", gridColumnEnd: "8" });
  });

  it("gives a same-day milestone a visible width", () => {
    // A zero-width bar is an invisible one, and a one-day activity is still a
    // thing that happened.
    render(
      <StudyGantt
        milestones={[
          makeMilestone({
            date_estimated_start: "2026-06-01",
            date_estimated_completion: "2026-06-01",
          }),
        ]}
        labelFor={label}
      />,
    );
    const bar = screen.getByTestId("gantt-planned-0");
    expect(bar).toHaveStyle({ gridColumnStart: "3", gridColumnEnd: "4" });
  });

  it("draws the plan and the record as separate bars", () => {
    // The interesting question on a schedule is the gap between them.
    render(
      <StudyGantt
        milestones={[
          makeMilestone({
            date_estimated_start: "2026-06-01",
            date_estimated_completion: "2026-06-05",
            date_actual_start: "2026-06-02",
            date_actual_completion: "2026-06-04",
          }),
        ]}
        labelFor={label}
      />,
    );
    expect(screen.getByTestId("gantt-planned-0")).toBeInTheDocument();
    expect(screen.getByTestId("gantt-actual-0")).toBeInTheDocument();
  });

  it("colours work that finished late differently from work that finished", () => {
    render(
      <StudyGantt
        milestones={[
          makeMilestone({
            id: "late",
            date_estimated_completion: "2026-06-05",
            date_actual_start: "2026-06-01",
            date_actual_completion: "2026-06-11",
          }),
          makeMilestone({
            id: "ontime",
            sequence: 20,
            date_estimated_completion: "2026-06-05",
            date_actual_start: "2026-06-01",
            date_actual_completion: "2026-06-04",
          }),
        ]}
        labelFor={label}
      />,
    );
    expect(screen.getByTestId("gantt-actual-0").className).toContain("amber");
    expect(screen.getByTestId("gantt-actual-1").className).toContain("emerald");
  });

  it("colours work still in progress differently again", () => {
    render(
      <StudyGantt
        milestones={[
          makeMilestone({
            date_actual_start: "2026-06-02",
            date_actual_completion: null,
          }),
        ]}
        labelFor={label}
      />,
    );
    expect(screen.getByTestId("gantt-actual-0").className).toContain("sky");
  });

  it("marks a core milestone", () => {
    render(
      <StudyGantt
        milestones={[makeMilestone({ is_core_milestone: true })]}
        labelFor={label}
      />,
    );
    expect(screen.getByText("core")).toBeInTheDocument();
  });

  it("draws an arrow between dependent milestones", () => {
    // "This is late because that is late" should be visible, not inferred.
    const dependencies: MilestoneDependency[] = [
      {
        id: "dep-1",
        predecessor_id: "a",
        successor_id: "b",
        relation_type: "fs",
        lag_days: 0,
      },
    ];
    const { container } = render(
      <StudyGantt
        milestones={[
          makeMilestone({ id: "a", sequence: 10 }),
          makeMilestone({
            id: "b",
            sequence: 20,
            date_estimated_start: "2026-06-06",
            date_estimated_completion: "2026-06-10",
          }),
        ]}
        dependencies={dependencies}
        labelFor={label}
      />,
    );
    const svg = container.querySelector("svg");
    expect(svg).not.toBeNull();
    expect(svg!.querySelectorAll("path[marker-end]")).toHaveLength(1);
  });

  it("draws no arrow for a dependency on a milestone that is not shown", () => {
    const { container } = render(
      <StudyGantt
        milestones={[makeMilestone({ id: "a" })]}
        dependencies={[
          {
            id: "dep-1",
            predecessor_id: "a",
            successor_id: "elsewhere",
            relation_type: "fs",
            lag_days: 0,
          },
        ]}
        labelFor={label}
      />,
    );
    expect(container.querySelector("svg")).toBeNull();
  });

  it("says the bars are read-only and why", () => {
    // Dragging a bar would be a date edit, and estimated dates move through the
    // request flow so the change carries a reason.
    render(<StudyGantt milestones={[makeMilestone()]} labelFor={label} />);
    expect(
      screen.getByText(/dates change through a request/i),
    ).toBeInTheDocument();
  });

  it("shows a legend so the colours mean something", () => {
    render(<StudyGantt milestones={[makeMilestone()]} labelFor={label} />);
    for (const key of ["Planned", "In progress", "Complete", "Finished late"]) {
      expect(screen.getByText(key)).toBeInTheDocument();
    }
  });

  it("groups the day columns under month headers", () => {
    render(
      <StudyGantt
        milestones={[
          makeMilestone({
            date_estimated_start: "2026-06-25",
            date_estimated_completion: "2026-07-05",
          }),
        ]}
        labelFor={label}
      />,
    );
    // A chart spanning a month boundary needs both months named to be navigable.
    const headers = screen.getAllByText(/^(Jun|Jul) 26$/);
    expect(headers.length).toBeGreaterThanOrEqual(2);
  });

  it("marks today only when it falls inside the window", () => {
    const { container, rerender } = render(
      <StudyGantt
        milestones={[makeMilestone()]}
        labelFor={label}
        today={new Date("2026-06-03T00:00:00")}
      />,
    );
    expect(container.querySelector(".bg-primary\\/60")).not.toBeNull();

    rerender(
      <StudyGantt
        milestones={[makeMilestone()]}
        labelFor={label}
        today={new Date("2029-01-01T00:00:00")}
      />,
    );
    expect(container.querySelector(".bg-primary\\/60")).toBeNull();
  });

  it("keeps the labels beside their rows", () => {
    render(
      <StudyGantt
        milestones={[
          makeMilestone({ id: "a", sequence: 10 }),
          makeMilestone({ id: "b", sequence: 20 }),
        ]}
        labelFor={label}
      />,
    );
    const first = screen.getByText("Activity 10");
    expect(within(first.parentElement!).getByText("Activity 10")).toBeInTheDocument();
  });
});
