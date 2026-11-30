# WhatsApp / SMS messaging

## Default mode

The application starts in **simulated** mode unless provider credentials are configured. Messages are queued and logged in Owner → Campaigns → Automatic sending, but nothing is delivered externally. The customer-facing WhatsApp number, owner alert number and test number are intentionally blank on a fresh setup; configure real numbers in Owner → Settings first.

Opening a `wa.me` link creates a prefilled WhatsApp draft. It does not send the message. The customer or owner must press Send in WhatsApp.

## What the system queues

1. A customer submits an enquiry or order and gives service consent: a confirmation/coupon message can be queued.
2. New leads/orders can queue an owner alert if an owner phone number is configured.
3. Campaign sends are restricted to marketing-consented customers. Customers marked opted out are excluded.
4. Duplicate campaign sends are prevented by campaign/customer tracking.

The messaging queue distinguishes simulated from live mode. A queued message is not proof of delivery.

## Going live: WhatsApp Business Platform

Automatic WhatsApp delivery requires a WhatsApp Business Platform number, approved templates and credentials. Do not assume a normal personal WhatsApp number can send API messages.

Configure environment variables before starting the server:

```bat
set WA_TOKEN=your-permanent-token
set WA_PHONE_ID=your-phone-number-id
set WA_TEMPLATE=approved_template_name
set WA_VERIFY_TOKEN=a-long-random-webhook-secret
python server.py
```

Configure the webhook through your provider at `https://YOUR-DOMAIN/api/wa/webhook?k=YOUR_VERIFY_TOKEN`. Use HTTPS. Messages outside the provider's customer-service window generally require an approved template. Review Meta's current template, consent and pricing requirements before launch.

## Going live: SMS in India

SMS delivery requires a provider account, DLT registration, sender ID and approved template. Configure:

```bat
set FAST2SMS_KEY=your-provider-key
set DLT_SENDER_ID=your-sender-id
set DLT_TEMPLATE_ID=your-template-id
python server.py
```

## Coupons

- Coupon percentage and validity days are controlled in Owner → Settings (`coupon_percent`, `coupon_valid_days`).
- Codes are customer-specific, checked against the registered WhatsApp number, expiry and redeemed state.
- The storefront validates a code before showing a live discount estimate; the order endpoint independently revalidates it at checkout.
- The order stores the coupon code and actual discount amount.
- The application does not currently configure minimum-order thresholds or maximum discount caps.

## Security and operations

Keep provider tokens, webhook secrets and the database private. Use HTTPS in production, set `MERRY_TRUSTED_PROXIES` if behind a proxy, and test provider delivery and STOP/opt-out handling in a dedicated test account before enabling customer campaigns.
