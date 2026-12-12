# Paperless-ngx

[Documentation](../../README.md) · [Integrations](README.md) · [Assets](../../guide/assets.md)

Store asset documents in Paperless-ngx instead of the app's blob storage.

When Paperless-ngx is configured (**App settings → Paperless-ngx** or
`PAPERLESS_*` in the [environment](../settings.md#printers)), **Add document**
has a **Paperless** tab: a full-text search over Paperless (without text the
newest documents); choose one and attach it. Nothing is copied: the app keeps
the Paperless id, title, date and file name, and the title opens the document
in Paperless (`PAPERLESS_PUBLIC_URL` if the browser reaches Paperless under
another address). The list shows Paperless's preview image; **Download**
fetches the file through the app, so it also works without a Paperless login.
A document already attached somewhere is attached again, not duplicated.
**Update from Paperless** takes title, date and link again after a change
there. Searching needs `assets:write` (it shows Paperless content); if
Paperless is unreachable, the document list still works and only preview and
download fail.

