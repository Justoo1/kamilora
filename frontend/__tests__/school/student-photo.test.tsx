/**
 * Student photos: the photo box (initials, a fetched photo, an offline
 * thumbnail) and the photo strip on the student's record (upload, refusals
 * before upload, remove after confirming, the ID card).
 */

import { StrictMode } from "react";

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { StudentPhoto, initialsOf } from "@/components/school/StudentPhoto";
import { StudentPhotoPanel } from "@/components/school/StudentPhotoPanel";
import * as files from "@/components/exams/files";
import * as api from "@/lib/school";
import type { Student } from "@/lib/school";

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchStudentPhoto: jest.fn(),
  uploadStudentPhoto: jest.fn(),
  removeStudentPhoto: jest.fn(),
  fetchStudentIdCard: jest.fn(),
}));
jest.mock("@/components/exams/files", () => ({
  ...jest.requireActual("@/components/exams/files"),
  openPdf: jest.fn(),
}));
jest.mock("@/components/shared/PermissionGate", () => ({
  PermissionGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/school/students/s1",
  useSearchParams: () => new URLSearchParams(),
}));

const createUrl = jest.fn(() => "blob:photo-1");
beforeAll(() => {
  Object.defineProperty(URL, "createObjectURL", { value: createUrl, writable: true });
  Object.defineProperty(URL, "revokeObjectURL", { value: jest.fn(), writable: true });
});
beforeEach(() => jest.clearAllMocks());

const student = (over: Partial<Student> = {}): Student => ({
  id: "s1",
  student_number: "STU00042",
  full_name: "Kofi Mensah",
  first_name: "Kofi",
  middle_name: null,
  last_name: "Mensah",
  gender: "male",
  date_of_birth: null,
  admission_date: null,
  status: "active",
  current_class: null,
  primary_guardian: null,
  photo_version: null,
  left_on: null,
  email: null,
  phone: null,
  address: null,
  city: null,
  previous_school: null,
  medical_notes: null,
  notes: null,
  guardians: [],
  enrollments: [],
  ...over,
});

describe("StudentPhoto", () => {
  it("shows initials and fetches nothing without a photo", () => {
    render(<StudentPhoto studentId="s1" name="Kofi Mensah" version={null} />);
    expect(screen.getByLabelText("No photo of Kofi Mensah")).toHaveTextContent("KM");
    expect(api.fetchStudentPhoto).not.toHaveBeenCalled();
  });

  it("keeps a cached photo when drawn again, as after a register is saved", async () => {
    // React's development checks run a new component's effects twice; the
    // photo's URL must survive that, and go only once nothing shows it.
    let made = 0;
    createUrl.mockImplementation(() => `blob:url-${++made}`);
    (api.fetchStudentPhoto as jest.Mock).mockResolvedValue(new Blob(["x"], { type: "image/jpeg" }));
    const { rerender } = render(
      <StrictMode>
        <StudentPhoto key="a" studentId="s1" name="Kofi Mensah" version="123" />
      </StrictMode>,
    );
    const first = (await screen.findByRole("img", { name: "Photo of Kofi Mensah" })).getAttribute("src");
    // Drawn again with the photo already cached.
    rerender(
      <StrictMode>
        <StudentPhoto key="b" studentId="s1" name="Kofi Mensah" version="123" />
      </StrictMode>,
    );
    await new Promise((r) => setTimeout(r, 1200));
    const shown = screen.getByRole("img", { name: "Photo of Kofi Mensah" }).getAttribute("src");
    expect(shown).not.toBe(first);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith(first);
    expect(URL.revokeObjectURL).not.toHaveBeenCalledWith(shown);
    expect(api.fetchStudentPhoto).toHaveBeenCalledTimes(1);
    createUrl.mockImplementation(() => "blob:photo-1");
  });

  it("fetches the thumbnail by version and shows it", async () => {
    (api.fetchStudentPhoto as jest.Mock).mockResolvedValue(new Blob(["x"], { type: "image/jpeg" }));
    render(<StudentPhoto studentId="s1" name="Kofi Mensah" version="123" />);
    const img = await screen.findByRole("img", { name: "Photo of Kofi Mensah" });
    expect(img).toHaveAttribute("src", "blob:photo-1");
    expect(api.fetchStudentPhoto).toHaveBeenCalledWith("s1", "thumb", "123");
  });

  it("asks for the full photo in the large box", async () => {
    (api.fetchStudentPhoto as jest.Mock).mockResolvedValue(new Blob(["x"]));
    render(<StudentPhoto studentId="s1" name="Kofi Mensah" version="9" size="lg" />);
    await screen.findByRole("img");
    expect(api.fetchStudentPhoto).toHaveBeenCalledWith("s1", "full", "9");
  });

  it("uses an offline thumbnail without asking the server", () => {
    render(<StudentPhoto studentId="s1" name="Kofi Mensah" dataUri="data:image/jpeg;base64,AA" />);
    expect(screen.getByRole("img")).toHaveAttribute("src", "data:image/jpeg;base64,AA");
    expect(api.fetchStudentPhoto).not.toHaveBeenCalled();
  });

  it("makes initials from first and last names", () => {
    expect(initialsOf("Ama  Serwaa Owusu")).toBe("AO");
    expect(initialsOf("Kwame")).toBe("K");
    expect(initialsOf("  ")).toBe("?");
  });
});

describe("StudentPhotoPanel", () => {
  const pick = (name: string, type: string, size = 1000) => {
    const file = new File([new Uint8Array(size)], name, { type });
    fireEvent.change(screen.getByTestId("photo-file"), { target: { files: [file] } });
    return file;
  };

  it("uploads a picked photo", async () => {
    (api.uploadStudentPhoto as jest.Mock).mockResolvedValue(student({ photo_version: "1" }));
    render(<StudentPhotoPanel student={student()} />);
    expect(screen.getByRole("button", { name: "Upload photo" })).toBeInTheDocument();
    const file = pick("kofi.jpg", "image/jpeg");
    await waitFor(() =>
      expect(api.uploadStudentPhoto).toHaveBeenCalledWith("s1", file, "kofi.jpg"),
    );
  });

  it("refuses an HEIC or oversized file before uploading", () => {
    render(<StudentPhotoPanel student={student()} />);
    pick("IMG_0001.HEIC", "image/heic");
    expect(screen.getByText(/HEIC photo/)).toBeInTheDocument();
    pick("huge.jpg", "image/jpeg", 11 * 1024 * 1024);
    expect(screen.getByText(/the most is 10 MB/)).toBeInTheDocument();
    pick("notes.txt", "text/plain");
    expect(screen.getByText("Use a JPEG, PNG or WebP image.")).toBeInTheDocument();
    expect(api.uploadStudentPhoto).not.toHaveBeenCalled();
  });

  it("shows the server's refusal", async () => {
    const { ApiError } = jest.requireActual("@/lib/api-client");
    (api.uploadStudentPhoto as jest.Mock).mockRejectedValue(
      new ApiError("This file isn't a photo we can read.", 422, null, {
        fields: { file: "This file isn't a photo we can read." },
      }),
    );
    render(<StudentPhotoPanel student={student()} />);
    pick("odd.jpg", "image/jpeg");
    expect(await screen.findByText(/isn't a photo we can read/)).toBeInTheDocument();
  });

  it("removes the photo after confirming", async () => {
    (api.removeStudentPhoto as jest.Mock).mockResolvedValue(student());
    (api.fetchStudentPhoto as jest.Mock).mockResolvedValue(new Blob(["x"]));
    render(<StudentPhotoPanel student={student({ photo_version: "5" })} />);
    expect(screen.getByRole("button", { name: "Replace photo" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(screen.getByText("Remove the photo?")).toBeInTheDocument();
    expect(api.removeStudentPhoto).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Remove photo" }));
    await waitFor(() => expect(api.removeStudentPhoto).toHaveBeenCalledWith("s1"));
  });

  it("opens the ID card", async () => {
    (files.openPdf as jest.Mock).mockImplementation(async (fetcher: () => Promise<Blob>) => {
      await fetcher();
    });
    (api.fetchStudentIdCard as jest.Mock).mockResolvedValue(new Blob(["%PDF"]));
    render(<StudentPhotoPanel student={student()} />);
    fireEvent.click(screen.getByRole("button", { name: "ID card" }));
    await waitFor(() => expect(api.fetchStudentIdCard).toHaveBeenCalledWith("s1"));
  });
});
