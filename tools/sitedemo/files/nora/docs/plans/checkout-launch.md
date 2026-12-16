# Launch plan: the new checkout

**Owner:** Nora · **Week:** this one

## What ships

The new one-page checkout, behind the `new_checkout` flag. The copy comes from Theo's studio.

![The checkout in three steps](checkout-flow.svg)

## Rollout

| Day | Share of visitors | Who watches |
|---|---|---|
| Thursday | 10% | api, web |
| Friday | 50% | api, web |
| Monday | 100% | everyone |

We move to the next step only when the error rate stays under 0.5% and the conversion does not drop. The share of
pay-later orders is watched too: a jump of more than 5 points holds the next step.

## Before Thursday

- [x] Cart endpoints checked: `GET /cart` p95 is 212 ms
- [x] Index for `/cart/shipping` (migration `0042_cart_shipping_idx`)
- [ ] Final copy from Theo's studio, signed off by web
- [ ] Changelog entry

## Rollback

Turn the flag off. Nothing else changes: the old checkout stays where it is until Monday.
