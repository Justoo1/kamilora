/**
 * The activity log has to say what actually went wrong.
 *
 * Every failure path in the thread UI used to collapse into "Couldn't load the
 * activity log." — or, for follow and delete, into nothing at all. An invited
 * SOP reviewer's 403 was therefore indistinguishable from a network blip, which
 * is why it read as "the feature is broken" and took a round trip to diagnose.
 */

import { ApiError } from "@/lib/api-client";
import { chatterErrorMessage } from "@/lib/chatter";

describe("chatterErrorMessage", () => {
  it("names a permission problem as a permission problem", () => {
    const msg = chatterErrorMessage(new ApiError("Forbidden", 403));
    expect(msg).toMatch(/permission/i);
    expect(msg).toMatch(/administrator/i);
  });

  it("distinguishes a record you cannot see from a permission problem", () => {
    // Chatter answers 404 for a record the caller may not see, matching how the
    // owning module hides rows. That is a different sentence from 403.
    const notFound = chatterErrorMessage(new ApiError("Record not found", 404));
    const forbidden = chatterErrorMessage(new ApiError("Forbidden", 403));
    expect(notFound).toMatch(/isn't available to you|has been removed/i);
    expect(notFound).not.toEqual(forbidden);
  });

  it("tells the user to sign in again on 401", () => {
    expect(chatterErrorMessage(new ApiError("Unauthorized", 401))).toMatch(
      /session|sign in/i,
    );
  });

  it("reports a server fault with its status, not as a permission issue", () => {
    const msg = chatterErrorMessage(new ApiError("Boom", 503));
    expect(msg).toContain("503");
    expect(msg).not.toMatch(/permission/i);
  });

  it("completes the sentence with the action that failed", () => {
    // The same mapping serves load, post, delete and follow.
    expect(chatterErrorMessage(new ApiError("Forbidden", 403), "post that message"))
      .toMatch(/post that message/);
    expect(chatterErrorMessage(new ApiError("Record not found", 404), "follow this record"))
      .toMatch(/follow this record/);
  });

  it("falls back to the server's own message for other API errors", () => {
    expect(chatterErrorMessage(new ApiError("Body must not be empty", 422))).toBe(
      "Body must not be empty",
    );
  });

  it("handles a non-API failure without claiming to know why", () => {
    const msg = chatterErrorMessage(new TypeError("network down"));
    expect(msg).toMatch(/connection/i);
    expect(msg).not.toMatch(/permission/i);
  });

  it("never returns the old catch-all on a known status", () => {
    for (const status of [401, 403, 404, 500, 503]) {
      expect(chatterErrorMessage(new ApiError("x", status))).not.toBe(
        "Couldn't load the activity log.",
      );
    }
  });
});
