"use client";

/**
 * Link a guardian to a student: either a contact that already exists (a
 * parent of a sibling is usually on file already) or a new one, created in
 * Contacts by the same request.
 *
 * The dialog is rendered outside the student `<form>` (see `StudentForm`), so
 * its own `<form>` is not nested and Enter here never saves the student.
 */

import { useState } from "react";

import { CheckField, ErpInput, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { PartnerCombobox, type PartnerRef } from "@/components/shared/PartnerCombobox";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  MAX_LEN,
  RELATIONSHIP_LABELS,
  type GuardianLinkInput,
  type GuardianRelationship,
} from "@/lib/school";
import { cn } from "@/lib/utils";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const RELATIONSHIP_OPTIONS = (Object.keys(RELATIONSHIP_LABELS) as GuardianRelationship[]).map(
  (r) => ({ value: r, label: RELATIONSHIP_LABELS[r] }),
);

type Mode = "existing" | "new";

interface Contact {
  name: string;
  phone: string;
  mobile: string;
  email: string;
  address_line1: string;
  city: string;
  job_position: string;
}

const EMPTY_CONTACT: Contact = {
  name: "",
  phone: "",
  mobile: "",
  email: "",
  address_line1: "",
  city: "",
  job_position: "",
};

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

export function AddGuardianDialog({
  open,
  onClose,
  linkedPartnerIds,
  firstGuardian,
  pending,
  error,
  onSubmit,
}: {
  open: boolean;
  onClose: () => void;
  /** Contacts already linked to this student, refused here before the server does. */
  linkedPartnerIds: string[];
  /** No guardian yet: the new one starts as primary. */
  firstGuardian: boolean;
  pending: boolean;
  /** The last failed attempt, for its field and form messages. */
  error: unknown;
  onSubmit: (body: GuardianLinkInput) => void;
}) {
  return (
    <Modal open={open} onClose={onClose} title="Add guardian" maxWidth="max-w-xl">
      {/* Remounts per opening, so every opening starts empty. */}
      {open && (
        <AddGuardianFields
          onClose={onClose}
          linkedPartnerIds={linkedPartnerIds}
          firstGuardian={firstGuardian}
          pending={pending}
          error={error}
          onSubmit={onSubmit}
        />
      )}
    </Modal>
  );
}

function AddGuardianFields({
  onClose,
  linkedPartnerIds,
  firstGuardian,
  pending,
  error,
  onSubmit,
}: Omit<React.ComponentProps<typeof AddGuardianDialog>, "open">) {
  const [mode, setMode] = useState<Mode>("existing");
  const [partner, setPartner] = useState<PartnerRef | null>(null);
  const [contact, setContact] = useState<Contact>(EMPTY_CONTACT);
  const [relationship, setRelationship] = useState<GuardianRelationship | "">("");
  const [isPrimary, setIsPrimary] = useState(firstGuardian);
  const [isEmergency, setIsEmergency] = useState(firstGuardian);
  const [localErrors, setLocalErrors] = useState<FieldErrors>({});
  // Server errors belong to the attempt that raised them; editing a field
  // hides that field's message.
  const [seenError, setSeenError] = useState<unknown>(null);
  const [cleared, setCleared] = useState<string[]>([]);
  if (error !== seenError) {
    setSeenError(error);
    setCleared([]);
  }
  const serverErrors: FieldErrors = error ? fieldErrorsFrom(error) : {};
  const errors: FieldErrors = { ...serverErrors, ...localErrors };
  for (const key of cleared) delete errors[key];
  // A field message for something this dialog has no input for (is_primary,
  // say) would otherwise be lost, so it goes in the banner.
  const shown = new Set([
    "partner_id",
    "relationship_type",
    ...Object.keys(EMPTY_CONTACT).map((k) => `contact.${k}`),
  ]);
  const stray = Object.entries(serverErrors)
    .filter(([key]) => !shown.has(key))
    .map(([, message]) => message);
  const formError =
    formErrorFrom(error, "Could not add the guardian.") ?? (stray.length ? stray.join(" ") : null);

  const touch = (key: string) => {
    setLocalErrors((prev) => clearField(prev, key));
    setCleared((prev) => (prev.includes(key) ? prev : [...prev, key]));
  };

  const setField = (key: keyof Contact, value: string) => {
    setContact((prev) => ({ ...prev, [key]: value }));
    touch(`contact.${key}`);
  };

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (mode === "existing") {
      if (!partner) next.partner_id = "Choose a contact, or switch to a new contact.";
      else if (linkedPartnerIds.includes(partner.id)) {
        next.partner_id = `${partner.name} is already a guardian of this student.`;
      }
    } else {
      if (!contact.name.trim()) next["contact.name"] = "Name is required.";
      if (contact.email.trim() && !EMAIL.test(contact.email.trim())) {
        next["contact.email"] = "Email must be a valid email address.";
      }
    }
    if (!relationship) next.relationship_type = "Relationship is required.";
    setLocalErrors(next);
    setCleared([]);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (pending || !validate()) return;
    const text = (s: string) => s.trim() || null;
    onSubmit({
      ...(mode === "existing"
        ? { partner_id: partner!.id, contact: null }
        : {
            partner_id: null,
            contact: {
              name: contact.name.trim(),
              phone: text(contact.phone),
              mobile: text(contact.mobile),
              email: text(contact.email),
              address_line1: text(contact.address_line1),
              city: text(contact.city),
              job_position: text(contact.job_position),
            },
          }),
      relationship_type: relationship as GuardianRelationship,
      is_primary: isPrimary,
      is_emergency_contact: isEmergency,
    });
  };

  const contactInput = (key: keyof Contact, max: number, type = "text") => (
    <>
      <ErpInput
        type={type}
        value={contact[key]}
        maxLength={max}
        onChange={(e) => setField(key, e.target.value)}
      />
      <FieldError message={errors[`contact.${key}`]} />
    </>
  );

  return (
    <form onSubmit={submit} className="space-y-5">
      {formError && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {formError}
        </div>
      )}

      <div role="radiogroup" aria-label="Guardian" className="flex gap-1 rounded-md bg-muted p-1">
        {(
          [
            ["existing", "Existing contact"],
            ["new", "New contact"],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={mode === value}
            onClick={() => {
              setMode(value);
              setLocalErrors({});
            }}
            className={cn(
              "flex-1 rounded px-3 py-1.5 text-sm transition-colors",
              mode === value
                ? "bg-card font-medium text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {label}
          </button>
        ))}
      </div>

      {mode === "existing" ? (
        <Field
          label="Contact"
          required
          htmlFor="guardian-partner"
          help="Anyone in Contacts: a parent already on file for a sibling, for example."
        >
          <PartnerCombobox
            inputId="guardian-partner"
            anyPartner
            value={partner}
            onChange={(p) => {
              setPartner(p);
              touch("partner_id");
            }}
            error={errors.partner_id}
          />
        </Field>
      ) : (
        <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
          <Field label="Name" required className="sm:col-span-2">
            {contactInput("name", MAX_LEN.guardianName)}
          </Field>
          <Field label="Phone">{contactInput("phone", MAX_LEN.phone, "tel")}</Field>
          <Field label="Mobile">{contactInput("mobile", MAX_LEN.phone, "tel")}</Field>
          <Field label="Email">{contactInput("email", MAX_LEN.email, "email")}</Field>
          <Field label="Job position">{contactInput("job_position", MAX_LEN.jobPosition)}</Field>
          <Field label="Address">{contactInput("address_line1", MAX_LEN.address)}</Field>
          <Field label="City">{contactInput("city", MAX_LEN.city)}</Field>
          <p className="text-xs text-muted-foreground sm:col-span-2">
            The guardian is saved in Contacts, where you can add more details later.
          </p>
        </div>
      )}

      <Field label="Relationship" required htmlFor="guardian-relationship">
        <SearchableSelect
          id="guardian-relationship"
          value={relationship}
          onChange={(v) => {
            setRelationship(v as GuardianRelationship);
            touch("relationship_type");
          }}
          options={RELATIONSHIP_OPTIONS}
          placeholder="Choose…"
          searchPlaceholder="Search…"
        />
        <FieldError message={errors.relationship_type} />
      </Field>

      <div className="space-y-3">
        <CheckField
          label="Primary guardian"
          help="The first person the school contacts. Only one guardian is primary."
          checked={isPrimary}
          onChange={setIsPrimary}
        />
        <CheckField
          label="Emergency contact"
          checked={isEmergency}
          onChange={setIsEmergency}
        />
      </div>

      <div className="flex justify-end gap-2 pt-1">
        <GhostButton onClick={onClose}>Cancel</GhostButton>
        <PrimaryButton type="submit" disabled={pending}>
          {pending ? "Adding…" : "Add guardian"}
        </PrimaryButton>
      </div>
    </form>
  );
}
