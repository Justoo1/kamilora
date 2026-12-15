/**
 * The media library (`/website/media`): filters in the URL go into the
 * request, enums show their labels, refused uploads are listed with their
 * reasons without stopping the rest, a bulk delete says what it could not
 * delete and why, and a picture's description is saved from the side panel.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { MediaLibrary } from "@/components/website/media/MediaLibrary";
import { TOAST_EVENT } from "@/lib/toast";

const mockSearchParams = new URLSearchParams();
let mockPermissions = ["read", "create", "update", "delete"];

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/website/media"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    formatDate: (iso: string) => `date:${iso}`,
    formatDateTime: (iso: string) => `time:${iso}`,
  }),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "editor@test.com",
        full_name: "Site Editor",
        is_admin: false,
        groups: [{ app_name: "website", permissions: mockPermissions }],
      },
      accessToken: "token",
    },
  }),
}));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    put: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
    postForm: jest.fn(),
  },
}));

import { apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const post = apiClient.post as jest.Mock;
const patch = apiClient.patch as jest.Mock;
const postForm = apiClient.postForm as jest.Mock;

const site = { id: "site-1", name: "Hill School", is_published: false, publish_problems: [], maintenance_mode: false, primary_url: null };

const hero = {
  id: "m1",
  kind: "image",
  url: "/uploads/website/hero.jpg",
  sizes: { "400": "/uploads/website/hero-400.jpg" },
  file_name: "hero.jpg",
  mime_type: "image/jpeg",
  size_bytes: 2 * 1024 * 1024,
  width: 1600,
  height: 900,
  alt_text: null,
  uploaded_by: { id: "user-1", name: "Site Editor" },
  created_at: "2026-03-01T09:00:00Z",
  used_in: ["Page: Home"],
};
const prospectus = {
  ...hero,
  id: "m2",
  kind: "document",
  url: "/uploads/website/prospectus.pdf",
  sizes: {},
  file_name: "prospectus.pdf",
  mime_type: "application/pdf",
  width: null,
  height: null,
  used_in: [],
};

const listCalls = () =>
  get.mock.calls.map(([path]) => path as string).filter((p) => /^\/website\/media(\?|$)/.test(p));

function file(name: string, type: string, size?: number): File {
  const f = new File(["x"], name, { type });
  if (size !== undefined) Object.defineProperty(f, "size", { value: size });
  return f;
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  mockPermissions = ["read", "create", "update", "delete"];
  for (const key of [...mockSearchParams.keys()]) mockSearchParams.delete(key);
  get.mockImplementation((path: string) => {
    if (path === "/website/site") return Promise.resolve({ exists: true, site, suggested_name: "Hill School", base_domain: null });
    if (path === "/website/media/m1") return Promise.resolve(hero);
    if (path === "/website/media/m2") return Promise.resolve(prospectus);
    if (/^\/website\/media(\?|$)/.test(path)) {
      return Promise.resolve({ items: [hero, prospectus], total: 2, page: 1, size: 24, pages: 1 });
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
});

it("sends the filters from the URL with the request", async () => {
  mockSearchParams.set("q", "hero");
  mockSearchParams.set("kind", "image");
  mockSearchParams.set("view", "table");
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");

  const url = new URL(listCalls()[0], "http://x");
  expect(url.pathname).toBe("/website/media");
  expect(Object.fromEntries(url.searchParams)).toEqual({ q: "hero", kind: "image", page: "1", size: "24" });
});

it("shows labels, sizes, the company's date format and where a file is used", async () => {
  mockSearchParams.set("view", "table");
  render(<MediaLibrary />);
  const row = (await screen.findByText("hero.jpg")).closest("tr")!;
  expect(within(row).getByText("Image")).toBeInTheDocument();
  expect(within(row).getByText("2.0 MB")).toBeInTheDocument();
  expect(within(row).getByText("1600 × 900")).toBeInTheDocument();
  expect(within(row).getByText("time:2026-03-01T09:00:00Z")).toBeInTheDocument();
  expect(within(row).getByText("Page: Home")).toBeInTheDocument();
  expect(within(screen.getByText("prospectus.pdf").closest("tr")!).getByText("Document")).toBeInTheDocument();
});

it("flags pictures with no description, in the grid and the table", async () => {
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");
  // Only the picture: a document needs no description.
  expect(screen.getAllByText("No description")).toHaveLength(1);

  fireEvent.click(screen.getByRole("button", { name: "Table view" }));
  expect(window.location.search).toContain("view=table");
  expect(screen.getAllByText("No description")).toHaveLength(1);
});

it("sorts on the server: ascending, then descending, in both views", async () => {
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");
  expect(listCalls()[0]).not.toContain("sort=");

  fireEvent.click(screen.getByRole("button", { name: /^File name/ }));
  await waitFor(() => expect(listCalls().at(-1)).toContain("sort=file_name"));
  fireEvent.click(screen.getByRole("button", { name: /^File name/ }));
  await waitFor(() => expect(listCalls().at(-1)).toContain("sort=-file_name"));
  expect(window.location.search).toContain("sort=file_name");

  fireEvent.click(screen.getByRole("button", { name: "Table view" }));
  fireEvent.click(screen.getByRole("button", { name: /^Size/ }));
  await waitFor(() => expect(listCalls().at(-1)).toContain("sort=size_bytes"));
  fireEvent.click(screen.getByRole("button", { name: /^Uploaded ,/ }));
  await waitFor(() => expect(listCalls().at(-1)).toContain("sort=created_at"));
});

it("puts the search and the kind into the request and the URL", async () => {
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");
  fireEvent.change(screen.getByLabelText("Search the media library"), { target: { value: "sports" } });
  await waitFor(() => expect(listCalls().at(-1)).toContain("q=sports"));
  fireEvent.change(screen.getByLabelText("Kind of file"), { target: { value: "document" } });
  await waitFor(() => expect(listCalls().at(-1)).toContain("kind=document"));
  expect(window.location.search).toContain("kind=document");
});

it("lists only pictures with no description when asked, and sorts by who uploaded", async () => {
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");
  fireEvent.click(screen.getByLabelText("Pictures with no description"));
  await waitFor(() => expect(listCalls().at(-1)).toContain("missing_alt=true"));
  expect(window.location.search).toContain("undescribed=1");
  fireEvent.click(screen.getByLabelText("Pictures with no description"));
  await waitFor(() => expect(listCalls().at(-1)).not.toContain("missing_alt"));

  fireEvent.click(screen.getByRole("button", { name: "Table view" }));
  fireEvent.click(await screen.findByRole("button", { name: /Uploaded by/ }));
  await waitFor(() => expect(listCalls().at(-1)).toContain("sort=uploaded_by"));
});

it("lists every refused file with its reason and still uploads the rest", async () => {
  postForm.mockResolvedValue(hero);
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");

  fireEvent.change(screen.getByLabelText("Choose files to upload"), {
    target: {
      files: [
        file("notes.txt", "text/plain"),
        file("huge.png", "image/png", 11 * 1024 * 1024),
        file("big.pdf", "application/pdf", 21 * 1024 * 1024),
        file("ok.png", "image/png"),
      ],
    },
  });

  expect(await screen.findByText("notes.txt: only JPEG, PNG and PDF files can be uploaded.")).toBeInTheDocument();
  expect(screen.getByText("huge.png: pictures must be 10 MB or smaller.")).toBeInTheDocument();
  expect(screen.getByText("big.pdf: documents must be 20 MB or smaller.")).toBeInTheDocument();
  expect(screen.getByText(/1 file uploaded\. 3 could not be uploaded/)).toBeInTheDocument();
  expect(postForm).toHaveBeenCalledTimes(1);
  expect((postForm.mock.calls[0][1] as FormData).get("file")).toHaveProperty("name", "ok.png");
});

it("carries on after one upload fails, and says which and why", async () => {
  const { ApiError } = jest.requireActual("@/lib/api-client");
  postForm
    .mockRejectedValueOnce(
      new ApiError("Invalid", 422, null, { fields: { file: "This file is not a picture we can open." } }),
    )
    .mockResolvedValueOnce(hero);
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");

  fireEvent.change(screen.getByLabelText("Choose files to upload"), {
    target: { files: [file("broken.png", "image/png"), file("fine.png", "image/png")] },
  });

  expect(await screen.findByText("broken.png: This file is not a picture we can open.")).toBeInTheDocument();
  expect(postForm).toHaveBeenCalledTimes(2);
});

it("shows how far an upload has got", async () => {
  let finish: (value: unknown) => void = () => {};
  postForm.mockReturnValueOnce(new Promise((resolve) => (finish = resolve))).mockResolvedValue(hero);
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");

  fireEvent.change(screen.getByLabelText("Choose files to upload"), {
    target: { files: [file("a.png", "image/png"), file("b.png", "image/png")] },
  });
  expect((await screen.findAllByText(/Uploading 1 of 2/)).length).toBeGreaterThan(0);
  finish(hero);
  await waitFor(() => expect(postForm).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(screen.queryByText(/Uploading \d of 2/)).not.toBeInTheDocument());
});

it("uploads files dropped on the page", async () => {
  postForm.mockResolvedValue(hero);
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");
  fireEvent.drop(screen.getByTestId("media-drop-zone"), {
    dataTransfer: { files: [file("dropped.pdf", "application/pdf")], types: ["Files"] },
  });
  await waitFor(() => expect(postForm).toHaveBeenCalledTimes(1));
  expect(postForm.mock.calls[0][0]).toBe("/website/media");
});

it("lists the files a bulk delete refused, with where they are used", async () => {
  post.mockResolvedValue({
    deleted: 1,
    failed: [
      { id: "m1", label: "hero.jpg", reason: "This file is used on the site (Page: Home). Take it off there first." },
    ],
  });
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");
  fireEvent.click(screen.getByLabelText("Select hero.jpg"));
  fireEvent.click(screen.getByLabelText("Select prospectus.pdf"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));

  await waitFor(() => expect(post).toHaveBeenCalledWith("/website/media/bulk-delete", { ids: ["m1", "m2"] }));
  expect(await screen.findByText(/1 file deleted\. 1 could not be deleted/)).toBeInTheDocument();
  expect(screen.getByText(/used on the site \(Page: Home\)/)).toBeInTheDocument();
});

it("saves a picture's description from the side panel, with a toast", async () => {
  const toasts: string[] = [];
  const onToast = (e: Event) => toasts.push((e as CustomEvent).detail.message);
  window.addEventListener(TOAST_EVENT, onToast);
  patch.mockResolvedValue({ ...hero, alt_text: "Pupils on the playing field" });

  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");
  fireEvent.click(screen.getByRole("button", { name: "Open hero.jpg" }));

  const save = await screen.findByRole("button", { name: "Save" });
  expect(save).toBeDisabled();
  const description = screen.getByLabelText("Description for people who can't see the picture");
  expect(description).toHaveAttribute("maxLength", "300");
  expect(screen.getByLabelText(/^File name/)).toHaveAttribute("maxLength", "255");
  fireEvent.change(description, { target: { value: "  Pupils on the playing field  " } });
  fireEvent.click(save);

  await waitFor(() =>
    expect(patch).toHaveBeenCalledWith("/website/media/m1", { alt_text: "Pupils on the playing field" }),
  );
  await waitFor(() => expect(toasts).toContain("Saved"));
  await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeDisabled());
  window.removeEventListener(TOAST_EVENT, onToast);
});

it("refuses a blank file name without calling the API", async () => {
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");
  fireEvent.click(screen.getByRole("button", { name: "Open hero.jpg" }));
  fireEvent.change(await screen.findByLabelText(/^File name/), { target: { value: "   " } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("File name is required.")).toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
});

it("won't delete a file in use, and says why", async () => {
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");
  fireEvent.click(screen.getByRole("button", { name: "Open hero.jpg" }));
  const panel = await screen.findByRole("dialog", { name: "hero.jpg" });
  expect(within(panel).getByRole("button", { name: "Delete" })).toBeDisabled();
  expect(within(panel).getByText("This file is used on the site. Take it off there first.")).toBeInTheDocument();
  expect(within(panel).getByText("time:2026-03-01T09:00:00Z")).toBeInTheDocument();
  expect(within(panel).getByText("1600 × 900 pixels")).toBeInTheDocument();
});

it("hides upload, selection and delete from someone who may only read", async () => {
  mockPermissions = ["read"];
  render(<MediaLibrary />);
  await screen.findByText("hero.jpg");
  expect(screen.queryByRole("button", { name: "Upload" })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Select hero.jpg")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Open hero.jpg" }));
  expect(await screen.findByText("You can view this file but not change it.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
});
