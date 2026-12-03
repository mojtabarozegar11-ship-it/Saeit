# MojProp private education file delivery

## Security contract

- Paid downloads are authenticated and require an independently verified, finalized digital entitlement for `site_key=mojprop`. The course, resource, asset, product, order request and invoice must remain tenant-consistent.
- Assets are registered in `EducationPrivateAsset`; only active and approved records attached to active, approved, paid resources in active, approved non-free courses are downloadable.
- `storage_key` is a relative POSIX path, never a URL or absolute path. Parent traversal, backslashes, symlink escape, non-regular files, size mismatch and SHA-256 mismatch fail closed.
- Files are streamed as attachments with `nosniff`, private/no-store caching and a success access audit. No IP address is collected.
- Asset metadata changes and approvals are superuser-only in Django admin. Access audit rows are read-only.
- The download endpoint never redirects to `EducationResource.file_url`; that legacy field is not trusted as a paid asset location.

## Private storage provisioning

Set `MPW_MOJPROP_DOCUMENT_ROOT` to the exact, resolved cPanel domain document root and `MPW_MOJPROP_PRIVATE_EDUCATION_ROOT` to an absolute private directory. Both settings are required. The endpoint rejects either nesting direction between the private store, document root and application base directory. Both settings are intentionally empty by default; downloads return HTTP 503 until the paths are provisioned and verified. The private directory must be readable by the Passenger application user and must not be web-served. Recommended permissions are owner-only (`0700`) with restrictive file permissions (`0600`). Do not place files in `static/`, `staticfiles/`, `media/`, `public_html/`, or any URL-addressable directory.

Before enabling the setting in production: provision the directory, verify its real path is disjoint from the exact domain document root and application base directory, confirm backup and restore, copy approved assets, calculate SHA-256 and exact byte size, register matching metadata, and run authenticated/unpaid/wrong-tenant/refund/expired/path traversal/symlink/hash-mismatch tests. Do not set this environment variable until these checks and an approved deployment are complete.

## Registering an asset

For each approved paid resource, store the file under a generated relative key (for example `course-<id>/resource-<id>.pdf`). Register the exact `file_name`, `content_type`, `file_size`, and lowercase SHA-256 in `EducationPrivateAsset`, with `site_key=mojprop`, `active=True`, and `approved=True` only after content/rights review. Do not put an externally accessible URL in `file_url` for paid content.

This change adds the delivery mechanism and audit schema; it does not provision storage, upload files, approve course content, activate a product, apply a production migration, or enable public sales.
