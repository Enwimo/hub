import { useState } from "react";
import { suggest } from "../geo/suggest";

// The address block: autocomplete, and what was typed stays when the visitor goes back.
export function Address({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const [hints, setHints] = useState<string[]>([]);
  return (
    <label className="address">
      Delivery address
      <input
        value={value}
        autoComplete="street-address"
        onChange={async (e) => {
          onChange(e.target.value);
          setHints(await suggest(e.target.value));
        }}
      />
      {hints.length > 0 && (
        <ul role="listbox">{hints.map((h) => <li key={h} onClick={() => onChange(h)}>{h}</li>)}</ul>
      )}
    </label>
  );
}
