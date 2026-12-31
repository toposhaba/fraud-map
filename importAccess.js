/**
 * CSV imports overwrite public funding and violation figures, so signing in is not enough:
 * the account must have a verified email listed in IMPORT_ADMIN_EMAILS (comma-separated).
 * With no list configured, every import is refused.
 */
export function isImportAdmin(decodedToken, adminEmails = process.env.IMPORT_ADMIN_EMAILS) {
  const allowed = String(adminEmails || '')
    .split(',')
    .map((e) => e.trim().toLowerCase())
    .filter(Boolean);
  const email = String(decodedToken?.email || '').trim().toLowerCase();
  return Boolean(email) && decodedToken.email_verified === true && allowed.includes(email);
}
