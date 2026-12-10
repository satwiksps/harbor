# Rules and approvals

Rules decide what an AI client may do by itself, what a person has to approve first, and what never happens. They apply to every client: Claude, Cursor, your own agent and the built-in chat.

A new installation asks before every change. Looking things up never asks, unless a rule names the tool.

## What an approval looks like

1. Someone's AI client asks for a change, such as a refund. Reeve checks that it is possible, saves the exact request and answers that it waits for approval. **Nothing has changed yet.**
2. An administrator opens **Approvals** and sees who asked, through which client, and the values before and after.
3. They approve it or turn it down, with a reason if they like.
4. Reeve makes the change itself, once, exactly as reviewed. The AI client fetches the result with `reeve_check_approval` and tells the person who asked.

This works in every MCP client, because the client only needs to call tools.

Approving needs a signed-in browser. API keys and connected apps cannot approve anything, so an AI client can never approve its own request. People can take back what they asked for.

### When something changes meanwhile

- **The values are different now.** If the price, stock or order changed since the request, Reeve does not go ahead. It shows the new values to review again, or reports that the request no longer fits.
- **Access was removed.** A request fails if the person was deactivated, their API key was revoked, the app was disconnected, the connection was edited, or a rule now blocks it.
- **Nobody decided.** Requests expire after 24 hours. Change this with [`REEVE_APPROVAL_HOURS`](configuration.md#limits).
- **The outcome is unknown.** If the store's answer gets lost, the request says so. Reeve never runs it a second time. Look in the store.

The call belongs to whoever asked for it. Activity shows it under their name, with the name of the person who approved it.

## Add a rule

Open **Rules** and choose **Add rule**. A rule says what should happen, and for which calls:

| Part | Choices |
| --- | --- |
| **What should happen** | Ask for approval, allow without asking, or block |
| **Where** | Every connection, or some |
| **For** | Every tool that makes changes, or some tools |
| **Used by** | Everyone, members, administrators, some people, or everyone except some |
| **Limits** | See below. All of them are optional |

The form shows the rule as a sentence while you fill it in. **Try on the last 30 days** shows what the rule would have done to calls your team really made, before you save it.

### Limits

| Limit | What it means |
| --- | --- |
| **Amount of one change** | Money given away: a refund, or a coupon with a fixed amount |
| **Amount in one day** | The same, added up since midnight |
| **Size in percent** | How much a price or stock level changes, compared with the value before. For a refund, its share of the order. For a coupon, its percentage |
| **Times in one day** | How often the rule's tools ran since midnight |

A rule that allows applies **up to** its limits. A rule that asks or blocks applies **above** them. With several limits, all have to be true.

Days follow the store's time zone, and each store counts by itself. Daily limits include calls that ended without a clear result. An amount only applies to stores with the same currency. A limit never applies to a tool that has no such number: adding a note has no amount.

### When several rules apply

The strictest one wins: **block beats ask, and ask beats allow**. The order of rules does not matter. If no rule applies, the setting at the top of the page decides: ask, or allow.

An "allow" rule is therefore an exception to asking, not to other rules.

### Examples

| You want | Rules |
| --- | --- |
| Small refunds without waiting, never large ones | Allow `refund_order` up to 500. Block `refund_order` above 5,000. Everything between asks |
| A limit on what goes out in a day | Allow `refund_order` up to 500 each and 2,000 in one day |
| Routine stock counts, but no typing mistakes | Allow `update_stock` up to 20 percent |
| Two people for large refunds | Ask for `refund_order` above 2,000, with **Someone else has to approve** |
| Notes that customers never see by accident | Ask for `add_order_note`, or block it |

**Someone else has to approve** means that administrators cannot approve what they asked for themselves. It needs a second administrator.

## Let members ask

Tools that change a store start as administrator-only. To let a member's AI client ask for refunds, open **Connections**, expand the store's tools and give `refund_order` to the **Whole team**. With the default setting, each refund then waits for an administrator.

Do this only for tools whose rules you have thought about: if a rule allows a call, a member's client can make it without asking.

## Get alerts

Requests show up in **Approvals**, with a count in the navigation. To hear about them elsewhere, open **Rules** and add an alert:

| Kind | What it needs |
| --- | --- |
| **Slack** | The address of an [incoming webhook](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) |
| **Email** | A mail server, set with [`REEVE_SMTP_URL`](configuration.md#alerts-by-email) |
| **Webhook** | Any HTTPS address that accepts a `POST` with JSON |

An alert contains the title of the request, who asked, and a link. It leaves out the exact request, because that can name customers. Send a test after adding one. If a message cannot be delivered, Reeve tries again four times over about half an hour and shows the problem next to the alert.

### Check a webhook's signature

Reeve shows a secret when you add a webhook. Every message carries a `Reeve-Signature` header such as `t=1798000000,v1=5f2b...`. To check it, calculate an HMAC with SHA-256 over the time, a dot and the raw body:

```python
import hashlib, hmac, time

def from_reeve(header: str, body: bytes, secret: str) -> bool:
    parts = dict(part.split("=", 1) for part in header.split(","))
    expected = hmac.new(secret.encode(), parts["t"].encode() + b"." + body, hashlib.sha256)
    recent = abs(time.time() - int(parts["t"])) < 300
    return recent and hmac.compare_digest(expected.hexdigest(), parts["v1"])
```

A message can arrive twice. Use the approval's `id` to recognize it.

## What is kept

The exact request and its result are deleted a week after the decision, because they can contain customer details. The title, the values before and after, who asked and who decided stay as long as [Activity](configuration.md#limits). The values can include text someone wrote, such as an order note.
