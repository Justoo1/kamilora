"use client";

/**
 * The "Portal" tab of a School student: who in this family can sign in to
 * the portal (the student and each guardian), and the buttons to invite,
 * resend, or switch an account off and on.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { GhostButton, ListTable, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  PORTAL_APP,
  fetchStudentAccess,
  inviteGuardian,
  inviteStudent,
  resendInvitation,
  switchOff,
  switchOn,
  type AccessEntry,
} from "@/lib/portal";
import { queryKeys } from "@/lib/query-keys";
import { STUDENT_RES_MODEL, refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";

import { StateBadge } from "./shared";

type Step = { kind: "invite" | "resend" | "off" | "on"; entry: AccessEntry };

export function StudentPortalPanel({ studentId }: { studentId: string }) {
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions(PORTAL_APP);
  const canManage = perms.has("manage");
  const [step, setStep] = useState<Step | null>(null);

  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.studentAccess(studentId),
    queryFn: () => fetchStudentAccess(studentId),
  });

  const act = useMutation({
    mutationFn: ({ kind, entry }: Step) => {
      if (kind === "invite") return entry.kind === "student" ? inviteStudent(studentId) : inviteGuardian(entry.partner_id!);
      if (kind === "resend") return resendInvitation(entry.user_id!);
      return kind === "off" ? switchOff(entry.user_id!) : switchOn(entry.user_id!);
    },
    onSuccess: (result) => {
      setStep(null);
      toast(result.message);
      queryClient.invalidateQueries({ queryKey: queryKeys.portal.accounts.all() });
      refreshChatter(STUDENT_RES_MODEL, studentId);
    },
  });

  if (isLoading) return <p className="text-sm text-muted-foreground">Loading portal access…</p>;
  if (error || !data)
    return (
      <p role="alert" className="text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load portal access.")}
      </p>
    );

  const entries = [data.student, ...data.guardians];

  const buttons = (entry: AccessEntry) => {
    const out: React.ReactNode[] = [];
    if (entry.state === "none" && perms.canCreate) {
      out.push(
        <GhostButton
          key="invite"
          disabled={Boolean(entry.cannot_invite)}
          title={entry.cannot_invite ?? undefined}
          onClick={() => setStep({ kind: "invite", entry })}
        >
          Invite
        </GhostButton>,
      );
    }
    if ((entry.state === "invited" || entry.state === "expired") && perms.canUpdate) {
      out.push(
        <GhostButton key="resend" onClick={() => setStep({ kind: "resend", entry })}>
          Resend
        </GhostButton>,
      );
    }
    if (canManage && entry.state === "off") {
      out.push(
        <GhostButton key="on" onClick={() => setStep({ kind: "on", entry })}>
          Switch on
        </GhostButton>,
      );
    } else if (canManage && entry.user_id && entry.state !== "none" && entry.state !== "staff") {
      out.push(
        <GhostButton key="off" onClick={() => setStep({ kind: "off", entry })}>
          Switch off
        </GhostButton>,
      );
    }
    return out;
  };

  const text = (s: Step) => {
    const who = s.entry.name;
    switch (s.kind) {
      case "invite":
        return {
          title: `Invite ${who} to the portal?`,
          message: `An email goes to ${s.entry.email} with a link to choose a password. The link works for 7 days.${
            s.entry.kind === "guardian" && !s.entry.is_primary ? " Only the primary guardian sees fees." : ""
          }`,
          label: "Send invitation",
        };
      case "resend":
        return {
          title: "Send the invitation again?",
          message: `A new link goes to ${s.entry.email}. The link sent before stops working.`,
          label: "Send invitation",
        };
      case "off":
        return {
          title: `Switch off ${who}'s account?`,
          message: "They are signed out everywhere at once and can't sign in until it is switched back on. Nothing is deleted.",
          label: "Switch off",
        };
      default:
        return {
          title: `Switch ${who}'s account back on?`,
          message: "They can sign in again with the password they chose.",
          label: "Switch on",
        };
    }
  };

  return (
    <div className="space-y-3">
      <p className="text-[13px] text-muted-foreground">
        Guardians see attendance, report cards, the timetable and announcements; the primary guardian also sees fees.
        The student sees the same without fees.
      </p>
      <ListTable
        minWidth="min-w-[760px]"
        head={
          <>
            <Th>Name</Th>
            <Th>Email</Th>
            <Th>State</Th>
            <Th>Last sign-in</Th>
            <Th>
              <span className="sr-only">Actions</span>
            </Th>
          </>
        }
      >
        {entries.map((entry) => {
          const role =
            entry.kind === "student"
              ? "Student"
              : [entry.relationship, entry.is_primary ? "primary" : null].filter(Boolean).join(", ") || "Guardian";
          const actions = buttons(entry);
          return (
            <Tr key={`${entry.kind}:${entry.partner_id ?? entry.student_id}`}>
              <Td className="max-w-[16rem]">
                <span className="block truncate font-medium" title={entry.name}>
                  {entry.name}
                </span>
                <span className="block truncate text-xs capitalize text-muted-foreground">{role}</span>
              </Td>
              <Td className="max-w-[16rem] truncate" title={entry.email ?? undefined}>
                {entry.email ?? <span className="text-muted-foreground">No email</span>}
              </Td>
              <Td>
                <StateBadge state={entry.state} />
              </Td>
              <Td className="whitespace-nowrap text-muted-foreground">
                {entry.last_login ? formatDateTime(entry.last_login) : entry.user_id ? "Never" : "—"}
              </Td>
              <Td>
                {actions.length > 0 ? (
                  <div className="flex flex-wrap justify-end gap-1.5">{actions}</div>
                ) : entry.cannot_invite && entry.state === "none" ? (
                  <span className="block text-right text-xs text-muted-foreground">{entry.cannot_invite}</span>
                ) : null}
              </Td>
            </Tr>
          );
        })}
      </ListTable>

      {step && (
        <ConfirmDialog
          open
          title={text(step).title}
          message={text(step).message}
          confirmLabel={text(step).label}
          destructive={step.kind === "off"}
          pending={act.isPending}
          error={act.error ? formErrorFrom(act.error, "That didn't work.") : undefined}
          onConfirm={() => act.mutate(step)}
          onCancel={() => {
            act.reset();
            setStep(null);
          }}
        />
      )}
    </div>
  );
}
