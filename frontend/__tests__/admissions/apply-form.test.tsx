/**
 * The application form on a school's public site: the closed notice, one
 * step at a time with every problem shown at once, what is sent, where the
 * server's messages land, and the confirmation.
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { ApplyForm } from "@/components/admissions/public/ApplyForm";
import type { PublicInfo } from "@/lib/admissions";

jest.mock("@/lib/admissions", () => ({
  ...jest.requireActual("@/lib/admissions"),
  sendPublicApplication: jest.fn(),
}));

import { sendPublicApplication } from "@/lib/admissions";

const send = sendPublicApplication as jest.Mock;

const TODAY = "2027-02-15";

const INFO: PublicInfo = {
  school: "Hilltop School",
  open: true,
  message: null,
  intake: "2027/28 academic year",
  opens_on: "2027-01-10",
  closes_on: "2027-03-31",
  instructions: "Have the child's birth certificate ready.\nOne form for each child.",
  declaration: "I confirm that the information given is true.",
  grade_levels: [
    { id: "g1", name: "Grade 1" },
    { id: "g2", name: "Grade 2" },
  ],
  documents: [
    { key: "birth_certificate", label: "Birth certificate", required: true },
    { key: "last_report", label: "Last school report", required: false },
  ],
  max_file_mb: 5,
  token: "form-token",
  turnstile_site_key: null,
};

const RESULT = {
  reference: "APP-2027-0042",
  child_name: "Ama Owusu",
  status_path: "/apply/status?ref=APP-2027-0042&token=secret",
  emailed_to: "abena@example.org",
};

const file = (name: string, type: string, size = 2048) => {
  const f = new File(["x"], name, { type });
  Object.defineProperty(f, "size", { value: size });
  return f;
};
const PDF = file("birth.pdf", "application/pdf");

const type = (label: string | RegExp, value: string, root: HTMLElement = document.body) =>
  fireEvent.change(within(root).getByLabelText(label), { target: { value } });
const next = () => fireEvent.click(screen.getByRole("button", { name: "Next" }));
const back = () => fireEvent.click(screen.getByRole("button", { name: "Back" }));
const sendButton = () => screen.getByRole("button", { name: "Send application" });
const stepTitle = () => screen.getByRole("heading", { level: 2 }).textContent;
const first = () => screen.getByRole("group", { name: "First parent or guardian" });
const choose = (label: string | RegExp, chosen: File) =>
  fireEvent.change(screen.getByLabelText(label), { target: { files: [chosen] } });

function fillChild() {
  type(/^First name/, "  Ama ");
  type(/^Last name/, "Owusu");
  type(/^Date of birth/, "2020-05-04");
  type(/^Applying for/, "g2");
}

function fillGuardian() {
  type(/^Name/, "Abena Owusu", first());
  type(/^Email/, "abena@example.org", first());
}

/** From a blank form to the last step, with the required document attached. */
function reachReview() {
  fillChild();
  next();
  fillGuardian();
  next();
  choose(/^Birth certificate/, PDF);
  next();
}

function agree() {
  fireEvent.click(screen.getByLabelText(/^I agree with this declaration/));
  type(/^Your full name/, " Abena Owusu ");
}

beforeEach(() => {
  jest.clearAllMocks();
  send.mockResolvedValue({ ok: true, result: RESULT });
});

describe("when applications are not being taken", () => {
  it("says why and shows no form", () => {
    render(
      <ApplyForm
        info={{ ...INFO, open: false, message: "Applications closed on 31 January 2027.", grade_levels: [], documents: [] }}
        today={TODAY}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Applications closed on 31 January 2027.");
    expect(screen.getByRole("link", { name: "Back to the home page" })).toHaveAttribute("href", "/");
    expect(screen.queryByRole("button", { name: "Next" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/^First name/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Come back on or after/)).not.toBeInTheDocument();
  });

  it("gives the opening date when it is still to come", () => {
    render(
      <ApplyForm
        info={{ ...INFO, open: false, message: "Applications open on 1 March 2027.", opens_on: "2027-03-01" }}
        today={TODAY}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Come back on or after 1 March 2027 to apply.");
  });

  it("has words of its own when the school gave no reason", () => {
    render(<ApplyForm info={{ ...INFO, open: false, message: null, opens_on: null }} today={TODAY} />);
    expect(screen.getByRole("status")).toHaveTextContent("The school is not taking applications at the moment.");
  });
});

describe("the form", () => {
  it("shows the instructions, the closing date and where the family is in the steps", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    expect(screen.getByText(/Have the child's birth certificate ready\./)).toBeInTheDocument();
    expect(screen.getByText(/Apply by/)).toHaveTextContent("Apply by 31 March 2027.");
    expect(stepTitle()).toBe("Step 1 of 4: The child");
    const steps = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(steps.map((li) => li.textContent)).toEqual(["The child", "Parents or guardians", "Documents", "Check and send"]);
    expect(steps[0]).toHaveAttribute("aria-current", "step");
    expect(steps[1]).not.toHaveAttribute("aria-current");
    expect(screen.queryByRole("button", { name: "Back" })).not.toBeInTheDocument();
  });

  it("limits each field to what the school's records hold", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    expect(screen.getByLabelText(/^First name/)).toHaveAttribute("maxLength", "100");
    expect(screen.getByLabelText("Previous school")).toHaveAttribute("maxLength", "200");
    const born = screen.getByLabelText(/^Date of birth/);
    expect(born).toHaveAttribute("max", TODAY);
    expect(born).toHaveAttribute("min", "1997-01-01");
    expect(screen.getByLabelText(/^Applying for/)).toHaveValue("");
  });

  it("chooses the grade level when only one is offered", () => {
    render(<ApplyForm info={{ ...INFO, grade_levels: [INFO.grade_levels[0]] }} today={TODAY} />);
    expect(screen.getByLabelText(/^Applying for/)).toHaveValue("g1");
  });

  it("reports every missing field of a step at once and moves to the first", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    next();
    expect(stepTitle()).toBe("Step 1 of 4: The child");
    expect(screen.getByText("First name is required.")).toBeInTheDocument();
    expect(screen.getByText("Last name is required.")).toBeInTheDocument();
    expect(screen.getByText("Date of birth is required.")).toBeInTheDocument();
    expect(screen.getByText("Choose what the child is applying for.")).toBeInTheDocument();

    const firstName = screen.getByLabelText(/^First name/);
    expect(firstName).toHaveFocus();
    expect(firstName).toHaveAttribute("aria-invalid", "true");
    expect(firstName).toHaveAccessibleDescription("First name is required.");

    // Typing in a field clears its own message and no other.
    type(/^First name/, "Ama");
    expect(screen.queryByText("First name is required.")).not.toBeInTheDocument();
    expect(screen.getByText("Last name is required.")).toBeInTheDocument();
  });

  it("treats spaces alone as nothing typed", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    fillChild();
    type(/^Last name/, "   ");
    next();
    expect(screen.getByText("Last name is required.")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Last name/)).toHaveFocus();
  });

  it("refuses a date of birth in the future", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    fillChild();
    type(/^Date of birth/, "2027-02-16");
    next();
    expect(screen.getByText("Date of birth can't be in the future.")).toBeInTheDocument();
    expect(stepTitle()).toBe("Step 1 of 4: The child");
  });

  it("keeps what was typed when going back", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    fillChild();
    type("Previous school", "Little Stars");
    next();
    expect(stepTitle()).toBe("Step 2 of 4: Parents or guardians");
    expect(screen.getByRole("heading", { level: 2 })).toHaveFocus();
    type(/^Name/, "Abena Owusu", first());
    type("Phone", "024 123 4567", first());

    back();
    expect(stepTitle()).toBe("Step 1 of 4: The child");
    expect(screen.getByLabelText(/^First name/)).toHaveValue("  Ama ");
    expect(screen.getByLabelText(/^Date of birth/)).toHaveValue("2020-05-04");
    expect(screen.getByLabelText(/^Applying for/)).toHaveValue("g2");
    expect(screen.getByLabelText("Previous school")).toHaveValue("Little Stars");

    next();
    expect(within(first()).getByLabelText(/^Name/)).toHaveValue("Abena Owusu");
    expect(within(first()).getByLabelText("Phone")).toHaveValue("024 123 4567");
  });

  it("needs the first guardian's name and email, and checks what is typed", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    fillChild();
    next();
    next();
    expect(screen.getByText("Name is required.")).toBeInTheDocument();
    expect(screen.getByText("Email is required.")).toBeInTheDocument();
    expect(within(first()).getByLabelText(/^Name/)).toHaveFocus();
    expect(screen.getByText("We send your reference and any decision to this address.")).toBeInTheDocument();

    type(/^Name/, "Abena Owusu", first());
    type(/^Email/, "abena@", first());
    type("Phone", "call me", first());
    next();
    expect(screen.getByText("Enter an email address, such as name@example.org.")).toBeInTheDocument();
    expect(screen.getByText("Enter a phone number, such as 024 123 4567.")).toBeInTheDocument();
    expect(stepTitle()).toBe("Step 2 of 4: Parents or guardians");
  });

  it("takes an optional second guardian, who can't be the first again", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    fillChild();
    next();
    fillGuardian();
    fireEvent.click(screen.getByRole("button", { name: "Add a second parent or guardian" }));
    const second = () => screen.getByRole("group", { name: "Second parent or guardian" });
    expect(within(second()).getByLabelText(/^Name/)).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Add a second parent or guardian" })).not.toBeInTheDocument();

    next();
    expect(within(second()).getByText("Name is required.")).toBeInTheDocument();
    type(/^Name/, " abena  OWUSU", second());
    next();
    expect(within(second()).getByText("The second guardian is the same person as the first.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Remove the second parent or guardian" }));
    expect(screen.queryByRole("group", { name: "Second parent or guardian" })).not.toBeInTheDocument();
    next();
    expect(stepTitle()).toBe("Step 3 of 4: Documents");
  });

  it("refuses a required document that is missing", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    fillChild();
    next();
    fillGuardian();
    next();
    expect(stepTitle()).toBe("Step 3 of 4: Documents");
    expect(screen.getAllByText("A JPEG or PNG picture, or a PDF, up to 5 MB")).toHaveLength(2);
    expect(screen.getByLabelText(/^Birth certificate/)).toHaveAttribute("accept", "image/jpeg,image/png,application/pdf");

    next();
    expect(screen.getByText("Birth certificate is required.")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Birth certificate/)).toHaveFocus();
    expect(stepTitle()).toBe("Step 3 of 4: Documents");

    choose(/^Birth certificate/, PDF);
    expect(screen.queryByText("Birth certificate is required.")).not.toBeInTheDocument();
    next();
    expect(stepTitle()).toBe("Step 4 of 4: Check and send");
  });

  it("refuses the wrong kind of file, and one too large, as soon as it is chosen", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    fillChild();
    next();
    fillGuardian();
    next();

    choose(/^Birth certificate/, file("birth.docx", "application/msword"));
    expect(screen.getByText("Choose a JPEG or PNG picture, or a PDF.")).toBeInTheDocument();
    expect(screen.queryByText("birth.docx")).not.toBeInTheDocument();

    choose("Last school report", file("report.pdf", "application/pdf", 5 * 1024 * 1024 + 1));
    expect(screen.getByText("report.pdf is larger than 5 MB.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove report.pdf" })).not.toBeInTheDocument();

    // A good file shows its name, and can be taken off again.
    choose(/^Birth certificate/, file("birth.png", "image/png"));
    expect(screen.queryByText("Choose a JPEG or PNG picture, or a PDF.")).not.toBeInTheDocument();
    expect(screen.getByText("birth.png")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove birth.png" }));
    expect(screen.queryByText("birth.png")).not.toBeInTheDocument();
    expect(screen.getByLabelText(/^Birth certificate/)).toBeInTheDocument();
  });

  it("skips the documents step when the school asks for none", () => {
    render(<ApplyForm info={{ ...INFO, documents: [] }} today={TODAY} />);
    expect(stepTitle()).toBe("Step 1 of 3: The child");
    fillChild();
    next();
    expect(stepTitle()).toBe("Step 2 of 3: Parents or guardians");
    fillGuardian();
    next();
    expect(stepTitle()).toBe("Step 3 of 3: Check and send");
    expect(screen.queryByRole("region", { name: "Documents" })).not.toBeInTheDocument();
  });

  it("sums up what was entered, with a way back to each step", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    reachReview();
    const child = screen.getByRole("region", { name: "The child" });
    expect(child).toHaveTextContent("Ama Owusu");
    expect(child).toHaveTextContent("4 May 2020");
    expect(child).toHaveTextContent("Grade 2");
    // Nothing is listed for an answer left empty.
    expect(child).not.toHaveTextContent("Previous school");
    const guardians = screen.getByRole("region", { name: "Parents or guardians" });
    expect(guardians).toHaveTextContent("Abena Owusu");
    expect(guardians).toHaveTextContent("Mother");
    expect(guardians).toHaveTextContent("abena@example.org");
    const documents = screen.getByRole("region", { name: "Documents" });
    expect(documents).toHaveTextContent("birth.pdf");
    expect(documents).toHaveTextContent("Not attached");
    expect(screen.getByText("I confirm that the information given is true.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Edit the parents or guardians" }));
    expect(stepTitle()).toBe("Step 2 of 4: Parents or guardians");
    expect(within(first()).getByLabelText(/^Email/)).toHaveValue("abena@example.org");
  });

  it("tells the family about the application fee before they send", () => {
    render(<ApplyForm info={{ ...INFO, application_fee: 1500, currency: "GHS", fee_payable_online: true }} today={TODAY} />);
    reachReview();
    expect(screen.getByRole("region", { name: "Application fee" })).toHaveTextContent(
      "This school asks for an application fee of GHS 1,500.00. Once you have sent the application, you can pay it online",
    );
  });

  it("promises no online payment when the school can't take one", () => {
    render(<ApplyForm info={{ ...INFO, application_fee: 50, currency: "GHS", fee_payable_online: false }} today={TODAY} />);
    reachReview();
    expect(screen.getByRole("region", { name: "Application fee" })).toHaveTextContent(
      "This school asks for an application fee of GHS 50.00. The school will tell you how to pay it.",
    );
  });

  it("says nothing of a fee when the school asks for none", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    reachReview();
    expect(screen.queryByRole("region", { name: "Application fee" })).not.toBeInTheDocument();
  });

  it("needs the declaration ticked and a name under it", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    reachReview();
    fireEvent.click(sendButton());
    expect(screen.getByText("Tick the declaration to send the application.")).toBeInTheDocument();
    expect(screen.getByText("Your full name is required.")).toBeInTheDocument();
    expect(screen.getByLabelText(/^I agree with this declaration/)).toHaveFocus();
    expect(send).not.toHaveBeenCalled();

    fireEvent.click(screen.getByLabelText(/^I agree with this declaration/));
    expect(screen.queryByText("Tick the declaration to send the application.")).not.toBeInTheDocument();
  });

  it("sends the application trimmed, with the files by document", async () => {
    let finish: (value: unknown) => void = () => undefined;
    send.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    render(<ApplyForm info={INFO} today={TODAY} />);
    reachReview();
    agree();
    fireEvent.click(sendButton());

    const sending = await screen.findByRole("button", { name: "Sending…" });
    expect(sending).toBeDisabled();
    fireEvent.click(sending);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledWith(
      {
        grade_level_id: "g2",
        first_name: "Ama",
        middle_name: null,
        last_name: "Owusu",
        gender: null,
        date_of_birth: "2020-05-04",
        previous_school: null,
        address: null,
        city: null,
        medical_notes: null,
        guardians: [
          { name: "Abena Owusu", relationship: "mother", phone: null, email: "abena@example.org", address: null, occupation: null },
        ],
        declaration_accepted: true,
        declared_by: "Abena Owusu",
        token: "form-token",
        website: null,
        turnstile_token: null,
      },
      { birth_certificate: PDF },
    );

    finish({ ok: true, result: RESULT });
    const done = await screen.findByRole("status");
    expect(done).toHaveTextContent("Thank you. We have received the application for Ama Owusu.");
    expect(done).toHaveTextContent("Keep this reference");
    expect(done).toHaveTextContent("APP-2027-0042");
    expect(done).toHaveTextContent("We have emailed it to abena@example.org.");
    expect(within(done).getByRole("link", { name: "See where the application stands" })).toHaveAttribute(
      "href",
      "/apply/status?ref=APP-2027-0042&token=secret",
    );
    expect(done).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Send application" })).not.toBeInTheDocument();
  });

  it("tells the family to write the reference down when it could not be emailed", async () => {
    send.mockResolvedValue({ ok: true, result: { ...RESULT, emailed_to: null } });
    render(<ApplyForm info={INFO} today={TODAY} />);
    reachReview();
    agree();
    fireEvent.click(sendButton());
    expect(await screen.findByRole("status")).toHaveTextContent("Write this reference down: we could not email it.");
  });

  it("sends what a program typed in the field people never see", async () => {
    const { container } = render(<ApplyForm info={INFO} today={TODAY} />);
    reachReview();
    agree();
    const trap = container.querySelector<HTMLInputElement>('input[name="website"]');
    expect(trap).toHaveAttribute("tabindex", "-1");
    fireEvent.change(trap as HTMLInputElement, { target: { value: "http://spam.example" } });
    fireEvent.click(sendButton());
    await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
    expect(send.mock.calls[0][0].website).toBe("http://spam.example");
  });

  it("puts the server's messages under their fields and goes to the first step that has one", async () => {
    send.mockResolvedValue({
      ok: false,
      failure: {
        status: 422,
        message: "Some answers need another look.",
        fields: {
          "guardians.0.email": "Email is not an email address.",
          "guardians.0.phone": "Phone is not a phone number.",
          doc_birth_certificate: "birth.pdf can't be used: send a JPEG or PNG picture, or a PDF.",
          declaration_accepted: "Tick the declaration to send the application.",
          guardians: "Guardians must have at least 1 item.",
        },
      },
    });
    render(<ApplyForm info={INFO} today={TODAY} />);
    reachReview();
    agree();
    fireEvent.click(sendButton());

    await waitFor(() => expect(stepTitle()).toBe("Step 2 of 4: Parents or guardians"));
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Some answers need another look.");
    // A message no input carries is not lost.
    expect(alert).toHaveTextContent("Guardians must have at least 1 item.");
    expect(within(first()).getByText("Email is not an email address.")).toBeInTheDocument();
    expect(within(first()).getByText("Phone is not a phone number.")).toBeInTheDocument();
    expect(within(first()).getByLabelText("Phone")).toHaveFocus();
    expect(within(first()).getByLabelText(/^Email/)).toHaveAttribute("aria-invalid", "true");

    // The other steps keep theirs until the family gets there.
    type(/^Email/, "abena@example.com", first());
    type("Phone", "", first());
    expect(within(first()).queryByText("Email is not an email address.")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(stepTitle()).toBe("Step 3 of 4: Documents");
  });

  it("goes to the child's step for a grade level the school no longer takes", async () => {
    send.mockResolvedValue({
      ok: false,
      failure: {
        status: 422,
        message: "Invalid.",
        fields: { grade_level_id: "Applications are not being taken for Grade 2." },
      },
    });
    render(<ApplyForm info={INFO} today={TODAY} />);
    reachReview();
    agree();
    fireEvent.click(sendButton());
    await waitFor(() => expect(stepTitle()).toBe("Step 1 of 4: The child"));
    expect(screen.getByText("Applications are not being taken for Grade 2.")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Applying for/)).toHaveFocus();
  });

  it.each([
    [409, "An application for this child was sent a few minutes ago. Check your email for its reference before sending another."],
    [409, "Applications closed on 31 March 2027."],
    [422, "This form has expired. Reload the page and try again."],
    [0, "The application couldn't be sent. Check your connection and try again."],
  ])("shows a refusal as it is (%s: %s) and lets the family try again", async (status, message) => {
    send.mockResolvedValue({ ok: false, failure: { status, message, fields: {} } });
    render(<ApplyForm info={INFO} today={TODAY} />);
    reachReview();
    agree();
    fireEvent.click(sendButton());
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(stepTitle()).toBe("Step 4 of 4: Check and send");
    expect(sendButton()).toBeEnabled();
    expect(screen.getByLabelText(/^Your full name/)).toHaveValue(" Abena Owusu ");
  });

  it("draws the visitor check on the last step and starts it again after a refusal", async () => {
    const renderCheck = jest.fn((_el: HTMLElement, options: Record<string, unknown>) => {
      (options.callback as (token: string) => void)("check-token");
      return "widget-1";
    });
    const reset = jest.fn();
    window.turnstile = { render: renderCheck, reset };
    send.mockResolvedValue({ ok: false, failure: { status: 422, message: "Please complete the visitor check and send the form again.", fields: {} } });

    render(<ApplyForm info={{ ...INFO, turnstile_site_key: "site-key" }} today={TODAY} />);
    expect(renderCheck).not.toHaveBeenCalled();
    reachReview();
    await waitFor(() => expect(renderCheck).toHaveBeenCalledTimes(1));
    expect(renderCheck.mock.calls[0][1]).toMatchObject({ sitekey: "site-key" });
    agree();
    fireEvent.click(sendButton());
    expect(await screen.findByRole("alert")).toHaveTextContent("Please complete the visitor check");
    expect(send.mock.calls[0][0].turnstile_token).toBe("check-token");
    expect(reset).toHaveBeenCalledWith("widget-1");
    delete window.turnstile;
  });

  it("checks the earlier steps again before sending", async () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    reachReview();
    agree();
    // Back to the documents, and the required one is taken off.
    fireEvent.click(screen.getByRole("button", { name: "Edit the documents" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove birth.pdf" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("Birth certificate is required.")).toBeInTheDocument();
    expect(stepTitle()).toBe("Step 3 of 4: Documents");
    expect(send).not.toHaveBeenCalled();
  });

  it("warns before the page is left with an application under way", () => {
    render(<ApplyForm info={INFO} today={TODAY} />);
    const leave = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(leave()).toBe(false);
    type(/^First name/, "Ama");
    expect(leave()).toBe(true);
  });
});
