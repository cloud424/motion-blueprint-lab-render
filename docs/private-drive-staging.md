# Motion Blueprint Lab private Drive staging

Only this channel uses this route. Existing editorial, rights, exact-media, publication-order and per-platform dedup gates are unchanged. Private Drive is a durable holding folder, not an anonymous download URL for social platforms. The runner still uses a supported media transport where a platform needs one. Do not make the Drive folder public.

## Activation

1. Use the verified private folder named **Motion Blueprint Lab｜發布暫存** in the designated Google account. Authorize a dedicated Google OAuth client for offline access. Prefer the `drive.file` scope with explicit app access to this folder (for example, the OAuth application's Google Picker); a user's personal access alone does not make a pre-existing folder accessible to a different OAuth client. Do not broaden OAuth scopes or change sharing just to pass a probe.
2. Set repository Actions variable `MBL_DRIVE_STAGE_FOLDER_ID` and repository Actions secrets `MBL_DRIVE_CLIENT_ID`, `MBL_DRIVE_CLIENT_SECRET`, `MBL_DRIVE_REFRESH_TOKEN`. No secrets in the repo, PR, logs, or chat.
3. Dispatch **Motion Blueprint Lab | Private Drive authorization probe** on main. It reads the account and the private folder only; it does not upload, publish, edit sharing or remove any file.
4. Enable `MBL_DRIVE_STAGE_ENABLED=true` only at the native publication cutover, after the no-Make publisher is ready. This enables private staging and cleanup and intentionally stops legacy Make bridge/dispatch jobs. It does not install that new publisher. No additional publication clock is added. Verify an approved exact binary is staged and that the stage record has the matching full SHA and length before making publication claims.

Before optional direct media delivery, the fully reviewed episode's exact MP4 must match the approved SHA and byte count, upload to the verified Drive folder and pass Drive SHA-256 readback. Retries reuse a single exact private copy; ambiguous duplicates are not overwritten. The tracked stage records contain no Drive file IDs, link, credentials or folder ID. The Drive folder itself remains private.

Cleanup requires the exact same full SHA and independently verified public receipts for all four intended channel accounts. It finds the canonical name in the configured folder, checks the file's own app markers, parent, media type, SHA, size and visibility, and moves only that video to Trash. No permanent deletion, episode-wide deletes, cleanup of earlier manual uploads, or removal on an upload-only/partial receipt. Keep source files, attribution and publication evidence. Missing or stale proof leaves the file alone.
