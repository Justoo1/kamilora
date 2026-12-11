import { render, screen } from "@testing-library/react";
import { SrStubPage } from "@/components/study-radar/SrStubPage";

describe("SrStubPage", () => {
  describe("always", () => {
    it("renders the page title", () => {
      render(<SrStubPage title="Study Type" />);
      expect(screen.getByRole("heading", { name: "Study Type" })).toBeInTheDocument();
    });

    it("renders description when provided", () => {
      render(<SrStubPage title="Study Type" description="Manage classifications" />);
      expect(screen.getByText("Manage classifications")).toBeInTheDocument();
    });

    it("does not render description when omitted", () => {
      render(<SrStubPage title="Study Type" />);
      expect(screen.queryByText("Manage classifications")).not.toBeInTheDocument();
    });
  });

  describe("with table data", () => {
    const columns = ["Name", "Code", "Active"];
    const rows = [
      ["Pharmacology", "PHARM", "Yes"],
      ["Toxicology", "TOX", "Yes"],
    ];

    it("renders column headers", () => {
      render(<SrStubPage title="Study Type" columns={columns} rows={rows} />);
      expect(screen.getByText("Name")).toBeInTheDocument();
      expect(screen.getByText("Code")).toBeInTheDocument();
      expect(screen.getByText("Active")).toBeInTheDocument();
    });

    it("renders row data", () => {
      render(<SrStubPage title="Study Type" columns={columns} rows={rows} />);
      expect(screen.getByText("Pharmacology")).toBeInTheDocument();
      expect(screen.getByText("PHARM")).toBeInTheDocument();
      expect(screen.getByText("Toxicology")).toBeInTheDocument();
    });

    it("renders a table element", () => {
      render(<SrStubPage title="Study Type" columns={columns} rows={rows} />);
      expect(screen.getByRole("table")).toBeInTheDocument();
    });
  });

  describe("without table data", () => {
    it("shows under construction message when no rows provided", () => {
      render(<SrStubPage title="Study Type" columns={["Name"]} />);
      expect(screen.getByText(/under construction/i)).toBeInTheDocument();
    });

    it("shows under construction message when no columns provided", () => {
      render(<SrStubPage title="Study Type" />);
      expect(screen.getByText(/under construction/i)).toBeInTheDocument();
    });
  });
});
