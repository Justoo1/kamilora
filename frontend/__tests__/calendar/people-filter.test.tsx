/**
 * The calendar's "People" filter: picked people's ids go to the API as
 * repeated ``user_ids``, and the picker stops adding at the cap.
 */
jest.mock("@/lib/api-client", () => ({
  apiClient: { get: jest.fn(() => Promise.resolve([])) },
}));
jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: jest.fn(() =>
    Promise.resolve([
      { id: "u1", email: "ama@example.com", full_name: "Ama Poster", active: true },
      { id: "u2", email: "kofi@example.com", full_name: "Kofi Reader", active: true },
    ]),
  ),
}));

import { fireEvent, render, screen } from "@/test-utils";

import { AttendeePicker } from "@/app/(dashboard)/calendar/components/AttendeePicker";
import { apiClient } from "@/lib/api-client";
import { listEvents } from "@/lib/calendar";

const mockGet = apiClient.get as jest.Mock;

describe("listEvents people", () => {
  beforeEach(() => mockGet.mockClear());

  it("sends each picked person as user_ids", async () => {
    await listEvents({ start: "s", end: "e", scope: "mine", userIds: ["a", "b"] });
    const url = new URL(mockGet.mock.calls[0][0], "http://x");
    expect(url.searchParams.getAll("user_ids")).toEqual(["a", "b"]);
  });

  it("sends none when nobody is picked", async () => {
    await listEvents({ start: "s", end: "e", scope: "all" });
    const url = new URL(mockGet.mock.calls[0][0], "http://x");
    expect(url.searchParams.getAll("user_ids")).toEqual([]);
    expect(url.searchParams.get("include_all")).toBe("true");
  });
});

describe("AttendeePicker as the people filter", () => {
  it("uses its own label and stops at the cap", async () => {
    const onChange = jest.fn();
    render(
      <AttendeePicker
        selectedUserIds={["u1"]}
        onChange={onChange}
        placeholder="Show someone's calendar…"
        ariaLabel="Show people's calendars"
        maxSelected={1}
      />,
    );
    const input = screen.getByLabelText("Show people's calendars");
    expect(input).toHaveAttribute("placeholder", "Show someone's calendar…");
    fireEvent.focus(input);
    fireEvent.click(await screen.findByText("Kofi Reader"));
    expect(onChange).not.toHaveBeenCalled(); // already at the cap of 1

    fireEvent.click(screen.getByRole("button", { name: "Remove Ama Poster" }));
    expect(onChange).toHaveBeenCalledWith([]);
  });
});
