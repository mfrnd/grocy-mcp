# Workflows: preview, confirm, apply

The workflow tools are for flows that start outside Grocy, such as a receipt, a photo or a chat
message, and end in a change to stock or to a shopping list. They are built so that nothing is
written before a person or an agent has confirmed what will be written.

The full contract is in the
[workflow design](./specs/2026-04-01-grocy-mcp-workflow-design.md).

## What this project does and what stays outside

`grocy-mcp` intentionally stays on the Grocy side of the boundary.

- This repo handles Grocy-aware matching, preview/apply flows, CLI commands, and MCP tools.
- Raw images, OCR payloads, and model-specific prompting stay outside this repo.
- ChatGPT, Claude, or another client should first turn receipts, photos, or chat into normalized
  JSON items, then call the workflow tools here.

That keeps the project easier to test, safer for mutations, and usable by any model or automation
stack.

## JSON contracts

Normalized input items are used for preview only:

```json
{
  "label": "whole milk",
  "quantity": 2,
  "unit_text": "cartons",
  "barcode": "5000112637922",
  "note": "organic"
}
```

Preview results return `matched`, `ambiguous`, or `unmatched` plus candidate Grocy products:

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

Apply steps accept explicit IDs only:

```json
{
  "product_id": 12,
  "amount": 2,
  "note": "organic"
}
```

Matching policy for preview tools:

1. exact barcode match
2. exact normalized product-name match
3. case-insensitive substring match

If a stage returns multiple plausible products, the result is `ambiguous` and should be confirmed
before any apply step.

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

2. Call `workflow_match_products_preview_tool(...)` or:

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
2. Call `workflow_stock_intake_preview_tool(...)`.
3. Review the proposed product matches and quantities.
4. Confirm explicit `product_id` values.
5. Call `workflow_stock_intake_apply_tool(...)`.

### Pantry photo -> read-only audit preview

1. External model describes visible pantry items as normalized JSON.
2. Call `workflow_match_products_preview_tool(...)`.
3. Use the preview as a read-only audit to compare what the model sees against Grocy product
   names.
4. Do not apply anything until quantities and matches are confirmed.

## Sample prompts for the step outside this project

Prompts like these, used with ChatGPT or Claude outside `grocy-mcp`, produce normalized items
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
