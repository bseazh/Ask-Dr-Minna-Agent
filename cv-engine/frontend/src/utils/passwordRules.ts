/**
 * Shared password rule for setting a NEW password (WP2 step 5).
 *
 * Mirrors the backend rule (`minna-core` admin_users.validate_password_strength):
 * at least 8 characters with at least one letter and one digit. Only paths
 * that SET a password consult this — login and verification must never gate
 * on it, so a legacy short password keeps working.
 */
export function isWeakPassword(password: string): boolean {
  return password.length < 8 || !/[A-Za-z]/.test(password) || !/\d/.test(password)
}
