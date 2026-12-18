/**
 * Bulk photo upload: the preview says what each picked file would do (new,
 * replace, not matched, duplicate, unusable), uploads go one request per
 * matched file, a failure is shown on its row, and Retry failed sends only
 * the failures again.
 */

import { act, fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { BulkPhotoUpload } from "@/components/school/BulkPhotoUpload";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/school/students/photos"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

let mockPermissions = ["read", "update"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "u",
        email: "e",
        full_name: "n",
        is_admin: false,
        groups: [{ app_name: "school", permissions: mockPermissions }],
      },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/components/school/StudentPhoto", () => ({
  StudentPhoto: ({ name }: { name: string }) => <span data-testid="photo">{name}</span>,
}));

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchPhotoMatches: jest.fn(),
  uploadStudentPhoto: jest.fn(),
}));

import { ApiError } from "@/lib/api-client";
import { fetchPhotoMatches, uploadStudentPhoto, type PhotoMatch } from "@/lib/school";

const matches = fetchPhotoMatches as jest.Mock;
const upload = uploadStudentPhoto as jest.Mock;

const student = (name: string, id: string, number: string, hasPhoto = false, status = "active") =>
  ({
    name,
    student_id: id,
    student_number: number,
    full_name: `Student ${id}`,
    status,
    has_photo: hasPhoto,
  }) as PhotoMatch;

const KNOWN: Record<string, PhotoMatch> = {
  "STU1.jpg": student("STU1.jpg", "s1", "STU1"),
  "STU2.jpg": student("STU2.jpg", "s2", "STU2", true),
  "stu1.png": student("stu1.png", "s1", "STU1"),
  "STU3.jpg": student("STU3.jpg", "s3", "STU3", false, "graduated"),
};

function file(name: string, type = "image/jpeg", size = 2048): File {
  const f = new File(["x".repeat(16)], name, { type });
  Object.defineProperty(f, "size", { value: size });
  return f;
}

async function pick(files: File[]) {
  const input = screen.getByTestId("photo-files");
  await act(async () => {
    fireEvent.change(input, { target: { files } });
  });
}

function row(name: string) {
  return screen.getByTitle(name).closest("tr") as HTMLElement;
}

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ["read", "update"];
  matches.mockImplementation((names: string[]) =>
    Promise.resolve(
      names.map(
        (n) =>
          KNOWN[n] ?? {
            name: n,
            student_id: null,
            student_number: null,
            full_name: null,
            status: null,
            has_photo: false,
          },
      ),
    ),
  );
});

it("is refused without School update", () => {
  mockPermissions = ["read"];
  render(<BulkPhotoUpload />);
  expect(screen.queryByText(/Name each photo/)).not.toBeInTheDocument();
});

it("previews what each file would do", async () => {
  render(<BulkPhotoUpload />);
  expect(screen.getByText(/Name each photo with the student's number/)).toBeInTheDocument();
  await pick([
    file("STU1.jpg"),
    file("STU2.jpg"),
    file("nobody.jpg"),
    file("stu1.png", "image/png"),
    file("IMG_0001.HEIC", "image/heic"),
    file("STU3.jpg"),
  ]);
  await waitFor(() => expect(screen.getByTitle("STU1.jpg")).toBeInTheDocument());
  // Unusable files never go to the server.
  expect(matches).toHaveBeenCalledWith(["STU1.jpg", "STU2.jpg", "nobody.jpg", "stu1.png", "STU3.jpg"]);

  expect(within(row("STU1.jpg")).getByText("New photo")).toBeInTheDocument();
  expect(within(row("STU2.jpg")).getByText("Replaces the current photo")).toBeInTheDocument();
  expect(within(row("nobody.jpg")).getByText("No student with this number")).toBeInTheDocument();
  expect(within(row("stu1.png")).getByText("Same student as another file")).toBeInTheDocument();
  expect(within(row("IMG_0001.HEIC")).getByText(/Can't use this file: This is an HEIC photo/)).toBeInTheDocument();
  // A leaver's status shows as a label, not a code.
  expect(within(row("STU3.jpg")).getByText(/Graduated/)).toBeInTheDocument();

  expect(screen.getByRole("tab", { name: "Matched (3)" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Not matched (1)" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Problems (2)" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "Problems (2)" }));
  expect(screen.queryByTitle("STU1.jpg")).not.toBeInTheDocument();
  expect(screen.getByTitle("stu1.png")).toBeInTheDocument();

  // Removing the first file for s1 lets the second one through.
  fireEvent.click(screen.getByRole("tab", { name: "All (6)" }));
  fireEvent.click(screen.getByRole("button", { name: "Remove STU1.jpg" }));
  expect(within(row("stu1.png")).getByText("New photo")).toBeInTheDocument();
});

it("explains a disabled Upload button", async () => {
  render(<BulkPhotoUpload />);
  await pick([file("nobody.jpg")]);
  await waitFor(() => expect(screen.getByTitle("nobody.jpg")).toBeInTheDocument());
  const button = screen.getByRole("button", { name: /Upload 0 photos/ });
  expect(button).toBeDisabled();
  expect(button).toHaveAttribute("title", "No file is matched to a student yet");
});

it("uploads one at a time, shows a failure, and retries only the failures", async () => {
  upload.mockImplementation((id: string) =>
    id === "s2"
      ? Promise.reject(new ApiError("The photo is too large.", 422, null))
      : Promise.resolve({}),
  );
  render(<BulkPhotoUpload />);
  await pick([file("STU1.jpg"), file("STU2.jpg"), file("nobody.jpg")]);
  await waitFor(() => expect(screen.getByTitle("STU2.jpg")).toBeInTheDocument());

  fireEvent.click(screen.getByRole("button", { name: /Upload 2 photos/ }));
  // STU2 already has a photo: asked first.
  expect(screen.getByText("Replace photos?")).toBeInTheDocument();
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Upload and replace" }));
  });
  await waitFor(() => expect(upload).toHaveBeenCalledTimes(2));
  expect(upload.mock.calls.map((c) => [c[0], c[2]])).toEqual([
    ["s1", "STU1.jpg"],
    ["s2", "STU2.jpg"],
  ]);
  await waitFor(() =>
    expect(within(row("STU2.jpg")).getByText(/Failed: The photo is too large\./)).toBeInTheDocument(),
  );
  expect(within(row("STU1.jpg")).getByText("Uploaded")).toBeInTheDocument();
  expect(screen.getByText("2 of 2 sent")).toBeInTheDocument();

  upload.mockClear();
  upload.mockResolvedValue({});
  fireEvent.click(screen.getByRole("button", { name: "Retry failed (1)" }));
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Upload and replace" }));
  });
  await waitFor(() => expect(upload).toHaveBeenCalledTimes(1));
  expect(upload.mock.calls[0][0]).toBe("s2");
  await waitFor(() => expect(within(row("STU2.jpg")).getByText("Uploaded")).toBeInTheDocument());
  expect(screen.queryByRole("button", { name: /Retry failed/ })).not.toBeInTheDocument();
});
