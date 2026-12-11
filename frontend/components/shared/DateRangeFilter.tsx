"use client";

import { useState } from "react";
import { format, parseISO, startOfMonth, startOfYear, subDays } from "date-fns";
import { CalendarDays, X } from "lucide-react";
import type { DateRange } from "react-day-picker";

import { cn } from "@/lib/utils";
import { Calendar } from "@/components/ui/calendar";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

const ISO = "yyyy-MM-dd";
const iso = (date: Date) => format(date, ISO);

const PRESETS: { label: string; from: (today: Date) => Date }[] = [
  { label: "Last 30 days", from: (today) => subDays(today, 29) },
  { label: "This month", from: startOfMonth },
  { label: "This year", from: startOfYear },
];

/**
 * A from/to date filter as one button: it opens a range calendar with a few
 * presets, and reads "Arrived: 09/01/2026 – 09/30/2026" once set, with a
 * clear button. Dates go in and out as ISO strings ("" = open-ended), the
 * shape a list's URL filters hold.
 */
export function DateRangeFilter({
  label,
  from,
  to,
  onChange,
  formatDate,
  maxToday = false,
  className,
}: {
  label: string;
  from: string;
  to: string;
  onChange: (range: { from: string; to: string }) => void;
  /** Writes an ISO date in the company's format. */
  formatDate: (value: string) => string;
  /** Refuse days after today: for dates of things that already happened. */
  maxToday?: boolean;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const today = new Date();
  const selected: DateRange | undefined =
    from || to
      ? { from: from ? parseISO(from) : undefined, to: to ? parseISO(to) : undefined }
      : undefined;
  const isSet = Boolean(from || to);
  const text = !isSet
    ? label
    : from && to
      ? from === to
        ? `${label}: ${formatDate(from)}`
        : `${label}: ${formatDate(from)} – ${formatDate(to)}`
      : from
        ? `${label}: from ${formatDate(from)}`
        : `${label}: to ${formatDate(to)}`;

  return (
    <div
      className={cn(
        "inline-flex items-center rounded-lg border border-border bg-background text-sm",
        className,
      )}
    >
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label={isSet ? text : `${label}: any date`}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 whitespace-nowrap hover:bg-muted/50",
              isSet ? "text-foreground" : "text-muted-foreground",
            )}
          >
            <CalendarDays className="size-4" />
            {text}
          </button>
        </PopoverTrigger>
        <PopoverContent align="end" className="w-auto p-0">
          <div className="flex flex-wrap gap-1 border-b border-border p-2">
            {PRESETS.map((preset) => (
              <button
                key={preset.label}
                type="button"
                onClick={() => {
                  onChange({ from: iso(preset.from(today)), to: iso(today) });
                  setOpen(false);
                }}
                className="rounded-md border border-border px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                {preset.label}
              </button>
            ))}
          </div>
          <Calendar
            mode="range"
            numberOfMonths={2}
            captionLayout="dropdown"
            defaultMonth={selected?.from ?? selected?.to ?? subDays(today, 30)}
            selected={selected}
            onSelect={(range) =>
              onChange({
                from: range?.from ? iso(range.from) : "",
                to: range?.to ? iso(range.to) : "",
              })
            }
            disabled={maxToday ? { after: today } : undefined}
            endMonth={maxToday ? today : undefined}
          />
        </PopoverContent>
      </Popover>
      {isSet ? (
        <button
          type="button"
          onClick={() => onChange({ from: "", to: "" })}
          aria-label={`Clear ${label.toLowerCase()} dates`}
          title="Clear"
          className="mr-1 rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <X className="size-3.5" />
        </button>
      ) : null}
    </div>
  );
}
