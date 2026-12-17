Copied from the response examples in Delhivery's official API reference
(https://delhivery-express-api-doc.readme.io, "Last-Mile API Integration Document"), read
2026-12-17: each file is a documented example, or a schema's example values where the page gives
no example (create_failed_package.json and track.json).

The reference shows no successful order creation; the tests build one from
create_failed_package.json by changing only the package status and the top-level flags.
cancel_refused.json is the Edit Order API's documented "Failure" answer (cancelling uses the same
endpoint). webhook.json is the documented push "Sample Scan Payload".
