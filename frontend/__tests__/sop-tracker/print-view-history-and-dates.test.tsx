/**
 * The on-screen SOP print (SopPrintView), three faults from US production
 * (2026-11-11):
 *  - History listed every approved revision, so the print of Rev 3 announced
 *    Rev 4. It lists the revisions up to the one on screen.
 *  - Prepared by named the submitter (whoever raised the revision). It names
 *    the document owner as of that version.
 *  - Both "Date Signed" lines printed the approval date. Each prints the date
 *    its own signature was made.
 */

import { render, screen, within } from "@/test-utils";

import { SopPrintView } from "@/components/sop-tracker/SopPrintView";

jest.mock("@/context/brand-context", () => ({
  useBrand: () => ({ companyName: "Brightway Science", logoUrl: null }),
}));

const DOC = { id: "doc-1", name: "Vermin Control" };

function listItem(rev: number, approved: string, reason: string) {
  return {
    id: `v-${rev}`,
    state: "approved",
    rev_number: rev,
    datetime_approved: approved,
    reason_for_change: reason,
  };
}

const VERSIONS = [
  listItem(3, "2025-11-24T15:00:00Z", "Third change"),
  listItem(4, "2026-02-24T15:00:00Z", "Fourth change"),
];

function renderRev3() {
  const version = {
    id: "v-3",
    state: "approved",
    owner_id: "jill",
    document_owner_id: "kim",
    approver_id: "phil",
    rev_number: 3,
    code: "AC:002:03",
    date_effective: "2025-12-08T15:00:00Z",
    datetime_approved: "2025-11-24T15:00:00Z",
    submitter_signature_image: "data:image/png;base64,AAAA",
    approver_signature_image: "data:image/png;base64,AAAA",
    submitter_signed_at: "2025-11-20T15:00:00Z",
    approver_signed_at: "2025-11-24T15:00:00Z",
  };
  return render(
    <SopPrintView
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      doc={DOC as any}
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      version={version as any}
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      allVersions={VERSIONS as any}
      ownerNames={{ kim: "Kimberlee Potter", jill: "Jill Hopkins", phil: "Phil Atterson" }}
      procedures={[]}
    />,
  );
}

describe("SOP print view", () => {
  it("names the document owner of the version beside Prepared by, not the submitter", () => {
    renderRev3();
    const prepared = screen.getByText("Prepared by:").closest("tr") as HTMLElement;
    expect(within(prepared).getByText("Kimberlee Potter")).toBeInTheDocument();
    expect(screen.queryByText("Jill Hopkins")).not.toBeInTheDocument();
  });

  it("lists the history up to the version on screen", () => {
    renderRev3();
    expect(screen.getByText("Third change")).toBeInTheDocument();
    expect(screen.queryByText("Fourth change")).not.toBeInTheDocument();
  });

  it("prints each signature's own date", () => {
    renderRev3();
    const prepared = screen.getByText("Prepared by:").closest("tr") as HTMLElement;
    const approved = screen.getByText("Approved by:").closest("tr") as HTMLElement;
    expect(within(prepared).getByText(/Date Signed: Nov 20, 2025/)).toBeInTheDocument();
    expect(within(approved).getByText(/Date Signed: Nov 24, 2025/)).toBeInTheDocument();
  });
});
