"use client";

import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import type { StudyListItem } from "@/lib/study-radar";

export function KanbanCard({ study }: { study: StudyListItem }) {
  return (
    <Link href={`/study-radar/studies/${study.id}`} className="block">
      <div className="bg-card border border-border rounded-xl p-3 transition-colors duration-150 hover:border-primary/40">
        <p className="text-sm font-medium text-foreground leading-snug line-clamp-2 mb-1">
          {study.title}
        </p>

        <div className="flex items-end justify-between gap-2 mt-3">
          <div className="min-w-0">
            <p className="text-xs font-mono text-primary font-semibold">
              {/* A study has no number until it is won, and saying so beats an
                  empty gap the reader has to interpret. */}
              {study.study_number ?? (
                <span className="text-muted-foreground font-sans font-normal">
                  Not yet numbered
                </span>
              )}
            </p>
          </div>
          {study.is_glp && (
            <Badge variant="destructive" className="shrink-0 text-[10px] px-1.5 py-0">
              GLP
            </Badge>
          )}
        </div>
      </div>
    </Link>
  );
}
