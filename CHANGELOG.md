# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.8.0] - 2026-12-26

Five breaking changes, the first three under Changed and the others under Fixed:

- A label that is only a part of a product's name is `ambiguous` in the workflow previews that match
  products, and no longer `matched`.
- `grocy --json` prints JSON for every command. One that has only text prints it as
  `{"result": "<text>"}`.
- `stock_levels` no longer knows `high_churn`; `product_list` filters by any userfield.
- Units, locations and product groups are looked up like other names: a name that fits several is
  refused, digits are an ID, and the ID of a product group that does not exist is an error.
- An update without a field to change is an error, no longer answered as if it had succeeded.

### Changed

- The documented way to run the tests, `uv run --locked pytest -n 8`, runs them in eight processes,
  in about a third of the time on Windows. The `dev` extra gains `pytest-xdist` and `dulwich`
- The integration tests run against the disposable Grocy of the testbed only, and in the `gate`
  workflow, on the newest and the oldest supported Grocy. `uv run --locked pytest
  tests/test_integration.py -m live` runs them; `GROCY_URL` and `GROCY_API_KEY`, which can name a
  household in use, no longer do. The testbed resets its Grocy in a moment instead of 15 seconds
- **Breaking: a label that is only a part of a product's name no longer counts as matched**: with
  "Milk chocolate" as the only product whose name holds "milk", `workflow_match_products_preview`
  and `workflow_stock_intake_preview` gave the label "milk" the status `matched`, and an agent could
  add the wrong product to stock. The status is `ambiguous` now, with the product as the only
  candidate, for the user to confirm. Exact names and barcodes match as before
- **Breaking: `grocy --json` prints JSON for every command**: about half of the commands, such as
  `stock add`, `stock info` and `recipe consume`, ignored `--json` and printed their text. They now
  print it as `{"result": "<text>"}`, the shape in which the MCP tools of the same names give it as
  structured output. A script that reads the text of such a command takes it from `result`, or
  leaves out `--json`. The commands that printed data print the same as before
- **Breaking: `stock_levels` no longer knows `high_churn`**: neither as a filter (`--high-churn` and
  `--no-high-churn` in the CLI) nor in its rows. It is a userfield that one household made for
  itself, and false for everybody else. `product_list` filters by any userfield: with
  `userfields_match` set to `{"high_churn": "1"}` (`grocy product list --userfield-match
  high_churn=1`) it gives the products that `high_churn` kept, and inactive ones, which
  `stock_levels` leaves out
- **A call with many names reads each of Grocy's tables once**: each name was looked up by reading
  the whole table again. `workflow_stock_apply` with 20 consumes by name now sends Grocy 41 requests
  instead of 60, and `recipe_create_by_name` with 10 ingredients 12 instead of 21. In a household
  with 300 products, that is about a twentieth and a tenth of the data
- **Fewer rows are read from Grocy**: `shopping_list_view`, `chore_undo`, `battery_history` and
  `recipe_details` ask for the rows of their list, chore, battery or recipe, and no longer for those
  of all of them
- **MCP tools take a JSON object or array as it is**: `data`, `items`, `actions` and `ingredients`
  of 15 tools, such as `entity_create`, `recipe_create` and `workflow_stock_apply`, took it only as
  a string that holds JSON. They now take the object or array itself too, and their schemas name
  both. A string of JSON works as before. Anything else, such as "null", is refused with the name of
  the parameter, and nothing is done. So is an array that holds something else than objects, which
  `workflow_stock_apply` reported per action, and `recipe_create` failed at after it had created
  the recipe
- **Two checkouts can run the testbed at the same time**: `TESTBED_NAME` names its Compose project
  and container, and `TESTBED_PORT` sets its port. A run from a worktree took down the demo Grocy of
  the main checkout. Without the two variables nothing changes

### Fixed

- **`stock_undo` notices when Grocy's undo changes the wrong part of a stock entry**: when an entry
  is in several parts, such as an opened and an unopened one, the undo of a transfer or an opening
  can take the wrong one, so that opened stock is unopened afterwards or the amounts of both are
  wrong. `stock_undo` (and `grocy stock undo`) said so only when nothing of the right state was left
  at the location. It now also reads the entries before the undo of a transfer or an opening, and
  compares amounts, locations and opened state with what should come of them, also when some was
  consumed or opened since. The note says what there should be at which location, next to the
  entries as they are
- The required check `code scanning passed` no longer fails on every pull request from a fork. The
  `codeql` workflow wrote a comment about suppressions on each pull request, which it may not do on
  one from a fork. It now writes one only when there is something to report
- **Breaking: units, locations and product groups are looked up like every other name**: with units
  "t" and "T", `product_create` with the stock unit "T" (`grocy product create --stock-unit T`) took
  the first of the two; now the one stored exactly as given is taken, and a name that fits several
  otherwise is refused. A name made only of digits is read as an ID, as elsewhere. `stock_levels`
  with the ID of a product group that does not exist answered with an empty list; it is an error
  now, as for a location. The error for an unknown name or ID still lists the valid ones. Spacing
  and the Unicode form of an accented letter no longer matter in these names either, and
  `--best-match` applies to them as to other names
- **Searches find a name whatever way its accents are typed**: "Pâté" with each accent as a
  character of its own, as text copied from a Mac can have it, was found by `stock_info` but not by
  `stock_search`, `catalog_list`, `workflow_match_products_preview`, the userfield filters of
  `product_list` or the `skip_if_present` of a note on the shopping list. All of them now compare
  text as names are compared: ignoring case, spacing and the Unicode form
- **Rounding residue no longer counts as an amount**: with 0.1 and 0.2 of a product on the
  shopping list and 0.3 bought, `workflow_shopping_reconcile_preview` left the second line on the
  list with 0.00000000000000003 instead of removing it, and could call a purchase that fits the list
  exactly `partial`. `stock_transfer` without `from_location` counted a location that holds only
  such a residue, and asked which one to take from. `stock_barcode`, `shopping_list_view`,
  `recipe_details` and the workflow previews printed 0.30000000000000004 for 0.3
- **What is never due is no longer due in the year 2999**: Grocy gives a battery without a charge
  interval the date 2999-12-31. `calendar_summary` with only a start date counted such batteries as
  due in the window, and leaves them out now. `grocy battery list`, `battery details` and `calendar
  summary` showed the date, and say "not scheduled", as `chore_list` does for a chore without a
  schedule. A battery that was never charged has no date in Grocy, and they say "unknown" instead of
  "None". For stock that never expires, `grocy stock entries` and the reply of `stock_edit_entry`
  say "never", as `stock_info` does. The JSON answers keep Grocy's date
- **Breaking: an update without a field to change is an error**: `battery_update`,
  `equipment_update`, `entity_update`, `catalog_update` and `shopping_list_update` without a field
  answered "updated". They are refused now, with a request to give one, and so is `recipe_update`,
  which said "No fields to update." as if it had succeeded. Their commands, such as `grocy battery
  update`, end with exit code 1 then
- **A product planned as a meal is shown by its name**: `meal_plan_list`, `meal_plan_summary` and
  `calendar_summary` named a planned recipe, but gave a planned product only as "product", "entry"
  or nothing. The data of the last two has a `product_name` next to `recipe_name`
- **`grocy calendar summary` names the batteries**, which it listed by ID only, and no longer says
  "due None" for a task without a due date
- **A refused MCP tool call is no longer logged as a crash**: a call that a tool refuses, such as
  one for a name that no product has, wrote a traceback of dozens of lines to the server's log. It
  now writes one line, which names the tool, and the reply is the reason alone, without
  "Error calling tool '...':" before it. The same goes for a configuration that breaks while the
  server runs, such as a key file that is gone. An unexpected error, which is a bug, keeps its
  traceback and that prefix. With `FASTMCP_MASK_ERROR_DETAILS=true` the reason of a refusal reaches
  the client now, too
- **FastMCP 4.2.9 is the oldest version allowed** (before: 3.2.0): with many older ones the server
  did not start with `--allowed-hosts`, or did not check the `Host` header as documented. The
  container image already has it
- **`grocy` says in one line what is wrong with its configuration or a local file**: without a Grocy
  URL or API key, with a URL or a config file that is not valid, and when `grocy file upload` could
  not read its file or `grocy file download` not write to `--output`, it printed a Python traceback
  of about 100 lines, also with `--json`. It now prints one `Error: ...` line, or
  `{"error": "..."}` with `--json`, and still ends with exit code 1. An argument that should be JSON
  and is not also follows `--json` now, with exit code 2 as before
- **`grocy-mcp` says in one line what is wrong with the URL or the config file**: a URL such as
  `http://host:port`, a config file that cannot be read and one in which `grocy` is not a table
  ended its start with a traceback, and the line about a file that is not valid TOML did not name
  the file. Both commands refuse a URL without `http://` or `https://`, without a host or with
  a space in its host before they connect
- **A password in the Grocy URL no longer gets into the log**: with `http://user:password@host`,
  `grocy-mcp` logged the whole URL at every start with `--auth passthrough`, and otherwise when the
  check of the API key failed. It now shows `http://***:***@host`
- **Tool descriptions and help texts say what applies to every Grocy**: `stock_search` said that
  product names are in English and named the userfields of one household, and so did the examples of
  `product_list`, `product_create` and `entity_set_userfields`. They now say in general words what
  the parameters do, such as what `include_userfields` finds
- **Tool descriptions and help texts leave out nothing a caller needs**:
  `workflow_match_products_preview` and `workflow_stock_intake_preview` name the fields an item
  takes (`label`, `quantity`, `unit_text`, `barcode` and `note`), where a guessed one such as `name`
  is refused. What `workflow_meal_plan_shopping_preview` returns is part of its description; it
  never reached an MCP client, and the command had it in the help of `--list-id`.
  `grocy stock --help` shows the whole first sentence of `edit-entry`
- **`product_copy` gives the ID of the copy as a number**: `product_id` in its answer, and in that
  of `grocy --json product copy`, was a string such as "21", next to a `source_id` that is a number
- **A command refuses JSON of the wrong kind before it does anything**: `grocy recipe create` with
  `--ingredients '["Flour"]'` created the recipe and then ended in a traceback, and so did
  `grocy entity update` with `null`, which changed nothing. An array where an object belongs, the
  reverse, or an array that holds something else than objects now ends every command with one line
  and exit code 2
- **A record without fields is refused**: `entity_create` and `catalog_create` with `{}` answered as
  if they had created something, such as "Created locations object with ID 0.", though Grocy creates
  nothing then

## [0.7.0] - 2026-12-25

Two breaking changes, both under Fixed:

- A user ID given for a task, a chore or the userfields of a user is refused when no user has it. An
  API key whose user lacks the permission `USERS_READ` can give only its own user's ID.
- `product_copy` ends in an error, and its command in exit code 1, when the copy could not be
  renamed; `rename_error` is gone from the reply. The copy exists then, and the error gives its ID.

### Added

- **The list of Grocy's users**: `system_user_list` (and `grocy system user-list`) gives the ID,
  display name and username of each user, and nothing else Grocy holds on them, so that
  `chore_execute` can be told who did a chore and `task_create` whom to assign a task to. It is
  offered with every `--toolsets`. The API key's user needs the permission `USERS_READ`
- **`stock_undo` undoes a whole transaction**: a consumed recipe, or one consume that takes from
  several stock entries, is several bookings, and each had to be undone alone. With
  `whole_transaction` (`grocy stock undo BOOKING_ID --whole-transaction`), any one of them undoes
  all that are not undone yet, and the reply lists them with their products. Grocy undoes them one
  by one and can stop in between, for example at a stock entry edited since; the error then lists
  what was undone and what was not. `stock_journal` (and `grocy stock journal`) shows which
  bookings belong to one transaction. A product that a recipe produces is booked apart, and Grocy
  cannot undo that booking
- **`recipe_copy` and `grocy recipe copy` copy a recipe**, such as to make a variation of it: with
  its description, picture, base servings, ingredients, nested recipes and the product it produces,
  under a given name or Grocy's "Copy of ...". An ingredient's setting to round up, which Grocy
  leaves out, is set on the copy. Userfields, meal plan entries and the desired servings are not
  copied, and both recipes name one picture file. When a copy fails part way, the error says
  what to check before copying again
- **`recipe_fulfillment` without a recipe says what can be cooked**: it lists all recipes with their
  ID, those that can be made from stock first, then the others with how many products are missing
  and whether the shopping list covers them, in one call instead of one per recipe. It reaches the
  same verdict as the call for a single recipe, and leaves out the hidden recipes Grocy keeps for
  the meal plan. A recipe without ingredients is marked, as there is nothing to check. `grocy recipe
  fulfillment` does the same; with `--json` it gives Grocy's own records with the names added, whose
  exact comparison can call a recipe short over a rounding residue. The idea comes from James
  Polley's fork
- **Merging a duplicate product into another**: `product_merge` (`grocy product merge KEEP
  REMOVE`) has Grocy move the stock, stock journal, barcodes, unit conversions, recipes, meal plan
  entries and shopping list entries of a product to another one and delete it, which cannot be
  undone. `product_merge_preview` (`grocy product merge-preview`) changes nothing and shows what
  would move, and the settings and userfields that would be deleted and are different on the
  product to keep. Both refuse, with what to change first, what Grocy gets wrong without an error:
  products with different stock units, where it leaves the prices as they are and without a unit
  conversion also turns 500 grams into 500 packs; unit conversions of the duplicate that could
  change those of the product to keep, and a barcode whose amount could change with them; a
  duplicate with child products, which would lose their parent, or that a chore consumes, which
  would fail from then on; and stock for a product set to have none of its own. When Grocy gives no
  answer, the product is looked up again and the reply says whether it was merged. Only exact names
  and IDs are taken, also with `--best-match`. Proposed in James Polley's fork

### Fixed

- **`recipe_fulfillment` says that everything missing is on the shopping list only when it is**:
  Grocy rounds to two decimals for that verdict, so it also counted an ingredient that only needs
  some in stock, or whose shortfall the rounding hides, as covered when no list held it, and as
  covered in a recipe set not to check against the shopping list. `recipe_fulfillment` (and `grocy
  recipe fulfillment`) passed this on; now a list has to hold the ingredient
- **A name in a request can no longer reach another endpoint**: an entity, file group or barcode
  given as text went into the address as it was, so that "tasks?x=1" or "../objects/tasks" passed
  the checks for another name, `entity_update` on "tasks/3?x=" changed task 3, and `file_delete`
  with such a group could delete any object. An entity or file group (also of the commands) now
  takes only ASCII letters, digits, "_" and "-", which refuses a userentity that was given another
  character through the API. A barcode with "?", "#" or "%" is now looked up whole by
  `stock_barcode` (Grocy 4.4.1 still decodes a "%" followed by two hex digits), and one with "/",
  which Grocy cannot look up, is refused. So is a file name whose base64 form has a "/", as some
  with a letter outside ASCII do: Grocy 4.7.1 answered as if the file had been stored or deleted
- **Breaking: a task or chore is assigned only to a user that exists**: Grocy saves any ID as the
  user of a task or chore, so that it belonged to nobody. `task_create` (`assigned_to`) and
  `entity_create` and `entity_update` (`assigned_to_user_id` of tasks; `assignment_config`,
  `next_execution_assigned_to_user_id` and `rescheduled_next_execution_assigned_to_user_id` of
  chores), and their commands, now refuse an ID that no user has, also 0, with an error that names
  it, and write nothing. Null or "" still stands for nobody, and `assignment_config` takes its IDs
  in one string, such as "1,2", now without spaces or leading zeros, with which Grocy never picks
  the user for a chore of the type `who-least-did-first`. An object under a field's name without
  "_id", such as `assigned_to_user`, is refused, as Grocy saved its ID and then failed.
  `entity_set_userfields` on `users` refuses an `obj_id` that no user has. A key whose user lacks
  the permission `USERS_READ` can now give only its own user's ID; any other is refused.
  `chore_execute` and `grocy chore execute` are the exception, as Grocy checks `done_by` itself, for
  every key: they now refuse 0, which Grocy recorded as the key's user, and the error for an unknown
  ID names it and `system_user_list`
- **`stock_undo` says when Grocy did not put the stock back where it was**: the undo of a transfer
  of a whole stock entry, also of one that opening made, brings the entry back at the product's
  default location, and an opened one as unopened, while the reply (also of `grocy stock undo`) was
  only that the booking is undone. It now says what was taken from where and lists the entries as
  they are now, to be corrected with `stock_edit_entry`. It does so too when an entry is left with a
  negative amount, as stock was consumed since, or opened although its opening is undone
- **A failed connection to Grocy is named**: when the network gave no reason, as with most timeouts,
  the error of every tool and command read "Connection failed: ." It now says what it was, such as
  `ReadTimeout`
- **A recipe with 0 servings is no longer called cookable or covered**: `entity_create` and
  `entity_update` can set 0 or nothing as its `base_servings` or `desired_servings`, which Grocy's
  web page does not take. Grocy then has no usable amounts, and `recipe_fulfillment` said that
  everything is in stock, `recipe_consume` said "consumed" without deducting the ingredients, or
  failed with an error, and `recipe_add_to_shopping_list` and `meal_plan_add_to_shopping_list` (and
  their previews) said that stock and the lists cover it. `recipe_fulfillment` now says that such a
  recipe cannot be made, and for one recipe why; `recipe_consume` refuses it and says what to set;
  and the shopping tools order the rest, name the ingredients they could not count, and list them in
  `not_counted` of the previews. The same goes for a recipe or meal that nests such a recipe, if its
  base servings are 0 or not set
- **Breaking: a product copied but not renamed is an error**: when the name was taken, for example,
  `product_copy` gave a normal reply with a `rename_error` in it, which is easy to miss, while
  `grocy product copy` ended in exit code 1. Both now end in an error, as `recipe_copy` does, that
  gives the ID and name of the copy and says to rename it and not to copy again; `rename_error` is
  gone, also from the command's `--json`. When only the answer to the rename is lost, the copy is
  read again, and it is a success if it has the name
- **An object or a list as the value of a field is refused before its record is written**: for
  `"category": {"id": 1}`, for example, `entity_create` gave a database error although Grocy had
  saved the task, so that a second try made a second one, and for `"category": [1]` it reported
  success and the category was missing. This goes for `entity_create`, `entity_update`,
  `entity_set_userfields`, which saved the userfields before such a one, `catalog_create`,
  `catalog_update`, `shopping_list_update`, the ingredients of `recipe_create`, and their commands.
  The error says to give the ID of another record, as in `category_id`

## [0.6.0] - 2026-12-23

One breaking change: `recipe_create_by_name` ends in an error, and its command in exit code 1, when
an ingredient could not be added. The recipe exists then, and the error names what is missing.

### Fixed

- **`stock_undo` says when it removed another amount than the booking's**: Grocy keeps stock added
  with the same details as one entry, and the undo of an add deletes that whole entry. So undoing
  the second of two equal adds of 1 took both away, and undoing an add of 5 of which 2 were
  consumed took 3, while the reply (also of `grocy stock undo`) was only "Undid booking 17". It
  now gives the amount removed, and how to correct it
- **`chore_execute` says when a failed chore was recorded as done**: Grocy records the execution
  before it consumes the chore's product, and keeps it when that fails, such as when too little is
  in stock. `chore_execute` (and `grocy chore execute`) gave only Grocy's error, so that trying
  again recorded the chore a second time. The error now says that it was recorded, and where to see
  whether the product was consumed. `chore_undo` says in the same way when a failed undo was saved
- **`recipe_consume` says when the ingredients are gone although it failed**: Grocy deducts the
  ingredients and then books the product the recipe produces. When that failed, `recipe_consume`
  (and `grocy recipe consume`) gave only Grocy's error, so that trying again deducted them a second
  time. A recipe that produces an inactive product is now refused before anything is deducted, and
  after another failure the error says that the ingredients were deducted
- **A booking is no longer reported as failed when only the automatic shopping list failed**: Grocy
  can add products below their minimum stock to a shopping list after a consume, an open, a lower
  inventory and a change of a product. When that list was deleted, it saves the write and answers
  "Shopping list does not exist", so `stock_consume`, `stock_open`, `stock_inventory`,
  `workflow_stock_apply` and creating or updating a product reported a failure, and trying again
  booked a second time. They now succeed, with a warning about the setting in the log. Grocy does
  not consume a recipe then, and `recipe_consume` names the setting
- **`stock_open` says when Grocy opened units before it failed**: Grocy opens the units and then
  moves them to the default consume location, where the product is set so. When that location was
  deactivated, `stock_open` said that Grocy refused, and trying again opened more. It now says how
  many were opened, `workflow_stock_apply` marks the action as partly applied, and Grocy's reason
  for refusing an open is given, also by `stock_inventory`
- **Breaking: a recipe created without all its ingredients is an error that names them**: when an
  ingredient failed, such as for an unknown field, `recipe_create` (and `grocy recipe create`)
  stopped with Grocy's error and did not say that the recipe existed with the ingredients before
  it, so that trying again made a second one. It now adds the others, and the error names the
  failed ones and says that the recipe exists. `recipe_create_by_name` (and `grocy recipe
  create-by-name`) said so too, but as an ordinary reply, with exit code 0; it is an error now as
  well. Both stop at a server error, and name the ingredients not tried
- **Adding to a product without stock of its own leaves no booking behind**: Grocy writes the
  booking to the journal before it refuses the stock entry of a product set to have no stock of its
  own. `stock_add`, a higher `stock_inventory`, `workflow_stock_intake_apply` and `recipe_consume`
  for a recipe that produces such a product now refuse it before anything is booked.
  `stock_transfer` refuses to move a part of a stock entry such a product still holds, as Grocy
  lost that part

## [0.5.0] - 2026-12-23

Breaking changes, in short: the amounts of products with tare weight handling are net everywhere,
so a caller that sent gross amounts to `stock_add`, `stock_consume`, `stock_inventory`,
`workflow_stock_apply` or `workflow_stock_intake_apply` leaves the container out now; `stock_open`
ends in an error, and its command in exit code 1, when it is refused, and so does
`stock_inventory` when it is only partly carried out or does not reach `opened_amount`; new stock
is refused for a location or store ID that does not exist, and a consume of more than a parent
product's own stock is refused; and the container's user has the group ID 10001 instead of 999,
which matters for a mounted file that only that group may read. Each is described below.

### Added

- **Tool annotations**: every MCP tool says what it does to Grocy through the MCP tool
  annotations. The tools that only read carry `readOnlyHint`, so that a client that approves
  tools by it can let them run without asking; the others carry `destructiveHint` and
  `idempotentHint` as they delete, overwrite or only add. Only `product_barcode_lookup` is
  open-world, since Grocy passes its request on to the internet; the others talk to one Grocy
  only
- **`--allowed-hosts` names the hosts the HTTP transport takes**: on `127.0.0.1`, the default,
  the server answered a request for any other host name with `421 Misdirected Request`, as a
  guard against DNS rebinding, so a reverse proxy on the same machine that passes on its public
  host name was refused, and only FastMCP's own `FASTMCP_HTTP_ALLOWED_HOSTS`, a JSON list, allowed
  it. `--allowed-hosts` (or `GROCY_MCP_ALLOWED_HOSTS`) takes the names comma-separated, with `*`
  and `?` as wildcards, and checks them at any `--host`, also `0.0.0.0` in the container image,
  which otherwise takes any name. `docs/troubleshooting.md` explains the `421` and the `403` a
  browser client can get behind a proxy that ends HTTPS
- **An inventory books the stock it adds with its details**: `stock_inventory` (and `grocy stock
  inventory` and the `inventory` action of `workflow_stock_apply`) takes `best_before_date`,
  `location` or `location_id`, `price`, `purchased_date`, `shopping_location` or
  `shopping_location_id`, and `note`, checked as `stock_add` checks them. They apply to the stock
  entry Grocy adds when the new amount is higher than the current one; without them Grocy uses the
  product's last price and store, its default best-before days (its default days after freezing when
  the location given is a freezer), its default location and today as the purchase date. An
  inventory that lowers the amount or leaves it unchanged does not use them, and the reply says so.
  A location or store ID given must exist, and one that does not is refused, also when the details
  would not be used. The best-before date was proposed in yoktobit's fork
- **One record of any entity, and lists filtered on its fields**: `entity_details` (`grocy entity
  details ENTITY OBJ_ID`) returns one record of any Grocy entity with all its fields and
  userfields, such as a product barcode, a recipe ingredient or a `stock_log` entry. `entity_list`
  takes conditions such as `product_id=12` in `query` (`--query`, repeatable), which Grocy
  combines with AND, and `order`, `limit` and `offset`; `grocy --json entity list` returns the
  records that meet them. A condition that Grocy would refuse or misread, such as `id!<3`, which
  it ignores, or `name~50%`, where `%` is a wildcard, is refused with what to change, and so is
  a field the entity does not have or one named after a word of SQL, such as `group`; a typo
  guard refuses a value that starts with `=`, `<`, `>` or `~`, as in `name==Milk`. `!=`, `!~` and
  the comparisons never match a field without a value (null), as in Grocy. Without conditions
  `entity_list` lists what it listed before. Proposed in James Polley's fork
- **Product details**: `product_details` (`grocy product details`) shows a product's settings,
  barcodes, unit conversions and stock, each item it refers to by name and ID: its product group,
  default location, consume location and store, its parent product or its child products, its
  four quantity units, min stock amount, due type and default days, its settings for stock,
  minimums and freezing, its barcodes with their unit, amount and store and its own unit
  conversions. For an active product it adds the amount in stock and opened, the next due date
  and the stock value, for a parent each with its active child products, the last and average
  price and when it was last purchased and used. `--json` gives the same as data, the stock under
  `stock`, null for an inactive product. The description is in `description_format`, as in
  `recipe_details`. Proposed in James Polley's fork
- **A store by name**: `stock_add` (and `grocy stock add`) takes the store (shopping location) as
  `shopping_location` (`--shopping-location`), a name or an ID, beside `shopping_location_id`, as
  it takes `location` beside `location_id`. Only an exact name is taken, and any other is refused
  with the closest stores; a store given both ways is refused. `entity_list` with
  `shopping_locations` lists the stores
- **Barcode lookup**: `product_barcode_lookup(barcode)` (and `grocy product barcode-lookup`)
  asks Grocy's external barcode lookup plugin, such as the Open Food Facts one, what it knows
  about a barcode Grocy does not have: the name and image URL, with the location and units the
  plugin sets, by name; the plugins Grocy ships take them from Grocy's presets for a new
  product, or else the first location and unit, which the reply then says. Grocy makes the
  request to the internet, so the tool is marked open-world; it always sends `add=false`, so
  nothing is created, and leaves creating the product to `product_create` and adding the
  barcode to `entity_create`. A plugin that fails, such as on a connection error, is reported
  as failed, and a plugin name in Grocy's config that names no plugin is reported as such. It
  is in the `product` and `stock` toolsets

### Changed

- **`stock_info` names the product by ID and its parent**: `stock_info` (`grocy stock info`)
  names the product as `[id] name` and, for a child product, its parent product
- **The stock journal names where a booking was, its price and its store**: each line of
  `stock_journal` (and `grocy stock journal`) gives the location, the price per stock unit and
  the store of the booking by name, where Grocy recorded them, as in
  `[79] Milk — purchase 3 — Fridge, price 1.5 each, store Farmers Market — 2026-12-23 02:47:26`;
  a location or store deleted since shows its ID. Grocy 4.4.1 records no store for a consume.
  `grocy --json stock journal` adds `location_name` and `shopping_location_name` to each entry.
  The locations and the stores are read once per call, and only when a line refers to one
- **CI deletes the cache of a closed pull request**: the `cache cleanup` workflow deletes the
  GitHub Actions cache entries of a pull request when it is closed. No other run can read them, and
  they were almost half of the repository's cache, which was past its limit. GitHub itself removes
  the entries that are no longer accessed
- **The container image installs into a virtual environment built by uv**: the dependencies
  `uv.lock` pins and the package are in `/opt/venv`, put there by the uv the lock pins, so pip no
  longer runs as root into the image's system Python. The group of the user `grocy` is now 10001,
  like its user ID, instead of 999. The image builds faster, most of all for `linux/arm64`, and
  a change under `src/` no longer installs the dependencies again

### Fixed

- **A parent product's stock counts its child products**: Grocy's own amount of a parent product
  leaves out the stock of its child products. `stock_overview` showed such a parent with only its
  own amount and left it out when that was 0, and `stock_info` and `stock_barcode` (and the
  commands of the same names) said 0 in stock while its children held stock. They now give the
  amount with the child products and the parent's own beside it; `stock_info` and `stock_barcode`
  list each active child's own stock in its unit and say when a child in another unit makes the
  total depend on a unit conversion, and `stock_info` gives the next best-before date of the
  children's stock too. Adopted from Graeme Foster's fork
- **The meal-plan and recipe shopping count a parent product's stock once**: a parent's stock
  holds its child products', and a parent and its child needed together each counted on all of
  it, so the list came out short, with only a warning. A meal before the window that needed the
  parent did not hold back the child's stock either. The stock is now shared out once: a child's
  need draws on its own stock, the parent's on its own and then on what the children leave, the
  meals before the window first; a parent needed before the window takes what the window's
  children need only when nothing else is left. Each product's entry in `products` gives the
  stock its meals can count on as `available`; a child in another unit than its parent with no
  unit conversion gets a warning, since its stock counts for the parent as it is, as in Grocy
- **A ticked shopping-list line is named only when it matters**: the meal-plan and recipe
  shopping warned that a ticked line counts as bought even when stock alone covered the need.
  The warning now comes only when the ticked lines keep something from being ordered
- **An ID sent as a JSON number is taken**: every MCP parameter that takes a name or an ID
  (`product`, `location`, `from_location`, `to_location`, `product_group`, `recipe`, `chore`,
  `battery`, `equipment`, `stock_unit`), and the locations in the actions of
  `workflow_stock_apply` (and `grocy workflow stock-apply`), refused a number such as `5` with
  "Input should be a valid string", although agents often pass an ID back as a number after a
  list. A whole number, also as `5.0`, now means its digits, and the parameters say in their
  schema that they take a string or an integer; `true` and `false` are still refused, also as a
  recipe ingredient's product, which took them as the names "True" and "False". Reported in
  Mohammad Abaeiani's fork
- **Breaking: new stock is booked only to a location and store that exist**: Grocy checks the
  location of added stock only when no best-before date is given and never checks the store, so
  `stock_add` and `workflow_stock_intake_apply` (and their commands) stored an unknown `location_id`
  (also a `location` given as digits) or `shopping_location_id` as a reference to nothing. They now
  look up a location or store ID given before writing, and refuse one that does not exist with an
  error naming the ID and the tool that lists them; `workflow_stock_intake_apply` checks the IDs of
  all its items before it adds anything
- **The testbed jobs no longer fail on a rate limit of ghcr.io**: the gate's testbed jobs failed
  at the first `retry-after` that ghcr.io answered a pull of the demo Grocy image with, which
  neither `docker pull` nor `docker compose pull` waits for. They now try a failed pull again
  three times, waiting 10, 30 and 60 seconds, and log in with the workflow's token first
- **The stock journal marks undone bookings**: `stock_journal` (and `grocy stock journal`) showed
  a booking that had been undone like any other. Its line now says "(undone)". `grocy --json stock
  journal` also listed bookings made in the same second oldest first, so that its limit of 50
  entries could drop the newest of them; it now orders them by booking ID, as the text does
- **Breaking: products with tare weight handling are booked in net amounts**: Grocy reads the amount
  of an add, of a consume and of an inventory of such a product as a gross weight, container
  included, while it reports its stock net. `stock_consume` was refused or took the wrong amount,
  `stock_add` was refused or booked the stock and the tare weight less than given, and
  `stock_inventory` was refused or set the wrong amount; `workflow_stock_intake_apply` and
  `workflow_stock_apply` (and the commands of all of them) did the same. Every amount they take is
  now net: a consume tells Grocy so, an inventory adds the tare weight, and an add adds the
  product's stock and tare weight, read just before. Grocy cannot open such a product, so
  `stock_open` now says so without asking Grocy, and an inventory refuses an `opened_amount` above 0
  for one
- **Breaking: a refused open is an error**: `stock_open` reported a refused open, for too little
  unopened stock, a product with tare weight handling or a refusal by Grocy, as an ordinary reply,
  so `grocy stock open` exited 0 and the MCP tool's result did not show an error. It now raises a
  validation error with the same message; nothing is opened, as before
- **Breaking: an inventory that is only partly carried out is an error**: `stock_inventory` reported
  an `opened_amount` it did not reach, or a step that failed after the new amount was booked, as an
  ordinary reply, so `grocy stock inventory` exited 0 and the MCP tool's result did not show an
  error. It now raises a validation error with the same message, which says what was written
- **The help says which units Grocy takes first**: the help of `stock_consume` and
  `stock_inventory` and the reply of a lower inventory said opened units go first, but Grocy takes
  those at the product's default consume location before any other, where the product has one
- **Breaking: a consume of more than a parent product's own stock is refused**: Grocy checks the
  amount against the stock with the child products but takes only the parent's own, so
  `stock_consume` (and `grocy stock consume` and the `consume` action of `workflow_stock_apply`)
  said "Consumed 5" when 1 was taken. It now consumes nothing and says how much the parent holds of
  its own
- **An API key with a stray space or line break is no longer printed**: such a key cannot be sent
  to Grocy, and the error about it quoted the key, on stderr of the CLI and the server and, with
  `--auth passthrough`, in the server's log for a caller's key. The key is now refused without
  naming it. One with a character outside ASCII ended in a traceback, and with `--auth passthrough`
  in a `500`, which is a `401` now

## [0.4.1] - 2026-12-21

### Changed

- **Dependencies are locked with the uv the lock pins**: `AGENTS.md` and `CONTRIBUTING.md` say
  `uv run --frozen --only-group ci uv lock` after a dependency change instead of `uv lock`, which
  runs whatever uv is installed and, when that one is older, rewrites the lock's format besides
  the change

### Fixed

- **The one-step shopping commands no longer speak of a preview**: when a list line changed while
  `meal_plan_add_to_shopping_list` or `recipe_add_to_shopping_list` (and their commands) wrote,
  the error said it changed "since the preview", to "preview again" and not to send applied
  actions again, though the caller saw no preview and sends no actions. It now says the line
  changed while the amounts were being written, names what was already added, and to run it again,
  which counts what the lists hold then; for a recipe that does not count the lists, to check the
  list first, as a second run adds all of it again. The warning about ticked-off lines ends with
  "work it out again"

## [0.4.0] - 2026-12-21

Breaking changes, in short: the MCP tools are named like the CLI commands, without the `_tool`
suffix; the CLI groups are singular and their commands and options have the tools' names; the
catalog takes Grocy's entity names on both sides; and `recipe_add_to_shopping_list` works out the
amounts itself and takes a list. The entries below set the old names beside the new ones; there
are no aliases.

### Added

- **Stock views on the command line**: `grocy stock levels` (every active product with its stock,
  those at 0 included; `--product-group`, `--high-churn/--no-high-churn`, `--location`),
  `grocy stock by-location` (what is stored where; `--location`, `--freezer-only`) and
  `grocy stock usage-stats PRODUCT [--days 90]`, as the tools of the same names have them;
  `--json` gives the tool's data. `grocy stock search --include-userfields` also matches userfield
  text, and with `--json` names the userfields that matched in `matched_userfields`
- **Stock corrections on the command line**: `grocy stock edit-entry ENTRY_ID` changes the amount,
  dates, price, location or opened state of one entry (`--open/--no-open`), and
  `grocy stock undo BOOKING_ID` reverses a booking, as `stock_edit_entry` and `stock_undo` do
- **The rest on the command line**: `grocy recipe create-by-name` takes the ingredients by product
  name, and `grocy entity set-userfields ENTITY OBJ_ID DATA` sets userfield values, as the tools of
  the same names do. Every tool now has a command of the same name
- **Previewing a recipe's shopping**: `recipe_add_to_shopping_list_preview` (and
  `grocy recipe add-to-shopping-list-preview`) shows what `recipe_add_to_shopping_list` would put
  on a list, with how each product's amount came about, and writes nothing; its actions can go to
  `workflow_meal_plan_shopping_apply`, all or some

### Changed

- **`SUPPORT.md` says where to get help**, as GitHub presents it: troubleshooting first, then bugs,
  ideas and questions as issues, and vulnerabilities through `SECURITY.md`. What it held before
  moved by reader: what callers rely on, the versioning rule and the supported Python and Grocy
  versions to `docs/compatibility.md`, and the release steps, the rehearsal and the settings a
  release needs to `RELEASING.md`. The pages that named the project by its old name use
  `grocy-mcp-ng`; the command `grocy-mcp`, the config folder and the forks' names keep theirs
- **Breaking: MCP tools are named like the CLI commands**, singular, noun first and without the
  `_tool` suffix: `stock_add_tool` is now `stock_add`, `shopping_list_view_tool`
  `shopping_list_view`. Beyond the suffix these change:

  | Before | Now |
  | --- | --- |
  | `stock_product_info_tool`, `stock_barcode_lookup_tool`, `stock_entry_edit_tool` | `stock_info`, `stock_barcode`, `stock_edit_entry` |
  | `products_list_tool`, `locations_list_tool`, `recipes_list_tool` | `product_list`, `location_list`, `recipe_list` |
  | `chores_list_tool`, `chores_overdue_tool`, `tasks_list_tool` | `chore_list`, `chore_overdue`, `task_list` |
  | `batteries_list_tool`, `batteries_due_tool`, `batteries_overdue_tool` | `battery_list`, `battery_due`, `battery_overdue` |
  | `recipe_add_to_shopping_tool`, `meal_plan_shopping_tool` | `recipe_add_to_shopping_list`, `meal_plan_add_to_shopping_list` |
  | `shopping_list_add_missing_tool` | `shopping_list_add_below_min_stock` |
  | `describe_entity_tool`, `userfields_set_tool` | `discover_describe`, `entity_set_userfields` |

  `task_create` takes `assigned_to` instead of `assigned_to_user_id`, and `meal_plan_add` `type`
  instead of `meal_type`. `--toolsets` has one set per command group: `stock`, `product`,
  `location`, `shopping-list`, `recipe`, `meal-plan`, `chore`, `task`, `battery`, `equipment`,
  `calendar`, `file`, `print`, `catalog`, `workflow` and `entity`; the `discover` and `system`
  tools are in `core`, which is always on. `stock` also brings the product and location tools
  and the stock workflows, `shopping-list` the tools that put a recipe or the meal plan on a list
  and the shopping workflows, `meal-plan` its shopping workflows. Client settings that name
  tools, such as an allowlist entry `mcp__grocy__stock_add_tool`, need the new names
- **Breaking: CLI groups are singular and the CLI names match the tools**: groups, commands
  and options take the names of the tools and their parameters:

  | Before | Now |
  | --- | --- |
  | `grocy products`, `locations`, `shopping`, `recipes` | `grocy product`, `location`, `shopping-list`, `recipe` |
  | `grocy chores`, `tasks`, `batteries`, `files` | `grocy chore`, `task`, `battery`, `file` |
  | `shopping add-missing` | `shopping-list add-below-min-stock` |
  | `recipes add-to-shopping`, `recipes preview` | `recipe add-to-shopping-list`, `recipe consume-preview` |
  | `meal-plan shopping` | `meal-plan add-to-shopping-list` |
  | `discover search`, `discover describe-entity` | `discover candidates`, `discover describe` |
  | `--from`, `--to` (`meal-plan`, `calendar summary`, the meal-plan workflow) | `--start-date`, `--end-date` |
  | `product create --unit --group --best-before-days --min-stock` | `--stock-unit --product-group --default-best-before-days --min-stock-amount` |
  | `chore create --period --interval` | `--period-type --period-interval` |
  | `location create --freezer` | `--is-freezer` |
  | `task list --done`, `task create --due --assign` | `--show-done`, `--due-date --assigned-to` |
  | `battery create/update --interval-days` | `--charge-interval-days` |
  | `file download --picture --width --height` | `--force-picture --best-fit-width --best-fit-height` |
  | `entity manage ENTITY ACTION --id --data` | `entity create ENTITY DATA`, `entity update ENTITY OBJ_ID DATA`, `entity delete ENTITY OBJ_ID` |
- **Breaking: the catalog takes Grocy's entity names, the same on both sides**:
  `grocy catalog list shopping_lists` instead of `shopping-lists`, which the CLI alone accepted
  (and `shopping_lists` it refused). The catalog tools take only the nine catalog entities, as the
  CLI did; products, recipes, chores, locations and tasks have tools of their own. An unknown
  entity is refused with the list of catalog entities, by `catalog_details` too, which passed any
  name to Grocy
- **Breaking: a recipe's shopping is worked out here and goes to any list**:
  `recipe_add_to_shopping_list` (and `grocy recipe add-to-shopping-list`) takes `list_id`
  (`--list-id`, default 1). It no longer calls Grocy's "put missing products on shopping list",
  which puts new lines on list 1 only and checks each ingredient row alone. The ingredients are
  added up per product at the recipe's desired servings, nested recipes included, and netted once
  against stock and all shopping lists, as `meal_plan_add_to_shopping_list` does: a product in two
  rows is ordered once for both, an open line on the list is raised instead of a second one added,
  and a second run adds nothing. A recipe set in Grocy not to check against the shopping list
  orders its whole shortfall each run, as before. The amounts can differ from those of Grocy's
  button

### Fixed

- **The version is reported**: MCP clients were told FastMCP's version as the server's, since
  none was given. They now get the version of grocy-mcp-ng, which `grocy --version` and
  `grocy-mcp --version` print as well, as the bug report template asks

## [0.3.0] - 2026-12-20

Breaking changes, in short: the project is published as `grocy-mcp-ng`, on PyPI and as the image
`ghcr.io/mfrnd/grocy-mcp-ng`; the HTTP transport needs `--auth` and listens on `127.0.0.1` by
default; names must be exact; `recipe_consume_tool` refuses a recipe with short ingredients;
`recipes_list_tool` returns records instead of text; a description given is Markdown by default;
the equipment tools no longer take `battery_id`; and Python 3.11 is no longer supported. Each is
described below.

### Added

- **Product creation**: `product_create_tool` (and `grocy products create`) creates a complete
  product in one call (name, stock unit and default location by name or ID and checked to exist,
  optional group, best-before days, minimum stock and userfields) and returns near-duplicate
  candidates instead of creating unless `force` is set
- **Shopping list notes**: `shopping_list_add_tool` (and `grocy shopping add`) accepts a note-only
  line without a product and an optional `skip_if_present` that does nothing when the product or
  identical note is already listed; the shopping list view shows note-only lines
- **Batch stock actions**: `workflow_stock_apply_tool` (and `grocy workflow stock-apply`) applies a
  mixed list of consume, open, inventory and transfer actions in order; a failing action does not
  abort the others and every action gets its own result
- **Usage summary**: `stock_usage_stats_tool(product, days=90)` returns purchases (count, amount,
  dates, spend, average price), consumes (spoiled kept apart), opens, average daily use, median and
  last gap in days between events, days since the last movement and current stock. The window
  ends at Grocy's own current time, as the journal is in Grocy's local time
- **Finding products by userfield content**: `stock_search_tool` takes `include_userfields` (matches
  userfield text incl. URL-decoded store links and says which field matched);
  `products_list_tool` takes `userfields_match` (comma-separated token, whitespace trimmed) and
  `userfields_contains` (substring)
- **Correcting stock**: `stock_entries_tool` (and `grocy stock entries`) lists a product's entries
  with entry IDs, `stock_entry_edit_tool` changes amount, dates, price, location or opened state of
  one entry, and `stock_undo_tool` reverses a booking (the ID shown in `stock_journal_tool`)
- **Consuming from a location**: `stock_consume_tool` (and `grocy stock consume`) takes optional
  `from_location` and `spoiled`; consuming from a location that holds too little consumes nothing
  and lists where the stock is
- **Stock by location**: `stock_by_location_tool` lists what is stored where (product name, amount,
  unit; optional location and `freezer_only`); `stock_product_info_tool` shows the locations that
  hold the stock and labels `Location` as the default location; `stock_levels_tool` takes an
  optional `location` filter
- **Price and details when adding stock**: `stock_add_tool` (and `grocy stock add`) and the items of
  `workflow_stock_intake_apply_tool` accept optional `price` (per stock unit), `best_before_date`
  (YYYY-MM-DD), `location_id`, `purchased_date` and `shopping_location_id`; `stock_add_tool` also
  accepts a location by name or ID via `location`, and a `note` (`--note`) stored on the new
  stock entry. The note is adopted from Nikos Koukis's fork
- **Bulk product read**: `products_list_tool` (and `grocy products list`) returns every product with
  its `userfields` in one request, with optional `fields` (e.g. `userfields.bilkatogo_ids`) and
  `userfields_set` filters
- **Stock levels**: `stock_levels_tool` lists all active products including those at 0 stock, with
  stock unit and default location, filterable by product group or `high_churn`
- **Userfields tool**: `userfields_set_tool` writes Grocy custom userfield values via
  `PUT /api/userfields/{entity}/{objectId}`, since the generic `/objects` endpoint rejects
  userfield keys
- **Container image**: `ghcr.io/mfrnd/grocy-mcp-ng` for `linux/amd64` and `linux/arm64`, running the
  server over streamable HTTP on port 8000 as a non-root user, with `--auth passthrough`. It is
  published from `main` (`latest`, `sha-<commit>`) and from `v*` tags (`X.Y.Z`, `X.Y`). It runs
  Python 3.15 on a base pinned by digest, installs exactly the runtime dependencies `uv.lock` pins
  (hash-checked), and is built with the uv and the hatchling that `uv.lock` pins, also hash-checked;
  the installed package carries the `LICENSE`. The gate builds it for both architectures and
  smoke-tests it on every pull request
- **Testbed**: the `testbed/` package validates real Grocy workflows end to end, through the CLI
  and MCP, against a disposable demo Grocy (`ghcr.io/linuxserver/grocy`, pinned by digest, started
  with Docker Compose). It gives that Grocy a real API key (`TESTBED_GROCY_API_KEY`), written into
  its database, and checks that Grocy accepts it and refuses any other before seeding a
  deterministic household. Scenarios bring frozen receipt, pantry and recipe fixtures with golden
  normalized JSON, confirmations and expected outcomes. The gate runs the deterministic `pr` suite,
  on the newest Grocy and on the oldest supported one (4.4.1, `TESTBED_GROCY_IMAGE`);
  the provider-backed `nightly` and `release` suites are run by hand
- **Code scanning**: CodeQL runs the `security-and-quality` queries on the Python code and the
  GitHub Actions workflows for every pull request, every push to `main` and weekly, and reports
  one `code scanning passed` check that every merge to `main` requires. It fails on any finding
  that nothing suppresses; a suppression is a `# codeql[py/rule-id] reason` comment where the
  finding is, which `tools/suppressions.py` checks in the gate's `lint` job. A pull request that
  touches a suppression gets a review thread and a summary comment, and on `main` the Security tab
  lists every suppression as a dismissed alert with its reason. The scripts in `tools/` are adopted
  from mfrnd/KeePassGate without its C# support. `CONTRIBUTING.md` has the rules under "Code
  scanning"
- **Type checking**: mypy (a dev dependency, configured in `pyproject.toml`) checks `src`, `tests`,
  `testbed` and `tools` as the gate's `types` job
- **Dependency updates**: Dependabot proposes one grouped pull request a week per ecosystem for
  `uv.lock` (lock file only), the commit-pinned actions, the Dockerfile's python base and the
  testbed's demo Grocy; a version update waits until the release is seven days old
- **Security policy**: `SECURITY.md` says where a vulnerability is reported (in private, through
  GitHub's vulnerability reporting for this repository), which versions get fixes, and what is
  already known. The "New issue" page links to it
- **Line endings**: `.gitattributes` stores and checks out every text file with LF on every
  platform, and `.editorconfig` gives editors the same defaults (UTF-8, LF, final newline,
  indentation)
- **Grocy version check**: a tool that needs a newer Grocy than the oldest supported one checks
  the connected Grocy's version first and fails with "... needs Grocy X.Y.Z or newer; the
  connected Grocy is ..." instead of a bare "Not found". A version found new enough is
  remembered per Grocy for the life of the server; an older one is asked again on the next call
- **Copying a product**: `product_copy_tool(product, name=None)` (and `grocy products copy`) copies
  a product's definition and its product-specific unit conversions into a new product (Grocy 4.7.1
  or newer), and renames the copy when a name is given. Stock, barcodes and userfields are not
  copied. When the rename fails, the copy is kept and the reply names it, so it is renamed rather
  than copied again
- **`GROCY_API_KEY_FILE`**: the API key can come from a file that holds only the key (a trailing
  newline is ignored); setting it together with `GROCY_API_KEY` is refused. The MCP server logs
  at start which source provided the key, never the key
- **Key check at start**: over stdio and with `--auth shared`, the MCP server checks the API key
  against Grocy (`GET /api/user`) before it answers a client, and exits with one line on stderr
  naming the cause when the key is missing or refused or Grocy cannot be reached. On success it
  logs the Grocy user and version, never the key
- **Pass-through for HTTP** (`--auth passthrough`): the server holds no Grocy API key, and each
  request carries its caller's own as `Authorization: Bearer <key>`. Every request is checked
  with Grocy; one without a key Grocy accepts gets `401` with `WWW-Authenticate: Bearer`. A key in
  `GROCY_API_KEY`, `GROCY_API_KEY_FILE` or the config file refuses to start. The container image
  runs in this mode by default
- **`GET /healthz`** over HTTP answers `200` without authentication and without calling Grocy
- **How far ahead counts as due**: `stock_expiring_tool` takes `days` and `grocy stock expiring`
  takes `--days`; without it, Grocy's default of 5 days applies
- **Chore schedules**: `chore_create_tool` takes `period_type` (`manually`, `hourly`, `daily`,
  `weekly`, `monthly`, `yearly`, `adaptive`), `period_interval`, `weekdays`, `day_of_month`,
  `start_date` and `description`, and `grocy chores create` takes the same as `--period`,
  `--interval`, `--weekday` (repeated), `--day-of-month`, `--start-date` and `--description`
- **Grocy's time zone in the system info**: `system_info_tool` (and `grocy system info`, with
  `--json` as `timezone` and `time_local`) shows Grocy's time zone and current local time, the
  zone all of Grocy's times are in and what now, today and yesterday are for that Grocy
- **Description formats**: the recipe and equipment tools show and take descriptions as
  `markdown`, `plain` or `html`, chosen with `description_format` (`--description-format` in
  the CLI). Grocy keeps them as HTML; Markdown and plain text are converted both ways, as far as
  they can say it (the new `markdownify` dependency reads the HTML, `markdown-it-py` writes it).
  The MCP tools read and write Markdown by default; the CLI shows plain text, and `--json`
  Grocy's HTML
- **Description length in lists**: `recipes_list_tool`, `equipment_list_tool` and
  `discover_candidates_tool` take `description_length`, and `grocy recipes list`, `equipment
  list`, `catalog list` and `discover search` take `--description-length`: the most characters of
  each description shown, as one line of plain text, 100 by default; 0 leaves them out. For
  recipes and equipment, `full` shows each whole description in the chosen format, in the CLI's
  text output as an indented block under its item
- **`--best-match`** for the CLI: a name that matches nothing exactly resolves to the one candidate
  that holds it as whole words ("milk" in "Whole milk") or is it with a typo, word for word and with
  the same numbers ("tomatos" for "Tomatoes"), said on stderr as it is taken, before the command
  acts on it (`Using "Tomatoes" (40) for "tomatos".`), and only when no other candidate comes close.
  A name inside a longer word ("tea" in "Steak", "milk" in "Milkshake" or "Milk-chocolate"), short
  words spelt alike ("peas" and "Pears"), another number or code ("Ibuprofen 400mg" and "Ibuprofen
  200mg", "Battery AAA" and "Battery AA"), a typo of one word of a longer name ("chiken" and
  "Chicken soup"), or a second close candidate ("tomato" against "Tomatoes" and "Tomato sauce") are
  refused as without the option
- **Ranked search**: `discover_candidates_tool` (and `grocy discover search`) ranks candidates
  by name: exact, then names that start with the query, names with a word that starts with it,
  names that hold it, and names spelt nearly like it; then items that hold it in another field.
  Each candidate's `match` says which. The MCP server's instructions state the name rule
- **Meal-plan shopping preview/apply**: `workflow_meal_plan_shopping_preview_tool` (`grocy
  workflow meal-plan-shopping-preview`) works out what the planned meals need beyond stock and
  the shopping lists and writes nothing; `workflow_meal_plan_shopping_apply_tool` (`grocy workflow
  meal-plan-shopping-apply`) writes the confirmed actions exactly and refuses one whose line
  changed since the preview. The contract is in `docs/workflows.md`
- **When a chore or task was done**: `chore_execute_tool` takes `tracked_time` (`grocy chores
  execute --tracked-time`) and `task_complete_tool` takes `done_time` (`grocy tasks complete
  --done-time`), so a chore done yesterday advances its schedule from yesterday. They take a time
  as the battery tool does, and a chore also a date alone; any other form, which Grocy would
  replace with the current time without an error, is refused
- **Toolsets**: `--toolsets` (or `GROCY_MCP_TOOLSETS`) limits the MCP server to the named sets
  of tools, such as `stock,shopping,recipes`, for clients that cope badly with about 100 tools;
  system information and the discover tools are always on, and all tools are offered when it is
  unset. An unknown name stops the server at start. The sets are listed in the README
- **Moving one stock entry**: `stock_transfer_tool` takes `entry_id` (`grocy stock transfer
  --entry-id`), as `stock_entries_tool` lists it, to move stock from that entry only, such as the
  pack due first; its location is the source. An entry that is gone, holds too little, is not
  in a given `from_location` or shares Grocy's `stock_id` with another entry there, which Grocy
  would move together, is refused. Adopted from Nikos Koukis's fork

### Changed

- `stock_product_info_tool` also returns stock unit, location, and unopened/opened amounts
- `stock_inventory_tool` (and the `inventory` batch action) names the locations that lost stock on a
  decrease and explains how Grocy picks units (opened first, then earliest best-before, then
  earliest purchase date, regardless of location); the tool description points to
  `stock_consume_tool` with `from_location` for taking from a specific location
- `stock_inventory_tool` (and `grocy stock inventory --opened-amount`) takes an optional
  `opened_amount` and always reports the resulting unopened/opened split; Grocy removes opened
  units first on a decrease, so missing opened units are opened afterwards (Grocy cannot un-open)
- The descriptions of `stock_entries_tool`, `stock_entry_edit_tool` and `stock_undo_tool`, and a
  usage example, say that stock entry IDs are not stable (transfers, inventory, opening, undo and
  edits can replace or split entries) and that entries should be listed again before editing
- `stock_journal_tool` lists bookings made in the same second newest-first (ties are broken by
  booking ID, which also keeps the newest 50 when many share a second) and marks spoiled consumes
  with `(spoiled)`
- `entity_create_tool` / `entity_update_tool` / `entity_delete_tool` reject read-only views such as
  `stock` up front, pointing to the `stock_*` tools, and the entity tool descriptions list which
  entities are read-only
- `entity_create_tool` and `entity_update_tool` translate Grocy constraint errors (missing required
  field, duplicate, unknown ID) into short messages instead of returning raw SQL errors
- `entity_update_tool` rejects a `userfields` key up front and points to `userfields_set_tool`
- `stock_open_tool` returns a clear message (product, unopened and opened amounts) instead of a raw
  API error when there is not enough unopened stock
- A stock row without `product_id` now raises `KeyError` instead of being summed under the key
  `None`
- **Python versions**: supported are Python 3.12 to 3.15; 3.14 and 3.15 are new. The gate runs the
  tests on all four, and lint, types and the build on 3.12
- **Breaking: the project is published as `grocy-mcp-ng`**: on PyPI (`uv tool install
  grocy-mcp-ng`), since the `grocy-mcp` package there is the original project's and lacks this
  fork's changes, and as the container image `ghcr.io/mfrnd/grocy-mcp-ng`; the repository is renamed
  from `mfrnd/grocy-mcp` to `mfrnd/grocy-mcp-ng`, whose old address GitHub redirects. The image
  `ghcr.io/mfrnd/grocy-mcp` gets no updates. The commands `grocy` and `grocy-mcp`, the import name
  `grocy_mcp` and the config folder keep their names, so the package cannot be installed beside the
  original's in one environment
- **README**: rewritten around what a first-time reader needs: what the project is, the
  requirements, install, configure, and the three ways to use it (MCP client, CLI, container). It
  explains the HTTP auth modes and warns that `--auth shared` does not authenticate its callers, so
  whoever reaches the port can use every tool with the server's Grocy API key, and names the
  original project and the forks whose work is adopted here. Its container section says that the
  image holds no Grocy API key by default and each caller sends its own. The reference material
  moved to pages under `docs/`: usage examples, workflows, container image, troubleshooting. The
  tool count is corrected to about 100
- **Docs**: the README, `CONTRIBUTING.md` and the issue templates no longer address the reader
  directly
- **License**: the copyright notice gains a second line, "grocy-mcp contributors", below the
  original author's, which is unchanged. The package metadata names "grocy-mcp contributors" as
  its authors
- **Version**: set in one place, `pyproject.toml`. The unused `grocy_mcp.__version__`, a second
  copy to keep in step by hand, is removed; `importlib.metadata.version("grocy-mcp-ng")` gives the
  installed version. A release sets it with `uv version`, and `SUPPORT.md` states the versioning
  rule: while the version is `0.x.y`, a breaking change raises the minor version
- **Development**: dependencies are locked in `uv.lock`. Set up with
  `uv sync --locked --extra dev` and run the tools with `uv run --locked`, so every checkout uses
  the same versions. CI takes its uv from `uv.lock` too, where it is locked as the `ci` group
- **CI**: the `gate` workflow replaces `ci.yml`. It installs exactly `uv.lock` and runs lint and
  the format check (over `src`, `tests`, `tools` and `testbed`), types, the tests on every
  supported Python, the deterministic testbed suite, the build and the container image, and
  reports one `gate passed` check, which every merge to `main` requires
- **Contributing**: a pull request template, and `CONTRIBUTING.md` gives the rules for landing a
  change: pull requests against this repository's `main`, one at a time and complete, green
  `gate passed` and `code scanning passed`, merge commits only on a branch rebased onto `main`,
  the form of commit messages, how work adopted from another fork is committed and credited, and
  that tests check behaviour, not a restated setting, a document's wording or an argument passed
  through to a mock
- **Agent instructions in AGENTS.md**: the instructions for coding agents moved from `CLAUDE.md`
  to `AGENTS.md`, which Codex, Kiro, GitHub Copilot and others read. `CLAUDE.md` now only imports
  it for Claude Code. `AGENTS.md` also gives the pull request rules in short, and points to the
  tree where it used to repeat tool counts and a file list
- **Breaking: the HTTP transport needs `--auth`** (or `GROCY_MCP_AUTH`): `passthrough`, or
  `shared` for the earlier behaviour of one key held by the server for every caller. Without it,
  the server does not start. Over stdio, `--auth` is refused
- **Grocy's auth errors** read "Grocy refused the API key (401)" and "Grocy denied this request to
  the key's user (403)" instead of "Auth failed"
- **Faster tool calls**: the TLS certificates load once per process instead of once per Grocy
  client, which saves about half a second per tool call on some systems. `SSL_CERT_FILE` and
  `SSL_CERT_DIR` are read when the first client is created; a change takes effect on restart.
  `httpx` 0.28 is the oldest supported
- **Breaking: a description given is Markdown by default** in `recipe_create_tool`,
  `recipe_create_by_name_tool`, `recipe_update_tool`, `equipment_create_tool`,
  `equipment_update_tool` and their CLI commands. HTML still passes through and most plain text
  reads the same, but `*`, `_`, `#` and line breaks now act as Markdown;
  `description_format="html"` (`--description-format html`) stores the text as given, as before
- **Breaking: `recipes_list_tool` returns Grocy's recipe records** instead of text, like
  `equipment_list_tool`, so that a whole description with line breaks stays one value.
  `equipment_list_tool` shows the start of each description by default instead of all of it;
  `description_length="full"` shows all of it
- **Breaking: names must be exact.** Every tool that takes a product, recipe, chore, location,
  battery or equipment name, read or write, takes only an exact name, ignoring case, spacing
  and Unicode form, or a numeric ID. A partial name such as "cream" used to act on the single
  item containing it (the ice cream); it is now refused with the five closest candidates and
  their IDs, and nothing is done. Names that differ only in case or spacing are refused as
  ambiguous unless one is given exactly as stored. `recipe_create_by_name_tool` resolves every
  ingredient first and creates no recipe when one is not found. The idea of refusing partial
  names for changes is adopted from Eugene Archibald's fork
- **Breaking: `recipe_consume_tool` refuses a recipe with short ingredients.** Grocy's own
  consume deducts what is in stock of each ingredient and skips the rest without an error, so
  the tool reported a consumed recipe while ingredients were missing. Now nothing is consumed
  and the shortfall is listed when Grocy finds an ingredient short, unless `allow_partial`
  (`grocy recipes consume --allow-partial`) is set; the result then names what was short.
  Grocy checks each ingredient against the whole stock, so ingredients that draw on the same
  stock can each pass and still be short together. Ingredients set in Grocy not to be checked
  for stock never refuse, and the result names them; a shortfall that rounds to nothing is not
  one. The result also says when Grocy booked the product the recipe produces.
  `recipe_consume_preview_tool` names the shortfall and says consuming would be refused, and
  both it and `recipe_fulfillment_tool` list an ingredient that only needs one unit in stock as
  "not in stock" instead of "short 0". Adopted from Eugene Archibald's fork
- **Breaking: the HTTP transport listens on `127.0.0.1` by default**, this machine only, instead
  of `0.0.0.0`, all interfaces, so a server started without `--host` cannot be reached from the
  network by accident. A client on another machine needs `--host 0.0.0.0` or the address of an
  interface. The container image passes `--host 0.0.0.0` itself and is unchanged
- **`meal_plan_shopping_tool` puts what the planned meals need on a list, added up per
  product.** It called Grocy's "put missing products on shopping list" once per planned recipe,
  which checks each ingredient against the whole stock and the list on its own: a recipe planned
  twice counted once, the servings of the plan entry and planned products were ignored, meals
  sharing a product ordered too little, and past and done meals counted. Now the needs of every
  meal from `start_date`, never before today on Grocy's clock, to `end_date` that is not done are
  added up per product at the meal's servings, nested recipes and planned products included, and
  netted once against stock and every shopping-list line, so a second run adds nothing. Stock
  and list lines the meals before the window will use are held back; ingredients set not to be
  checked for stock are left out. `list_id` (`--list-id`) picks the list and an open line on it
  is raised. A parent product and its child are counted apart, and a recipe's "do not check
  against the shopping list" setting, a common workaround for Grocy's own behaviour, does not
  apply. The result lists the products and amounts, no longer the recipes. It writes in one
  step; the preview/apply pair above shows the amounts first. Adopted from Eugene Archibald's
  and Graeme Foster's forks
- **The `note` of a stock intake item is stored**: `workflow_stock_intake_apply_tool` echoed it
  in its result and wrote nothing of it to Grocy; it is now stored on the new stock entry, as
  with `stock_add_tool`
- **Releases**: `release.yml` replaces the PyPI release workflow. A release is a `vX.Y.Z` tag on
  `main`; it is refused for another version than `pyproject.toml`'s, a commit `main` does not hold
  or the gate has not passed on, a version without its changelog section or one PyPI holds already.
  It publishes the image tags `X.Y.Z` and `X.Y`, then the package on PyPI through Trusted
  Publishing, with no API token. A run started by hand rehearses it on TestPyPI. The README's links
  point to GitHub on PyPI (`hatch-fancy-pypi-readme`). `SUPPORT.md` lists the steps

### Removed

- **Python 3.11**: no longer supported; `requires-python` refuses it
- **`docs/specs/`**: the dated design, plan and status files are removed. Their content that still
  holds moved where it is kept current: the workflow contract rules and the matching policy to
  `docs/workflows.md`, which `SUPPORT.md` now names as the definition of the stable contracts;
  how the testbed works to `testbed/README.md`; the design principles and name resolution to
  `AGENTS.md`. The rest (a first design and its plan, a Home Assistant add-on that is not part of
  this repository, an implementation status with outdated counts) was superseded. The files stay
  in the git history
- **`ROADMAP.md`**: its checkpoints CP01 to CP16 were all done. What stays outside this
  repository is in `docs/workflows.md` and `AGENTS.md`, and areas without first-class tools are
  reached through the generic entity tools, as `AGENTS.md` says. The file stays in the git history
- **`battery_id` of the equipment tools**: `equipment_create_tool` and `equipment_update_tool`
  no longer take `battery_id`, nor `grocy equipment create` and `update` `--battery-id`. Grocy
  has no link from equipment to a battery, so a call with it failed in Grocy and saved nothing,
  not even the name or description

### Fixed

- `stock_transfer_tool` (and `grocy stock transfer --from-location`) takes an optional
  `from_location`; without it the single location holding stock is used, and stock spread over
  several locations returns an error asking for `from_location`. Before, every call failed with
  "A transfer from location is required"
- `workflow_shopping_reconcile_apply_tool` accepts (and ignores) `previous_amount`, so actions
  from the preview can be passed straight through
- `stock_levels_tool` rows include `amount_aggregated` (own stock plus child products), so parent
  products with stocked children are no longer reported as out of stock
- Amounts in `stock_levels_tool`, `stock_overview_tool`, `stock_product_info_tool`,
  `stock_journal_tool` and `entity_list_tool stock_current_locations` are rounded to 6 decimals
  (no more `1.0000000000000007`); rows that round to zero, such as float residue like `2.2e-16`
  from opening or transferring, are hidden with a note of how many were hidden
- **Writes are never sent twice**: after a timeout or a 502, 503 or 504, only reads are retried,
  because Grocy may already have applied a write, and a second attempt would apply it again (for
  example, book the stock twice). The error then says the action may have been carried out.
  Printing a label counts as a write. A request whose connection was never made is still retried
- **Recipes against a real Grocy**:
  - `recipe_fulfillment_tool` always said a recipe could not be fulfilled, because it read a field
    Grocy does not send. It now reads `need_fulfilled`, lists each missing product with its
    shortfall, and says when everything missing is already on the shopping list
  - `recipe_add_to_shopping_tool` failed with "Bad Content-Type"
  - `recipes_list_tool` (and `grocy recipes list`) listed the hidden recipes Grocy keeps for the
    meal plan, and full HTML descriptions. It lists only real recipes, each with the start of its
    description as plain text
  - `recipe_consume_preview_tool` compared ingredient amounts with stock without units, servings,
    nested recipes or parent products. It now shows Grocy's own calculation, and an ingredient that
    only needs to be in stock as "nothing deducted"
  - `recipe_details_tool` shows the servings, each ingredient's unit and note, and the position ID
    that `recipe_remove_ingredient_tool` needs, and the description last, unindented
- **Due dates against a real Grocy**:
  - `stock_expiring_tool` (and `grocy stock expiring`) never listed products due soon, because it
    read a list Grocy no longer sends, and it left out products whose best-before date had
    passed. It now lists expired (use-by date passed), overdue (best-before date passed) and due
    soon products, each with its amount and date, and below-minimum products with their
    shortfall instead of "Product None"
  - `stock_product_info_tool` always showed the next best-before date as unknown. It reads
    Grocy's `next_due_date`, shows Grocy's "never" date as "never", and "nothing in stock" when
    there is none
- **Chores and tasks against a real Grocy**:
  - `chore_create_tool` (and `grocy chores create`) always failed, because Grocy requires a
    period type. It now sends one, `manually` unless a schedule is given
  - `task_complete_tool` reported an error after completing the task, because Grocy answers
    without a body
  - `chore_undo_tool` picked an execution that was already undone, which Grocy refuses; it now
    undoes the newest one that is not
  - `chores_list_tool` and `chores_overdue_tool` showed "Chore N" instead of the name, and the list
    shows a chore without a schedule as "not scheduled"
- **Overdue and due go by Grocy's clock**: Grocy writes its times as the wall-clock time where it
  runs, and the overdue chores and the due and overdue batteries compared them with UTC, so they
  were off by Grocy's offset from UTC (an hour late in Berlin in winter, eight hours early on
  the US West Coast). They now compare with Grocy's own current time (`GET /api/system/time`),
  asked on every call, because Grocy's time zone can change while this server runs. The due
  times in the battery views are given as Grocy writes them (`2026-12-20 18:00:00`) instead of
  with a `T` and a `+00:00` offset
- **Times given to the battery tool**: Grocy takes a charge time only as `YYYY-MM-DD HH:MM:SS`
  and records the current time for any other form without an error, so a `tracked_time` such
  as `2026-12-20T17:00:00Z` was lost. `battery_charge_tool` (and `grocy batteries charge
  --tracked-time`) now takes a date and time with a space or a `T`, seconds optional, in
  Grocy's local time or with `Z` or an offset, which is converted to Grocy's local time by the
  rules of its time zone (from the system or the new `tzdata` dependency); any other form is
  refused
- **Dates checked**: the day of `meal_plan_add_tool`, the `due_date` of `task_create_tool` and
  the windows of the meal plan and calendar tools (and the same commands of the CLI) refuse
  anything but `YYYY-MM-DD`. Before, the meal plan entry and the task were stored with the value
  as given, the meal plan windows compared it as text, and the calendar failed with a bare
  Python error
- **Workflow applies that stop part-way**: `workflow_stock_intake_apply_tool` and
  `workflow_shopping_reconcile_apply_tool` (and `grocy workflow stock-intake-apply` and
  `shopping-reconcile-apply`) stop at the first item that fails, and reported only that item's
  error although the items before it were already applied, so sending the list again booked them
  twice. The error now also names the item it stopped at, the items already applied and the
  items not attempted, and keeps its type and any note that the item may still have been carried
  out
- **Equipment views**: `equipment_list_tool` fetched every battery on each call to show a linked
  battery that Grocy never has, and `grocy equipment list` and `details` showed descriptions as
  Grocy's raw HTML. The list asks for equipment only; the CLI's text output shows descriptions as
  plain text, the list cut to 100 characters
- **Recipe names** were also matched against the hidden recipes Grocy keeps for each meal-plan
  day and week; names now resolve against real recipes only, as `recipes_list_tool` lists them,
  and `discover_candidates_tool` leaves the hidden ones out too
- **Meal plan servings**: `meal_plan_add_tool` gave Grocy no servings, so every recipe was
  planned at 1 serving. It now plans a recipe at its base servings, as Grocy's own form does, or
  at `servings` (`grocy meal-plan add --servings`). Entries planned earlier keep their 1 serving

## [0.2.0] - 2026-04-01

### Added

- **Workflow contracts**: stable preview/apply JSON schemas for chat- and vision-driven Grocy workflows
- **Workflow tools**: product-match preview, stock-intake preview/apply, and shopping-reconcile preview/apply in both MCP and CLI surfaces
- **Workflow design docs**: new current design doc describing the two-layer architecture and no-raw-image boundary
- **Catalog surface**: first-class metadata access for shopping lists, shopping locations, quantity units, quantity-unit conversions, product groups, task categories, meal-plan sections, products-last-purchased, and products-average-price
- **Batteries**: list/details, due and overdue views, charge-cycle history, charge and undo-cycle actions, plus create/update flows
- **Equipment**: list/details/create/update with linked battery visibility
- **Calendar helpers**: combined planning summary, iCal export, and sharing-link access
- **Files**: scoped file-group download/upload/delete helpers for Grocy-managed files
- **Print helpers**: stock-entry, product, recipe, chore, battery, and shopping-list thermal print triggers
- **Discovery helpers**: candidate search, entity description, and field discovery for safer generic CRUD usage
- **Support policy**: release checklist and compatibility guidance in `SUPPORT.md`
- **Locations**: list and create storage locations (with freezer flag)
- **Stock journal**: view recent stock transaction history, optionally filtered by product
- **Tasks**: list, create, complete, and delete tasks (separate from chores)
- **Meal plan**: list, add, and remove meal plan entries; `meal-plan shopping` workflow
  to add missing ingredients for all planned recipes to the shopping list
- **Recipe editing**: update recipe name/description, add/remove ingredients by product name
- **Recipe create by name**: create recipes with ingredients specified by product name
  instead of numeric IDs
- **Recipe consume preview**: dry-run showing what stock would be deducted with OK/SHORT status
- **Shopping list ergonomics**: `set-amount` and `set-note` commands for quick edits
  without raw JSON
- **`--json` flag**: global CLI option for machine-readable JSON output on all list/view commands
- **`--url` / `--api-key` flags**: top-level CLI config overrides
- **Short option flags**: `-l`, `-a`, `-n`, `-d`, `-i`, `-r` across relevant commands
- **JSON validation**: clear error messages for malformed JSON arguments (exit code 2)
- **Entity tool split**: `entity_manage_tool` split into `entity_create_tool`,
  `entity_update_tool`, `entity_delete_tool` for safer agent use
- **GitHub Actions CI**: lint, test (Python 3.11/3.12/3.13), and build verification
- **Integration test support**: opt-in tests gated on `GROCY_URL` + `GROCY_API_KEY`

### Changed

- Roadmap rewritten as a checkpoint ledger with Track A/B/C execution slices and merge gates
- Roadmap completed through CP16 with a finished coverage matrix
- README updated to document workflow contracts, external LLM/image handoff, new CLI groups, and richer examples
- Current design and implementation docs rewritten as the authoritative source of truth
- MCP tool descriptions rewritten for AI agent readability with examples and cross-references
- Output formatting standardized: consistent empty states, quoted names, bracket IDs, em-dash separators
- Removed unused `client.search_products()` and `client.update_recipe()` methods
- Replaced `Optional[]` with `str | None` union syntax throughout CLI

## [0.1.1] - 2026-03-31

### Fixed

- Shopping list add now forwards `list_id` and `note` to client
- Chore execution now forwards `done_by` to client
- Removed unused `--json` CLI flag that was advertised but not implemented
- CLI tests rewritten to avoid unawaited coroutine warnings
- Unused imports removed

### Changed

- README and design docs aligned with current implementation

## [0.1.0] - 2026-03-31

### Added

- Initial release with 30 MCP tools and full CLI
- Stock management: overview, expiring, add, consume, transfer, inventory, open, search, barcode
- Shopping list: view, add, update, remove, clear, add-missing
- Recipes: list, details, fulfillment, consume, add-to-shopping, create
- Chores: list, overdue, execute, undo, create
- System: info, entity list, entity manage (create/update/delete)
- Name-to-ID resolution for products, recipes, chores, and locations
- Async HTTP client with retry logic for transient errors
- Configuration from CLI args, environment variables, or TOML file
- stdio and streamable-http MCP transports
