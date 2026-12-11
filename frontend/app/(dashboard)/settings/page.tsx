"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/context/auth-context";
import CompanyPage from "./company/page";

export default function SettingsPage() {
  const { state } = useAuth();
  const router = useRouter();
  // Company is admin-only; the only non-admins who reach Settings are User
  // Access Managers, whose one page is the user list.
  const nonAdmin = state.status === "authenticated" && !state.user.is_admin;

  useEffect(() => {
    if (nonAdmin) router.replace("/settings/users");
  }, [nonAdmin, router]);

  if (nonAdmin) return null;
  return <CompanyPage />;
}
