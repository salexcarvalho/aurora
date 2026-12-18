import { useId, type InputHTMLAttributes } from "react";
import { cn } from "../../lib/cn";

export const FIELD_CONTROL =
  "min-h-11 w-full rounded-lg border border-slate-700 bg-slate-900/70 px-3 text-sm text-slate-100 placeholder:text-slate-500 transition-colors hover:border-slate-600 focus-visible:border-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 disabled:cursor-not-allowed disabled:opacity-60";

interface TextFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "id"> {
  label: string;
}

/** Campo de formulário com rótulo associado (label/htmlFor) no padrão visual do app. */
export function TextField({ label, className, ...inputProps }: Readonly<TextFieldProps>) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-xs font-medium text-slate-300">
        {label}
      </label>
      <input id={id} className={cn(FIELD_CONTROL, className)} {...inputProps} />
    </div>
  );
}
