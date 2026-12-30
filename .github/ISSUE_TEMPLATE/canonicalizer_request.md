---
name: New canonicalizer request
about: You have an action type you want dedup for
labels: canonicalizer
---

## Action type

<!-- e.g. "zapier_webhook", "shopify_order", "twilio_sms" -->

## What two inputs SHOULD be considered the same?

```python
a = {...}
b = {...}
# Explain what makes them semantically identical.
```

## What two inputs SHOULD be considered different?

```python
a = {...}
c = {...}
```

## Identity fields

Which fields define "same action" for this type?

- [ ] field_1
- [ ] field_2

## Volatile fields

Which fields are present in the payload but must be stripped before hashing?

## Would you be willing to send a PR?

- [ ] Yes
- [ ] No — happy to describe the action semantics though
