/**
 * The rules of the Start your school form that can be told without the
 * server, so every mistake shows at once (CB-18). The server checks them all
 * again (`backend/app/api/v1/tenants/signup.py`).
 */

import { PASSWORD_RULES } from "@/lib/password-rules";
import { placeProblems } from "@/lib/tenants";

export type StartValues = {
  school_name: string;
  country: string;
  country_name: string;
  currency: string;
  timezone: string;
  date_format: string;
  level: string;
  plan_id: string;
  full_name: string;
  email: string;
  password: string;
  password_confirm: string;
};

export const EMPTY_START: StartValues = {
  school_name: "",
  country: "",
  country_name: "",
  currency: "",
  timezone: "",
  date_format: "",
  level: "",
  plan_id: "",
  full_name: "",
  email: "",
  password: "",
  password_confirm: "",
};

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export function startProblems(values: StartValues): Record<string, string> {
  const problems: Record<string, string> = {};
  if (!values.school_name.trim()) problems.school_name = "School name is required.";
  Object.assign(problems, placeProblems(values));
  if (!values.level) problems.level = "Choose what the school teaches.";
  if (!values.full_name.trim()) problems.full_name = "Your name is required.";
  if (!values.email.trim()) problems.email = "Email is required.";
  else if (!EMAIL.test(values.email.trim())) problems.email = "Enter an email address, like name@example.org.";
  const failed = PASSWORD_RULES.filter((rule) => !rule.test(values.password));
  if (!values.password) problems.password = "Password is required.";
  else if (failed.length > 0) problems.password = `Password needs: ${failed.map((r) => r.label.toLowerCase()).join(", ")}.`;
  if (!values.password_confirm) problems.password_confirm = "Type the password again.";
  else if (values.password && values.password !== values.password_confirm) {
    problems.password_confirm = "The two passwords don't match.";
  }
  return problems;
}

/** The code the email carries: four digits, nothing else. */
export function cleanCode(typed: string): string {
  return typed.replace(/\D/g, "").slice(0, 4);
}
