/**
 * The public application form's rules, apart from its drawing: the steps,
 * what each step refuses (keyed as the server keys its own messages, so both
 * land under the same input), and the body that is sent.
 *
 * Mirrors `PublicApplication` in the backend's admissions schemas; the server
 * checks everything again.
 */

import {
  ADM_LIMITS,
  documentProblem,
  type Gender,
  type GuardianInput,
  type PublicApplicationInput,
  type PublicInfo,
  type Relationship,
} from "@/lib/admissions";

export type StepId = "child" | "guardians" | "documents" | "review";

export interface Step {
  id: StepId;
  label: string;
}

export type Problems = Record<string, string>;

export interface GuardianValues {
  name: string;
  relationship: Relationship;
  phone: string;
  email: string;
  address: string;
  occupation: string;
}

export interface ApplyValues {
  first_name: string;
  middle_name: string;
  last_name: string;
  gender: Gender | "";
  date_of_birth: string;
  grade_level_id: string;
  previous_school: string;
  address: string;
  city: string;
  medical_notes: string;
  /** One or two; the school writes to the first. */
  guardians: GuardianValues[];
  declaration_accepted: boolean;
  declared_by: string;
}

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const PHONE = /^[0-9+()\-.\s]{5,32}$/;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** The steps in order; the documents step is left out when none are asked for. */
export function stepsFor(info: Pick<PublicInfo, "documents">): Step[] {
  const steps: Step[] = [
    { id: "child", label: "The child" },
    { id: "guardians", label: "Parents or guardians" },
  ];
  if (info.documents.length > 0) steps.push({ id: "documents", label: "Documents" });
  steps.push({ id: "review", label: "Check and send" });
  return steps;
}

export function emptyGuardian(relationship: Relationship = "guardian"): GuardianValues {
  return { name: "", relationship, phone: "", email: "", address: "", occupation: "" };
}

/** A blank form; the grade level is chosen already when there is only one. */
export function emptyValues(info: Pick<PublicInfo, "grade_levels">): ApplyValues {
  return {
    first_name: "",
    middle_name: "",
    last_name: "",
    gender: "",
    date_of_birth: "",
    grade_level_id: info.grade_levels.length === 1 ? info.grade_levels[0].id : "",
    previous_school: "",
    address: "",
    city: "",
    medical_notes: "",
    guardians: [emptyGuardian("mother")],
    declaration_accepted: false,
    declared_by: "",
  };
}

/** The earliest date of birth taken: 1 January, `maxAgeYears` years back. */
export function earliestBirthDate(today: string): string {
  return `${Number(today.slice(0, 4)) - ADM_LIMITS.maxAgeYears}-01-01`;
}

/** A name as the server compares it: trimmed, single spaces, case ignored. */
const nameKey = (value: string) => value.trim().replace(/\s+/g, " ").toLowerCase();

function phoneProblem(value: string): string | null {
  const phone = value.trim();
  if (!phone) return null;
  const digits = phone.replace(/\D/g, "").length;
  return PHONE.test(phone) && digits >= 5 ? null : "Enter a phone number, such as 024 123 4567.";
}

function emailProblem(value: string): string | null {
  const email = value.trim();
  if (!email) return null;
  return EMAIL.test(email) ? null : "Enter an email address, such as name@example.org.";
}

export function childProblems(values: ApplyValues, info: Pick<PublicInfo, "grade_levels">, today: string): Problems {
  const problems: Problems = {};
  if (!values.first_name.trim()) problems.first_name = "First name is required.";
  if (!values.last_name.trim()) problems.last_name = "Last name is required.";

  const born = values.date_of_birth;
  if (!born) problems.date_of_birth = "Date of birth is required.";
  else if (!ISO_DATE.test(born) || Number.isNaN(new Date(`${born}T00:00:00Z`).getTime())) {
    problems.date_of_birth = "Date of birth is not a date.";
  } else if (born > today) problems.date_of_birth = "Date of birth can't be in the future.";
  else if (born < earliestBirthDate(today)) problems.date_of_birth = "Date of birth is too long ago. Check the year.";

  if (!values.grade_level_id) problems.grade_level_id = "Choose what the child is applying for.";
  else if (!info.grade_levels.some((level) => level.id === values.grade_level_id)) {
    problems.grade_level_id = "Choose one of the options.";
  }
  return problems;
}

export function guardianProblems(values: ApplyValues): Problems {
  const problems: Problems = {};
  values.guardians.forEach((guardian, i) => {
    const at = (field: string) => `guardians.${i}.${field}`;
    if (!guardian.name.trim()) problems[at("name")] = "Name is required.";
    const email = emailProblem(guardian.email);
    if (email) problems[at("email")] = email;
    // The reference and every update go to the first guardian's address.
    else if (i === 0 && !guardian.email.trim()) problems[at("email")] = "Email is required.";
    const phone = phoneProblem(guardian.phone);
    if (phone) problems[at("phone")] = phone;
  });
  const [first, second] = values.guardians;
  if (second && second.name.trim() && nameKey(second.name) === nameKey(first.name)) {
    problems["guardians.1.name"] = "The second guardian is the same person as the first.";
  }
  return problems;
}

export function documentProblems(files: Record<string, File>, info: Pick<PublicInfo, "documents">): Problems {
  const problems: Problems = {};
  for (const kind of info.documents) {
    const file = files[kind.key];
    if (!file) {
      if (kind.required) problems[`doc_${kind.key}`] = `${kind.label} is required.`;
      continue;
    }
    const problem = documentProblem(file);
    if (problem) problems[`doc_${kind.key}`] = problem;
  }
  return problems;
}

export function reviewProblems(values: ApplyValues): Problems {
  const problems: Problems = {};
  if (!values.declaration_accepted) problems.declaration_accepted = "Tick the declaration to send the application.";
  if (!values.declared_by.trim()) problems.declared_by = "Your full name is required.";
  return problems;
}

/** Everything one step refuses, all at once. */
export function stepProblems(
  step: StepId,
  values: ApplyValues,
  files: Record<string, File>,
  info: Pick<PublicInfo, "grade_levels" | "documents">,
  today: string,
): Problems {
  switch (step) {
    case "child":
      return childProblems(values, info, today);
    case "guardians":
      return guardianProblems(values);
    case "documents":
      return documentProblems(files, info);
    case "review":
      return reviewProblems(values);
  }
}

const CHILD_FIELDS = [
  "first_name", "middle_name", "last_name", "gender", "date_of_birth", "grade_level_id",
  "previous_school", "address", "city", "medical_notes",
]; // prettier-ignore
const GUARDIAN_FIELDS = ["name", "relationship", "phone", "email", "address", "occupation"];

/** The inputs of a step, in the order they are drawn (for moving to the first bad one). */
export function stepFields(step: StepId, values: ApplyValues, info: Pick<PublicInfo, "documents">): string[] {
  switch (step) {
    case "child":
      return CHILD_FIELDS;
    case "guardians":
      return values.guardians.flatMap((_, i) => GUARDIAN_FIELDS.map((field) => `guardians.${i}.${field}`));
    case "documents":
      return info.documents.map((kind) => `doc_${kind.key}`);
    case "review":
      return ["declaration_accepted", "declared_by"];
  }
}

/** The step that draws `field`, or null when no input carries it. */
export function stepOfField(
  field: string,
  steps: Step[],
  values: ApplyValues,
  info: Pick<PublicInfo, "documents">,
): StepId | null {
  return steps.find((step) => stepFields(step.id, values, info).includes(field))?.id ?? null;
}

const text = (value: string): string | null => value.trim() || null;

function guardianBody(guardian: GuardianValues): GuardianInput {
  return {
    name: guardian.name.trim(),
    relationship: guardian.relationship,
    phone: text(guardian.phone),
    email: text(guardian.email),
    address: text(guardian.address),
    occupation: text(guardian.occupation),
  };
}

/** What is sent: trimmed, an empty answer as null. */
export function buildBody(
  values: ApplyValues,
  extras: { token: string; website: string | null; turnstile_token: string | null },
): PublicApplicationInput {
  return {
    grade_level_id: values.grade_level_id,
    first_name: values.first_name.trim(),
    middle_name: text(values.middle_name),
    last_name: values.last_name.trim(),
    gender: values.gender || null,
    date_of_birth: values.date_of_birth,
    previous_school: text(values.previous_school),
    address: text(values.address),
    city: text(values.city),
    medical_notes: text(values.medical_notes),
    guardians: values.guardians.map(guardianBody),
    declaration_accepted: values.declaration_accepted,
    declared_by: values.declared_by.trim(),
    token: extras.token,
    website: extras.website || null,
    turnstile_token: extras.turnstile_token,
  };
}

/** True once anything has been typed, ticked or attached (for the leave-page warning). */
export function hasInput(values: ApplyValues, files: Record<string, File>, info: Pick<PublicInfo, "grade_levels">): boolean {
  if (Object.keys(files).length > 0) return true;
  const start = emptyValues(info);
  const { guardians, ...rest } = values;
  const { guardians: startGuardians, ...startRest } = start;
  if (JSON.stringify(rest) !== JSON.stringify(startRest)) return true;
  if (guardians.length !== startGuardians.length) return true;
  return guardians.some((g) => [g.name, g.phone, g.email, g.address, g.occupation].some((v) => v.trim() !== ""));
}
