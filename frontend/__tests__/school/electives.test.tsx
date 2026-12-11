/**
 * Electives: who in a class takes each elective subject (chosen on the
 * class page) and which electives a student takes (on the student page).
 * Only the chosen students are on the subject's score sheet and report.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ClassElectivesPanel } from "@/components/school/ClassElectivesPanel";
import { StudentElectivesPanel } from "@/components/school/StudentElectivesPanel";
import type { SchoolClass } from "@/lib/school";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/school/classes/class-1"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

let mockPermissions = ["read", "update"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u", email: "e", full_name: "n", is_admin: false, groups: [{ app_name: "school", permissions: mockPermissions }] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), put: jest.fn() },
}));

import { ApiError, apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const put = apiClient.put as jest.Mock;

const schoolClass = { id: "class-1", name: "SHS 2 Science" } as SchoolClass;

const classStudent = (id: string, name: string, status = "active") => ({
  enrollment_id: `en-${id}`,
  student_id: id,
  student_number: `STU-${id}`,
  full_name: name,
  gender: null,
  status,
  enrolled_on: "2025-09-01",
  ended_on: null,
});

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read", "update"];
});

describe("the class's electives", () => {
  beforeEach(() => {
    get.mockImplementation((path: string) => {
      if (path === "/school/classes/class-1/electives")
        return Promise.resolve([
          {
            class_subject_id: "cs-bio",
            subject: { id: "bio", name: "Biology" },
            students: [{ id: "s1", name: "Ama Owusu", student_number: "STU-s1" }],
          },
          { class_subject_id: "cs-fr", subject: { id: "fr", name: "French" }, students: [] },
        ]);
      if (path === "/school/classes/class-1/students")
        return Promise.resolve([
          classStudent("s1", "Ama Owusu"),
          classStudent("s2", "Kofi Mensah"),
          classStudent("s3", "Esi Boateng"),
          classStudent("s4", "Yaw Left", "transferred"),
        ]);
      return Promise.reject(new Error(`unexpected GET ${path}`));
    });
  });

  it("lists each elective with who takes it", async () => {
    render(<ClassElectivesPanel schoolClass={schoolClass} />);
    expect(await screen.findByText("Biology")).toBeInTheDocument();
    expect(screen.getByText("Ama Owusu")).toBeInTheDocument();
    expect(screen.getByText("Nobody takes it yet.")).toBeInTheDocument();
  });

  it("saves the chosen students, offering only those in the class now", async () => {
    put.mockResolvedValue([{ class_subject_id: "cs-bio", subject: { id: "bio", name: "Biology" }, students: [] }]);
    render(<ClassElectivesPanel schoolClass={schoolClass} />);
    await screen.findByText("Biology");
    fireEvent.click(screen.getAllByRole("button", { name: "Choose students" })[0]);
    const dialog = screen.getByRole("dialog");
    await within(dialog).findByText("Kofi Mensah");
    expect(within(dialog).queryByText("Yaw Left")).not.toBeInTheDocument();
    expect(within(dialog).getByText("1 of 3 chosen")).toBeInTheDocument();

    const save = within(dialog).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    expect(save).toHaveAttribute("title", "Nothing has changed yet");

    fireEvent.click(within(dialog).getByRole("checkbox", { name: /Ama Owusu/ }));
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /Kofi Mensah/ }));
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /Esi Boateng/ }));
    fireEvent.click(save);
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith("/school/classes/class-1/electives/cs-bio", { student_ids: ["s2", "s3"] }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("chooses everyone the search shows", async () => {
    put.mockResolvedValue([{ class_subject_id: "cs-fr", subject: { id: "fr", name: "French" }, students: [] }]);
    render(<ClassElectivesPanel schoolClass={schoolClass} />);
    await screen.findByText("French");
    fireEvent.click(screen.getAllByRole("button", { name: "Choose students" })[1]);
    const dialog = screen.getByRole("dialog");
    await within(dialog).findByText("Kofi Mensah");
    fireEvent.change(within(dialog).getByRole("searchbox", { name: "Search students" }), { target: { value: "o" } });
    // "o" matches Ama Owusu, Kofi Mensah and Esi Boateng.
    fireEvent.change(within(dialog).getByRole("searchbox", { name: "Search students" }), { target: { value: "kofi" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Choose all shown" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith("/school/classes/class-1/electives/cs-fr", { student_ids: ["s2"] }),
    );
  });

  it("shows the server's reason inside the dialog", async () => {
    put.mockRejectedValue(
      new ApiError("Invalid", 422, null, { fields: { student_ids: "Kofi Mensah is not in this class." } }),
    );
    render(<ClassElectivesPanel schoolClass={schoolClass} />);
    await screen.findByText("Biology");
    fireEvent.click(screen.getAllByRole("button", { name: "Choose students" })[0]);
    const dialog = screen.getByRole("dialog");
    fireEvent.click(await within(dialog).findByRole("checkbox", { name: /Kofi Mensah/ }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Kofi Mensah is not in this class.");
  });

  it("hides the chooser from a viewer", async () => {
    mockPermissions = ["read"];
    render(<ClassElectivesPanel schoolClass={schoolClass} />);
    await screen.findByText("Biology");
    expect(screen.queryByRole("button", { name: "Choose students" })).not.toBeInTheDocument();
  });
});

describe("a student's electives", () => {
  const shs2 = { id: "c-shs2", name: "SHS 2 Science" };
  const year = { id: "y-1", name: "2025/26" };
  const electives = [
    { class_subject_id: "cs-bio", subject: { id: "bio", name: "Biology" }, teacher: null, taken: true },
    { class_subject_id: "cs-fr", subject: { id: "fr", name: "French" }, teacher: null, taken: false },
  ];
  const rows = { school_class: shs2, academic_year: year, electives };

  it("saves the ticked electives", async () => {
    const saved = {
      ...rows,
      electives: [
        { ...electives[0], taken: false },
        { ...electives[1], taken: true },
      ],
    };
    let stored = rows;
    get.mockImplementation(() => Promise.resolve(stored));
    put.mockImplementation(() => {
      stored = saved;
      return Promise.resolve(saved);
    });
    render(<StudentElectivesPanel studentId="st-1" />);
    const biology = await screen.findByRole("checkbox", { name: "Biology" });
    expect(get).toHaveBeenCalledWith("/school/students/st-1/electives");
    expect(biology).toBeChecked();
    expect(screen.getByRole("button", { name: "Save electives" })).toBeDisabled();

    fireEvent.click(biology);
    fireEvent.click(screen.getByRole("checkbox", { name: "French" }));
    fireEvent.click(screen.getByRole("button", { name: "Save electives" }));
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith("/school/students/st-1/electives", { class_subject_ids: ["cs-fr"] }),
    );
    // Saved: the editor now starts from what the server returned, so Save is off again.
    await waitFor(() => expect(screen.getByRole("button", { name: "Save electives" })).toBeDisabled());
    expect(screen.getByRole("checkbox", { name: "French" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Biology" })).not.toBeChecked();
  });

  it("puts back what was saved on Discard", async () => {
    get.mockResolvedValue(rows);
    render(<StudentElectivesPanel studentId="st-1" />);
    const french = await screen.findByRole("checkbox", { name: "French" });
    fireEvent.click(french);
    expect(french).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(french).not.toBeChecked();
    expect(put).not.toHaveBeenCalled();
  });

  it("says why there is nothing to choose", async () => {
    get.mockResolvedValueOnce({ school_class: null, academic_year: null, electives: [] });
    const { unmount } = render(<StudentElectivesPanel studentId="st-1" />);
    expect(
      await screen.findByText("The student is not in a class, so there are no electives to choose."),
    ).toBeInTheDocument();
    unmount();
    get.mockResolvedValueOnce({
      school_class: { id: "c-jhs1", name: "JHS 1A" },
      academic_year: year,
      electives: [],
    });
    render(<StudentElectivesPanel studentId="st-2" />);
    expect(await screen.findByText("JHS 1A has no elective subjects.")).toBeInTheDocument();
  });

  it("is read-only for a viewer", async () => {
    mockPermissions = ["read"];
    get.mockResolvedValue(rows);
    render(<StudentElectivesPanel studentId="st-1" />);
    expect(await screen.findByRole("checkbox", { name: "Biology" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save electives" })).not.toBeInTheDocument();
  });
});
