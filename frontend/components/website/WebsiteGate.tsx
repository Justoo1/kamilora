"use client";

/**
 * Every Website screen sits inside this: it needs `read` on the website app,
 * and a site to work on. A company with no site yet is offered to create one
 * (with or without the ready-made pages) instead of an empty screen.
 */

import { useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Globe } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { CheckField, ErpInput, Field, PrimaryButton } from "@/components/erp";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions, type PermissionAction } from "@/lib/use-app-permissions";
import { WEB_LIMITS, createSite, fetchSiteState, type Site, type SiteState } from "@/lib/website";

/** The site, shared by every screen through one cached query. */
export function useSiteState() {
  return useQuery({ queryKey: queryKeys.website.site(), queryFn: fetchSiteState });
}

function CreateSite({ state }: { state: SiteState }) {
  const perms = useAppPermissions("website");
  const queryClient = useQueryClient();
  const [name, setName] = useState(state.suggested_name);
  const [starter, setStarter] = useState(true);
  const [nameError, setNameError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () => createSite({ name: name.trim(), with_starter_pages: starter }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.website.all() });
      toast("Website created");
    },
    onError: (err) => setNameError(fieldErrorsFrom(err).name ?? null),
  });

  if (!perms.has("configure")) {
    return (
      <AccessDenied
        title="No website yet"
        message="This company has not set up its website. Ask a Website Manager to create it."
      />
    );
  }

  return (
    <div className="flex flex-1 items-center justify-center p-8">
      <form
        className="w-full max-w-md space-y-5 rounded-xl border border-border bg-card p-8"
        onSubmit={(e) => {
          e.preventDefault();
          if (!name.trim()) {
            setNameError("Site name is required.");
            return;
          }
          create.mutate();
        }}
      >
        <div className="flex items-center gap-3">
          <span className="flex size-10 items-center justify-center rounded-full bg-primary/10 text-primary">
            <Globe className="size-5" aria-hidden="true" />
          </span>
          <div>
            <h1 className="text-base font-semibold">Create your website</h1>
            <p className="text-sm text-muted-foreground">Nothing is public until you switch the site on.</p>
          </div>
        </div>

        <Field label="Site name" required>
          <ErpInput
            value={name}
            maxLength={WEB_LIMITS.name}
            aria-invalid={nameError ? true : undefined}
            onChange={(e) => {
              setName(e.target.value);
              setNameError(null);
            }}
          />
          {nameError && <p className="text-[13px] text-destructive">{nameError}</p>}
        </Field>

        <CheckField
          label="Start with ready-made pages"
          help="Home, About and Contact pages, a contact form and the menus, written from your company's details. You can change or delete any of it."
          checked={starter}
          onChange={setStarter}
        />

        {create.error && !nameError && (
          <p role="alert" className="text-sm text-destructive">
            {formErrorFrom(create.error, "Couldn't create the website.")}
          </p>
        )}

        <PrimaryButton type="submit" disabled={create.isPending}>
          {create.isPending ? "Creating…" : "Create website"}
        </PrimaryButton>
      </form>
    </div>
  );
}

function Inner({ children }: { children: (site: Site, state: SiteState) => ReactNode }) {
  const { data, error } = useSiteState();
  if (error) {
    return (
      <div className="m-6 rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the website.")}
      </div>
    );
  }
  if (!data) return <div className="p-8 text-sm text-muted-foreground">Loading…</div>;
  if (!data.exists || !data.site) return <CreateSite state={data} />;
  return <>{children(data.site, data)}</>;
}

/**
 * `action` is what the screen itself needs beyond reading (`configure` for
 * the settings screens); the API checks again.
 */
export function WebsiteGate({
  action = "read",
  children,
}: {
  action?: PermissionAction;
  children: (site: Site, state: SiteState) => ReactNode;
}) {
  return (
    <PermissionGate appId="website" action={action} fallback={<AccessDenied />}>
      <Inner>{children}</Inner>
    </PermissionGate>
  );
}
