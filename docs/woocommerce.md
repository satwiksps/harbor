# WooCommerce stores

Reeve works with WooCommerce through the REST API that every store already has. There is no plugin to install and no extra service to run: you enter the store's address and an API key.

## Before you start

- **HTTPS.** Reeve only connects to public stores over HTTPS, because the key travels with every request.
- **Readable permalinks.** In WordPress, open **Settings > Permalinks** and choose anything except **Plain**. WooCommerce's API needs this.
- **A current WooCommerce.** The connection is tested with WooCommerce 11.2 and 8.2.

## Create a key

1. In WordPress, open **WooCommerce > Settings > Advanced > REST API** and choose **Add key**.
2. Describe it, for example `Reeve`, and pick a user who can manage WooCommerce.
3. Choose **Read/Write**. Choose **Read** if AI clients should only look things up; changes are then refused by the store itself.
4. Generate the key and keep the page open. WooCommerce shows the secret once.

Create a key for Reeve alone. You can then revoke it in WooCommerce without breaking anything else.

## Connect the store

In Reeve, open **Connections** and choose **Connect a store**. Enter the address, the consumer key and the consumer secret. Reeve tries them before saving anything, and tells you what to fix if the store refuses.

The store's title, currency and time zone come from WooCommerce. The title becomes the start of each tool's name, so AI clients can tell stores apart.

Leave **Let the whole team look up products, stock, orders, sales and coupons** ticked if members should use the store too. Changes and customer details stay with administrators until you decide otherwise, one tool at a time.

### Connect several stores

Repeat this for each store. AI clients still use one address and one key, and see each store's tools under its own name. Permissions, currency and time zone belong to each store. Ask "How much did each store sell today?" and the assistant asks every store it may use.

## What AI clients can do

| Tool | What it does | Who can use it at first |
| --- | --- | --- |
| `list_products`, `get_product` | Prices, stock and variations | Team, if you allow it |
| `list_low_stock` | Products at or below the store's low stock level | Team, if you allow it |
| `list_orders`, `get_order` | Items, totals, status, refunds and delivery region | Team, if you allow it |
| `sales_summary` | Adds up orders, refunds, tax, shipping and discounts over some days | Team, if you allow it |
| `list_coupons` | Codes, limits and use | Team, if you allow it |
| `get_order_customer` | Name, contact details, addresses and note for one order | Administrators |
| `list_customers`, `get_customer` | People with an account, and their details | Administrators |
| `create_product`, `update_product` | New products start as drafts. Prices, sales, text and status | Administrators |
| `update_stock` | Sets the number in stock | Administrators |
| `update_order_status`, `add_order_note` | WooCommerce may email the customer | Administrators |
| `refund_order` | Refunds all or part of an order | Administrators |
| `create_coupon`, `update_coupon` | Discounts with a last day and limits | Administrators |

Order tools leave out who the customer is. Names, emails, phone numbers and addresses come only from the three customer tools, so you can let someone work with orders without giving them your customer list. An order search still accepts a customer's name or email, and shows which orders match.

The built-in chat asks before every change. Other AI clients apply their own rules, so give people member keys unless they need to change the store. Approvals that cover every client are on the [roadmap](https://github.com/satwiksps/reeve/blob/main/ROADMAP.md).

## Refunds and stock

These two need the most care, so the tools ask for more than an amount.

**A refund says whether money moves.** `send_money` is a required choice. With `true`, WooCommerce asks the payment provider to return the money. With `false`, it only records a refund that you paid another way. Reeve checks first whether the payment method can return money at all.

**Requests state what they expect to find.** A refund includes the amount already refunded, and a stock change includes the current quantity. If either is no longer true, nothing happens and the assistant has to read it again. This matters when a connection breaks at the wrong moment: if the first refund did go through, the repeat no longer matches and is refused.

**The same thing cannot run twice at once.** Two refunds for one order, or two stock changes for one product, take turns, even when several copies of Reeve are running. After a change without a clear result, the next attempt waits up to a minute.

**Full refunds and refunds with items keep the books right.** They are split over the order's lines and their taxes the way WooCommerce does it. A partial refund without items is recorded as one amount without tax.

Someone working in WooCommerce at the same second is outside these checks. WooCommerce never refunds more than the order's total.

## Days, sales and money

"Today" means today in the store's time zone, not yours. Amounts are exact, in the store's currency, and are refused rather than rounded if they have too many decimals.

`sales_summary` adds up the orders themselves, because WooCommerce's own analytics can lag by hours. Pending, failed and cancelled orders are left out. Orders in different currencies are not added together. It handles up to 1,000 orders at once; for a busier store, ask about fewer days.

## Change or remove a store

Edit the store to rename it or replace its keys. A different address counts as a different store: enter its keys again, then decide again who may use each tool.

Removing a store deletes its keys from Reeve. Past activity stays. Revoke the key in WooCommerce as well.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| "The store did not accept these keys" | Copy both again; the secret is only shown once, so create a new key if you no longer have it. If they are right, the web server may be dropping the `Authorization` header. On Apache, add `SetEnvIf Authorization "(.*)" HTTP_AUTHORIZATION=$1` to `.htaccess` |
| "WooCommerce was not found at this address" | Check the address, and that permalinks are not set to **Plain** |
| "The store sent Reeve to another address" | Use the address shown in the message, often with or without `www` |
| "A firewall or security plugin ... refused the request" | Allow requests to `/wp-json/` whose user agent starts with `Reeve` |
| "This key can only read" | The key was created with **Read**. Create one with **Read/Write** |
| "This address leads to a private network" | For a store on your own network, add its host name to [`REEVE_ALLOWED_INTERNAL_HOSTS`](configuration.md#main-settings) |
| "The store took too long to answer" | Try again. If it keeps happening, raise [`REEVE_TOOL_TIMEOUT_SECONDS`](configuration.md#limits) |
| A change "may have gone through" | Look in the store before repeating it. Reeve never repeats a change by itself |

Reeve checks a working store every five minutes, and one that failed every 30 seconds. **Check connection** does it at once.
