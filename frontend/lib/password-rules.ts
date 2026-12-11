// The password rules the API enforces (backend/app/core/security.py
// validate_password_complexity), shown as a checklist while a password is
// typed on the account-activation and reset-password pages. Keep them in step
// with the backend, or a password the page accepts is refused on submit.

export const PASSWORD_MIN_LENGTH = 12;

export const PASSWORD_RULES: { label: string; test: (p: string) => boolean }[] = [
  {
    label: `At least ${PASSWORD_MIN_LENGTH} characters`,
    test: (p) => p.length >= PASSWORD_MIN_LENGTH,
  },
  { label: "One uppercase letter", test: (p) => /[A-Z]/.test(p) },
  { label: "One lowercase letter", test: (p) => /[a-z]/.test(p) },
  { label: "One number", test: (p) => /[0-9]/.test(p) },
  {
    label: "One special character",
    test: (p) => /[!@#$%^&*(),.?":{}|<>_\-+=\[\]\;'/`~]/.test(p),
  },
];
