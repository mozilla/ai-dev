// The visual building blocks the pages share.
import type { ComponentProps, ReactNode } from "react";

export const linkClass = "text-accent hover:underline";

export function Panel({
  title,
  actions,
  children,
}: {
  title?: ReactNode;
  // Controls shown at the end of the title's line.
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="mb-6 rounded-[10px] border border-line bg-panel p-5">
      {title && (
        <div className="mb-4 flex items-center justify-between">
          <h2 className="font-bold tracking-[0.04em] text-muted uppercase">
            {title}
          </h2>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

const BUTTON_VARIANTS = {
  primary: "bg-accent text-white enabled:hover:bg-accent-hover",
  secondary:
    "border border-line text-muted enabled:hover:bg-raised enabled:hover:text-fg",
};

const BUTTON_SIZES = { md: "px-4.5 py-2", sm: "px-3 py-1" };

export function Button({
  variant = "primary",
  size = "md",
  className = "",
  type = "button",
  ...props
}: ComponentProps<"button"> & {
  variant?: keyof typeof BUTTON_VARIANTS;
  size?: keyof typeof BUTTON_SIZES;
}) {
  return (
    <button
      type={type}
      className={`cursor-pointer rounded-md text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-55 ${BUTTON_VARIANTS[variant]} ${BUTTON_SIZES[size]} ${className}`}
      {...props}
    />
  );
}

const BADGE_TONES = {
  neutral: "",
  success: "bg-success/18 text-success",
  warning: "bg-warning/16 text-warning",
  danger: "bg-danger/18 text-danger",
  info: "bg-info/18 text-info",
  nightly: "bg-violet-500/20 text-violet-300",
};

export type BadgeTone = keyof typeof BADGE_TONES;

export function Badge({
  tone = "neutral",
  children,
}: {
  tone?: BadgeTone;
  children: ReactNode;
}) {
  return (
    <span
      className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize ${BADGE_TONES[tone]}`}
    >
      {children}
    </span>
  );
}

export function ErrorBanner({ children }: { children: ReactNode }) {
  return (
    <div className="mb-4 rounded-md border border-danger/40 bg-danger/12 px-3.5 py-3 text-sm text-[#f3b0ac] last:mb-0">
      {children}
    </div>
  );
}

export function LogBlock({ children }: { children: ReactNode }) {
  return (
    <pre className="max-h-130 overflow-auto rounded-lg border border-line bg-well p-4 text-[13px] leading-[1.55] wrap-anywhere whitespace-pre-wrap">
      {children}
    </pre>
  );
}

// Key/value lists. `nested` ones, inside another list's value, get a narrower
// key column.
export function KeyValues({
  nested = false,
  children,
}: {
  nested?: boolean;
  children: ReactNode;
}) {
  return (
    <dl
      className={`grid gap-x-4 gap-y-2 text-[13px] ${
        nested
          ? "grid-cols-[140px_minmax(0,1fr)]"
          : "grid-cols-[160px_minmax(0,1fr)]"
      }`}
    >
      {children}
    </dl>
  );
}

// A `section` spans both columns: its key is a heading, and its value flows
// beneath, indented with a rule. For values too large for the value column.
export function Key({
  section = false,
  children,
}: {
  section?: boolean;
  children: ReactNode;
}) {
  return (
    <dt
      className={
        section ? "col-span-full pt-1.5 font-semibold text-fg" : "text-muted"
      }
    >
      {children}
    </dt>
  );
}

export function Value({
  section = false,
  children,
}: {
  section?: boolean;
  children: ReactNode;
}) {
  return (
    <dd
      className={`min-w-0 font-mono wrap-anywhere ${
        section ? "col-span-full mt-1 border-l-2 border-line pl-3" : ""
      }`}
    >
      {children}
    </dd>
  );
}

const CONTROL =
  "rounded-md border border-line bg-raised text-fg placeholder:text-muted/70 focus:border-accent focus:outline-none";
const FULL_CONTROL = `${CONTROL} w-full px-[11px] py-2 text-sm`;

export function Field({ children }: { children: ReactNode }) {
  return <div className="mb-4">{children}</div>;
}

// Fields side by side.
export function FieldRow({ children }: { children: ReactNode }) {
  return (
    <div className="mb-4 grid grid-cols-3 gap-4 *:mb-0 last:mb-0">
      {children}
    </div>
  );
}

export function Label(props: ComponentProps<"label">) {
  return <label className="mb-1.5 block text-[13px] text-muted" {...props} />;
}

export function Input(props: ComponentProps<"input">) {
  return <input className={FULL_CONTROL} {...props} />;
}

export function Textarea(props: ComponentProps<"textarea">) {
  return <textarea className={FULL_CONTROL} {...props} />;
}

// `compact` selects size to their content, for toolbars.
export function Select({
  compact = false,
  ...props
}: ComponentProps<"select"> & { compact?: boolean }) {
  return (
    <select
      className={
        compact
          ? `${CONTROL} min-w-[130px] px-2.5 py-1.5 text-[13px]`
          : FULL_CONTROL
      }
      {...props}
    />
  );
}

export function Checkbox({
  children,
  ...props
}: Omit<ComponentProps<"input">, "type">) {
  return (
    <label className="mb-4 flex cursor-pointer items-center gap-2 text-[13px] text-muted">
      <input type="checkbox" className="accent-accent" {...props} />
      {children}
    </label>
  );
}
