/**
 * The family's own status page on the school's site: what it shows for an
 * application, and what it says when the link leads to none. (The page
 * itself is an async server component; these are the two things it draws.)
 */

import { render, screen } from "@testing-library/react";

import { StatusNotFound, StatusView } from "@/components/admissions/public/StatusView";
import type { PublicStatus } from "@/lib/admissions";

const STATUS: PublicStatus = {
  reference: "APP-2027-0042",
  child_name: "Ama Owusu",
  grade_level: "Grade 2",
  intake: "2027/28 academic year",
  status: "under_review",
  status_label: "Being reviewed",
  message: "The school is looking at the application. You will hear from us by email.",
  note: null,
  submitted_on: "2027-02-15",
  updated_on: null,
};

it("shows where the application stands", () => {
  const { container } = render(<StatusView status={STATUS} />);
  expect(screen.getByRole("heading", { level: 1, name: "Application APP-2027-0042" })).toBeInTheDocument();
  expect(screen.getByText("Ama Owusu")).toBeInTheDocument();
  expect(screen.getByText("Grade 2")).toBeInTheDocument();
  expect(screen.getByText("2027/28 academic year")).toBeInTheDocument();
  expect(screen.getByText("Being reviewed")).toBeInTheDocument();
  expect(screen.getByText("The school is looking at the application. You will hear from us by email.")).toBeInTheDocument();
  expect(container).toHaveTextContent("Sent on 15 February 2027.");
  expect(container).not.toHaveTextContent("Updated on");
  expect(screen.queryByText("Message from the school")).not.toBeInTheDocument();
  expect(screen.getByText(/Keep the link to this page private/)).toBeInTheDocument();
  // The label the school chose for families, never the stored value.
  expect(container).not.toHaveTextContent("under_review");
});

it("shows the school's message and when the application last moved", () => {
  const { container } = render(
    <StatusView
      status={{
        ...STATUS,
        status: "offered",
        status_label: "Place offered",
        note: "Please come to the office by Friday.\nBring the birth certificate.",
        updated_on: "2027-03-02",
        intake: null,
      }}
    />,
  );
  expect(screen.getByText("Place offered")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Message from the school" })).toBeInTheDocument();
  const note = screen.getByText(/Please come to the office by Friday\./);
  expect(note).toHaveTextContent("Bring the birth certificate.");
  expect(note).toHaveClass("ws-apply-pre");
  expect(container).toHaveTextContent("Sent on 15 February 2027. Updated on 2 March 2027.");
  expect(screen.queryByText("Intake")).not.toBeInTheDocument();
});

it("says so when the link leads to no application", () => {
  render(<StatusNotFound />);
  expect(
    screen.getByText("We couldn't find that application. Check the link in the email the school sent you."),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to the home page" })).toHaveAttribute("href", "/");
});

it("asks the family to try again when the records can't be reached", () => {
  render(<StatusNotFound unavailable />);
  expect(screen.getByText("We can't show this application right now. Open the link again in a few minutes.")).toBeInTheDocument();
  expect(screen.queryByText(/We couldn't find that application/)).not.toBeInTheDocument();
});
