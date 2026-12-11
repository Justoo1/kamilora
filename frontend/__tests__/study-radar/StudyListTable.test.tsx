import { render, screen } from "@/test-utils";
import { StudyListTable } from "@/components/study-radar/StudyListTable";
import { makeStudy } from "@/test-fixtures/study-radar";

describe("StudyListTable", () => {
  it("renders a row per study", () => {
    render(
      <StudyListTable
        studies={[
          makeStudy({ id: "a", title: "First study" }),
          makeStudy({ id: "b", title: "Second study" }),
        ]}
      />,
    );
    expect(screen.getByText("First study")).toBeInTheDocument();
    expect(screen.getByText("Second study")).toBeInTheDocument();
  });

  it("links each study to its detail page", () => {
    render(<StudyListTable studies={[makeStudy({ id: "abc" })]} />);
    expect(screen.getByRole("link", { name: /acute oral toxicity/i })).toHaveAttribute(
      "href",
      "/study-radar/studies/abc",
    );
  });

  it("shows the human label for a state, not the raw enum", () => {
    render(<StudyListTable studies={[makeStudy({ state: "protocol_issued" })]} />);
    expect(screen.getByText("Protocol Issued")).toBeInTheDocument();
    expect(screen.queryByText("protocol_issued")).not.toBeInTheDocument();
  });

  it("labels an archived study as Archived rather than Completed", () => {
    // The enum value stays `completed` so nothing keys on the display string,
    // but the business calls this state Archived.
    render(<StudyListTable studies={[makeStudy({ state: "completed" })]} />);
    expect(screen.getByText("Archived")).toBeInTheDocument();
  });

  it("marks an unnumbered study rather than leaving a blank cell", () => {
    render(<StudyListTable studies={[makeStudy({ study_number: null })]} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("distinguishes GLP from non-GLP studies", () => {
    render(
      <StudyListTable
        studies={[
          makeStudy({ id: "a", is_glp: true }),
          makeStudy({ id: "b", is_glp: false }),
        ]}
      />,
    );
    // Query the cells, not the document: the column header is also "GLP".
    expect(screen.getByRole("cell", { name: "GLP" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Non GLP" })).toBeInTheDocument();
  });

  it("says so when there is nothing to show", () => {
    render(<StudyListTable studies={[]} />);
    expect(screen.getByText(/no studies match/i)).toBeInTheDocument();
  });
});
