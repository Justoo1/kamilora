/**
 * A Chatter entry written by a change made through the AI Assistant says so
 * ("via AI Assistant"), on both a comment and a field-tracking entry, while
 * keeping the approving user as its author. Ordinary entries carry no badge.
 */

import { render, screen } from "@/test-utils";
import { MessageItem } from "@/components/shared/Chatter/MessageItem";
import type { ChatterMessage } from "@/lib/chatter";

function message(overrides: Partial<ChatterMessage> = {}): ChatterMessage {
  return {
    id: "m-1",
    res_model: "facility.reservation",
    res_id: "r-1",
    author: { id: "u-1", full_name: "Riley Rep", email: "riley@test.com", picture: null },
    message_type: "comment",
    body: "Reservation confirmed.",
    is_internal: false,
    tracking_values: [],
    created_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

it("marks a tracking entry made through the assistant, under the user's name", () => {
  render(
    <MessageItem
      message={message({
        message_type: "tracking",
        body: null,
        via: "ai_assistant",
        tracking_values: [
          {
            field_name: "checkout_date",
            field_label: "Check-out",
            old_value: "2026-11-05",
            new_value: "2026-11-07",
            field_type: "date",
          },
        ],
      })}
    />,
  );
  expect(screen.getByText("Riley Rep")).toBeInTheDocument();
  expect(screen.getByText("via AI Assistant")).toBeInTheDocument();
});

it("marks a comment made through the assistant", () => {
  render(<MessageItem message={message({ via: "ai_assistant" })} />);
  expect(screen.getByText("via AI Assistant")).toBeInTheDocument();
});

it("shows no badge on an ordinary entry", () => {
  render(<MessageItem message={message()} />);
  expect(screen.queryByText("via AI Assistant")).not.toBeInTheDocument();
});
