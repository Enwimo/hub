import { useCart } from "../cart/useCart";
import { copy } from "./copy";
import { Money } from "../ui/Money";

// The last block of the one-page checkout: what is in the order, what it costs, the button.
export function Summary({ onPlace }: { onPlace: () => void }) {
  const { items, total, shipping } = useCart();
  return (
    <section className="summary" aria-label={copy.summaryTitle}>
      <h2>{copy.summaryTitle}</h2>
      <ul>
        {items.map((it) => (
          <li key={it.id}>
            {it.name} × {it.qty} <Money value={it.price * it.qty} />
          </li>
        ))}
      </ul>
      <p className="trust">{copy.trust.join(" · ")}</p>
      <p className="total">
        {copy.total} <Money value={total + shipping} />
      </p>
      <button type="button" onClick={onPlace}>{copy.button}</button>
    </section>
  );
}
