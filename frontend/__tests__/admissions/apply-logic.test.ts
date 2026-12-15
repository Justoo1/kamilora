/**
 * The public application form's rules: the steps, what each one refuses
 * (keyed as the server keys its own messages) and the body that is sent.
 */

import {
  buildBody,
  childProblems,
  documentProblems,
  earliestBirthDate,
  emptyGuardian,
  emptyValues,
  guardianProblems,
  hasInput,
  reviewProblems,
  stepFields,
  stepOfField,
  stepProblems,
  stepsFor,
  type ApplyValues,
} from "@/components/admissions/public/apply-logic";

const TODAY = "2027-02-15";
const LEVELS = [
  { id: "g1", name: "Grade 1" },
  { id: "g2", name: "Grade 2" },
];
const DOCUMENTS = [
  { key: "birth_certificate", label: "Birth certificate", required: true },
  { key: "last_report", label: "Last school report", required: false },
];
const info = { grade_levels: LEVELS, documents: DOCUMENTS };

const file = (name: string, type: string, size = 1024) => {
  const f = new File(["x"], name, { type });
  Object.defineProperty(f, "size", { value: size });
  return f;
};

function filled(patch: Partial<ApplyValues> = {}): ApplyValues {
  return {
    ...emptyValues(info),
    first_name: "Ama",
    last_name: "Owusu",
    date_of_birth: "2020-05-04",
    grade_level_id: "g1",
    guardians: [{ ...emptyGuardian("mother"), name: "Abena Owusu", email: "abena@example.org" }],
    declaration_accepted: true,
    declared_by: "Abena Owusu",
    ...patch,
  };
}

describe("steps", () => {
  it("has four steps when documents are asked for", () => {
    expect(stepsFor(info).map((s) => s.label)).toEqual(["The child", "Parents or guardians", "Documents", "Check and send"]);
  });

  it("leaves the documents step out when none are asked for", () => {
    expect(stepsFor({ documents: [] }).map((s) => s.id)).toEqual(["child", "guardians", "review"]);
  });

  it("knows which step draws a field", () => {
    const steps = stepsFor(info);
    const values = filled();
    expect(stepOfField("first_name", steps, values, info)).toBe("child");
    expect(stepOfField("grade_level_id", steps, values, info)).toBe("child");
    expect(stepOfField("guardians.0.email", steps, values, info)).toBe("guardians");
    expect(stepOfField("doc_birth_certificate", steps, values, info)).toBe("documents");
    expect(stepOfField("declaration_accepted", steps, values, info)).toBe("review");
    // No second guardian is drawn, and no input is called `token`.
    expect(stepOfField("guardians.1.name", steps, values, info)).toBeNull();
    expect(stepOfField("token", steps, values, info)).toBeNull();
    expect(stepOfField("doc_birth_certificate", stepsFor({ documents: [] }), values, { documents: [] })).toBeNull();
  });

  it("lists a step's inputs in the order they are drawn", () => {
    expect(stepFields("child", filled(), info).slice(0, 3)).toEqual(["first_name", "middle_name", "last_name"]);
    expect(stepFields("documents", filled(), info)).toEqual(["doc_birth_certificate", "doc_last_report"]);
  });
});

describe("a blank form", () => {
  it("chooses the grade level when there is only one", () => {
    expect(emptyValues({ grade_levels: [LEVELS[0]] }).grade_level_id).toBe("g1");
    expect(emptyValues(info).grade_level_id).toBe("");
  });

  it("counts as input only once something is entered", () => {
    expect(hasInput(emptyValues(info), {}, info)).toBe(false);
    expect(hasInput({ ...emptyValues(info), first_name: "A" }, {}, info)).toBe(true);
    expect(hasInput({ ...emptyValues(info), guardians: [{ ...emptyGuardian("mother"), phone: "024" }] }, {}, info)).toBe(true);
    expect(hasInput(emptyValues(info), { last_report: file("r.pdf", "application/pdf") }, info)).toBe(true);
    // A grade level chosen for them is not something they typed.
    const one = { grade_levels: [LEVELS[0]] };
    expect(hasInput(emptyValues(one), {}, one)).toBe(false);
  });
});

describe("the child", () => {
  it("reports every missing field at once", () => {
    expect(childProblems(emptyValues(info), info, TODAY)).toEqual({
      first_name: "First name is required.",
      last_name: "Last name is required.",
      date_of_birth: "Date of birth is required.",
      grade_level_id: "Choose what the child is applying for.",
    });
  });

  it("treats spaces alone as empty", () => {
    expect(childProblems(filled({ first_name: "   " }), info, TODAY)).toEqual({ first_name: "First name is required." });
  });

  it("refuses a date of birth in the future or too long ago", () => {
    expect(childProblems(filled({ date_of_birth: "2027-02-16" }), info, TODAY).date_of_birth).toBe(
      "Date of birth can't be in the future.",
    );
    expect(childProblems(filled({ date_of_birth: TODAY }), info, TODAY)).toEqual({});
    expect(earliestBirthDate(TODAY)).toBe("1997-01-01");
    expect(childProblems(filled({ date_of_birth: "1997-01-01" }), info, TODAY)).toEqual({});
    expect(childProblems(filled({ date_of_birth: "1996-12-31" }), info, TODAY).date_of_birth).toBe(
      "Date of birth is too long ago. Check the year.",
    );
    expect(childProblems(filled({ date_of_birth: "2020-13-40" }), info, TODAY).date_of_birth).toBe("Date of birth is not a date.");
  });

  it("refuses a grade level that is not offered", () => {
    expect(childProblems(filled({ grade_level_id: "g9" }), info, TODAY).grade_level_id).toBe("Choose one of the options.");
  });
});

describe("parents or guardians", () => {
  it("needs the first one's name and email", () => {
    expect(guardianProblems(emptyValues(info))).toEqual({
      "guardians.0.name": "Name is required.",
      "guardians.0.email": "Email is required.",
    });
  });

  it("checks emails and phone numbers", () => {
    const values = filled({
      guardians: [
        { ...emptyGuardian(), name: "Abena", email: "abena@", phone: "call me" },
        { ...emptyGuardian(), name: "Kofi", email: "kofi", phone: "12" },
      ],
    });
    expect(guardianProblems(values)).toEqual({
      "guardians.0.email": "Enter an email address, such as name@example.org.",
      "guardians.0.phone": "Enter a phone number, such as 024 123 4567.",
      "guardians.1.email": "Enter an email address, such as name@example.org.",
      "guardians.1.phone": "Enter a phone number, such as 024 123 4567.",
    });
  });

  it("needs only a name of the second one", () => {
    const second = (name: string) =>
      filled({ guardians: [{ ...emptyGuardian(), name: "Abena Owusu", email: "a@example.org" }, { ...emptyGuardian(), name }] });
    expect(guardianProblems(second("Kofi Owusu"))).toEqual({});
    expect(guardianProblems(second(" "))).toEqual({ "guardians.1.name": "Name is required." });
  });

  it("refuses a second guardian with the first one's name, whatever the case and spacing", () => {
    const values = filled({
      guardians: [
        { ...emptyGuardian(), name: "Abena Owusu", email: "a@example.org" },
        { ...emptyGuardian(), name: "  abena   OWUSU " },
      ],
    });
    expect(guardianProblems(values)).toEqual({
      "guardians.1.name": "The second guardian is the same person as the first.",
    });
  });
});

describe("documents", () => {
  it("refuses a missing required document and lets an optional one go", () => {
    expect(documentProblems({}, info)).toEqual({ doc_birth_certificate: "Birth certificate is required." });
    expect(documentProblems({ birth_certificate: file("b.pdf", "application/pdf") }, info)).toEqual({});
  });

  it("refuses the wrong kind of file and one that is too large", () => {
    expect(
      documentProblems(
        {
          birth_certificate: file("b.docx", "application/msword"),
          last_report: file("report.pdf", "application/pdf", 5 * 1024 * 1024 + 1),
        },
        info,
      ),
    ).toEqual({
      doc_birth_certificate: "Choose a JPEG or PNG picture, or a PDF.",
      doc_last_report: "report.pdf is larger than 5 MB.",
    });
  });
});

describe("check and send", () => {
  it("needs the declaration ticked and a name under it", () => {
    expect(reviewProblems(filled({ declaration_accepted: false, declared_by: "  " }))).toEqual({
      declaration_accepted: "Tick the declaration to send the application.",
      declared_by: "Your full name is required.",
    });
    expect(reviewProblems(filled())).toEqual({});
  });

  it("checks one step at a time", () => {
    const blank = emptyValues(info);
    expect(Object.keys(stepProblems("child", blank, {}, info, TODAY))).toHaveLength(4);
    expect(Object.keys(stepProblems("guardians", blank, {}, info, TODAY))).toHaveLength(2);
    expect(Object.keys(stepProblems("documents", blank, {}, info, TODAY))).toEqual(["doc_birth_certificate"]);
    expect(Object.keys(stepProblems("review", blank, {}, info, TODAY))).toHaveLength(2);
  });
});

describe("the body", () => {
  it("is trimmed, with an empty answer as null", () => {
    const values = filled({
      first_name: "  Ama ",
      middle_name: "   ",
      last_name: " Owusu",
      gender: "female",
      previous_school: " Little Stars ",
      medical_notes: "",
      guardians: [
        { name: " Abena Owusu ", relationship: "mother", phone: " 024 123 4567 ", email: " abena@example.org ", address: "", occupation: " Nurse " },
        { ...emptyGuardian("father"), name: "Kofi Owusu" },
      ],
      declared_by: " Abena Owusu ",
    });
    expect(buildBody(values, { token: "tok", website: "", turnstile_token: null })).toEqual({
      grade_level_id: "g1",
      first_name: "Ama",
      middle_name: null,
      last_name: "Owusu",
      gender: "female",
      date_of_birth: "2020-05-04",
      previous_school: "Little Stars",
      address: null,
      city: null,
      medical_notes: null,
      guardians: [
        { name: "Abena Owusu", relationship: "mother", phone: "024 123 4567", email: "abena@example.org", address: null, occupation: "Nurse" },
        { name: "Kofi Owusu", relationship: "father", phone: null, email: null, address: null, occupation: null },
      ],
      declaration_accepted: true,
      declared_by: "Abena Owusu",
      token: "tok",
      website: null,
      turnstile_token: null,
    });
  });

  it("carries the trap field and the visitor check", () => {
    const body = buildBody(filled(), { token: "tok", website: "http://spam.example", turnstile_token: "check" });
    expect(body.website).toBe("http://spam.example");
    expect(body.turnstile_token).toBe("check");
    expect(body.gender).toBeNull();
  });
});
