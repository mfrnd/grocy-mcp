# Usage examples

What an agent does with the MCP tools, and what the same looks like on the command line. Both
interfaces call the same code, so every flow here works either way.

## Tool chains for an agent

These are practical multi-step flows an AI agent can perform by chaining grocy-mcp-ng's tools together.

Names are exact, ignoring case and spacing, or numeric IDs. A name that matches nothing exactly
is refused with the closest candidates and their IDs, and nothing is done; a flow that starts
from a loose name first looks it up with `discover_candidates` or `stock_search`.

### "What can I cook tonight?"

1. `recipe_fulfillment()` — all recipes, those that can be made from stock first
2. `recipe_fulfillment("Spaghetti Bolognese")` — for one that cannot be made, what is missing
3. If it can be made: `recipe_consume("Spaghetti Bolognese")` — deduct ingredients; with an
   ingredient short it consumes nothing and lists the shortfall, unless `allow_partial` is set
4. If not: `recipe_add_to_shopping_list_preview("Spaghetti Bolognese")` — see what is missing
   beyond stock and the shopping lists, then `recipe_add_to_shopping_list("Spaghetti Bolognese",
   list_id=2)` — put it on shopping list 2

### "Shop for next week's meals"

1. `meal_plan_summary(start_date, end_date)` — see the planned meals
2. `workflow_meal_plan_shopping_preview(start_date, end_date)` — what the meals need beyond stock
   and the shopping lists, added up per product; nothing is written
3. Show the actions; drop any the user does not want
4. `workflow_meal_plan_shopping_apply(actions)` — write exactly those; a second preview finds
   nothing more to add

### "Restock after a grocery run"

1. `shopping_list_view` — see what was on the list
2. For each purchased item: `stock_add("Milk", 2)` — add to stock
3. `shopping_list_remove(item_id)` — clear purchased items from the list

### "Weekly kitchen check"

1. `stock_expiring` — find expiring or below-minimum products
2. `chore_overdue` — find overdue household chores
3. `shopping_list_add_below_min_stock` — auto-add understocked products to shopping list
4. For each overdue chore: `chore_execute("Vacuum living room")` — mark as done; one done
   earlier gets `tracked_time`, e.g. `"2026-12-19"`, so its next date counts from then

### "Correct a wrong entry or booking"

1. `stock_entries("Beef")` — list the product's entries with their `entry_id`
2. `stock_edit_entry(entry_id, price=..., best_before_date=...)` — fix one entry
3. Or `stock_journal("Beef")` — find the booking, then `stock_undo(booking_id)`; with
   `whole_transaction=True` it undoes all bookings of one transaction, such as a consumed recipe,
   which the journal marks as belonging together

Entry IDs are **not stable**: any booking (transfer, consume, open, inventory, undo, or another
edit) can replace or split entries, and undoing a consume brings the unit back as a *new* entry.
Undoing the transfer of a whole entry brings it back at the product's default location instead of
where it was; the reply of `stock_undo` says what there should be where, next to the entries as they
are.
List the entries again right before every edit instead of reusing an ID. The edit tool reads the
entry itself and refuses to write (nothing is written) if it changes *while the edit is in
progress*; it cannot know what the listing showed earlier, so an entry that kept its ID but changed
since that listing would receive a correction based on the old view. Both tools rewrite history, so
confirm with the user first.

### "Move the pack that is due first"

1. `stock_entries("Beef")` — the entries with their `entry_id`, location and best-before date
2. `stock_transfer("Beef", 1, "Fridge", entry_id=24)` — move from that entry only; its
   location is the source

### "Add a new recipe from a description"

1. `stock_search("flour")` — find product IDs for ingredients
2. `recipe_create("Banana Bread", "Easy banana bread", '[{"product_id": 3, "amount": 2}, ...]')`
   — create the recipe
3. `recipe_fulfillment("Banana Bread")` — check whether it can be made right away

### "Read records that have no tool of their own"

1. `discover_fields("product_barcodes")` — the fields its records have
2. `entity_list("product_barcodes", query=["product_id=12"])` — only the product's barcodes;
   further conditions narrow it down, `order`, `limit` and `offset` page through a long table such
   as `stock_log`
3. `entity_details("product_barcodes", 3)` — one record with all its fields and userfields

A condition is `field<op>value`, as Grocy's API takes it: `=`, `!=`, `<`, `>`, `<=`, `>=`, `~`
(contains), `!~` (does not contain) and `§` (regular expression). `!=`, `!~`, `<`, `>`, `<=` and
`>=` never match a field without a value (null); ask for `field=null` separately. Grocy itself
ignores a condition such as `id!<3`, cuts a value off at a `{` and reads `%` and `_` after `~`
or `!~` as wildcards; such a condition is refused with what to change, and so is a field the
entity does not have or one named after a word of SQL, such as `group`.

### "Add a product from a scanned barcode"

1. `stock_barcode("4006381333931")` — check whether Grocy knows the barcode already
2. If not: `product_barcode_lookup("4006381333931")` — ask Grocy's barcode lookup plugin, such
   as the Open Food Facts one; Grocy makes the request to the internet and creates nothing
3. Settle the name with the user: names from public databases can be poor or in another
   language. The plugin sets the location and units in the reply; the plugins Grocy ships take
   Grocy's presets for a new product, or else the first location and unit, not data of the item
4. `product_create("Pencil, HB", "Piece", "Office")` — create the product
5. `entity_create("product_barcodes", '{"product_id": 51, "barcode": "4006381333931"}')` — add
   the barcode to it, with the product ID from `product_create`'s reply

The lookup needs a plugin set as `STOCK_BARCODE_LOOKUP_PLUGIN` in Grocy's `config.php`, and a key
whose user may edit master data.

### "These two products are the same"

1. Ask the user which product to keep; printed Grocycode labels of the other one and of its stock
   entries stop working
2. `product_merge_preview("Flour", "Flour 500g")` — what a merge would move to "Flour", and which
   settings and userfields of "Flour 500g" it would delete; nothing is changed
3. When it is refused, show the user what it asks to change first, such as the stock unit or the
   unit conversions of the duplicate, make the change and ask for the preview again
4. Show the preview to the user and ask whether to merge
5. `product_merge("Flour", "Flour 500g")` — merge the second into the first; this cannot be undone

Flows that start from a receipt or a photo are in [Workflows](./workflows.md).

## Times and time zones

Grocy keeps every time as the wall-clock time where it runs, without a time zone, and takes a
time only in that form. The tools follow it:

- **Times returned** are Grocy's local time as Grocy writes them (`2026-12-20 18:00:00`), and
  dates are calendar days (`2026-12-20`). `system_info` (`grocy system info`) names Grocy's
  time zone and its current local time, which says what now, today and yesterday are for that
  Grocy. The one exception is `generated_at` in the calendar summary: the time of this server,
  in UTC and with its offset.
- **Times given** (`tracked_time` of `battery_charge`, `--tracked-time` of `grocy battery
  charge`) are a date and time with a space or a `T`, with or without seconds. Without an
  offset the time is Grocy's local time; with `Z` or an offset such as `+01:00` it is converted
  to Grocy's local time by the rules of Grocy's time zone, so a time before a change to or from
  summer time gets the offset of its own day. A zone name without known rules falls back to
  Grocy's current offset. Any other form is refused, because Grocy would record the current time
  instead, without an error.
- **Dates given** are `YYYY-MM-DD` only, a calendar day in Grocy's time zone.
- **Overdue and due** compare with Grocy's current time, asked from Grocy on every call, never
  with the clock of the machine this server runs on.

## Descriptions

Grocy keeps the descriptions of products, recipes and equipment as HTML from its editor. The
recipe and equipment tools show and take them, and `product_details` shows them, in one of three
formats, chosen with `description_format` (`--description-format` in the CLI):

- **`markdown`**: converted from Grocy's HTML and back, as far as Markdown can say it. Bold,
  lists, links, pictures and tables stay; underline, colours, font sizes and alignment become
  plain text, and an embedded video becomes a link. HTML written into Markdown passes through.
- **`plain`**: plain text. A description given is escaped, and its blank lines and line breaks
  become paragraphs and line breaks.
- **`html`**: Grocy's own value, unchanged both ways.

The MCP tools read and write Markdown by default. The CLI shows plain text and `--json` Grocy's
HTML, and both take Markdown. An update replaces the whole description: to keep formatting that
Markdown cannot say, the description is read as `html` and given back as `html`. A description
stored without any HTML tag, as written through Grocy's API, is shown as it is stored.

Lists show the start of each description as one line of plain text, at most `description_length`
characters (`--description-length` in the CLI, 100 by default); 0 leaves them out. Markdown or HTML
cut short would break, so an excerpt is always plain text. With `full`, `recipe_list`,
`equipment_list`, `grocy recipe list` and `grocy equipment list` show each whole description in the
chosen format. The two tools return Grocy's records, so a description with line breaks stays one
value. The CLI's text output shows a whole description as a block under its item, indented by four
spaces, with a blank line before the next item: the block ends where the next item starts, whatever
the description holds. `--json` returns Grocy's records unchanged unless a length or a format is
given.

`discover_candidates`, `grocy catalog list` and `grocy discover candidates` take a number only,
for the descriptions in their one-line summaries. The entity and catalog tools return Grocy's
records with their HTML unchanged.

## Command line

The command groups:

```bash
grocy stock ...
grocy shopping-list ...
grocy product ...
grocy recipe ...
grocy chore ...
grocy location ...
grocy task ...
grocy meal-plan ...
grocy catalog ...
grocy battery ...
grocy equipment ...
grocy calendar ...
grocy file ...
grocy print ...
grocy discover ...
grocy workflow ...
grocy system ...
grocy entity ...
```

`grocy --help` and `grocy <group> --help` list every command.

`--json`, given before the group, makes every command print one JSON value on stdout:

- the data, for a command that has some, such as the lists, the reports and the workflow commands
- `{"result": "<text>"}` for a command that only has text, such as `stock add`, `stock info` or
  `recipe consume-preview`, with the text it prints without `--json`
- `{"error": "<text>"}` for an error, with exit code 1, or 2 when an argument that should be JSON is
  not, or is not the object or the array of objects that belongs there. A wrong option or a missing
  argument is still reported as text on stderr, with exit code 2.

`product create` that finds similar products and creates nothing prints them as data, with
`"created": false` and exit code 1.

`--url` and `--api-key` override the configured Grocy for one call. `--best-match` takes, for a name
that matches nothing exactly, the one candidate that holds it as whole words or is it with a typo,
instead of refusing it, and says which on stderr:

```bash
grocy --best-match stock consume tomatos 2
# Using "Tomatoes" (40) for "tomatos".
```

A merge cannot be undone, so `product merge` and `product merge-preview` take exact names or IDs
only, also with `--best-match`.

```bash
# Stock and shopping
grocy stock overview
grocy stock info Milk
grocy stock add Milk 2
grocy stock entries Beef
grocy stock transfer Beef 1 Fridge --entry-id 24
grocy stock levels --product-group Dairy
grocy stock by-location --freezer-only
grocy stock usage-stats Milk --days 30
grocy stock search smoked --include-userfields
grocy stock edit-entry 24 --price 2.5 --best-before-date 2026-12-31
grocy stock undo 512
grocy stock undo 512 --whole-transaction
grocy shopping-list view --list-id 1
grocy shopping-list add "Oat Milk" --amount 2 --list-id 2 --note "for breakfast"

# Products
grocy product details "Milk, whole"
grocy product create "Milk, whole" --stock-unit Pack --location Fridge --min-stock-amount 2
grocy product copy "Milk, whole" --name "Oat milk"
grocy product merge-preview "Milk, whole" "Whole milk 1L"
grocy product merge "Milk, whole" "Whole milk 1L"
grocy product barcode-lookup 5000112637922
grocy product list --userfield-set shop_ids --field userfields.shop_ids

# Recipes and chores
grocy recipe list
grocy recipe details "Spaghetti Bolognese"
grocy recipe add-to-shopping-list "Spaghetti Bolognese" --list-id 2
grocy recipe create-by-name "Banana Bread" --ingredients '[{"product":"Flour","amount":2}]'
grocy recipe copy "Spaghetti Bolognese" --name "Vegan Bolognese"
grocy chore overdue
grocy chore execute "Vacuum living room"
grocy chore execute "Water plants" --tracked-time 2026-12-19

# Workflow preview/apply
grocy --json workflow match-products-preview '[{"label":"whole milk","quantity":2}]'
grocy --json workflow stock-intake-preview '[{"label":"whole milk","quantity":2}]'
grocy --json workflow stock-intake-apply '[{"product_id":12,"amount":2}]'
grocy --json workflow shopping-reconcile-preview '[{"product_id":12,"amount":2}]'

# Catalog, planning, and discovery
grocy --json catalog list shopping_lists
grocy --json battery list
grocy --json meal-plan summary --start-date 2026-04-01 --end-date 2026-04-07
grocy --json calendar summary --start-date 2026-04-01 --end-date 2026-04-07
grocy --json discover candidates products milk

# Any entity
grocy entity list stock_log --query product_id=12 --query 'amount>1' --order id:desc --limit 10
grocy --json entity details product_barcodes 3
grocy entity update locations 3 '{"description":"Top shelf"}'
grocy entity set-userfields products 12 '{"notes":"Prefer paprika"}'
```
