# Community <-> Enterprise Bridge Connector

Syncs, in real time, over a simple authenticated HTTP/JSON endpoint:

| Direction | Data |
|---|---|
| **Enterprise → Community** | UoM, Pricelists |
| **Both directions** | Contacts / Customers / Vendors (`res.partner`), Products |
| **Community → Enterprise** | Quotations & Sales Orders |

No third-party middleware, message broker, or hosting is required — the same
module runs inside both Odoo instances and talks directly to the other one's
web server.

## 1. Install

Copy the `oc_bridge_connector` folder into the `addons` path of **both**
databases, then:

```
Apps > Update Apps List > search "Community-Enterprise Bridge Connector" > Install
```

Do this on **both** the Community database and the Enterprise database.

## 2. Configure

Go to **Settings > Connector Bridge** (or Settings app search "Connector
Bridge") on each database:

**On the Enterprise database:**
- This instance is: `Enterprise (master data source)`
- Remote Odoo URL: the public URL of your **Community** instance
- Shared API Key: any long random string, e.g. generate with
  `python3 -c "import secrets; print(secrets.token_hex(32))"`

**On the Community database:**
- This instance is: `Community (sales source)`
- Remote Odoo URL: the public URL of your **Enterprise** instance
- Shared API Key: **the exact same value** you set on Enterprise

Both servers must be reachable from each other over HTTPS (open the
firewall/reverse-proxy for `/oc_connector/receive` on each side).

## 3. Test it

1. On Enterprise, create or edit a product, a customer, or a pricelist.
   Within a second or two it should appear on Community. Do the same with a
   contact on **Community** and check it arrives on Enterprise.
2. On Community, create a quotation and add a couple of lines. Within a
   second or two it should appear on Enterprise as a Sales Order, with the
   Community order number stored in the "Customer Reference" field so you
   can trace it back.
3. If anything fails to send (e.g. one server was briefly down), it lands
   in **Connector Bridge > Sync Queue** with the error message, and is
   retried automatically every 5 minutes. You can also open a queue record
   and re-save it, or just wait for the next cron run.
4. **Connector Bridge > Record Mapping** shows which local record
   corresponds to which remote record — useful for debugging duplicates.

## How matching works (to avoid duplicate records)

Since there's no shared database, the two sides don't share record IDs.
Matching is done by business key, then cached in the mapping table so future
updates hit the *same* remote record:

- **Products** — matched by Internal Reference (`default_code`); make sure
  every product you want synced has one.
- **Customers** — matched by VAT number, then email, then name (first match
  wins).
- **UoM** — matched by name + category.
- **Pricelists** — matched by name. Pricelist items are fully replaced on
  every sync (simplest way to keep them in lock-step).
- **Sales Orders** — matched by Community's order reference, stored in the
  "Customer Reference" field on the Enterprise order.

## Notes / things to double check for your setup

- This connector doesn't touch Odoo Enterprise licensing — Enterprise still
  needs its own valid subscription; the connector is just moving data
  between two independently-licensed databases.
- Deleting a record on the pushing side sends an `unlink`, which deletes the
  mapped record on the other side too. If you'd rather archive than delete,
  say so and the `unlink` handling can be changed to write `active = False`
  instead.
- Only the fields listed in each `_oc_*_payload()` method (in
  `models/*.py`) are synced. If you need more fields (e.g. product
  categories, customer tags, multi-currency pricelists), add them there —
  each payload builder is a short, self-contained method.
- Pricelist items are matched to products via `default_code`, so variants
  without one won't get pricelist rules synced.

---

## Odoo 20 port (20.0.1.0.0)

- Security moved to `security/ir.access.csv`.
- `_sql_constraints` replaced by `models.Constraint` (the old attribute is ignored in Odoo 20, which silently dropped the uniqueness guarantees).
- **UoM sync rewritten** for the new hierarchical units: Odoo 20 has no `uom.category`, `uom_type` or `rounding`; units are synced as name + reference unit + ratio (`relative_uom_id` / `relative_factor`).
- **Pricelist sync updated**: `percent_price` is gone; rules sync `price_discount`, `price_surcharge`, `price_round`; `compute_price` is now `fixed` / `discount` / `markup`.
- Install the same 20.0 version on BOTH databases; payloads are not compatible with the 19.0 version.

---

## 20.0.1.1.0 - non-blocking sync

**Timeouts fixed.** Saving a record no longer makes an HTTP call. The change is
written to the Sync Queue inside the same transaction and a background job
("OC Connector: send queued sync jobs", every minute, also triggered on
demand) sends it. Several quick edits of one record collapse into one push,
the payload is built at send time (always the latest values), and the connect
timeout is 3 s. Nothing is queued until the Remote URL and API key are set,
and nothing is pushed while the module itself is being installed/updated.
Dependency changed from `sale_management` to `sale` (lighter install).

---

## 20.0.1.2.0 - contacts sync both ways

Salespersons can now create contacts directly on Community, so
`res.partner` is synced **Enterprise <-> Community** (previously Enterprise ->
Community only). Products, UoM and pricelists are still Enterprise -> Community;
sales orders are still Community -> Enterprise.

- `res_partner.py`: removed the "Enterprise only" role check; both roles push.
  A write only queues a push if one of the synced fields changed (name,
  is_company, email, phone, street, street2, city, zip, country, state, vat,
  ref), so unrelated writes (e.g. customer rank on sale confirmation) do not
  flood the queue.
- `connector_mapping.get_remote_id`: falls back to the 'pull' mapping, so a
  contact that originated on the other side is updated, not duplicated, when
  edited here.
- `_oc_receive_res_partner`: uses the sender's `_remote_id` hint to find the
  exact record before falling back to VAT / email / name matching.
- No ping-pong: the receiving side applies changes with
  `oc_connector_sync=True`, which never queues a push.
- **Upgrade both databases** to this version. The payload format is unchanged,
  so no data migration is needed.
- Conflict rule: last write wins. If the same contact is edited on both sides
  between two syncs, the later push overwrites the earlier one.
- Contacts that already exist on Community from before this version are not
  pushed retroactively; they sync the next time one of their synced fields is
  edited.

---

## 20.0.1.3.0 - initial sync button

New **Sync Existing Records** button on Settings > Connector Bridge. The
connector only queues records that are created/edited after it is configured,
so a database that already holds data (typical on production) stayed empty
until each record was touched by hand. The button queues everything that
already exists:

- Enterprise: UoM, Products, Pricelists, then Contacts.
- Community: Contacts.
- Contacts linked to a user, and the companies' own partners, are skipped.
- Sales Orders are not included (re-save the ones you want to replay).

Press it after saving URL / API key / role on BOTH sides and after Test
Connection succeeds. It is safe to press again; nothing is duplicated.

---

## 20.0.1.4.0 - products both ways, duplicate-safe initial sync

- **Products (`product.template`) now sync both ways**, matched by internal
  reference (else name). A write only queues a push if a synced field changed.
  Last write wins if both sides edit the same product between syncs.
- **Purchase Orders** (Community -> Enterprise) live in the separate add-on
  `oc_bridge_connector_purchase`, so Purchase is never force-installed. They
  arrive on Enterprise as DRAFT RFQs only.
- **Link-only initial sync.** *Sync Existing Records* now never overwrites or
  duplicates: if the other side already has the record it is linked and left
  untouched; only missing records are created. Community sends Contacts,
  Products, Sales Orders, then Purchase Orders (cancelled orders skipped).
  Orders always land as drafts - auto-confirm is bypassed during this sync.
- **Preview Sync (no changes)** button: same run, but the other side only
  reports what it WOULD do. Nothing is created, changed or linked anywhere.
- **Sync Queue** has a new *Result* column (Created / Updated / Already existed
  - linked, NOT changed / PREVIEW ...), filters and group-by.
- Receiving an order whose customer is unknown now creates the customer WITH
  its VAT/email, so the real contact finds it later instead of duplicating it.
- Receiving an order line whose product does not exist yet now fails the job
  (and retries) instead of silently creating a line with no product.
- Handlers run in a savepoint: a failed record leaves nothing half-applied.
- Matching now also considers archived records, so an archived twin is found
  instead of duplicated.
- Both Community and Enterprise must run this version.
