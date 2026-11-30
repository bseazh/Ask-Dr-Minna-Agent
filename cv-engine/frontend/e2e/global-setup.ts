import { execSync } from 'node:child_process'

// Reset volatile rows in the dedicated minna_e2e database so the queue slot and
// the alerts desk start clean on every run. The database is E2E-private (see
// playwright.config.ts), so this never touches the resident dev stack.
export default function globalSetup() {
  const sql = [
    // Free the avatar room and clear any stale queue rows from earlier runs.
    "UPDATE chat_sessions SET status = 'ended', queued_position = NULL WHERE status IN ('ready', 'active', 'queued');",
    // Alerts are created fresh within the suite; drop stale ones.
    'DELETE FROM safety_alerts;',
  ].join(' ')
  try {
    execSync(`psql -h 127.0.0.1 -U postgres -d minna_e2e -c ${JSON.stringify(sql)}`, {
      stdio: 'pipe',
    })
    console.log('[e2e-global-setup] minna_e2e volatile rows reset')
  } catch (error) {
    console.warn('[e2e-global-setup] psql reset failed (continuing):', (error as Error).message)
  }
}
