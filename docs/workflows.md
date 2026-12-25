# Workflows: preview, confirm, apply

The workflow tools are for flows that end in a change to stock or to a shopping list: most start
outside Grocy, such as a receipt, a photo or a chat message, and one starts from Grocy's own meal
plan. They are built so that nothing is written before a person or an agent has confirmed what
will be written.

The JSON contracts below are a stable surface: [Compatibility and versions](./compatibility.md) treats a change to them
as compatibility-sensitive, and a change that adds a contract updates this page in the same pull
request.

## What this project does and what stays outside

grocy-mcp-ng intentionally stays on the Grocy side of the boundary.

- This repo handles Grocy-aware matching, preview/apply flows, CLI commands, and MCP tools.
- Raw images, OCR payloads, and model-specific prompting stay outside this repo.
- ChatGPT, Claude, or another client should first turn receipts, photos, or chat into normalized
  JSON items, then call the workflow tools here.

That keeps the project easier to test, safer for mutations, and usable by any model or automation
stack.

## JSON contracts

An MCP tool takes its `items` or `actions` as a JSON array of these objects, or as a string that
holds that array. A command takes the string.

### Normalized input item

Used by the preview tools only; a preview never changes Grocy.

```json
{
  "label": "whole milk",
  "quantity": 2,
  "unit_text": "cartons",
  "barcode": "5000112637922",
  "note": "organic"
}
```

- `label` is required and must not be empty; its whitespace is collapsed.
- `quantity` defaults to `1.0` and must be greater than `0`.
- `unit_text`, `barcode` and `note` are optional.
- Any other field is refused.

### Preview result item

Returned by the product-match and stock-intake previews.

```json
{
  "input_index": 0,
  "label": "whole milk",
  "status": "matched",
  "matched_product_id": 12,
  "matched_product_name": "Whole Milk",
  "candidates": [{"product_id": 12, "name": "Whole Milk"}],
  "suggested_amount": 2,
  "unit_text": "cartons"
}
```

- `status` is `matched`, `ambiguous` or `unmatched`.
- `matched_product_id` and `matched_product_name` are present only for `matched`.
- `candidates` holds every plausible product from the matching stage that decided.
- `suggested_amount` is the input item's `quantity`.

### Confirmed apply item

Used by the stock-intake apply and by the shopping-reconcile preview.

```json
{
  "product_id": 12,
  "amount": 2,
  "note": "organic"
}
```

- Only explicit Grocy IDs are accepted; apply steps never resolve names.
- `amount` must be greater than `0`. The stock-intake apply books it as a net amount, the
  container left out, also for a product with tare weight handling: Grocy reads an add of one as a
  gross weight, so the product's stock and tare weight are added to `amount` first.
- Optional: `price`, `best_before_date`, `location_id`, `purchased_date`,
  `shopping_location_id` and `note`, which are booked with the stock; the note is stored on the
  new stock entry.
- Any other field is refused.

### Shopping reconcile actions

The preview returns actions such as:

```json
{
  "shopping_item_id": 5,
  "action": "set_amount",
  "previous_amount": 3,
  "new_amount": 1
}
```

The apply takes the same shape, `previous_amount` optional, so the preview's actions can be passed
on unchanged.

- `action` is `remove` or `set_amount`.
- `new_amount` is required for `set_amount`, and must be greater than `0`.
- Apply actions come from a prior preview; nothing is matched again.

### Meal-plan shopping actions

`workflow_meal_plan_shopping_preview` adds up per product what the meals in a date window
need, at their servings, nets it once against stock and every shopping list, and returns:

```json
{
  "start_date": "2026-12-21",
  "end_date": "2026-12-27",
  "list_id": 1,
  "actions": [
    {"action": "add", "product_id": 4, "product_name": "Eggs", "list_id": 1, "amount": 3, "qu_id": 2},
    {"action": "raise", "product_id": 7, "product_name": "Butter", "list_id": 1, "amount": 0.5,
     "shopping_item_id": 12, "previous_amount": 1, "new_amount": 1.5}
  ],
  "products": [
    {"product_id": 4, "product_name": "Eggs", "needed": 9, "needs_some": 0, "in_stock": 6,
     "held_back": 0, "available": 6, "on_lists": 0, "to_buy": 3, "unit": "pieces"}
  ],
  "not_counted": [],
  "warnings": []
}
```

- `action` is `add`, a new line of `amount` for a product with no open line on the list, or
  `raise`, `amount` added to an open line that held `previous_amount`. `new_amount` shows what
  the line comes to; an agent that lowers `amount` drops `new_amount` or changes it to match, or
  the apply refuses the action.
- Amounts are in the product's stock unit; `qu_id` is the unit the new line shows, the product's
  purchase unit, as Grocy writes it.
- `products` says how each product's amount came about. `in_stock` is Grocy's own figure, a parent
  product's with its child products' stock; `held_back` is what the meals before the window need of
  the product; `available` is the stock the window's meals can count on once the meals before it
  have theirs, and for a parent product once its children's needs have theirs. `warnings` names
  meals planned at 1 serving of a recipe for more, ticked-off lines that keep a product from being
  ordered (they count as bought, as in Grocy, and are counted twice if already booked into stock),
  and a child product in another unit than its parent with no unit conversion, whose stock counts
  for the parent as it is.
- `not_counted` holds, as `{"recipe_id": 9, "recipe_name": "Stew", "products": ["Beef"]}`, the
  ingredients Grocy has no usable amount for, as the recipe has no `base_servings` or
  `desired_servings` above 0, or a nested one no `base_servings` above 0. They are not ordered,
  and a warning says so; a product that another meal needs too is ordered for that meal only.
- `workflow_meal_plan_shopping_apply` takes the actions, all or some, and writes exactly
  those; nothing is worked out again. It refuses an action whose line changed since the preview:
  a raised line must still be open and hold `previous_amount`, and an added product must still
  have no open line on its list.

What counts: the meals from the first day, never before today, to the last that are not marked
done, nested recipes and planned products included. Stock and list lines that the meals planned
before the window will use are held back. Ingredients set not to be checked for stock are left
out; one that only needs some in stock is ordered, in its recipe amount, only when nothing is
left. A recipe's "do not check against the shopping list" setting does not apply.

A parent product's stock holds its active child products' stock, as Grocy counts it, and is shared
out once like any other: a child's need draws on its own stock, and the parent's on its own and then
on what the children leave. A parent needed before the window takes what its children's needs in the
window want only when nothing else is left. This is a share that fits the needs: Grocy books the
stock by best-before date when a meal is cooked. A child in another unit counts in the parent's unit
through a unit conversion that applies to the child, and as it is without one, as in Grocy. Only a
product without a parent of its own collects its children's stock, so a grandchild's counts for its
own parent only. List lines count for their own product only: a line for the child does not cover
the parent. Grocy's own recipe check counts the child's stock for both and can find both covered
when only one is.

A recipe's shopping works out the same for one recipe at its desired servings.
`recipe_add_to_shopping_list_preview` returns the same `actions`, `products`, `not_counted`
and `warnings`, with `recipe_id`, `recipe_name`, `servings`, `list_id` and `lists_counted` in place
of the window;
`workflow_meal_plan_shopping_apply` writes its actions, all or some, and
`recipe_add_to_shopping_list` does both in one step. A recipe set in Grocy not to check against
the shopping list orders its whole shortfall, whatever the lists hold, as Grocy does: each run
adds it again, and a warning says so.

### Matching policy

Preview tools try these stages in order, until one finds a product:

1. exact barcode
2. exact product name, ignoring case, spacing and the Unicode form
3. product names that hold the label, compared the same way

A barcode or name that exactly one product has gives `matched`, one that several have gives
`ambiguous`. The third stage only finds candidates: it gives `ambiguous`, also when it finds a
single product, as "milk" can mean another product than "Milk chocolate". If every stage finds
nothing, the result is `unmatched`. An `ambiguous` or `unmatched` item is confirmed with the user
before any apply step.

### Tools

`workflow_stock_apply` applies a confirmed batch of consume, open, inventory and transfer
actions in the order given; a failing action does not stop the others, and each gets its own
result. Its parameters are in the tool's description. Its amounts are net, the container left
out, also for a product with tare weight handling; Grocy cannot open such a product, so an `open`
action on one fails and changes nothing, and so does an `inventory` with an `opened_amount` above
`0`.

`workflow_stock_intake_apply`, `workflow_shopping_reconcile_apply` and
`workflow_meal_plan_shopping_apply` apply their items in the order given and stop at the first one
that fails. If that is the first item, its error is returned as it is and nothing was applied.
Otherwise the error names the item it stopped at, by its position in the list counted from 0, the
items already applied, which must not be sent again, and the items not attempted. An error that says
the action may still have been carried out keeps saying so; that item's state is checked in Grocy
before it is sent again.

| MCP tool | CLI command |
| --- | --- |
| `workflow_match_products_preview` | `grocy workflow match-products-preview` |
| `workflow_stock_intake_preview` | `grocy workflow stock-intake-preview` |
| `workflow_stock_intake_apply` | `grocy workflow stock-intake-apply` |
| `workflow_stock_apply` | `grocy workflow stock-apply` |
| `workflow_shopping_reconcile_preview` | `grocy workflow shopping-reconcile-preview` |
| `workflow_shopping_reconcile_apply` | `grocy workflow shopping-reconcile-apply` |
| `workflow_meal_plan_shopping_preview` | `grocy workflow meal-plan-shopping-preview` |
| `workflow_meal_plan_shopping_apply` | `grocy workflow meal-plan-shopping-apply` |
| `recipe_add_to_shopping_list_preview` | `grocy recipe add-to-shopping-list-preview` |

## Examples

These flows use the workflow surface instead of asking an LLM to mutate Grocy directly.

### Receipt text -> preview -> confirm -> apply

1. External client extracts normalized items from a receipt:

```json
[
  {"label": "whole milk", "quantity": 2, "unit_text": "cartons"},
  {"label": "bananas", "quantity": 6},
  {"label": "oat milk", "quantity": 1}
]
```

2. Call `workflow_match_products_preview(...)` or:

```bash
grocy --json workflow match-products-preview '[{"label":"whole milk","quantity":2},{"label":"bananas","quantity":6}]'
```

3. Confirm any `ambiguous` or `unmatched` lines with the user.
4. Apply confirmed stock additions:

```bash
grocy --json workflow stock-intake-apply '[{"product_id":12,"amount":2},{"product_id":44,"amount":6}]'
```

5. Preview shopping reconciliation:

```bash
grocy --json workflow shopping-reconcile-preview '[{"product_id":12,"amount":2},{"product_id":44,"amount":6}]'
```

6. Apply only the explicit actions returned by the preview.

### Grocery photo interpreted by an LLM -> preview -> confirm -> apply

1. ChatGPT or Claude looks at a grocery-bag photo and produces normalized JSON items.
2. Call `workflow_stock_intake_preview(...)`.
3. Review the proposed product matches and quantities.
4. Confirm explicit `product_id` values.
5. Call `workflow_stock_intake_apply(...)`.

### Pantry photo -> read-only audit preview

1. External model describes visible pantry items as normalized JSON.
2. Call `workflow_match_products_preview(...)`.
3. Use the preview as a read-only audit to compare what the model sees against Grocy product
   names.
4. Do not apply anything until quantities and matches are confirmed.

## Sample prompts for the step outside this project

Prompts like these, used with ChatGPT or Claude outside grocy-mcp-ng, produce normalized items
before the MCP or CLI workflow commands are called:

```text
Read this grocery receipt and return only JSON.
Return an array of objects with:
- label
- quantity
- unit_text
- barcode
- note
Do not guess Grocy product IDs.
If quantity is unclear, use 1.
```

```text
Look at this grocery photo and list the likely purchased items as JSON only.
Use this schema for each item:
{"label":"string","quantity":number,"unit_text":"string|null","barcode":"string|null","note":"string|null"}
Do not include commentary.
Do not invent product IDs.
```

```text
Look at this pantry photo and return the visible products as JSON only.
Keep the output read-only and approximate if needed, but do not invent Grocy IDs.
Use the same normalized item schema as above.
```
