import { execFileSync, execSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// The E2E staff accounts (ops/reviewer) are bootstrapped through the same
// production entrypoint scripts/bootstrap_staff.py with RANDOM credentials —
// no fixed password lives in this repo (WP2). The credentials land in a
// gitignored JSON next to helpers.ts; on reruns the same values go back into
// bootstrap_staff.py, which is idempotent, so existing accounts keep working.
const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO = path.resolve(HERE, '../../..')
const MINNA_CORE = path.join(REPO, 'minna-core')
const VENV_PY = path.join(REPO, 'cv-engine/.venv/bin/python')
const STAFF_CREDENTIALS_FILE = path.join(HERE, '.staff-credentials.json')

function randomPassword(): string {
  const alphabet = 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
  for (;;) {
    const raw = Array.from(
      { length: 12 },
      () => alphabet[Math.floor(Math.random() * alphabet.length)],
    ).join('')
    if (/[0-9]/.test(raw) && /[a-zA-Z]/.test(raw)) return raw
  }
}

function randomStaffPhone(): string {
  // 11 local digits starting 13 (valid mainland mobile), E.164 for the env.
  return `+8613${Math.floor(Math.random() * 1_000_000_000)
    .toString()
    .padStart(9, '0')}`
}

interface StaffCredential {
  phone: string
  password: string
}

function bootstrapStaff(): void {
  let creds: Record<string, StaffCredential>
  if (fs.existsSync(STAFF_CREDENTIALS_FILE)) {
    creds = JSON.parse(fs.readFileSync(STAFF_CREDENTIALS_FILE, 'utf8'))
  } else {
    creds = {
      ops: { phone: randomStaffPhone(), password: randomPassword() },
      reviewer: { phone: randomStaffPhone(), password: randomPassword() },
    }
  }
  execFileSync(
    VENV_PY,
    ['scripts/bootstrap_staff.py'],
    {
      cwd: MINNA_CORE,
      env: {
        ...process.env,
        PYTHONPATH: MINNA_CORE,
        MINNA_ENV: 'development',
        MINNA_DATABASE_URL:
          process.env.MINNA_E2E_DATABASE_URL ||
          'postgresql+psycopg://postgres@127.0.0.1:5432/minna_e2e',
        MINNA_BOOTSTRAP_OPS_PHONE: creds.ops.phone,
        MINNA_BOOTSTRAP_OPS_PASSWORD: creds.ops.password,
        MINNA_BOOTSTRAP_REVIEWER_PHONE: creds.reviewer.phone,
        MINNA_BOOTSTRAP_REVIEWER_PASSWORD: creds.reviewer.password,
      },
      stdio: 'pipe',
    },
  )
  fs.writeFileSync(STAFF_CREDENTIALS_FILE, JSON.stringify(creds, null, 2))
  console.log('[e2e-global-setup] staff accounts bootstrapped (credentials in .staff-credentials.json)')
}

export default function globalSetup() {
  try {
    bootstrapStaff()
  } catch (error) {
    console.warn('[e2e-global-setup] staff bootstrap failed:', (error as Error).message)
    throw error
  }

  // Reset volatile rows in the dedicated minna_e2e database so the queue slot
  // and the alerts desk start clean on every run. The database is E2E-private
  // (see playwright.config.ts), so this never touches the resident dev stack.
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
